"""Spłata raty, leasingu albo kredytu przed terminem (Z1) → app.usp_SplacPrzedTerminem.

Panel od dołu na karcie z zakładki Raty (rola EDYCJA lub ADMIN):
- cała umowa: wszystkie niezapłacone terminy zamyka jedna operacja; koszt w budżecie w miesiącu
  faktycznej zapłaty (D20, D33). Wykup leasingu to ostatnia rata, więc wchodzi w kwotę automatycznie,
- nadpłata częściowa: najbliższy termin zapłacony podaną kwotą, reszta rat dostaje nowy harmonogram
  (liczba rat po płatności i, opcjonalnie, nowa rata).
Kwota: netto przy umowie firmowej, brutto w pozostałych. Cofnięcie — klik w zielony przycisk spłaty
(app.usp_CofnijOplacenie cofa całą spłatę i stan umowy).
"""
import uuid
from decimal import ROUND_HALF_UP, Decimal

from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from . import db
from .dodaj import _data, _int, kwota_z_tekstu
from .panel import do_panelu, z_panelu
from .plan import _miesiac, _odpowiedz
from .templatetags.budzet_tags import zl

KOLUMNY = ("zobowiazanie_id, nazwa, typ, osoba_id, osoba, firma, czy_firmowe, stawka_vat, rata_brutto, kwota_netto, "
           "liczba_rat, pozostalo_rat, do_splaty, wykup_netto, wykup_data, wykup_brutto, domyslne_zrodlo_id, aktywne, "
           "nastepny_termin")


def _umowa(zobowiazanie_id):
    u = db.jeden(f"SELECT {KOLUMNY} FROM rpt.v_Zobowiazania WHERE zobowiazanie_id = ? AND zakladka = 'RATY'", zobowiazanie_id)
    if not u:
        raise Http404("Nie ma takiej umowy.")
    return u


def _tekst_kwoty(d):
    return f"{Decimal(d):.2f}".replace(".", ",")


def _propozycja(u):
    """Kwota do wpisania: do spłaty brutto → netto dla umowy firmowej (podpowiedź, do poprawienia)."""
    do = Decimal(str(u["do_splaty"] or 0))
    if u["czy_firmowe"] and u["stawka_vat"] is not None:
        do = (do * 100 / (100 + Decimal(u["stawka_vat"]))).quantize(Decimal("0.01"), ROUND_HALF_UP)
    return do


def _panel(request, u, m, blad=None):
    wpisane = request.POST if z_panelu(request) else {}
    zrodla = db.zapytanie(
        "SELECT zrodlo_id, nazwa, czy_domyslne FROM rpt.v_ZrodlaPlatnosci WHERE osoba_id = ? AND aktywne = 1 "
        "ORDER BY kolejnosc, nazwa", u["osoba_id"])
    wybrane = _int(wpisane.get("zrodlo_id")) or u["domyslne_zrodlo_id"] or next((z["zrodlo_id"] for z in zrodla if z["czy_domyslne"]), None)
    odpowiedz = render(request, "budzet/_panel_przedterminowa.html", {
        "u": u, "blad": blad, "m": m, "klucz": wpisane.get("klucz") or str(uuid.uuid4()),
        "calosc": wpisane.get("calosc") != "0",
        "kwota_tekst": wpisane.get("kwota") or _tekst_kwoty(_propozycja(u)),
        "data": _data(wpisane.get("data")) or timezone.localdate(),
        "pozostalo_rat": wpisane.get("pozostalo_rat", ""), "nowa_rata": wpisane.get("nowa_rata", ""),
        "zrodla": zrodla, "wybrane": wybrane,
        "rata_netto_lub_brutto": u["kwota_netto"] if u["czy_firmowe"] else u["rata_brutto"],
    })
    return do_panelu(odpowiedz) if blad else odpowiedz


@login_required
@require_GET
def formularz(request, zobowiazanie_id):
    u = _umowa(zobowiazanie_id)
    if not u["aktywne"]:
        raise Http404("Ta umowa jest wyłączona w planie.")
    return _panel(request, u, _miesiac(request.GET.get("m"), timezone.localdate().replace(day=1)).strftime("%Y-%m"))


@login_required
@require_POST
def zapisz(request, zobowiazanie_id):
    u = _umowa(zobowiazanie_id)
    p = request.POST
    m_tekst = p.get("m") or timezone.localdate().strftime("%Y-%m")
    m = _miesiac(m_tekst, timezone.localdate().replace(day=1))

    def blad(tekst):
        return _panel(request, u, m_tekst, blad=tekst)

    calosc = p.get("calosc") != "0"
    kwota = kwota_z_tekstu(p.get("kwota"))
    if kwota is None or kwota <= 0:
        return blad("Podaj kwotę większą od zera, np. 12 500,00.")
    data = _data(p.get("data")) or timezone.localdate()
    if data > timezone.localdate():
        return blad("Data spłaty nie może być z przyszłości — spłatę wpisujesz po zapłaceniu.")
    parametry = {"klucz_zadania": p.get("klucz") or str(uuid.uuid4()), "zobowiazanie_id": zobowiazanie_id,
                 "kwota": kwota, "data_splaty": data, "calosc": 1 if calosc else 0}
    if _int(p.get("zrodlo_id")):
        parametry["zrodlo_id"] = _int(p.get("zrodlo_id"))
    if not calosc:
        pozostalo = _int(p.get("pozostalo_rat"))
        if pozostalo is None or not 1 <= pozostalo <= 600:
            return blad("Podaj, ile rat zostaje po tej płatności (od 1 do 600) — albo spłać całą umowę.")
        parametry["pozostalo_rat"] = pozostalo
        if (p.get("nowa_rata") or "").strip():
            nowa = kwota_z_tekstu(p.get("nowa_rata"))
            if nowa is None or nowa <= 0:
                return blad("Nowa rata musi być kwotą większą od zera (albo zostaw puste — rata bez zmian).")
            parametry["nowa_rata"] = nowa
    try:
        db.procedura("app.usp_SplacPrzedTerminem", login=request.user.username, **parametry)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        return blad(e.komunikat)
    opis = zl(kwota) + (" netto" if u["czy_firmowe"] else "")
    if calosc:
        komunikat = f"Spłacono przed terminem: {u['nazwa']} · {opis}. Koszt w budżecie w miesiącu spłaty ({data:%d.%m.%Y})."
    else:
        komunikat = f"Nadpłata: {u['nazwa']} · {opis}. Zostaje {parametry['pozostalo_rat']} rat — nowy harmonogram."
    return _odpowiedz(request, "raty", m, komunikat=komunikat)
