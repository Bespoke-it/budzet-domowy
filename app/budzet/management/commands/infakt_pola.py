"""Diagnostyka API inFakt: same nazwy pól (bez wartości) w odpowiedziach, z których korzysta import.

    python manage.py infakt_pola                       wszystkie firmy z kluczem INFAKT_KLUCZ_<numer>
    python manage.py infakt_pola --firma 1             jedna firma
    python manage.py infakt_pola --firma 1 --uuid …    szczegóły konkretnego kosztu (np. tankowanie)

Nie potrzebuje bazy ani włączonego importu — tylko klucza w zadania.env. Tylko odczyt (GET).
Wartości są ukryte; widać je tylko przy polach pojazdu, odliczenia VAT, stawek i statusów —
żeby ustalić, skąd import ma brać pojazd i odliczenie VAT. Na końcu: co rozpozna import.
"""
import os
import re

from django.core.management.base import BaseCommand, CommandError

from budzet import infakt, zadania

ZASOBY = (                     # (nazwa, ścieżka listy, czy pobrać szczegół pierwszego rekordu)
    ("Koszty — lista", "costs", True),
    ("Księga KPiR", "books", True),
    ("Pliki JPK", infakt.SCIEZKA_JPK, True),
    ("PIT miesięczny", "income_taxes", True),
    ("Składki ZUS", "insurance_fees", True),
)


class Command(BaseCommand):
    help = "Pokazuje strukturę odpowiedzi API inFakt (nazwy pól bez wartości) — do ustalenia mapowania importu."

    def add_arguments(self, parser):
        parser.add_argument("--firma", type=int, help="numer firmy jak w INFAKT_KLUCZ_<numer>")
        parser.add_argument("--uuid", help="uuid kosztu do pokazania szczegółów (domyślnie pierwszy z listy)")

    def handle(self, *args, **opcje):
        if opcje.get("firma"):
            firmy = [opcje["firma"]]
        else:
            firmy = sorted(int(m.group(1)) for k in os.environ if (m := re.fullmatch(r"INFAKT_KLUCZ_(\d+)", k))
                           and os.environ[k].strip())
        if not firmy:
            raise CommandError("Brak kluczy INFAKT_KLUCZ_<numer> w zadania.env "
                               "(wpisz: sudo sh haslo.sh zadania.env INFAKT_KLUCZ_1, potem sudo docker compose up -d zadania).")
        for firma_id in firmy:
            klucz = zadania.klucz_infakt(firma_id)
            self.stdout.write(f"\n===== Firma {firma_id} (INFAKT_KLUCZ_{firma_id}) =====")
            if not klucz:
                self.stdout.write("  brak klucza — pomijam")
                continue
            klient = infakt.Klient(klucz, zadania.adres_infakt())
            for nazwa, sciezka, szczegol in ZASOBY:
                self._zasob(klient, nazwa, sciezka, szczegol, opcje.get("uuid") if sciezka == "costs" else None)
            self.stdout.write(f"\n  zapytań do API: {klient.zapytan}")
        self.stdout.write("\nWartości ukryte (poza polami pojazdu, odliczenia, stawek i statusów). Wklej wynik do czatu.")

    def _zasob(self, klient, nazwa, sciezka, szczegol, uuid_=None):
        self.stdout.write(f"\n--- {nazwa}: GET {sciezka} ---")
        try:
            odp = klient.get(sciezka, {"limit": 1, "offset": 0})
        except infakt.BladInfakt as e:
            self.stdout.write(f"  błąd: {e}")
            return
        if isinstance(odp, dict):
            koperta = [k for k in odp if not isinstance(odp[k], list)]
            if koperta:
                self.stdout.write("  koperta: " + ", ".join(koperta))
        lista = infakt.lista_z_odpowiedzi(odp)
        if not lista:
            self.stdout.write("  (pusta lista)")
            return
        self._wypisz(lista[0])
        if not szczegol:
            return
        klucz = uuid_ or (lista[0].get("uuid") if sciezka == "costs" else lista[0].get("id"))
        if klucz is None:
            self.stdout.write("  (brak id/uuid — bez szczegółów)")
            return
        self.stdout.write(f"\n--- {nazwa}: GET {sciezka}/<{'uuid' if sciezka == 'costs' else 'id'}> (szczegóły) ---")
        try:
            rekord = infakt.szczegol_z_odpowiedzi(klient.get(f"{sciezka}/{klucz}"))
        except infakt.BladInfakt as e:
            self.stdout.write(f"  błąd: {e}")
            return
        self._wypisz(rekord)
        if sciezka == "costs":
            vat = infakt.kwota(rekord.get("tax_price"))
            pojazd, odliczenie = infakt.pojazd_i_odliczenie(rekord, vat)
            self.stdout.write(f"\n  import rozpozna: pojazd = {pojazd!r}, odliczenie VAT = "
                              f"{'brak' if odliczenie is None else str(odliczenie) + '%'}")

    def _wypisz(self, rekord):
        for linia in infakt.struktura(rekord):
            self.stdout.write("  " + linia)
