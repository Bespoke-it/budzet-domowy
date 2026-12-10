"""Zadanie nocne — generator harmonogramu, import z inFakt i cotygodniowa kopia zapasowa.

    python manage.py zadania          pętla: codziennie o ZADANIA_GODZINA (kontener budzet_zadania),
                                      a między przebiegami co 30 s zlecenia „Pobierz teraz” z aplikacji;
                                      po przebiegu w dniu KOPIA_DZIEN — kopia zapasowa (budzet/kopie.py)
    python manage.py zadania --raz    jedno uruchomienie teraz (test)
    python manage.py zadania --sucho  tylko pobranie z inFakt i podsumowanie: niczego nie zapisuje
                                      w bazie, nie uruchamia generatora, nie zmienia zadania.json
    python manage.py zadania --sucho --firma 1   jedna firma, także bez włączonego importu
    python manage.py zadania --raz --pelny   ignoruje zapamiętane odciski (wysyła koszty od nowa)
"""
import signal
import sys
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from budzet import kopie, zadania


class Command(BaseCommand):
    help = "Dopisuje terminy harmonogramu (planowanie.usp_GenerujHarmonogram) i importuje dane z inFakt — raz albo co noc."

    def add_arguments(self, parser):
        parser.add_argument("--raz", action="store_true", help="uruchom teraz jeden raz i zakończ")
        parser.add_argument("--sucho", action="store_true",
                            help="tylko import inFakt „na sucho”: pobiera i podsumowuje, nic nie zapisuje")
        parser.add_argument("--pelny", action="store_true", help="wyślij koszty od nowa (bez zapamiętanych odcisków)")
        parser.add_argument("--firma", type=int, help="import inFakt tylko tej firmy (numer jak w INFAKT_KLUCZ_<numer>)")

    def _log(self, tekst):
        self.stdout.write(f"{timezone.localtime():%Y-%m-%d %H:%M:%S} {tekst}")

    def handle(self, *args, **opcje):
        # docker stop wysyła SIGTERM; proces nr 1 w kontenerze bez obsługi sygnału by go zignorował
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        miesiecy = settings.ZADANIA["MIESIECY"]
        try:
            godzina = zadania.godzina_uruchomienia()
        except ValueError as e:
            raise CommandError(str(e))
        c = settings.BUDZET_DB
        self._log(f"Zadanie nocne: {c['HOST']}:{c['PORT']}, baza {c['NAME']}, login {c['USER']}, "
                  f"codziennie o {godzina:%H:%M}, {miesiecy} mies. do przodu; kopie: {kopie.opis_harmonogramu()}")

        stan = zadania.wczytaj_stan()
        if opcje["sucho"]:
            firmy = [opcje["firma"]] if opcje.get("firma") else None
            stan, linia = zadania.przebieg(stan, timezone.now(), miesiecy, sucho=True, pelny=opcje["pelny"], firmy=firmy)
            self._log(linia)
            if stan["infakt"]["wynik"] == "BLAD":
                raise CommandError(stan["infakt"]["komunikat"])
            return
        if opcje["raz"]:
            firmy = [opcje["firma"]] if opcje.get("firma") else None
            stan, linia = zadania.przebieg(stan, timezone.now(), miesiecy, pelny=opcje["pelny"], firmy=firmy)
            zadania.zapisz_stan(stan)
            self._log(linia)
            if stan["wynik"] != "OK":
                raise CommandError(stan["komunikat"])
            if (stan.get("infakt") or {}).get("wynik") == "BLAD":
                raise CommandError("Import inFakt: " + stan["infakt"]["komunikat"])
            return

        teraz = timezone.now()
        nastepne = teraz if zadania.czy_nadrobic(stan, teraz) else zadania.nastepne_uruchomienie(teraz, godzina)
        if nastepne == teraz:
            self._log("Ostatni udany przebieg ponad 24 godziny temu (albo brak) — uruchamiam od razu.")
        proba = 0
        while True:
            teraz = timezone.now()
            if teraz >= nastepne:
                proba += 1
                # świeży odczyt: uwzględnia ręczne uruchomienie (--raz) w międzyczasie
                stan, linia = zadania.przebieg(zadania.wczytaj_stan(), teraz, miesiecy)
                if not zadania.czy_ponowic(stan):
                    proba = 0
                    nastepne = zadania.nastepne_uruchomienie(teraz, godzina)
                elif proba < zadania.PROB_MAKS:
                    nastepne = teraz + zadania.PONOW_CO
                    linia += f" — ponowię o {timezone.localtime(nastepne):%H:%M} (próba {proba} z {zadania.PROB_MAKS})"
                else:
                    proba = 0
                    nastepne = zadania.nastepne_uruchomienie(teraz, godzina)
                    linia += " — koniec prób na dziś"
                stan["nastepne"] = nastepne
                zadania.zapisz_stan(stan)
                self._log(linia)
                if kopie.czy_pora(kopie.wczytaj_stan(), teraz):
                    try:
                        self._log(kopie.opis_wyniku(kopie.wykonaj(teraz)))
                    except Exception as e:          # kopia nie może zatrzymać zadania nocnego
                        self._log(f"BŁĄD kopii zapasowej: {e}")
                self._log(f"Następne uruchomienie: {timezone.localtime(nastepne):%d.%m.%Y %H:%M}")
            else:
                # „Pobierz teraz” z aplikacji: zlecenia w bazie, sprawdzane co ZLECENIA_CO sekund
                firmy = zadania.zlecenia()
                if firmy:
                    stan, linia = zadania.przebieg_zlecen(zadania.wczytaj_stan(), teraz, firmy)
                    stan["nastepne"] = nastepne
                    zadania.zapisz_stan(stan)
                    self._log(linia)
                elif not stan.get("nastepne") or stan["nastepne"] != nastepne:
                    stan["nastepne"] = nastepne
                    zadania.zapisz_stan(stan)
                    self._log(f"Następne uruchomienie: {timezone.localtime(nastepne):%d.%m.%Y %H:%M}")
            time.sleep(max(1, min(zadania.ZLECENIA_CO, (nastepne - timezone.now()).total_seconds())))
