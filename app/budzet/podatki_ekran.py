"""Ekrany zakładki Podatki: strona roku, symulacja „Co jeśli”, dodanie pozycji do planu.

Obliczenia są w budzet/podatki.py, dane z widoków rpt.v_Podatki*. Zapis — wyłącznie przez
app.usp_ZapiszZobowiazanie (rola EDYCJA lub ADMIN; procedura sama pilnuje uprawnień).
Użytkownik z zakresem WLASNE widzi tylko siebie i nie ma rozliczenia wspólnego.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from . import db, podatki
from .context_processors import zalogowany
from .dodaj import _data, _int, kwota_z_tekstu
from .templatetags.budzet_tags import zl
from .views import _pokaz

STAWKI = (23, 8, 5, 0)
ODLICZENIA = (100, 50, 0)


def _rok(tekst, domyslnie):
    try:
        r = int(tekst)
        return r if 2000 <= r <= 2100 else domyslnie
    except (TypeError, ValueError):
        return domyslnie


def _ograniczenie(ja):
    """(osoba_id do filtra albo None, czy rozliczenie wspólne w ogóle możliwe)."""
    if (ja or {}).get("zakres") == "WLASNE":
        return ja["osoba_id"], False
    return None, True


def kontekst_podatki(ja, rok, wspolnie):
    dzis = timezone.localdate()
    osoba_filtr, wspolne_mozliwe = _ograniczenie(ja)
    wspolnie = wspolnie and wspolne_mozliwe
    p = podatki.parametry_roku(rok)
    wiersze = podatki.wiersze_osob(rok, osoba_filtr)
    osoby = podatki.osoby_z_wierszy(wiersze, podatki.koszty_infakt(rok))
    podatnicy = [o for o in osoby if o["ma_jdg"] or o["zasilek_rok"]]
    kontekst = {
        "aktywna": "przeglad", "podmenu": "podatki", "dzis": dzis, "rok": rok, "rok_poprzedni": rok - 1, "rok_nastepny": rok + 1,
        "wspolnie": wspolnie, "wspolne_mozliwe": wspolne_mozliwe and len(podatnicy) > 1,
        "p": p, "osoby": osoby, "podatnicy": podatnicy,
        "platnosci": podatki.platnosci(dzis), "do_uzgodnienia": podatki.do_uzgodnienia(),
        "infakt_konta": podatki.inFakt_konta(), "infakt_pit": podatki.inFakt_pit(rok),
        "kontrola_vat": podatki.kontrola_vat(),
        "moze_planowac": (ja or {}).get("rola") in ("EDYCJA", "ADMIN"),
        "jest_admin": (ja or {}).get("rola") == "ADMIN",
    }
    if p and podatnicy:
        kontekst.update({
            "pasek": podatki.pasek_progu(podatnicy, p, wspolnie),
            "pit": podatki.pit_roczny(podatnicy, p, wspolnie),
            "zdrowotna": [podatki.zdrowotna_roczna(o, p, rok) for o in podatnicy if o["ma_jdg"]],
            "wykup": sum((o["wykup"] for o in podatnicy), Decimal("0")),
        })
    kontekst["symulacja"] = _stan_symulacji({}, podatnicy, rok)
    return kontekst


@login_required
@require_GET
def strona(request):
    ja = zalogowany(request)
    rok = _rok(request.GET.get("rok"), timezone.localdate().year)
    wspolnie = request.GET.get("wspolnie") != "0"
    return _pokaz(request, "budzet/podatki.html", kontekst_podatki(ja, rok, wspolnie), "budzet/_podatki.html")


# --- symulacja „Co jeśli” ------------------------------------------------------------

def _stan_symulacji(dane, podatnicy, rok):
    """Stan formularza symulacji z parametrów GET (puste → wartości domyślne)."""
    firmowi = [o for o in podatnicy if o["ma_jdg"]]
    dzis = timezone.localdate()
    domyslna_data = date(rok, dzis.month, 1) if rok == dzis.year else date(rok, 1, 1)
    osoba_id = _int(dane.get("osoba_id")) or (firmowi[0]["osoba_id"] if firmowi else None)
    rodzaj = dane.get("rodzaj") if dane.get("rodzaj") in dict(podatki.RODZAJE_SYM) else "JEDNORAZOWY"
    stawka, odliczenie = _int(dane.get("stawka")), _int(dane.get("odliczenie"))
    return {
        "osoba_id": osoba_id, "firmowi": firmowi, "rodzaj": rodzaj, "rodzaje": podatki.RODZAJE_SYM,
        "nazwa": (dane.get("nazwa") or "").strip()[:150],
        "kwota": (dane.get("kwota") or "").strip(),
        "stawka": stawka if stawka in STAWKI else 23, "stawki": STAWKI,
        "odliczenie": odliczenie if odliczenie in ODLICZENIA else 100, "odliczenia": ODLICZENIA,
        "data": _data(dane.get("data")) or domyslna_data,
        "liczba_rat": (dane.get("liczba_rat") or "").strip(),
        "oplata_wstepna": (dane.get("oplata_wstepna") or "").strip(),
        "wykup": (dane.get("wykup") or "").strip(),
        "auto": dane.get("auto") == "1", "elektryczne": dane.get("elektryczne") == "1",
        "wartosc_auta": (dane.get("wartosc_auta") or "").strip(),
        "rok": rok,
    }


def _wejscie(s):
    """Stan formularza → dane dla podatki.symuluj (kwoty jako Decimal albo None przy błędnym zapisie)."""
    return {
        "osoba_id": s["osoba_id"], "rodzaj": s["rodzaj"], "kwota": kwota_z_tekstu(s["kwota"]),
        "stawka": s["stawka"], "odliczenie": s["odliczenie"], "data": s["data"],
        "liczba_rat": _int(s["liczba_rat"]), "oplata_wstepna": kwota_z_tekstu(s["oplata_wstepna"]),
        "wykup": kwota_z_tekstu(s["wykup"]), "auto": s["auto"], "elektryczne": s["elektryczne"],
        "wartosc_auta": kwota_z_tekstu(s["wartosc_auta"]),
    }


def _wynik_symulacji(ja, s, rok, wspolnie):
    p_rok = podatki.parametry_roku(rok)
    if not p_rok:
        return {"blad": f"Brak parametrów podatkowych na rok {rok}."}
    osoba_filtr, wspolne_mozliwe = _ograniczenie(ja)
    osoby = podatki.osoby_z_wierszy(podatki.wiersze_osob(rok, osoba_filtr), podatki.koszty_infakt(rok))
    podatnicy = [o for o in osoby if o["ma_jdg"] or o["zasilek_rok"]]
    return podatki.symuluj(_wejscie(s), podatnicy, rok, p_rok, podatki.parametry_roku(rok + 1),
                           wspolnie and wspolne_mozliwe)


@login_required
@require_GET
def symulacja(request):
    ja = zalogowany(request)
    rok = _rok(request.GET.get("rok"), timezone.localdate().year)
    wspolnie = request.GET.get("wspolnie") != "0"
    osoba_filtr, _ = _ograniczenie(ja)
    osoby = podatki.osoby_z_wierszy(podatki.wiersze_osob(rok, osoba_filtr), podatki.koszty_infakt(rok))
    s = _stan_symulacji(request.GET, [o for o in osoby if o["ma_jdg"] or o["zasilek_rok"]], rok)
    kontekst = {"symulacja": s, "rok": rok, "wspolnie": wspolnie, "moze_planowac": (ja or {}).get("rola") in ("EDYCJA", "ADMIN")}
    if request.GET.get("licz") == "1":
        kontekst["wynik"] = _wynik_symulacji(ja, s, rok, wspolnie)
    return render(request, "budzet/_podatki_symulacja.html", kontekst)


def _kategoria(glowna, nazwa):
    w = db.jeden(
        "SELECT TOP (1) kategoria_id FROM rpt.v_Kategorie "
        "WHERE rodzaj = 'WYDATEK' AND aktywna = 1 AND nazwa = ? AND kategoria_glowna = ?", nazwa, glowna)
    return w["kategoria_id"] if w else None


def _firma_osoby(osoba_id):
    w = db.jeden("SELECT TOP (1) firma_id FROM rpt.v_Firmy WHERE wlasciciel_osoba_id = ? AND aktywna = 1 ORDER BY firma_id", osoba_id)
    return w["firma_id"] if w else None


def _karta_firmowa(osoba_id, firma_id):
    w = db.jeden(
        "SELECT TOP (1) z.zrodlo_id FROM rpt.v_ZrodlaPlatnosci z JOIN rpt.v_Konta k ON k.konto_id = z.konto_id "
        "WHERE z.osoba_id = ? AND k.firma_id = ? AND z.aktywne = 1 ORDER BY z.kolejnosc", osoba_id, firma_id)
    return w["zrodlo_id"] if w else None


def _odpowiedz_planu(request, komunikat=None, blad=None):
    kontekst = {"komunikat_planu": komunikat, "blad_planu": blad}
    return render(request, "budzet/_podatki_plan_wynik.html", kontekst)


@login_required
@require_POST
def symulacja_do_planu(request):
    """Przycisk „dodaj do planu”: tworzy pozycję planu z parametrów symulacji (nic nie zapisuje przy błędzie)."""
    ja = zalogowany(request)
    rok = _rok(request.POST.get("rok"), timezone.localdate().year)
    s = _stan_symulacji(request.POST, [], rok)
    w = _wejscie(s)
    if not s["osoba_id"] or not w["kwota"] or w["kwota"] <= 0:
        return _odpowiedz_planu(request, blad="Uzupełnij osobę i kwotę netto.")
    if not s["nazwa"]:
        return _odpowiedz_planu(request, blad="Podaj nazwę pozycji, np. „Leasing samochodu”.")
    firma_id = _firma_osoby(s["osoba_id"])
    if not firma_id:
        return _odpowiedz_planu(request, blad="Ta osoba nie ma firmy w bazie.")

    odliczenie = 50 if s["auto"] else s["odliczenie"]
    n = max(w["liczba_rat"] or 1, 1)
    parametry = {
        "login": request.user.username, "nazwa": s["nazwa"], "osoba_id": s["osoba_id"], "kwota": w["kwota"],
        "czy_firmowe": 1, "firma_id": firma_id, "stawka_vat": s["stawka"], "vat_odliczenie_proc": odliczenie,
        "data_pierwszej_platnosci": s["data"],
    }
    zrodlo = _karta_firmowa(s["osoba_id"], firma_id)
    if zrodlo:
        parametry["domyslne_zrodlo_id"] = zrodlo
    if s["rodzaj"] == "JEDNORAZOWY":
        parametry.update(typ="OPLATA", kategoria_id=_kategoria("Firma (JDG)", "sprzęt i usługi firmowe"), data_konca=s["data"])
    elif s["rodzaj"] == "RATY":
        parametry.update(typ="RATY", kategoria_id=_kategoria("Finanse i opłaty", "raty kredytów"), liczba_rat=n)
    else:
        wykup = w["wykup"] or Decimal("0")
        parametry.update(typ="LEASING", kategoria_id=_kategoria("Pojazdy", "leasing"), liczba_rat=n + (1 if wykup > 0 else 0))
        if wykup > 0:
            parametry.update(wykup_netto=wykup, wykup_data=podatki._dodaj_miesiace(s["data"], n))
        if w["oplata_wstepna"]:
            return _odpowiedz_planu(request, blad="Opłatę wstępną dopisz w planie osobno — pozycja leasingu jej nie obejmuje.")
    if not parametry.get("kategoria_id"):
        return _odpowiedz_planu(request, blad="Brak w bazie kategorii dla tej pozycji (sprawdź ekran Kategorie).")
    try:
        db.procedura("app.usp_ZapiszZobowiazanie", **parametry)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        return _odpowiedz_planu(request, blad=e.komunikat)
    return _odpowiedz_planu(request, komunikat=f"Dodano do planu: {s['nazwa']} · {zl(w['kwota'])} netto"
                                              f"{' × ' + str(n) if s['rodzaj'] != 'JEDNORAZOWY' else ''}.")


@login_required
@require_POST
def zdrowotna_do_planu(request, osoba_id, rok):
    """Dopłata roczna składki zdrowotnej jako pozycja planu z terminem 20.05 następnego roku."""
    ja = zalogowany(request)
    osoba_filtr, _ = _ograniczenie(ja)
    if osoba_filtr is not None and osoba_filtr != osoba_id:
        raise Http404("Brak dostępu.")
    p = podatki.parametry_roku(rok)
    osoby = podatki.osoby_z_wierszy(podatki.wiersze_osob(rok, osoba_id), podatki.koszty_infakt(rok))
    if not p or not osoby:
        raise Http404("Brak danych podatkowych tej osoby.")
    z = podatki.zdrowotna_roczna(osoby[0], p, rok)
    if z["roznica"] <= 0:
        return _odpowiedz_planu(request, blad="Nie ma dopłaty do planowania — składki miesięczne pokrywają należną kwotę.")
    plan = db.jeden(
        "SELECT TOP (1) z.kategoria_id, z.firma_id, z.domyslne_zrodlo_id FROM rpt.v_Zobowiazania z "
        "JOIN rpt.v_KategoriePodatkowe k ON k.kategoria_id = z.kategoria_id AND k.rola = 'ZDROWOTNA' "
        "WHERE z.osoba_id = ? AND z.aktywne = 1 ORDER BY z.zobowiazanie_id", osoba_id)
    if not plan:
        return _odpowiedz_planu(request, blad="Ta osoba nie ma w planie miesięcznej składki zdrowotnej — dodaj ją najpierw.")
    nazwa = f"Zdrowotna roczna {rok} – {z['osoba']}"
    if db.jeden("SELECT TOP (1) zobowiazanie_id FROM rpt.v_Zobowiazania WHERE nazwa = ? AND aktywne = 1", nazwa):
        return _odpowiedz_planu(request, blad=f"„{nazwa}” jest już w planie — zmień kwotę w jej terminie.")
    parametry = {
        "login": request.user.username, "typ": "OPLATA", "nazwa": nazwa, "kategoria_id": plan["kategoria_id"],
        "osoba_id": osoba_id, "kwota": z["roznica"], "data_pierwszej_platnosci": z["termin"], "data_konca": z["termin"],
        "czy_firmowe": 1, "firma_id": plan["firma_id"], "stawka_vat": 0, "vat_odliczenie_proc": 100, "czy_szacunkowa": 1,
    }
    if plan["domyslne_zrodlo_id"]:
        parametry["domyslne_zrodlo_id"] = plan["domyslne_zrodlo_id"]
    try:
        db.procedura("app.usp_ZapiszZobowiazanie", **parametry)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        return _odpowiedz_planu(request, blad=e.komunikat)
    return _odpowiedz_planu(request, komunikat=f"Dodano do planu: {nazwa} · {zl(z['roznica'])} do {z['termin']:%d.%m.%Y} (szacunkowo).")
