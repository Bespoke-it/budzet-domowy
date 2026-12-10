"""Test klucza API inFakt (tylko odczyt, GET) — używa go budzet.sh przy wpisywaniu klucza.

    python manage.py infakt_test --lista       firmy w bazie: numer, nazwa, import, czy jest klucz
    python manage.py infakt_test --firma 1     sprawdza klucz: INFAKT_TEST_KLUCZ (podany przez budzet.sh
                                               tylko na czas testu) albo INFAKT_KLUCZ_1 z zadania.env

Kody wyjścia: 0 = klucz działa (odpowiada co najmniej jeden zasób), 2 = inFakt odrzucił klucz (HTTP 401),
1 = brak klucza albo brak połączenia z inFakt. Klucz nie jest wypisywany ani zapisywany — do zadania.env
wpisuje go budzet.sh dopiero po udanym teście.
"""
import os
import sys

from django.core.management.base import BaseCommand

from budzet import db, infakt, zadania

ZASOBY = (
    ("Księga KPiR", "books"),
    ("PIT miesięczny", "income_taxes"),
    ("Składki ZUS", "insurance_fees"),
    ("JPK (VAT)", infakt.SCIEZKA_JPK),
    ("Koszty", "costs"),
)


class Command(BaseCommand):
    help = "Sprawdza klucz API inFakt (GET, bez zapisu) albo wypisuje firmy z bazy (--lista)."

    def add_arguments(self, parser):
        parser.add_argument("--firma", type=int, help="numer firmy (jak w INFAKT_KLUCZ_<numer>)")
        parser.add_argument("--lista", action="store_true", help="firmy w bazie i stan kluczy")

    def _firmy(self):
        """[(firma_id, nazwa, opis importu)] z bazy; None, gdy baza niedostępna."""
        try:
            firmy = db.zapytanie("SELECT firma_id, nazwa FROM rpt.v_Firmy WHERE aktywna = 1 ORDER BY firma_id")
            konta = {k["firma_id"]: k for k in db.zapytanie("SELECT firma_id, aktywne, od_daty FROM rpt.v_InfaktKonta")}
        except db.BladBazy as e:
            self.stderr.write(f"Baza niedostępna: {e.komunikat}")
            return None
        wynik = []
        for f in firmy:
            k = konta.get(f["firma_id"])
            opis = (f"import od {k['od_daty']:%d.%m.%Y}" if k and k["aktywne"] else "import wyłączony")
            wynik.append((f["firma_id"], f["nazwa"], opis))
        return wynik

    def handle(self, *args, **opcje):
        if opcje["lista"]:
            firmy = self._firmy()
            if firmy is None:
                sys.exit(1)
            if not firmy:
                self.stdout.write("Brak firm w bazie (arkusz Firmy w pliku danych).")
            for firma_id, nazwa, opis in firmy:
                klucz = "klucz jest" if zadania.klucz_infakt(firma_id) else "bez klucza"
                self.stdout.write(f"  {firma_id}  {nazwa:<24} {opis:<22} {klucz}")
            return
        firma = opcje.get("firma")
        if not firma:
            self.stderr.write("Podaj --firma <numer> albo --lista.")
            sys.exit(1)
        klucz = os.environ.get("INFAKT_TEST_KLUCZ", "").strip() or zadania.klucz_infakt(firma)
        if not klucz:
            self.stderr.write(f"Brak klucza (INFAKT_KLUCZ_{firma} w zadania.env).")
            sys.exit(1)
        klient = infakt.Klient(klucz, zadania.adres_infakt(), timeout=20)
        self.stdout.write(f"Klucz inFakt dla firmy {firma} — sprawdzam (tylko odczyt):")
        dziala = 0
        for nazwa, sciezka in ZASOBY:
            try:
                odp = klient.get(sciezka, {"limit": 1, "offset": 0})
                rekordy = infakt.lista_z_odpowiedzi(odp)
                self.stdout.write(f"  ✓ {nazwa:<16} działa" + ("" if rekordy else " (pusta lista)"))
                dziala += 1
            except infakt.BladInfakt as e:
                if e.kod == 401:
                    self.stdout.write(f"  ✗ {nazwa:<16} inFakt odrzucił klucz (HTTP 401)")
                    self.stdout.write("Klucz jest zły albo nieaktywny — skopiuj go jeszcze raz z inFakt (Ustawienia → API).")
                    sys.exit(2)
                if e.kod == 403:
                    self.stdout.write(f"  ! {nazwa:<16} brak uprawnień (HTTP 403) — ten zasób będzie pomijany")
                elif e.kod == 404:
                    self.stdout.write(f"  ! {nazwa:<16} nie znaleziono (HTTP 404)")
                else:
                    self.stdout.write(f"  ✗ {nazwa:<16} {e}")
                    if e.kod is None and not dziala:    # brak połączenia — kolejne zasoby skończą się tak samo
                        self.stdout.write("Brak połączenia z inFakt — sprawdź internet NAS-a i zaporę "
                                          "(ruch do api.infakt.pl).")
                        sys.exit(1)
        if dziala:
            self.stdout.write(f"Klucz działa ({dziala} z {len(ZASOBY)} zasobów, zapytań: {klient.zapytan}).")
            return
        self.stdout.write("Żaden zasób nie odpowiedział — klucz nie daje dostępu do danych tej firmy.")
        sys.exit(1)
