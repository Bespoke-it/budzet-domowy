"""Ekran Wydarzenia (rola EDYCJA lub ADMIN): wakacje, urodziny, święta, remonty.

Wydarzenie ma zakres dat; operację można do niego przypisać w Dodaj (pole „Wydarzenie”, podpowiedź wg daty).
Z Dodaj („+ nowe wydarzenie”, ?z=dodaj): panel z datą operacji, po zapisie zamyka się, a Dodaj wybiera nowe
wydarzenie (zdarzenie wydarzenieDodane) — wpisana kwota i reszta pól zostają.
Wykresy pokazują koszt wydarzenia osobno od „zwykłych” wydatków. Wydarzeń się nie usuwa —
wyłączone znika z listy w Dodaj, operacje zostają przypisane (app.usp_ZapiszWydarzenie, 16_*.sql).
"""
import json
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from . import db
from .context_processors import zalogowany
from .dodaj import _data, _int
from .panel import do_panelu, zamknij, z_panelu
from .views import _pokaz
from .wykresy import TYPY_WYDARZEN

KOLUMNY = "wydarzenie_id, nazwa, typ, data_od, data_do, rok, dni, aktywne, liczba_operacji, koszt_lacznie"


def tylko_edycja(widok):
    @wraps(widok)
    def sprawdz(request, *args, **kwargs):
        if (zalogowany(request) or {}).get("rola") not in ("EDYCJA", "ADMIN"):
            raise PermissionDenied("Wydarzenia zmienia osoba z rolą EDYCJA albo ADMIN.")
        return widok(request, *args, **kwargs)
    return login_required(sprawdz)


def _wydarzenie(wydarzenie_id):
    w = db.jeden(f"SELECT {KOLUMNY} FROM rpt.v_Wydarzenia WHERE wydarzenie_id = ?", wydarzenie_id)
    if not w:
        raise Http404("Nie ma takiego wydarzenia.")
    return w


def kontekst(komunikat=None, blad=None, wyroznij=None):
    wiersze = db.zapytanie(f"SELECT {KOLUMNY} FROM rpt.v_Wydarzenia ORDER BY data_od DESC, nazwa")
    for w in wiersze:
        w["typ_nazwa"] = TYPY_WYDARZEN.get(w["typ"], w["typ"].lower())
    lata = []
    for w in wiersze:
        if not lata or lata[-1]["rok"] != w["rok"]:
            lata.append({"rok": w["rok"], "wydarzenia": [], "koszt": 0})
        lata[-1]["wydarzenia"].append(w)
        lata[-1]["koszt"] += w["koszt_lacznie"] or 0
    return {"aktywna": "przeglad", "lata": lata, "komunikat": komunikat, "blad": blad, "wyroznij": wyroznij}


def _lista(request, **kw):
    return render(request, "budzet/_wydarzenia.html", kontekst(**kw))


@tylko_edycja
@require_GET
def strona(request):
    return _pokaz(request, "budzet/wydarzenia.html", kontekst(), "budzet/_wydarzenia.html")


def _z_dodaj(request):
    return (request.POST if request.method == "POST" else request.GET).get("z") == "dodaj"


def _panel(request, *, wydarzenie=None, blad=None):
    """Panel od dołu; po błędzie wraca z tym, co wpisano. Z Dodaj: daty = data operacji."""
    wpisane = request.POST if z_panelu(request) else {}
    dzis = (_data(request.GET.get("data")) if _z_dodaj(request) else None) or timezone.localdate()
    odpowiedz = render(request, "budzet/_panel_wydarzenie.html", {
        "w": wydarzenie, "blad": blad, "typy": list(TYPY_WYDARZEN.items()), "z_dodaj": _z_dodaj(request),
        "nazwa": wpisane.get("nazwa", wydarzenie["nazwa"] if wydarzenie else ""),
        "typ": wpisane.get("typ", wydarzenie["typ"] if wydarzenie else "WAKACJE"),
        "data_od": wpisane.get("data_od", (wydarzenie["data_od"] if wydarzenie else dzis).isoformat()),
        "data_do": wpisane.get("data_do", (wydarzenie["data_do"] if wydarzenie else dzis).isoformat()),
        "aktywne": (wpisane.get("aktywne") == "1") if wpisane else (bool(wydarzenie["aktywne"]) if wydarzenie else True),
    })
    return do_panelu(odpowiedz) if blad else odpowiedz


@tylko_edycja
@require_GET
def nowe(request):
    return _panel(request)


@tylko_edycja
@require_GET
def edycja(request, wydarzenie_id):
    return _panel(request, wydarzenie=_wydarzenie(wydarzenie_id))


@tylko_edycja
@require_POST
def zapisz(request):
    p = request.POST
    wydarzenie_id = _int(p.get("wydarzenie_id"))
    stare = _wydarzenie(wydarzenie_id) if wydarzenie_id else None
    nazwa = " ".join((p.get("nazwa") or "").split())
    typ = p.get("typ") if p.get("typ") in TYPY_WYDARZEN else None
    data_od, data_do = _data(p.get("data_od")), _data(p.get("data_do")) or _data(p.get("data_od"))

    def blad(tekst):
        return _panel(request, wydarzenie=stare, blad=tekst)

    if not nazwa:
        return blad("Podaj nazwę wydarzenia.")
    if len(nazwa) > 100:
        return blad("Nazwa może mieć najwyżej 100 znaków.")
    if not typ:
        return blad("Wybierz rodzaj wydarzenia.")
    if not data_od or not data_do or data_do < data_od:
        return blad("Podaj daty: początek nie może być późniejszy niż koniec.")
    try:
        wynik = db.procedura("app.usp_ZapiszWydarzenie", login=request.user.username, wydarzenie_id=wydarzenie_id,
                             nazwa=nazwa, typ=typ, data_od=data_od, data_do=data_do,
                             aktywne=1 if (p.get("aktywne") == "1" or not stare) else 0)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        return blad(e.komunikat)
    nowe_id = (wynik[0].get("wydarzenie_id") if wynik else None) or wydarzenie_id
    if _z_dodaj(request) and not stare:
        odpowiedz = zamknij(HttpResponse(""))
        odpowiedz["HX-Reswap"] = "none"
        odpowiedz["HX-Trigger"] = json.dumps({"wydarzenieDodane": {"wydarzenie_id": nowe_id, "nazwa": nazwa}})
        return odpowiedz
    komunikat = f"Zapisano wydarzenie „{nazwa}”." if stare else f"Dodano wydarzenie „{nazwa}”."
    return zamknij(_lista(request, komunikat=komunikat, wyroznij=nowe_id))
