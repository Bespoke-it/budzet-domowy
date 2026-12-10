"""Zakładki Stałe i Raty: zapłacone / otrzymane, inna kwota, cofnięcie, pominięcie.

Każda akcja wywołuje procedurę app.usp_* i odsyła całą zawartość miesiąca
(_stale.html albo _raty.html), bo zmieniają się też sumy i „ile zostało”.

- klik w kwotę → app.usp_OplacPozycje z kwotą z planu (data = termin, karta z planu),
- pozycja szacunkowa albo ołówek → panel od dołu: kwota, „tylko ten miesiąc” / „od teraz na stałe”,
  data, karta lub konto → app.usp_OplacPozycje z podaną kwotą; błąd wraca do panelu,
- klik w zapłaconą kwotę → app.usp_CofnijOplacenie, pomiń / przywróć → app.usp_PominPozycje.
"""
import uuid
from datetime import date
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from . import db
from .context_processors import zalogowany
from .dodaj import _data, kwota_z_tekstu
from .panel import do_panelu, z_panelu, zamknij
from .templatetags.budzet_tags import zl
from .views import MIESIACE, _meta_terminu, kontekst_raty, kontekst_stale

SZABLONY = {"stale": ("budzet/_stale.html", kontekst_stale), "raty": ("budzet/_raty.html", kontekst_raty)}


def _miesiac(tekst, domyslnie):
    try:
        rok, mies = (int(x) for x in str(tekst).split("-"))
        return date(rok, mies, 1)
    except (ValueError, TypeError):
        return domyslnie


def _termin(harmonogram_id):
    t = db.jeden(
        "SELECT harmonogram_id, zobowiazanie_id, nazwa, zakladka, rodzaj, osoba_id, osoba, obiekt, firma_id, firma, "
        "       czy_firmowe, czy_szacunkowa, co_ile_miesiecy, termin, miesiac, nr_raty, liczba_rat, kwota_brutto, kwota_netto, "
        "       stawka_vat, status, domyslne_zrodlo_id, domyslne_konto_id "
        "FROM rpt.v_Harmonogram WHERE harmonogram_id = ?", harmonogram_id)
    if not t:
        raise Http404("Nie ma takiego terminu.")
    return t


def _odpowiedz(request, termin_lub_widok, m, komunikat=None, blad=None):
    widok = termin_lub_widok if isinstance(termin_lub_widok, str) else termin_lub_widok["zakladka"].lower()
    szablon, budowniczy = SZABLONY.get(widok, SZABLONY["stale"])
    kontekst = budowniczy(m)
    kontekst.update({"komunikat": komunikat, "blad": blad})
    return zamknij(render(request, szablon, kontekst))


def _wywolaj(request, t, m, nazwa, komunikat, **parametry):
    try:
        db.procedura(nazwa, login=request.user.username, **parametry)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        if z_panelu(request):
            return _panel(request, t, m, blad=e.komunikat)
        return _odpowiedz(request, t, m, blad=e.komunikat)
    return _odpowiedz(request, t, m, komunikat=komunikat)


def _opis_kwoty(t, kwota=None):
    if kwota is None:
        return zl(t["kwota_brutto"])
    return zl(kwota) + (" netto" if t["czy_firmowe"] else "")


@login_required
@require_POST
def oplac(request, harmonogram_id):
    t = _termin(harmonogram_id)
    m = _miesiac(request.POST.get("m"), t["miesiac"])
    parametry = {"klucz_zadania": request.POST.get("klucz") or str(uuid.uuid4()), "harmonogram_id": harmonogram_id}

    kwota = None
    if request.POST.get("kwota") not in (None, ""):
        kwota = kwota_z_tekstu(request.POST.get("kwota"))
        if kwota is None or kwota <= 0:
            blad = f"{t['nazwa']}: podaj kwotę większą od zera, np. 245,30."
            return _panel(request, t, m, blad=blad) if z_panelu(request) else _odpowiedz(request, t, m, blad=blad)
        parametry["kwota"] = kwota
        parametry["na_stale"] = 1 if request.POST.get("na_stale") == "1" else 0
    data_operacji = request.POST.get("data")
    if data_operacji:
        try:
            parametry["data_operacji"] = date.fromisoformat(data_operacji)
        except ValueError:
            return _panel(request, t, m, blad="Nieprawidłowa data.") if z_panelu(request) else \
                _odpowiedz(request, t, m, blad="Nieprawidłowa data.")
    for pole in ("zrodlo_id", "konto_id"):
        if request.POST.get(pole):
            parametry[pole] = int(request.POST[pole])

    slowo = "Otrzymane" if t["rodzaj"] == "PRZYCHOD" else "Zapłacone"
    komunikat = f"{slowo}: {t['nazwa']} · {_opis_kwoty(t, kwota)}"
    if parametry.get("na_stale"):
        komunikat += " — nowa kwota także w kolejnych terminach"
    return _wywolaj(request, t, m, "app.usp_OplacPozycje", komunikat, **parametry)


@login_required
@require_POST
def cofnij(request, harmonogram_id):
    t = _termin(harmonogram_id)
    m = _miesiac(request.POST.get("m"), t["miesiac"])
    return _wywolaj(request, t, m, "app.usp_CofnijOplacenie", f"Cofnięto: {t['nazwa']}", harmonogram_id=harmonogram_id)


@login_required
@require_POST
def pomin(request, harmonogram_id):
    t = _termin(harmonogram_id)
    m = _miesiac(request.POST.get("m"), t["miesiac"])
    pomin_ = 0 if request.POST.get("pomin") == "0" else 1
    komunikat = f"{'Pominięte' if pomin_ else 'Przywrócone'}: {t['nazwa']}"
    return _wywolaj(request, t, m, "app.usp_PominPozycje", komunikat, harmonogram_id=harmonogram_id, pomin=pomin_)


def _panel(request, t, m, blad=None):
    """Panel od dołu z formularzem terminu; po błędzie zapisu z wpisanymi wartościami."""
    ja = zalogowany(request)
    wpisane = request.POST if request.method == "POST" else {}
    kwota = t["kwota_netto"] if t["czy_firmowe"] else t["kwota_brutto"]
    zrodla, konta = [], []
    if t["rodzaj"] == "WYDATEK":
        zrodla = db.zapytanie(
            "SELECT zrodlo_id, nazwa, typ, czy_domyslne FROM rpt.v_ZrodlaPlatnosci "
            "WHERE osoba_id = ? AND aktywne = 1 ORDER BY kolejnosc, nazwa", t["osoba_id"])
        wybrane = t["domyslne_zrodlo_id"] or next((z["zrodlo_id"] for z in zrodla if z["czy_domyslne"]), None)
        pole = "zrodlo_id"
    else:
        konta = db.zapytanie(
            "SELECT konto_id, nazwa, typ, wlasciciel_osoba_id, firma_id FROM rpt.v_Konta "
            "WHERE aktywne = 1 AND typ IN ('BIEZACY', 'GOTOWKA') "
            "  AND (wlasciciel_osoba_id = ? OR wlasciciel_osoba_id IS NULL) "
            "ORDER BY CASE typ WHEN 'BIEZACY' THEN 0 ELSE 1 END, nazwa", t["osoba_id"])
        firmowe = [k for k in konta if t["czy_firmowe"] and k["firma_id"] == t["firma_id"]]
        wlasne = [k for k in konta if k["wlasciciel_osoba_id"] == t["osoba_id"] and k["firma_id"] is None]
        wybrane = t["domyslne_konto_id"] or next(iter(k["konto_id"] for k in (firmowe or wlasne or konta)), None)
        pole = "konto_id"
    if wpisane.get(pole, "").isdigit():
        wybrane = int(wpisane[pole])
    odpowiedz = render(request, "budzet/_panel_termin.html", {
        "t": t, "meta": _meta_terminu(t), "blad": blad,
        "kwota_tekst": wpisane.get("kwota") or f"{Decimal(kwota):.2f}".replace(".", ","),
        "data": _data(wpisane.get("data")) or t["termin"],
        "na_stale": wpisane.get("na_stale") == "1",
        "zrodla": zrodla, "konta": konta, "wybrane": wybrane,
        "moze_na_stale": (ja or {}).get("rola") in ("EDYCJA", "ADMIN"),
        "miesiac_nazwa": MIESIACE[t["miesiac"].month - 1],
        "widok": t["zakladka"].lower(), "m": request.GET.get("m") or wpisane.get("m") or t["miesiac"].strftime("%Y-%m"),
        "klucz": wpisane.get("klucz") or str(uuid.uuid4()),
    })
    return do_panelu(odpowiedz) if blad else odpowiedz


@login_required
@require_GET
def edycja(request, harmonogram_id):
    """Panel od dołu: kwota (firmowe: netto), zakres zmiany, data, karta albo konto."""
    t = _termin(harmonogram_id)
    if t["status"] != "DO_ZAPLATY":
        raise Http404("Ten termin jest już zapłacony albo pominięty.")
    return _panel(request, t, t["miesiac"])


@login_required
@require_GET
def lista(request):
    """Odświeżenie zawartości miesiąca (np. „Anuluj” w formularzu terminu)."""
    widok = request.GET.get("widok", "stale")
    m = _miesiac(request.GET.get("m"), timezone.localdate().replace(day=1))
    return _odpowiedz(request, widok if widok in SZABLONY else "stale", m)
