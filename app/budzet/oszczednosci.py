"""Zakładka Oszczędności: salda, wpłata / wypłata / odsetki / korekta, historia z anulowaniem.

Ruchy oszczędności nie są wydatkiem ani przychodem (D22) — w Przeglądzie trafiają do „odłożone”.
Wpłać / Wypłać otwierają panel od dołu: konto oszczędnościowe, konto skąd/dokąd, kwota, data, opis.
Zapis: app.usp_RuchOszczednosci (klucz żądania), anulowanie: app.usp_AnulujRuch.
"""
import uuid

from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from . import db
from .context_processors import zalogowany
from .dodaj import _data, _int, kwota_z_tekstu
from .panel import do_panelu, zamknij
from .templatetags.budzet_tags import zl
from .views import MIESIACE_W

TYPY = {"WPLATA": "Wpłata", "WYPLATA": "Wypłata", "ODSETKI": "Odsetki", "KOREKTA": "Korekta"}


def _konta():
    return db.zapytanie(
        "SELECT konto_id, nazwa, wlasciciel, saldo_otwarcia, saldo, wplaty, wyplaty, odsetki, korekty, "
        "       odlozone_ten_miesiac FROM rpt.v_SaldaOszczednosci ORDER BY nazwa")


def kontekst(komunikat=None, blad=None):
    konta = _konta()
    ruchy = db.zapytanie(
        "SELECT TOP (30) ruch_id, konto_id, konto, data, typ, kwota_ze_znakiem, konto_powiazane, opis, "
        "       wprowadzil, wprowadzil_osoba FROM rpt.v_RuchyOszczednosci ORDER BY data DESC, ruch_id DESC")
    for r in ruchy:
        r["typ_nazwa"] = TYPY.get(r["typ"], r["typ"])
        r["tytul"] = r["opis"] or _tytul_ruchu(r)
    return {
        "aktywna": "oszczednosci", "konta": konta, "ruchy": ruchy,
        "razem": sum((k["saldo"] for k in konta), start=0),
        "odlozone_razem": sum((k["odlozone_ten_miesiac"] for k in konta), start=0),
        "w_miesiacu": MIESIACE_W[timezone.localdate().month - 1],
        "komunikat": komunikat, "blad": blad,
    }


def _tytul_ruchu(r):
    if r["konto_powiazane"] and r["typ"] in ("WPLATA", "WYPLATA"):
        return f"{r['typ_nazwa']} {'z' if r['typ'] == 'WPLATA' else 'na'} {r['konto_powiazane']}"
    return r["typ_nazwa"]


def _czy_htmx(request):
    return request.headers.get("HX-Request") == "true" and not request.headers.get("HX-History-Restore-Request")


@login_required
def strona(request):
    return render(request, "budzet/oszczednosci.html", kontekst())


def _odpowiedz(request, komunikat=None, blad=None):
    return zamknij(render(request, "budzet/_oszczednosci.html", kontekst(komunikat=komunikat, blad=blad)))


def _panel(request, typ, wartosci=None, blad=None):
    """Panel od dołu: wpłata / wypłata / odsetki / korekta (korekta tylko EDYCJA i ADMIN)."""
    ja = zalogowany(request) or {}
    konta = _konta()
    rachunki = db.zapytanie(
        "SELECT konto_id, nazwa FROM rpt.v_Konta WHERE aktywne = 1 AND typ IN ('BIEZACY', 'GOTOWKA') "
        "ORDER BY CASE WHEN wlasciciel_osoba_id = ? THEN 0 ELSE 1 END, nazwa", ja.get("osoba_id"))
    typy = ["WPLATA", "WYPLATA", "ODSETKI"] + (["KOREKTA"] if ja.get("rola") in ("EDYCJA", "ADMIN") else [])
    typ = typ if typ in typy else "WPLATA"
    w = wartosci or {}
    konto_id = _int(w.get("konto_id"))
    if konto_id not in {k["konto_id"] for k in konta}:
        konto_id = konta[0]["konto_id"] if konta else None
    powiazane = _int(w.get("konto_powiazane_id"))
    if "konto_powiazane_id" not in w and rachunki:
        powiazane = rachunki[0]["konto_id"]
    odpowiedz = render(request, "budzet/_panel_ruch.html", {
        "typ": typ, "typy": [(t, TYPY[t]) for t in typy], "konta": konta, "rachunki": rachunki,
        "konto_id": konto_id, "powiazane": powiazane, "blad": blad,
        "kwota": w.get("kwota", ""), "data": _data(w.get("data")) or timezone.localdate(),
        "opis": w.get("opis", ""), "klucz": w.get("klucz") or str(uuid.uuid4()),
    })
    return do_panelu(odpowiedz) if blad else odpowiedz


@login_required
@require_GET
def formularz(request):
    return _panel(request, request.GET.get("typ", "WPLATA"), request.GET)


@login_required
@require_POST
def zapisz(request):
    typ = request.POST.get("typ") if request.POST.get("typ") in TYPY else "WPLATA"
    konto = next((k for k in _konta() if k["konto_id"] == _int(request.POST.get("konto_id"))), None)
    if konto is None:
        return _panel(request, typ, request.POST, "Wybierz konto oszczędnościowe.")
    kwota = kwota_z_tekstu(request.POST.get("kwota"))
    if kwota is None or (typ != "KOREKTA" and kwota <= 0) or (typ == "KOREKTA" and kwota == 0):
        blad = ("Podaj kwotę korekty (np. −50,00 albo 120,00)." if typ == "KOREKTA"
                else "Podaj kwotę większą od zera, np. 500,00.")
        return _panel(request, typ, request.POST, blad)

    parametry = {
        "login": request.user.username,
        "klucz_zadania": request.POST.get("klucz") or str(uuid.uuid4()),
        "konto_id": konto["konto_id"],
        "typ": typ,
        "kwota": kwota,
        "data": _data(request.POST.get("data")) or timezone.localdate(),
    }
    powiazane = _int(request.POST.get("konto_powiazane_id"))
    if powiazane and typ in ("WPLATA", "WYPLATA"):
        parametry["konto_powiazane_id"] = powiazane
    opis = (request.POST.get("opis") or "").strip()[:400]
    if opis:
        parametry["opis"] = opis

    try:
        wynik = db.procedura("app.usp_RuchOszczednosci", **parametry)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        return _panel(request, typ, request.POST, e.komunikat)

    saldo = wynik[0]["saldo"] if wynik and "saldo" in wynik[0] else None
    komunikat = f"{TYPY[typ]} {zl(kwota)} · {konto['nazwa']}" + (f" · saldo {zl(saldo)}" if saldo is not None else "")
    return _odpowiedz(request, komunikat=komunikat)


@login_required
@require_POST
def anuluj(request, ruch_id):
    try:
        db.procedura("app.usp_AnulujRuch", login=request.user.username, ruch_id=ruch_id)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        return _odpowiedz(request, blad=e.komunikat)
    return _odpowiedz(request, komunikat="Ruch anulowany.")


@login_required
@require_GET
def odswiez(request):
    return render(request, "budzet/_oszczednosci.html", kontekst())
