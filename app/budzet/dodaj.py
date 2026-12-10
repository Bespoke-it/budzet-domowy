"""Zakładka Dodaj: wydatek albo przychód → app.usp_DodajOperacje.

Formularz żyje w jednym stanie (słownik `f`) odtwarzanym z GET/POST:
- zmiana pola sterującego (rodzaj, osoba, firmowe, obiekt) przerysowuje pola
  (/dodaj/pola/) i ustawia sensowne domyślne wartości,
- wpisywanie kwoty odświeża tylko podgląd (/dodaj/podglad/): netto, VAT,
  odliczenie, kwota w budżecie, termin spłaty karty kredytowej,
- zapis niesie klucz żądania (GUID), więc podwójne kliknięcie nie tworzy duplikatu.
Ostateczne kwoty i reguły liczy baza (app.usp_NormalizujOperacje) — podgląd je tylko pokazuje.
"""
import logging
import uuid
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import db
from .context_processors import zalogowany

log = logging.getLogger("budzet")

STAWKI = [23, 8, 5, 0]
ODLICZENIA = [100, 50, 0]
RODZAJE = ("WYDATEK", "PRZYCHOD")
MAKS_KWOTA = Decimal("9999999.99")


# --- parsowanie --------------------------------------------------------------

def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def kwota_z_tekstu(tekst):
    """„1 234,56 zł” → Decimal('1234.56'); błędne → None."""
    if tekst is None:
        return None
    t = str(tekst).replace(" ", "").replace(" ", "").replace("zł", "").replace(",", ".").strip()
    if not t:
        return None
    try:
        d = Decimal(t)
    except InvalidOperation:
        return None
    if not d.is_finite():
        return None
    return d.quantize(Decimal("0.01"), ROUND_HALF_UP)


def _data(tekst):
    try:
        return date.fromisoformat(str(tekst))
    except (TypeError, ValueError):
        return None


def _r2(d):
    return d.quantize(Decimal("0.01"), ROUND_HALF_UP)


def oblicz_kwoty(rodzaj, kwota, firmowe, tryb, stawka, odliczenie):
    """Te same zasady co app.usp_NormalizujOperacje i kolumny wyliczane w fin.operacja."""
    if kwota is None or kwota <= 0:
        return None
    if not firmowe:
        return {"brutto": kwota, "netto": None, "vat": None, "odliczony": Decimal("0.00"), "budzet": kwota}
    st = Decimal(stawka)
    if tryb == "brutto":
        brutto = kwota
        netto = _r2(brutto * 100 / (100 + st))
        vat = brutto - netto
    else:
        netto = kwota
        vat = _r2(netto * st / 100)
        brutto = netto + vat
    if rodzaj == "PRZYCHOD":
        return {"brutto": brutto, "netto": netto, "vat": vat, "odliczony": Decimal("0.00"), "budzet": netto}
    odl = _r2(vat * Decimal(odliczenie) / 100)
    return {"brutto": brutto, "netto": netto, "vat": vat, "odliczony": odl, "budzet": brutto - odl}


# --- stan formularza --------------------------------------------------------

def _stan(dane, ja):
    rodzaj = dane.get("rodzaj") if dane.get("rodzaj") in RODZAJE else "WYDATEK"
    osoba_id = _int(dane.get("osoba_id")) or ja["osoba_id"]
    if ja.get("zakres") == "WLASNE":
        osoba_id = ja["osoba_id"]
    stawka = _int(dane.get("stawka"))
    odliczenie = _int(dane.get("odliczenie"))
    return {
        "rodzaj": rodzaj,
        "kwota": (dane.get("kwota") or "").strip(),
        "data": _data(dane.get("data")) or timezone.localdate(),
        "osoba_id": osoba_id,
        "kategoria_id": _int(dane.get("kategoria_id")),
        "zrodlo_id": _int(dane.get("zrodlo_id")),
        "konto_id": _int(dane.get("konto_id")),
        "firmowe": dane.get("firmowe") == "1",
        "firma_id": _int(dane.get("firma_id")),
        "tryb": "brutto" if dane.get("tryb") == "brutto" else "netto",
        "stawka": stawka if stawka in STAWKI else 23,
        "odliczenie": odliczenie if odliczenie in ODLICZENIA else None,
        "obiekt_id": _int(dane.get("obiekt_id")),
        "wydarzenie_id": _int(dane.get("wydarzenie_id")),
        "odbiorca_id": _int(dane.get("odbiorca_id")),
        "kontrahent_id": _int(dane.get("kontrahent_id")),
        "opis": (dane.get("opis") or "").strip()[:400],
        "nr_dokumentu": (dane.get("nr_dokumentu") or "").strip()[:50],
        "klucz": dane.get("klucz") or str(uuid.uuid4()),
    }


def _uzupelnij(f, ja, zmiana):
    """Listy do formularza + domyślne wartości zależne od tego, co się zmieniło."""
    osoby = db.zapytanie("SELECT osoba_id, imie FROM rpt.v_Osoby WHERE aktywna = 1 ORDER BY osoba_id")
    if ja.get("zakres") == "WLASNE":
        osoby = [o for o in osoby if o["osoba_id"] == ja["osoba_id"]]
    kategorie = db.zapytanie(
        "SELECT kategoria_id, nazwa, kategoria_glowna FROM rpt.v_Kategorie "
        "WHERE rodzaj = ? AND aktywna = 1 AND czy_podkategoria = 1 AND czy_lisc = 1 "
        "ORDER BY kolejnosc_glownej, kategoria_glowna, kolejnosc, nazwa", f["rodzaj"])
    ostatnie = db.zapytanie(
        "SELECT TOP (6) kategoria_id, kategoria FROM rpt.v_OstatnieKategorie "
        "WHERE osoba_id = ? AND rodzaj = ? ORDER BY ranking", f["osoba_id"], f["rodzaj"])
    obiekty = db.zapytanie(
        "SELECT obiekt_id, nazwa, typ, firma_id, vat_odliczenie_proc FROM rpt.v_Obiekty WHERE aktywny = 1 ORDER BY nazwa")
    firmy = db.zapytanie(
        "SELECT firma_id, nazwa, wlasciciel_osoba_id FROM rpt.v_Firmy WHERE aktywna = 1 ORDER BY nazwa")
    kontrahenci = db.zapytanie(
        "SELECT kontrahent_id, nazwa FROM rpt.v_Kontrahenci WHERE aktywny = 1 ORDER BY nazwa")
    zrodla, konta = [], []
    if f["rodzaj"] == "WYDATEK":
        zrodla = db.zapytanie(
            "SELECT zrodlo_id, nazwa, typ, czy_domyslne FROM rpt.v_ZrodlaPlatnosci "
            "WHERE osoba_id = ? AND aktywne = 1 ORDER BY kolejnosc, nazwa", f["osoba_id"])
    else:
        konta = db.zapytanie(
            "SELECT konto_id, nazwa, typ, wlasciciel_osoba_id, firma_id FROM rpt.v_Konta "
            "WHERE aktywne = 1 AND typ IN ('BIEZACY', 'GOTOWKA') "
            "  AND (wlasciciel_osoba_id = ? OR wlasciciel_osoba_id IS NULL) "
            "ORDER BY CASE typ WHEN 'BIEZACY' THEN 0 ELSE 1 END, nazwa", f["osoba_id"])

    def ids(lista, klucz):
        return {w[klucz] for w in lista}

    if f["kategoria_id"] not in ids(kategorie, "kategoria_id"):
        f["kategoria_id"] = None
    if f["obiekt_id"] not in ids(obiekty, "obiekt_id"):
        f["obiekt_id"] = None
    wydarzenia = []
    if f["rodzaj"] == "WYDATEK":
        # aktywne wydarzenia z ostatniego roku (wakacje, urodziny, święta, remont); podpowiedź wg daty robi formularz
        wydarzenia = db.zapytanie(
            "SELECT wydarzenie_id, nazwa, typ, data_od, data_do FROM rpt.v_Wydarzenia "
            "WHERE aktywne = 1 AND data_do >= DATEADD(MONTH, -12, ?) ORDER BY data_od DESC, nazwa", f["data"])
    if f["wydarzenie_id"] not in ids(wydarzenia, "wydarzenie_id"):
        f["wydarzenie_id"] = None
    obiekt = next((o for o in obiekty if o["obiekt_id"] == f["obiekt_id"]), None)

    # obiekt firmowy (np. Motocykl, Bus) od razu podpowiada wydatek firmowy z jego odliczeniem
    if zmiana == "obiekt":
        if obiekt and obiekt["firma_id"] and f["rodzaj"] == "WYDATEK":
            f["firmowe"] = True
            f["firma_id"] = obiekt["firma_id"]
        f["odliczenie"] = None

    if f["firmowe"]:
        if f["firma_id"] not in ids(firmy, "firma_id"):
            wlasne = [x for x in firmy if x["wlasciciel_osoba_id"] == f["osoba_id"]]
            f["firma_id"] = (wlasne or firmy or [{"firma_id": None}])[0]["firma_id"]
        if f["odliczenie"] is None:
            f["odliczenie"] = (obiekt or {}).get("vat_odliczenie_proc")
            if f["odliczenie"] not in ODLICZENIA:
                f["odliczenie"] = 100

    if zrodla and f["zrodlo_id"] not in ids(zrodla, "zrodlo_id"):
        domyslne = [z for z in zrodla if z["czy_domyslne"]]
        f["zrodlo_id"] = (domyslne or zrodla)[0]["zrodlo_id"]
    if konta and f["konto_id"] not in ids(konta, "konto_id"):
        firmowe = [k for k in konta if f["firmowe"] and k["firma_id"] == f["firma_id"] and k["typ"] == "BIEZACY"]
        wlasne = [k for k in konta if k["wlasciciel_osoba_id"] == f["osoba_id"] and k["firma_id"] is None
                  and k["typ"] == "BIEZACY"]
        f["konto_id"] = (firmowe or wlasne or konta)[0]["konto_id"]

    for z in zrodla:
        z["wybrane"] = z["zrodlo_id"] == f["zrodlo_id"]

    return {
        "f": f, "osoby": osoby, "kategorie": kategorie, "ostatnie_kategorie": ostatnie,
        "obiekty": obiekty, "wydarzenia": wydarzenia, "firmy": firmy, "kontrahenci": kontrahenci,
        "zrodla": zrodla, "konta": konta, "stawki": STAWKI, "odliczenia": ODLICZENIA,
        "pojazdy": [o for o in obiekty if o.get("typ") == "POJAZD"],
        "kategorie_pojazdu": kategorie_pojazdu() if f["rodzaj"] == "WYDATEK" else set(),
        "moze_wydarzenia": (ja or {}).get("rola") in ("EDYCJA", "ADMIN"),   # „+ nowe wydarzenie” (wydarzenia.py)
    }


def kategorie_pojazdu():
    """Kategorie z rolą pojazdu (paliwo, serwis, przegląd — skrypt 20): przy nich Dodaj podpowiada wybór pojazdu.
    Baza bez wersji 20 → pusty zbiór (bez podpowiedzi)."""
    try:
        return {w["kategoria_id"] for w in db.zapytanie(
            "SELECT kategoria_id FROM rpt.v_PojazdyKategorie WHERE rola IN ('PALIWO', 'SERWIS', 'PRZEGLAD')")}
    except db.BrakPolaczenia:
        raise
    except db.BladBazy:
        return set()


def _podglad(f):
    kwota = kwota_z_tekstu(f["kwota"])
    wynik = oblicz_kwoty(f["rodzaj"], kwota, f["firmowe"], f["tryb"], f["stawka"], f["odliczenie"] or 100)
    termin = None
    if wynik and f["rodzaj"] == "WYDATEK" and f["zrodlo_id"]:
        termin = db.wartosc("SELECT app.fn_TerminSplatyKarty(?, ?)", f["zrodlo_id"], f["data"])
    return {"p": wynik, "termin_karty": termin, "f": f}


def _ostatnie(login):
    return db.zapytanie(
        "SELECT TOP (5) operacja_id, rodzaj, data_operacji, kategoria, kategoria_glowna, osoba, kwota_brutto, "
        "       kwota_budzetowa, czy_firmowe, firma, zrodlo_platnosci, konto, termin_splaty_karty, opis "
        "FROM rpt.v_Operacje WHERE wprowadzil = ? ORDER BY utworzono DESC, operacja_id DESC", login)


def _ja_lub_blad(request):
    ja = zalogowany(request)
    if not ja:
        raise db.BladBazy(f"Login „{request.user.username}” nie istnieje w bazie (cfg.uzytkownik) — zapis jest niemożliwy.")
    return ja


def _czy_htmx(request):
    return request.headers.get("HX-Request") == "true" and not request.headers.get("HX-History-Restore-Request")


# --- widoki -------------------------------------------------------------------

@login_required
def dodaj(request):
    ja = _ja_lub_blad(request)
    if request.method == "POST":
        return _zapisz(request, ja)
    f = _stan(request.GET, ja)
    # link z karty pojazdu (?obiekt_id=…&zmiana=obiekt): pojazd firmowy od razu ustawia wydatek firmowy z odliczeniem
    zmiana = "obiekt" if request.GET.get("zmiana") == "obiekt" else None
    kontekst = {"aktywna": "dodaj", "ja": ja, **_uzupelnij(f, ja, zmiana), **_podglad(f),
                "ostatnie": _ostatnie(request.user.username)}
    return render(request, "budzet/dodaj.html", kontekst)


@login_required
def pola(request):
    """Przerysowanie pól po zmianie rodzaju, osoby, firmowe/prywatne albo obiektu."""
    ja = _ja_lub_blad(request)
    f = _stan(request.GET, ja)
    kontekst = {"ja": ja, **_uzupelnij(f, ja, request.GET.get("zmiana"))}
    kontekst.update(_podglad(f))  # po _uzupelnij: domyślna karta, firma i odliczenie są już ustawione
    return render(request, "budzet/_dodaj_pola.html", kontekst)


@login_required
def podglad(request):
    ja = _ja_lub_blad(request)
    return render(request, "budzet/_dodaj_podglad.html", _podglad(_stan(request.GET, ja)))


def parametry_procedury(f, login):
    """Stan formularza → parametry app.usp_DodajOperacje (puste pomijamy — działają domyślne z bazy)."""
    kwota = kwota_z_tekstu(f["kwota"])
    p = {
        "login": login,
        "klucz_zadania": f["klucz"],
        "rodzaj": f["rodzaj"],
        "data_operacji": f["data"],
        "kategoria_id": f["kategoria_id"],
        "osoba_id": f["osoba_id"],
        "czy_firmowe": 1 if f["firmowe"] else 0,
    }
    if f["firmowe"]:
        p["firma_id"] = f["firma_id"]
        p["stawka_vat"] = f["stawka"]
        p["kwota_netto" if f["tryb"] == "netto" else "kwota_brutto"] = kwota
        if f["rodzaj"] == "WYDATEK":
            p["vat_odliczenie_proc"] = f["odliczenie"] if f["odliczenie"] is not None else 100
    else:
        p["kwota_brutto"] = kwota
    if f["rodzaj"] == "WYDATEK":
        p["zrodlo_id"] = f["zrodlo_id"]
    else:
        p["konto_id"] = f["konto_id"]
    p.update({
        "obiekt_id": f["obiekt_id"],
        "wydarzenie_id": f["wydarzenie_id"] if f["rodzaj"] == "WYDATEK" else None,
        "odbiorca_osoba_id": f["odbiorca_id"],
        "kontrahent_id": f["kontrahent_id"],
        "opis": f["opis"] or None,
        "nr_dokumentu": f["nr_dokumentu"] or None,
    })
    return {k: v for k, v in p.items() if v is not None}


def _zapisz(request, ja):
    f = _stan(request.POST, ja)
    blad = None
    kwota = kwota_z_tekstu(f["kwota"])
    if kwota is None or kwota <= 0:
        blad = "Podaj kwotę większą od zera, np. 125,50."
    elif kwota > MAKS_KWOTA:
        blad = "Kwota jest za duża."
    elif not f["kategoria_id"]:
        blad = "Wybierz kategorię."

    sukces = None
    if blad is None:
        try:
            wynik = db.procedura("app.usp_DodajOperacje", **parametry_procedury(f, request.user.username))
            operacja_id = wynik[0]["operacja_id"] if wynik else None
            sukces = db.jeden(
                "SELECT operacja_id, rodzaj, kategoria, kwota_brutto, kwota_budzetowa, zrodlo_platnosci, konto, "
                "       termin_splaty_karty, data_operacji, obiekt_id, obiekt FROM rpt.v_Operacje WHERE operacja_id = ?",
                operacja_id)
        except db.BrakPolaczenia:
            raise
        except db.BladBazy as e:
            blad = e.komunikat if e.dla_uzytkownika else f"Baza odrzuciła zapis: {e.komunikat}"

    if sukces:
        # nowy formularz: zostają rodzaj, osoba, data i karta — wygodnie przy kilku paragonach z rzędu
        f = _stan({"rodzaj": f["rodzaj"], "osoba_id": f["osoba_id"], "data": f["data"].isoformat(),
                   "zrodlo_id": f["zrodlo_id"], "konto_id": f["konto_id"]}, ja)

    kontekst = {"aktywna": "dodaj", "ja": ja, **_uzupelnij(f, ja, None), **_podglad(f),
                "ostatnie": _ostatnie(request.user.username), "blad": blad, "sukces": sukces}
    szablon = "budzet/_dodaj.html" if _czy_htmx(request) else "budzet/dodaj.html"
    return render(request, szablon, kontekst)


@login_required
@require_POST
def anuluj(request, operacja_id):
    komunikat = None
    try:
        db.procedura("app.usp_AnulujOperacje", login=request.user.username, operacja_id=operacja_id)
        komunikat = "Operacja anulowana."
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        komunikat = e.komunikat
    return render(request, "budzet/_ostatnie.html",
                  {"ostatnie": _ostatnie(request.user.username), "komunikat_ostatnie": komunikat})
