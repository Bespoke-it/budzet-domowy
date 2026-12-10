"""Ustawienia budżetu z bazy (rpt.v_Ustawienia, wersja 14): start budżetu, start bazy, baza testowa, nazwa.

Odczyt raz na 5 minut na proces. Baza bez wersji 14: wartości dawne — start 01.2027,
baza testowa = nazwa bazy inna niż produkcyjna (budzet_dom albo dawna Budzet). Brak połączenia: te same
wartości, bez zapamiętania.
"""
import time
from datetime import date

from django.conf import settings

from . import db

CZAS = 300
_pamiec = {"kiedy": 0.0, "wartosci": None}


def domyslne():
    return {
        "data_startu_budzetu": date(2027, 1, 1), "start_bazy": date(2027, 1, 1), "terminy_do": None,
        "miesiecy_do_przodu": 13, "baza_testowa": settings.BUDZET_DB["NAME"].lower() not in ("budzet", "budzet_dom"),
        "nazwa_budzetu": "Budżet domowy", "wersja_bazy": None, "z_bazy": False,
    }


def ustawienia():
    teraz = time.monotonic()
    if _pamiec["wartosci"] is not None and teraz - _pamiec["kiedy"] < CZAS:
        return _pamiec["wartosci"]
    wartosci = domyslne()
    try:
        w = db.jeden("SELECT data_startu_budzetu, start_bazy, terminy_do, miesiecy_do_przodu, baza_testowa, "
                     "nazwa_budzetu, wersja_bazy, ustawien FROM rpt.v_Ustawienia")
    except db.BrakPolaczenia:
        return wartosci
    except db.BladBazy:            # baza sprzed wersji 14 — widoku nie ma
        w = None
    if w:
        wartosci["wersja_bazy"] = w["wersja_bazy"]
        if w["ustawien"]:
            wartosci.update({k: w[k] for k in ("data_startu_budzetu", "terminy_do", "miesiecy_do_przodu", "nazwa_budzetu")})
            wartosci["start_bazy"] = w["start_bazy"] or w["data_startu_budzetu"]
            wartosci["baza_testowa"] = bool(w["baza_testowa"])
            wartosci["z_bazy"] = True
    _pamiec.update(kiedy=teraz, wartosci=wartosci)
    return wartosci


def zapamietaj(wartosci):
    """Testy i atrapy: ustawienia bez zapytania do bazy."""
    _pamiec.update(kiedy=time.monotonic(), wartosci={**domyslne(), **wartosci})
