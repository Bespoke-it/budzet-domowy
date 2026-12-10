"""Kopia zapasowa teraz (to samo, co zadanie nocne robi raz w tygodniu) albo lista kopii.

    python manage.py kopia                          kopia bazy i danych aplikacji teraz
    python manage.py kopia --powod przed-aktualizacja   z dopiskiem w nazwie pliku
    python manage.py kopia --lista                  kopie w folderze kopie/ (od najnowszej)

Uruchamiane w kontenerze zadania (budzet.sh → Kopia zapasowa teraz). Kod wyjścia 1 = kopia się nie udała.
"""
from django.core.management.base import BaseCommand, CommandError

from budzet import kopie


class Command(BaseCommand):
    help = "Kopia zapasowa bazy budżetu i danych aplikacji do folderu kopie/ (albo --lista)."

    def add_arguments(self, parser):
        parser.add_argument("--powod", help="dopisek w nazwie pliku: małe litery, cyfry, myślnik")
        parser.add_argument("--lista", action="store_true", help="pokaż kopie w folderze kopie/")

    def handle(self, *args, **opcje):
        if opcje["lista"]:
            lista = kopie.lista()
            if not lista:
                self.stdout.write("Brak kopii w folderze kopie/.")
                return
            for i, k in enumerate((k for k in lista if k["rodzaj"] == "baza"), start=1):
                self.stdout.write(f"{i:3}  {k['kiedy']:%Y-%m-%d %H:%M}  {k['rozmiar'] / 1024 / 1024:7.1f} MB  {k['plik']}")
            aplikacji = [k for k in lista if k["rodzaj"] == "aplikacja"]
            self.stdout.write(f"Dane aplikacji (konta logowania): {len(aplikacji)} kopii"
                              + (f", najnowsza {aplikacji[0]['kiedy']:%Y-%m-%d %H:%M}" if aplikacji else ""))
            self.stdout.write(kopie.opis_harmonogramu())
            return
        wynik = kopie.wykonaj(powod=opcje.get("powod"))
        self.stdout.write(kopie.opis_wyniku(wynik))
        if wynik["wynik"] != "OK":
            raise CommandError(wynik["komunikat"])
