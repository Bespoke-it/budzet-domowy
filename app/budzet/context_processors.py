"""Imię, rola i osoba_id zalogowanego (z rpt.v_Osoby), zapamiętane w sesji."""

from .db import BladBazy, jeden
from .ustawienia import ustawienia


def zalogowany(request):
    """Słownik {osoba_id, imie, rola, zakres} albo {} gdy loginu nie ma w cfg.uzytkownik.

    Wynik trzymany w sesji; wyjątek BladBazy przechodzi dalej."""
    osoba = request.session.get("osoba")
    if osoba is None or (osoba and "osoba_id" not in osoba):
        w = jeden("SELECT osoba_id, imie, rola, zakres FROM rpt.v_Osoby WHERE login = ? AND uzytkownik_aktywny = 1",
                  request.user.username)
        osoba = {"osoba_id": w["osoba_id"], "imie": w["imie"], "rola": w["rola"], "zakres": w["zakres"]} if w else {}
        request.session["osoba"] = osoba
    return osoba


def uzytkownik(request):
    u = ustawienia()
    baza = {"baza_testowa": u["baza_testowa"], "nazwa_budzetu": u["nazwa_budzetu"]}
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return baza
    try:
        osoba = zalogowany(request)
    except BladBazy:
        return {**baza, "osoba": None}
    return {**baza, "osoba": osoba or None}
