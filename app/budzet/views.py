"""Ekrany aplikacji. Na tym etapie: odczyt z widoków rpt.* (zapis — kolejne etapy)."""
import uuid
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils import timezone

from config.wersja import WERSJA

from . import db, kopie, ustawienia, zadania

MIESIACE_W = ["styczniu", "lutym", "marcu", "kwietniu", "maju", "czerwcu", "lipcu", "sierpniu", "wrześniu",
              "październiku", "listopadzie", "grudniu"]
MIESIACE = ["styczeń", "luty", "marzec", "kwiecień", "maj", "czerwiec", "lipiec",
            "sierpień", "wrzesień", "październik", "listopad", "grudzień"]


# --- pomocnicze -----------------------------------------------------------

def _czy_htmx(request):
    return request.headers.get("HX-Request") == "true" and not request.headers.get("HX-History-Restore-Request")


def _pokaz(request, szablon, kontekst, czesc=None):
    """Pełna strona albo — przy żądaniu HTMX — tylko wymieniana część."""
    if czesc and _czy_htmx(request):
        return render(request, czesc, kontekst)
    return render(request, szablon, kontekst)


def _miesiac(request):
    """Miesiąc z ?m=RRRR-MM; domyślnie bieżący. Na bazie produkcyjnej nie wcześniej niż start bazy
    (ustawienia z pliku danych, rpt.v_Ustawienia), na testowej — zawsze bieżący."""
    tekst = request.GET.get("m", "")
    try:
        rok, mies = (int(x) for x in tekst.split("-"))
        return date(rok, mies, 1)
    except (ValueError, TypeError):
        dzis = timezone.localdate().replace(day=1)
        u = ustawienia.ustawienia()
        if u["baza_testowa"]:
            return dzis
        return max(dzis, u["start_bazy"] or u["data_startu_budzetu"])


def _nawigacja(miesiac):
    pop = date(miesiac.year - (miesiac.month == 1), 12 if miesiac.month == 1 else miesiac.month - 1, 1)
    nast = date(miesiac.year + (miesiac.month == 12), 1 if miesiac.month == 12 else miesiac.month + 1, 1)
    return {
        "miesiac": miesiac,
        "miesiac_nazwa": f"{MIESIACE[miesiac.month - 1]} {miesiac.year}",
        "poprzedni": pop.strftime("%Y-%m"),
        "nastepny": nast.strftime("%Y-%m"),
    }


# --- ekrany ---------------------------------------------------------------

@login_required
def start(request):
    return redirect("przeglad")


KWARTALY = ["I", "II", "III", "IV"]


def _okres_vat_nazwa(v):
    """„styczeń 2027” (miesięczny) albo „I kw. 2027” (kwartalny)."""
    okres = v["okres"]
    if v.get("okres_vat") == "KWARTALNY" or (v.get("okres_do") and v["okres_do"].month != okres.month):
        return f"{KWARTALY[(okres.month - 1) // 3]} kw. {okres.year}"
    return f"{MIESIACE[okres.month - 1]} {okres.year}"


PROG_BLISKO_LIMITU = 90   # % limitu: pasek budżetu żółty (zielony poniżej, czerwony po przekroczeniu)


def _wiersz_budzetu(b, tryb):
    """Wiersz „Budżet a wydane” dla miesiąca albo narastająco od stycznia (pola pokaz_*, szerokosc)."""
    if tryb == "ytd":
        wydane, limit, proc, przekroczony = b["wydane_ytd"], b["limit_ytd"] or None, b["wykonanie_ytd_proc"], b["czy_przekroczony_ytd"]
    else:
        wydane, limit, proc, przekroczony = b["wydane"], b["kwota_limitu"], b["wykonanie_proc"], b["czy_przekroczony"]
    b.update(pokaz_wydane=wydane, pokaz_limit=limit, pokaz_przekroczony=bool(przekroczony),
             pokaz_blisko=bool(limit) and not przekroczony and (proc or 0) >= PROG_BLISKO_LIMITU,
             szerokosc=min(100, int(round(proc or 0))))
    return b


def kontekst_przeglad(m, tryb="miesiac"):
    tryb = "ytd" if tryb == "ytd" else "miesiac"
    wynik = db.jeden(
        "SELECT przychody, wydatki, wynik, odlozone, wydatki_karta_kredytowa, "
        "       plan_przychody, plan_wydatki, wynik_prognozowany "
        "FROM rpt.v_PrzegladMiesiaca WHERE miesiac = ?", m) or {}
    narastajaco = db.jeden(
        "SELECT rok, kwartal, przychody_kw, wydatki_kw, wynik_kw, przychody_ytd, wydatki_ytd, wynik_ytd, odlozone_ytd "
        "FROM rpt.v_PrzegladNarastajaco WHERE miesiac = ?", m)
    vat = db.zapytanie(
        "SELECT firma_id, firma, wlasciciel, okres_vat, okres, okres_do, termin, vat_nalezny, vat_odliczony, "
        "       nadwyzka_z_poprzedniego, do_zaplaty, status, data_zaplaty, zmiana_po_zamknieciu "
        "FROM rpt.v_VatFirmy WHERE ? BETWEEN okres AND okres_do ORDER BY firma", m)
    warunek = "(wydane_ytd > 0 OR limit_ytd > 0)" if tryb == "ytd" else "ma_pozycje = 1"
    budzet = db.zapytanie(
        "SELECT kategoria, kwota_limitu, wydane, zaplanowane_do_zaplaty, pozostalo, wykonanie_proc, czy_przekroczony, "
        "       wydane_ytd, limit_ytd, pozostalo_ytd, wykonanie_ytd_proc, czy_przekroczony_ytd "
        f"FROM rpt.v_BudzetWykonanie WHERE miesiac = ? AND {warunek} ORDER BY kolejnosc", m)
    najblizsze = db.zapytanie(
        "SELECT TOP (10) zrodlo, nazwa, osoba, termin, kwota, czy_szacunkowa, po_terminie, dni_do_terminu "
        "FROM rpt.v_NajblizszePlatnosci ORDER BY termin, nazwa")
    # do spłaty: wszystkie niespłacone; spłacone: z terminem w tym miesiącu (żeby dało się poprawić kwotę lub datę)
    karty = db.zapytanie(
        "SELECT zrodlo_id, karta, posiadacz, termin, zakupy, splacono, do_splaty, data_splaty, status, po_terminie "
        "FROM rpt.v_KartyDoSplaty "
        "WHERE status <> 'SPLACONA' OR (termin >= ? AND termin < DATEADD(MONTH, 1, ?)) "
        "ORDER BY CASE WHEN status = 'SPLACONA' THEN 1 ELSE 0 END, termin, karta", m, m)
    for v in vat:
        v["okres_nazwa"] = _okres_vat_nazwa(v)
    for b in budzet:
        _wiersz_budzetu(b, tryb)
    from . import pojazdy   # pojazdy importuje views
    dzis = timezone.localdate()
    pojazdy_terminy = pojazdy.terminy_do_przegladu(dzis) if (m.year, m.month) == (dzis.year, dzis.month) else None
    return {
        "aktywna": "przeglad", "podmenu": "miesiac", "m": m.strftime("%Y-%m"), "dzis": timezone.localdate(), **_nawigacja(m),
        "w": wynik, "vat": vat, "budzet": budzet, "najblizsze": najblizsze, "karty": karty,
        "nar": narastajaco, "kwartal_nazwa": KWARTALY[narastajaco["kwartal"] - 1] if narastajaco else None,
        "tryb_budzetu": tryb, "pojazdy_terminy": pojazdy_terminy,
    }


@login_required
def przeglad(request):
    return _pokaz(request, "budzet/przeglad.html", kontekst_przeglad(_miesiac(request), request.GET.get("b")),
                  "budzet/_przeglad.html")


def _terminy(zakladka, m):
    terminy = db.zapytanie(
        "SELECT harmonogram_id, zobowiazanie_id, nazwa, typ, rodzaj, grupa, grupa_kolejnosc, osoba, obiekt, firma, "
        "       czy_firmowe, czy_szacunkowa, co_ile_miesiecy, termin, nr_raty, liczba_rat, kwota_brutto, kwota_netto, "
        "       kwota_vat, stawka_vat, vat_odliczenie_proc, kwota_budzetowa, status, po_terminie, dni_do_terminu, "
        "       pozostalo_rat, czy_wykup, splata_id, zbiorcza, data_zaplaty, operacja_id "
        "FROM rpt.v_Harmonogram WHERE zakladka = ? AND miesiac = ? AND aktywne = 1 AND ukryta = 0 "
        "ORDER BY CASE rodzaj WHEN 'PRZYCHOD' THEN 0 ELSE 1 END, grupa_kolejnosc, termin, nazwa",
        zakladka, m)
    for t in terminy:
        t["klucz"] = str(uuid.uuid4())  # klucz żądania dla kliknięcia „zapłacone” (podwójny klik = jeden zapis)
        t["stan_tekst"], t["stan_klasa"] = _stan_terminu(t)
        t["meta"] = _meta_terminu(t)
    return terminy


def _stan_terminu(t):
    """Status jak w prototypie: zapłacone / po terminie / termin dziś / do DD.MM (kolor = klasa)."""
    przychod = t["rodzaj"] == "PRZYCHOD"
    if t["status"] == "ZAPLACONA":
        return ("otrzymane" if przychod else "zapłacone"), "st-ok"
    if t["status"] == "POMINIETA":
        return "pominięte", "st-szary"
    dzien = t["termin"].strftime("%d.%m")
    dni = t.get("dni_do_terminu")
    if dni is not None and dni < 0:
        return f"po terminie {dzien}", "st-blad"
    if dni == 0:
        return "termin dziś", "st-uwaga"
    return (f"wpływ do {dzien}" if przychod else f"do {dzien}"), "st-szary"


def _meta_terminu(t):
    czesci = [t.get("obiekt") or t.get("osoba")]
    if (t.get("co_ile_miesiecy") or 1) > 1:
        czesci.append(f"co {t['co_ile_miesiecy']} mies.")
    return " · ".join(c for c in czesci if c)


def _pct(czesc, calosc):
    return int(round(czesc * 100 / calosc)) if calosc else 0


def _suma(terminy, warunek=lambda t: True):
    return sum((t["kwota_brutto"] for t in terminy if warunek(t)), start=Decimal("0"))


def _liczone(terminy):
    """Terminy, które liczą się do „zapłacone X z Y” (bez pominiętych)."""
    return [t for t in terminy if t["status"] != "POMINIETA"]


def kontekst_stale(m):
    terminy = _terminy("STALE", m)
    wplywy = [t for t in terminy if t["rodzaj"] == "PRZYCHOD"]
    wydatki = [t for t in terminy if t["rodzaj"] == "WYDATEK"]
    oplaty, wpl = _liczone(wydatki), _liczone(wplywy)
    zaplacone = [t for t in oplaty if t["status"] == "ZAPLACONA"]
    otrzymane = [t for t in wpl if t["status"] == "ZAPLACONA"]

    grupy = []
    if wplywy:
        grupy.append({"nazwa": "Wpływy planowane", "suma": _suma(wpl), "pozycje": wplywy})
    for t in wydatki:   # kolejność grup z bazy (grupa_kolejnosc)
        if not grupy or grupy[-1].get("grupa") != t["grupa"]:
            grupy.append({"grupa": t["grupa"], "nazwa": t["grupa"], "pozycje": []})
        grupy[-1]["pozycje"].append(t)
    for g in grupy:
        g.setdefault("suma", _suma(_liczone(g["pozycje"])))

    return {
        "aktywna": "stale", "widok": "stale", "m": m.strftime("%Y-%m"), **_nawigacja(m),
        "grupy": grupy,
        "p": {
            "oplat": len(oplaty), "zaplaconych": len(zaplacone), "pct": _pct(len(zaplacone), len(oplaty)),
            "zaplacono": _suma(zaplacone), "zostalo": _suma(oplaty, lambda t: t["status"] == "DO_ZAPLATY"),
            "wplywow": len(wpl), "otrzymanych": len(otrzymane), "otrzymano": _suma(otrzymane),
        },
    }


TYPY_RAT = [("KREDYT", "Kredyty"), ("LEASING", "Leasing"), ("RATY", "Raty")]


def _kwoty_splat(terminy):
    """Termin zamknięty spłatą przed terminem pokazuje kwotę tej jednej operacji, nie raty (t["kwota_splaty"])."""
    ids = sorted({t["operacja_id"] for t in terminy if t.get("zbiorcza") and t.get("operacja_id")})
    if not ids:
        return
    kwoty = {w["operacja_id"]: w["kwota_brutto"] for w in db.zapytanie(
        "SELECT operacja_id, kwota_brutto FROM rpt.v_Operacje WHERE operacja_id IN (%s)" % ", ".join("?" * len(ids)), *ids)}
    for t in terminy:
        if t.get("zbiorcza"):
            t["kwota_splaty"] = kwoty.get(t.get("operacja_id"))


def kontekst_raty(m):
    terminy = _terminy("RATY", m)
    pozycje = db.zapytanie(
        "SELECT zobowiazanie_id, nazwa, typ, osoba, obiekt, firma, czy_firmowe, rata_brutto, kwota_netto, stawka_vat, "
        "       vat_odliczenie_proc, liczba_rat, zaplacono_rat, pozostalo_rat, do_splaty, nastepny_termin, "
        "       ostatni_termin, wykup_netto, wykup_data, wykup_brutto, splacona_przed_terminem, splata_data "
        "FROM rpt.v_Zobowiazania WHERE zakladka = 'RATY' AND aktywne = 1 ORDER BY nazwa")
    termin_pozycji = {}
    for t in terminy:
        termin_pozycji.setdefault(t["zobowiazanie_id"], t)
    _kwoty_splat(terminy)

    karty = []
    for p in pozycje:
        t = termin_pozycji.get(p["zobowiazanie_id"])
        if not t and not p["pozostalo_rat"]:
            continue    # spłacone w całości
        p["t"] = t
        p["pct"] = _pct(p["zaplacono_rat"] or 0, p["liczba_rat"] or 0)
        if p.get("czy_firmowe"):
            netto = t["kwota_netto"] if t else p.get("kwota_netto")
            brutto = t["kwota_brutto"] if t else p["rata_brutto"]
            if netto is not None and brutto is not None:
                vat = brutto - netto
                odl = p.get("vat_odliczenie_proc") or 0
                p["firmowe"] = {"netto": netto, "vat": vat, "stawka": p.get("stawka_vat"), "odliczenie": odl,
                                "vat_odliczony": (vat * odl / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)}
        karty.append(p)

    grupy = []
    for typ, nazwa in TYPY_RAT:
        w_grupie = [p for p in karty if p["typ"] == typ and p["t"]]
        if w_grupie:
            grupy.append({"nazwa": nazwa, "pozycje": w_grupie,
                          "suma": sum((p["t"]["kwota_brutto"] for p in w_grupie), start=Decimal("0"))})
    bez_terminu = sorted((p for p in karty if not p["t"]), key=lambda p: (p["nastepny_termin"] or m, p["nazwa"]))

    liczone = _liczone(terminy)
    zaplacone = [t for t in liczone if t["status"] == "ZAPLACONA"]
    return {
        "aktywna": "raty", "widok": "raty", "m": m.strftime("%Y-%m"), **_nawigacja(m),
        "grupy": grupy, "bez_terminu": bez_terminu,
        "p": {
            "rat": len(liczone), "zaplaconych": len(zaplacone), "pct": _pct(len(zaplacone), len(liczone)),
            "na_miesiac": _suma(liczone), "zostalo": _suma(liczone, lambda t: t["status"] == "DO_ZAPLATY"),
            "do_splaty": sum((p["do_splaty"] or 0 for p in pozycje), start=Decimal("0")),
        },
    }


@login_required
def stale(request):
    return _pokaz(request, "budzet/stale.html", kontekst_stale(_miesiac(request)), "budzet/_stale.html")


@login_required
def raty(request):
    return _pokaz(request, "budzet/raty.html", kontekst_raty(_miesiac(request)), "budzet/_raty.html")


@login_required
def status(request):
    polaczenie = db.jeden(
        "SELECT DB_NAME() AS baza, SUSER_SNAME() AS login_sql, app.fn_Dzis() AS dzis, "
        "       CAST(SERVERPROPERTY('ProductVersion') AS NVARCHAR(40)) AS wersja")
    osoba = db.jeden(
        "SELECT imie, login, rola, zakres, uzytkownik_aktywny FROM rpt.v_Osoby WHERE login = ?",
        request.user.username)
    liczby = db.jeden(
        "SELECT (SELECT COUNT(*) FROM rpt.v_Zobowiazania) AS pozycje_planu, "
        "       (SELECT COUNT(*) FROM rpt.v_Harmonogram)  AS terminy, "
        "       (SELECT COUNT(*) FROM rpt.v_Operacje)     AS operacje, "
        "       (SELECT COUNT(*) FROM rpt.v_Kategorie)    AS kategorie, "
        "       (SELECT MAX(termin) FROM rpt.v_Harmonogram) AS ostatni_termin")
    zadanie = zadania.wczytaj_stan()
    kopia = kopie.wczytaj_stan()
    teraz = timezone.now()
    return render(request, "budzet/status.html", {
        "aktywna": None, "p": polaczenie, "osoba": osoba, "liczby": liczby, "u": ustawienia.ustawienia(),
        "zadanie": zadanie, "zadanie_nieaktualne": zadania.czy_nieaktualne(zadanie, teraz),
        "wersja_aplikacji": WERSJA, "kopia": kopia, "kopie_harmonogram": kopie.opis_harmonogramu(),
        "kopia_zalegla": bool(kopie.ustawienia()["DZIEN"]) and (
            not kopia.get("ostatnia_udana") or teraz - kopia["ostatnia_udana"] > kopie.ZALEGLA_PO * 2),
    })
