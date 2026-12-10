"""Wersja bazy budżetu a wersja, której wymaga ta aplikacja — dla budzet.sh (aktualizacja, stan).

    python manage.py wersja_bazy

Wypisuje jedną linię: „budzet_dom: wersja bazy 19, aplikacja 1.0.0 wymaga 19 — aktualna”.
Kody wyjścia: 0 = baza aktualna, 10 = trzeba wgrać nowe skrypty (instalator aktualizuj, hasło sa),
2 = brak połączenia z bazą.
"""
import sys

from django.conf import settings
from django.core.management.base import BaseCommand

from budzet import db
from config.wersja import WERSJA
from instalator.skrypty import STRUKTURA


class Command(BaseCommand):
    help = "Porównuje wersję bazy budżetu z wersją wymaganą przez aplikację (kod 10 = potrzebna aktualizacja bazy)."

    def handle(self, *args, **opcje):
        wymagana = STRUKTURA[-1][0]
        baza = settings.BUDZET_DB["NAME"]
        try:
            w = db.jeden("SELECT wersja_bazy, baza_testowa FROM rpt.v_Ustawienia")
            wersja = w["wersja_bazy"] if w else None
            testowa = bool(w and w["baza_testowa"])
        except db.BrakPolaczenia as e:
            self.stdout.write(f"{baza}: brak połączenia z bazą — {e.komunikat}")
            sys.exit(2)
        except db.BladBazy:                     # baza sprzed wersji 14 (bez rpt.v_Ustawienia)
            wersja, testowa = None, True
        opis = f"{baza}{' (testowa)' if testowa else ''}: wersja bazy {wersja or 'sprzed 14'}, aplikacja {WERSJA} wymaga {wymagana}"
        if wersja is not None and wersja >= wymagana:
            self.stdout.write(opis + " — aktualna")
            return
        self.stdout.write(opis + " — potrzebna aktualizacja bazy")
        sys.exit(10)
