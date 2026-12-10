"""Przegląd: spłata kart kredytowych i rozliczenie VAT.

- karta: klik w kwotę = panel od dołu z łączną kwotą spłaty za termin (domyślnie suma zakupów) i datą
  spłaty (domyślnie dziś) → app.usp_SplataKarty; przy spłaconej karcie ten sam panel poprawia kwotę lub datę,
- VAT: „zamknij okres” / „przelicz” = app.usp_ZamknijVat, „zapłacone” = app.usp_OplacVat.
Każda akcja odsyła całą zawartość Przeglądu z komunikatem.
"""
from datetime import date

from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from . import db
from .dodaj import _data, kwota_z_tekstu
from .panel import do_panelu, z_panelu, zamknij
from .templatetags.budzet_tags import zl
from .views import kontekst_przeglad


def _miesiac(tekst):
    try:
        rok, mies = (int(x) for x in str(tekst).split("-"))
        return date(rok, mies, 1)
    except (ValueError, TypeError):
        return timezone.localdate().replace(day=1)


def _odpowiedz(request, komunikat=None, blad=None):
    kontekst = kontekst_przeglad(_miesiac(request.POST.get("m") or request.GET.get("m")))
    kontekst.update({"komunikat": komunikat, "blad": blad})
    return zamknij(render(request, "budzet/_przeglad.html", kontekst))


def _wywolaj(request, nazwa, komunikat, **parametry):
    try:
        db.procedura(nazwa, login=request.user.username, **parametry)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        return _odpowiedz(request, blad=e.komunikat)
    return _odpowiedz(request, komunikat=komunikat)


def _karta(zrodlo_id, termin):
    k = db.jeden(
        "SELECT zrodlo_id, karta, posiadacz, termin, zakupy, splacono, do_splaty, data_splaty, status "
        "FROM rpt.v_KartyDoSplaty WHERE zrodlo_id = ? AND termin = ?", zrodlo_id, termin)
    if not k:
        raise Http404("Brak zakupów tą kartą z tym terminem spłaty.")
    return k


def _termin(tekst):
    d = _data(tekst)
    if d is None:
        raise Http404("Nieprawidłowy termin.")
    return d


# --- karty kredytowe ------------------------------------------------------------

def _panel(request, k, blad=None):
    """Panel spłaty: łączna kwota za termin i data; po błędzie z wpisanymi wartościami."""
    wpisane = request.POST if request.method == "POST" else {}
    splacona = k["status"] == "SPLACONA"   # poprawka: obecna kwota i data
    kwota = k["splacono"] if splacona else k["zakupy"]
    odpowiedz = render(request, "budzet/_panel_splata.html", {
        "k": k, "m": wpisane.get("m") or request.GET.get("m", ""), "poprawka": splacona, "blad": blad,
        "data": _data(wpisane.get("data")) or (k["data_splaty"] if splacona and k["data_splaty"] else timezone.localdate()),
        "kwota_tekst": wpisane.get("kwota") or f"{kwota:.2f}".replace(".", ","),
    })
    return do_panelu(odpowiedz) if blad else odpowiedz


@login_required
@require_POST
def splac(request, zrodlo_id, termin):
    termin = _termin(termin)
    k = _karta(zrodlo_id, termin)

    def blad(tekst):
        return _panel(request, k, tekst) if z_panelu(request) else _odpowiedz(request, blad=tekst)

    parametry = {"zrodlo_id": zrodlo_id, "termin": termin}
    kwota = None
    if request.POST.get("kwota") not in (None, ""):
        kwota = kwota_z_tekstu(request.POST.get("kwota"))
        if kwota is None or kwota <= 0:
            return blad("Podaj kwotę spłaty większą od zera.")
        parametry["kwota"] = kwota
    tekst_daty = (request.POST.get("data") or "").strip()
    data_splaty = _data(tekst_daty)
    if tekst_daty and data_splaty is None:
        return blad("Podaj prawidłową datę spłaty.")
    if data_splaty:
        parametry["data_splaty"] = data_splaty
    try:
        wynik = db.procedura("app.usp_SplataKarty", login=request.user.username, **parametry)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        return blad(e.komunikat)
    w = wynik[0] if wynik else {}
    kwota = w.get("kwota", kwota if kwota is not None else k["zakupy"])
    data_splaty = w.get("data_splaty") or data_splaty or timezone.localdate()
    return _odpowiedz(request, komunikat=f"Spłacono {k['karta']} za termin {termin:%d.%m.%Y}: {zl(kwota)} · data spłaty {data_splaty:%d.%m.%Y}")


@login_required
@require_GET
def splata_formularz(request, zrodlo_id, termin):
    return _panel(request, _karta(zrodlo_id, _termin(termin)))


# --- VAT --------------------------------------------------------------------------

def _okres_vat(firma_id, okres):
    v = db.jeden(
        "SELECT firma_id, firma, okres, okres_do, termin, do_zaplaty, status "
        "FROM rpt.v_VatFirmy WHERE firma_id = ? AND okres = ?", firma_id, okres)
    if not v:
        raise Http404("Nie ma takiego okresu VAT.")
    return v


@login_required
@require_POST
def vat_zamknij(request, firma_id, okres):
    okres = _termin(okres)
    v = _okres_vat(firma_id, okres)
    try:
        wynik = db.procedura("app.usp_ZamknijVat", login=request.user.username, firma_id=firma_id, okres=okres)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        return _odpowiedz(request, blad=e.komunikat)
    do_zaplaty = wynik[0]["do_zaplaty"] if wynik else v["do_zaplaty"]
    if do_zaplaty is not None and do_zaplaty < 0:
        tresc = f"nadwyżka {zl(-do_zaplaty)} przejdzie na następny okres"
    else:
        tresc = f"do zapłaty {zl(do_zaplaty)} do {v['termin']:%d.%m.%Y}"
    return _odpowiedz(request, komunikat=f"VAT {v['firma']} {v['okres']:%m.%Y}–{v['okres_do']:%m.%Y} zamknięty: {tresc}")


@login_required
@require_POST
def vat_zaplac(request, firma_id, okres):
    okres = _termin(okres)
    v = _okres_vat(firma_id, okres)
    parametry = {"firma_id": firma_id, "okres": okres}
    data_zaplaty = _data(request.POST.get("data"))
    if data_zaplaty:
        parametry["data_zaplaty"] = data_zaplaty
    return _wywolaj(request, "app.usp_OplacVat", f"VAT {v['firma']} zapłacony: {zl(v['do_zaplaty'])}", **parametry)
