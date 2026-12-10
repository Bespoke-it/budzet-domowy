"""Import z inFakt w aplikacji (Przegląd → Podatki → „Zgodność z inFakt”).

- Ustaw (ADMIN): włączenie importu dla firmy, domyślna kategoria i karta, data początkowa
  (app.usp_ZapiszInfaktKonto) oraz numery rejestracyjne pojazdów firmy (app.usp_ZapiszRejestracje) —
  po nich import rozpoznaje pojazd wybrany w inFakt i jego odliczenie VAT (50% / 100%).
- Pobierz teraz (EDYCJA, ADMIN): app.usp_ZlecImportInfakt zapisuje zlecenie; zadanie w kontenerze
  budzet_zadania sprawdza zlecenia co 30 s i pobiera dane. Wiersz firmy odświeża się sam, aż skończy.
- Pojazdy w kosztach (EDYCJA, ADMIN): koszty z inFakt z pojazdem i odliczeniem VAT; zmiana pojazdu
  przez app.usp_UstawPojazdOperacji.

Klucza API tu nie ma i nie będzie — wpisuje się go na serwerze
(sudo sh haslo.sh zadania.env INFAKT_KLUCZ_<numer firmy>).
"""
import re
from datetime import timedelta
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from . import db, podatki
from .context_processors import zalogowany
from .dodaj import _data, _int
from .panel import do_panelu, z_panelu

ODSWIEZ = "HX-Redirect"
CZEKAJ_NA_ZADANIE = timedelta(minutes=5)     # dłużej = zadanie nie odpowiada, przestajemy odpytywać
DNI_KOSZTOW = 90


def _rola(request, *role, komunikat):
    ja = zalogowany(request) or {}
    if ja.get("rola") not in role:
        raise PermissionDenied(komunikat)
    return ja


def tylko_admin(widok):
    @wraps(widok)
    def sprawdz(request, *args, **kwargs):
        _rola(request, "ADMIN", komunikat="Import z inFakt włącza administrator.")
        return widok(request, *args, **kwargs)
    return login_required(sprawdz)


def edycja(widok):
    @wraps(widok)
    def sprawdz(request, *args, **kwargs):
        _rola(request, "EDYCJA", "ADMIN", komunikat="Ta czynność wymaga roli EDYCJA albo ADMIN.")
        return widok(request, *args, **kwargs)
    return login_required(sprawdz)


def _rej(tekst):
    """Numer rejestracyjny jak w app.fn_Rejestracja: wielkie litery, bez spacji, myślników, kropek, dwukropków."""
    return re.sub(r"[\s\-.:]", "", (tekst or "")).upper()


def _firma(firma_id):
    f = db.jeden("SELECT firma_id, nazwa, wlasciciel_osoba_id FROM rpt.v_Firmy WHERE firma_id = ? AND aktywna = 1", firma_id)
    if not f:
        raise Http404("Nie ma takiej firmy.")
    return f


def _konto(firma_id):
    try:
        k = db.jeden("SELECT firma_id, aktywne, od_daty, domyslna_kategoria_id, domyslne_zrodlo_id, ostatni_import, "
                     "ostatni_blad FROM rpt.v_InfaktKonta WHERE firma_id = ?", firma_id)
    except db.BladBazy:         # baza sprzed wersji 17
        return None
    if k:
        k["ostatni_import"] = podatki.lokalnie(k["ostatni_import"])
    return k


def _pojazdy(firma_id):
    """Pojazdy firmy (i pojazdy bez firmy) z numerem rejestracyjnym — od wersji 18."""
    try:
        return db.zapytanie(
            "SELECT obiekt_id, nazwa, vat_odliczenie_proc, nr_rejestracyjny FROM rpt.v_Obiekty "
            "WHERE typ = 'POJAZD' AND aktywny = 1 AND (firma_id = ? OR firma_id IS NULL) ORDER BY nazwa", firma_id)
    except db.BladBazy:
        return []


def _kategoria_firmy(kategorie, firma):
    """Podkategoria „Firma (JDG) › <nazwa firmy>” (skrypt 18) jako podpowiedź domyślnej kategorii."""
    nazwa = firma["nazwa"].casefold()
    return next((k["kategoria_id"] for k in kategorie
                 if k["nazwa"].casefold() == nazwa and (k.get("kategoria_glowna") or "").startswith("Firma")), None)


def _panel(request, firma, *, blad=None):
    konto = _konto(firma["firma_id"])
    wpisane = request.POST if z_panelu(request) else {}
    kategorie = db.zapytanie(
        "SELECT kategoria_id, nazwa, kategoria_glowna FROM rpt.v_Kategorie "
        "WHERE rodzaj = 'WYDATEK' AND aktywna = 1 AND czy_podkategoria = 1 AND czy_lisc = 1 "
        "ORDER BY kolejnosc_glownej, kategoria_glowna, kolejnosc, nazwa")
    zrodla = db.zapytanie(
        "SELECT zrodlo_id, nazwa FROM rpt.v_ZrodlaPlatnosci WHERE osoba_id = ? AND aktywne = 1 ORDER BY kolejnosc, nazwa",
        firma["wlasciciel_osoba_id"])
    pojazdy = _pojazdy(firma["firma_id"])
    for p in pojazdy:
        p["wpisany"] = wpisane.get(f"rej_{p['obiekt_id']}", p["nr_rejestracyjny"] or "") if wpisane else (p["nr_rejestracyjny"] or "")
    kategoria = (_int(wpisane.get("kategoria_id")) if wpisane
                 else (konto or {}).get("domyslna_kategoria_id") or _kategoria_firmy(kategorie, firma))
    odpowiedz = render(request, "budzet/_panel_infakt.html", {
        "firma": firma, "konto": konto, "blad": blad, "kategorie": kategorie, "zrodla": zrodla, "pojazdy": pojazdy,
        "aktywne": (wpisane.get("aktywne") == "1") if wpisane else bool(konto and konto["aktywne"]),
        "kategoria_id": kategoria,
        "zrodlo_id": _int(wpisane.get("zrodlo_id")) if wpisane else (konto or {}).get("domyslne_zrodlo_id"),
        "od_daty": wpisane.get("od_daty") or ((konto or {}).get("od_daty") or _data("2027-01-01")).isoformat(),
        "zmienna": f"INFAKT_KLUCZ_{firma['firma_id']}",
    })
    return do_panelu(odpowiedz) if blad else odpowiedz


@tylko_admin
@require_GET
def panel(request, firma_id):
    return _panel(request, _firma(firma_id))


@tylko_admin
@require_POST
def zapisz(request, firma_id):
    firma = _firma(firma_id)
    p = request.POST
    aktywne = 1 if p.get("aktywne") == "1" else 0
    kategoria_id, zrodlo_id, od_daty = _int(p.get("kategoria_id")), _int(p.get("zrodlo_id")), _data(p.get("od_daty"))
    if p.get("od_daty") and not od_daty:
        return _panel(request, firma, blad="Podaj poprawną datę początku importu.")
    if aktywne and not (kategoria_id and zrodlo_id):
        return _panel(request, firma, blad="Do włączenia importu wybierz domyślną kategorię i kartę.")
    try:
        db.procedura("app.usp_ZapiszInfaktKonto", login=request.user.username, firma_id=firma_id, aktywne=aktywne,
                     kategoria_id=kategoria_id, zrodlo_id=zrodlo_id, od_daty=od_daty)
        for poj in _pojazdy(firma_id):
            nowy = (p.get(f"rej_{poj['obiekt_id']}") or "").strip()
            if f"rej_{poj['obiekt_id']}" in p and _rej(nowy) != (poj["nr_rejestracyjny"] or ""):
                db.procedura("app.usp_ZapiszRejestracje", login=request.user.username, obiekt_id=poj["obiekt_id"],
                             nr_rejestracyjny=nowy or None)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        return _panel(request, firma, blad=e.komunikat)
    # zmiana dotyczy całej strony Podatki (sekcja zgodności z inFakt), więc odświeżamy ją w całości
    odpowiedz = HttpResponse(status=204)
    odpowiedz[ODSWIEZ] = reverse("podatki")
    return odpowiedz


# --- „Pobierz teraz” ----------------------------------------------------------------------

def _wiersz(request, firma_id, *, blad=None, po_odpytaniu=False):
    konta = podatki.inFakt_konta(firma_id)
    if not konta:
        raise Http404("Nie ma takiej firmy.")
    k = konta[0]
    ja = zalogowany(request) or {}
    zlecone = bool(k.get("czy_zlecone"))
    czeka = zlecone and k.get("zlecono") and timezone.now() - k["zlecono"] > CZEKAJ_NA_ZADANIE
    return render(request, "budzet/_infakt_wiersz.html", {
        "k": k, "blad": blad, "zlecone": zlecone, "czeka_za_dlugo": czeka, "odpytuj": zlecone and not czeka,
        "gotowe": po_odpytaniu and not zlecone,
        "moze_planowac": ja.get("rola") in ("EDYCJA", "ADMIN"), "jest_admin": ja.get("rola") == "ADMIN",
    })


@login_required
@require_GET
def wiersz(request, firma_id):
    return _wiersz(request, firma_id, po_odpytaniu=request.GET.get("po") == "1")


@edycja
@require_POST
def zlec(request, firma_id):
    try:
        db.procedura("app.usp_ZlecImportInfakt", login=request.user.username, firma_id=firma_id)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        return _wiersz(request, firma_id, blad=e.komunikat)
    return _wiersz(request, firma_id)


# --- pojazdy w kosztach z inFakt ----------------------------------------------------------

def _koszt(operacja_id):
    k = db.jeden("SELECT operacja_id, firma_id, firma, osoba_id, data, nr_dokumentu, opis, netto, vat, brutto, stawka_vat, "
                 "       vat_odliczenie_proc, vat_odliczony, kwota_budzetowa, obiekt_id, obiekt, pojazd_infakt, pojazd_nieznany "
                 "FROM rpt.v_KosztyImportu WHERE operacja_id = ?", operacja_id)
    if not k:
        raise Http404("Nie ma takiego kosztu.")
    return k


def _wszystkie_pojazdy():
    try:
        return db.zapytanie("SELECT obiekt_id, nazwa, vat_odliczenie_proc FROM rpt.v_Obiekty "
                            "WHERE typ = 'POJAZD' AND aktywny = 1 ORDER BY nazwa")
    except db.BladBazy:
        return []


@edycja
@require_GET
def koszty(request):
    ja = zalogowany(request) or {}
    od = timezone.localdate() - timedelta(days=DNI_KOSZTOW)
    sql = ("SELECT TOP (60) operacja_id, firma, data, nr_dokumentu, opis, netto, vat, brutto, stawka_vat, "
           "       vat_odliczenie_proc, vat_odliczony, obiekt_id, obiekt, pojazd_infakt, pojazd_nieznany "
           "FROM rpt.v_KosztyImportu WHERE data >= ?")
    parametry = [od]
    if ja.get("zakres") == "WLASNE":
        sql += " AND osoba_id = ?"
        parametry.append(ja.get("osoba_id"))
    try:
        lista = db.zapytanie(sql + " ORDER BY pojazd_nieznany DESC, data DESC, operacja_id DESC", *parametry)
    except db.BladBazy:         # baza sprzed wersji 18
        lista = []
    return render(request, "budzet/_panel_koszty_infakt.html", {
        "koszty": lista, "pojazdy": _wszystkie_pojazdy(), "dni": DNI_KOSZTOW})


@edycja
@require_POST
def pojazd(request, operacja_id):
    obiekt_id = _int(request.POST.get("obiekt_id"))
    blad = None
    try:
        db.procedura("app.usp_UstawPojazdOperacji", login=request.user.username, operacja_id=operacja_id,
                     obiekt_id=obiekt_id)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        blad = e.komunikat
    return render(request, "budzet/_koszt_infakt.html", {
        "c": _koszt(operacja_id), "pojazdy": _wszystkie_pojazdy(), "blad": blad, "zapisano": blad is None})
