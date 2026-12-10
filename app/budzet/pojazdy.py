"""Zakładka Pojazdy (Z9, skrypt 20): samochody, motocykle i maszyny — terminy, przebiegi, koszty, kartoteka.

Lista: terminy wszystkich pojazdów (po terminie / w ciągu 30 dni), paliwo i koszty od stycznia, przebiegi za miesiąc.
Karta pojazdu: przebieg (odczyty wpisywane osobno, np. raz w miesiącu), terminy z „Zrobione”, koszty roku z paliwem
po miesiącach, kartoteka serwisowa.

Kwoty to kwoty w budżecie: przy pojeździe firmowym z odliczonym VAT (D33; decyzja 27.10.2026), brutto obok.
Paliwo i koszty pojazdu = wydatki z pojazdem jako obiektem (Dodaj „Czego dotyczy”, Stałe, import z inFakt po numerze
rejestracyjnym), bez leasingu, rat i spłat przed terminem (rpt.v_PojazdyKoszty).

Zapis tylko procedurami (D32): app.usp_ZapiszPojazd (ADMIN), usp_ZapiszPrzebiegi, usp_UsunPrzebieg (EDYCJA),
usp_ZapiszTermin (EDYCJA), usp_WykonajTermin, usp_CofnijWykonanieTerminu, usp_ZapiszWpisPojazdu, usp_AnulujWpisPojazdu.
"""
import calendar
import json
import re
import uuid
from datetime import date
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from . import db, ustawienia
from .context_processors import zalogowany
from .dodaj import _data, _int, kwota_z_tekstu
from .panel import do_panelu, z_panelu, zamknij
from .templatetags.budzet_tags import NBSP, odmiana, zl
from .views import MIESIACE, _pokaz

GRUPY = [("SAMOCHOD", "Samochody"), ("MOTOCYKL", "Motocykle"), ("MASZYNA", "Maszyny")]
RODZAJE_POJAZDU = {"SAMOCHOD": "Samochód", "MOTOCYKL": "Motocykl", "MASZYNA": "Maszyna"}
JEDNOSTKI = {"KM": "km", "MTH": "mth", "BRAK": ""}
RODZAJE_PRAC = [("OLEJ", "Olej"), ("FILTRY", "Filtry"), ("OPONY", "Opony"), ("HAMULCE", "Hamulce"),
                ("ROZRZAD", "Rozrząd"), ("AKUMULATOR", "Akumulator"), ("PLYNY", "Płyny"), ("PRZEGLAD", "Przegląd"),
                ("NAPRAWA", "Naprawa"), ("INNE", "Inne")]
NAZWY_PRAC = dict(RODZAJE_PRAC)
FILTRY = [("wszystko", "Wszystko", None), ("olej", "Olej i filtry", {"OLEJ", "FILTRY"}), ("opony", "Opony", {"OPONY"}),
          ("hamulce", "Hamulce", {"HAMULCE"}), ("inne", "Inne", None)]
RODZAJE_TERMINU = [("OC", "Ubezpieczenie OC"), ("BADANIE", "Badanie techniczne"), ("OLEJ", "Wymiana oleju i filtrów"),
                   ("OPONY", "Zmiana opon"), ("INNE", "Inny")]
KROTKIE = {"OC": "OC", "BADANIE": "Badanie", "OLEJ": "Olej"}
ZRODLA_KOSZTU = {"INFAKT": ("koszt z inFakt", "tag-infakt"), "BUDZET": ("wydatek w budżecie", ""),
                 "POZA": ("poza budżetem", "tag-uwaga")}
TRYBY_KOSZTU = [("NOWY", "Nowy wydatek"), ("ISTN", "Z wydatków"), ("BRAK", "Bez kosztu")]
LBL = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII"]
STATUS_KOLEJNOSC = {"ZLE": 0, "BLISKO": 1, "OK": 2}

KOLUMNY_POJAZDU = ("obiekt_id, nazwa, rodzaj_pojazdu, licznik, nr_rejestracyjny, firma_id, firma, vat_odliczenie_proc, "
                   "aktywny, licznik_stan, licznik_data, wpisany_w_miesiacu, terminy_po_terminie, terminy_blisko")
KOLUMNY_TERMINU = ("termin_id, obiekt_id, pojazd, rodzaj_pojazdu, licznik, rodzaj, nazwa, co_miesiecy, co_licznik, "
                   "nastepny_data, nastepny_licznik, ostatnio_data, ostatnio_licznik, licznik_stan, dni_do, licznik_do, "
                   "status, zuzycie_proc, ostatnie_wykonanie_id, ostatnie_wykonanie_data")


# --- formatowanie -----------------------------------------------------------------

def tys(n):
    """84230 → „84 230” (twarda spacja)."""
    return f"{int(n):,}".replace(",", NBSP) if n is not None else "—"


def ile(n, jedn):
    return f"{tys(n)}{NBSP}{jedn}" if jedn else tys(n)


def data_krotka(d, dzis=None):
    """Ten sam rok → „19.11”, inny → „19.11.2028”."""
    if d is None:
        return ""
    dzis = dzis or timezone.localdate()
    return d.strftime("%d.%m") if d.year == dzis.year else d.strftime("%d.%m.%Y")


def dni_slownie(dni):
    if dni is None:
        return ""
    if dni < -1:
        return f"{-dni} dni po terminie"
    if dni == -1:
        return "wczoraj"
    if dni == 0:
        return "dziś"
    if dni == 1:
        return "jutro"
    return f"za {dni} dni"


def opis_terminu(t, dzis=None):
    """Teksty terminu: kiedy (główny), ile (pomocniczy), chip (krótki — lista), klasa (zle/blisko/ok), pilnosc."""
    dzis = dzis or timezone.localdate()
    jedn = JEDNOSTKI.get(t.get("licznik") or "KM", "")
    status = t.get("status") or "OK"
    kiedy, dodatek, chip = "", "", ""
    krotka = KROTKIE.get(t["rodzaj"], t["nazwa"])
    if t.get("nastepny_licznik") is not None and t.get("licznik_do") is not None:
        do = t["licznik_do"]
        kiedy = f"przekroczone o {ile(-do, jedn)}" if do < 0 else f"zostało {ile(do, jedn)}"
        dodatek = f"przy {ile(t['nastepny_licznik'], jedn)}"
        if t.get("nastepny_data"):
            dodatek += f" · najpóźniej {data_krotka(t['nastepny_data'], dzis)}"
        chip = f"{krotka}: przekroczone o {ile(-do, jedn)}" if do < 0 else f"{krotka} za {ile(do, jedn)}"
    elif t.get("nastepny_licznik") is not None:
        kiedy = f"przy {ile(t['nastepny_licznik'], jedn)}"
        dodatek = "brak odczytu licznika"
        chip = f"{krotka} przy {ile(t['nastepny_licznik'], jedn)}"
    elif t.get("nastepny_data"):
        kiedy = f"do {t['nastepny_data']:%d.%m.%Y}"
        dodatek = dni_slownie(t.get("dni_do"))
        chip = f"{krotka} {data_krotka(t['nastepny_data'], dzis)}"
    else:
        kiedy = "bez następnego terminu"
        chip = f"{krotka} — zrobione"
    pilnosc = (STATUS_KOLEJNOSC.get(status, 2),
               t["dni_do"] if t.get("dni_do") is not None else 99999,
               t["licznik_do"] if t.get("licznik_do") is not None else 99999999)
    return {"kiedy": kiedy, "dodatek": dodatek, "chip": chip, "klasa": status.lower(), "pilnosc": pilnosc}


def terminy_do_przegladu(dzis=None):
    """Baner w Przeglądzie: terminy pojazdów po terminie i bliskie (stan na dziś). None — nic pilnego albo baza
    bez wersji 20 (Przegląd działa dalej)."""
    try:
        wiersze = db.zapytanie(
            "SELECT obiekt_id, pojazd, licznik, rodzaj, nazwa, nastepny_data, nastepny_licznik, dni_do, licznik_do, status "
            "FROM rpt.v_PojazdyTerminy WHERE status IN ('ZLE', 'BLISKO')")
    except db.BrakPolaczenia:
        raise
    except db.BladBazy:
        return None
    if not wiersze:
        return None
    for t in wiersze:
        t.update(opis_terminu(t, dzis))
    wiersze.sort(key=lambda t: (t["pilnosc"], t["pojazd"]))
    po_terminie = sum(1 for t in wiersze if t["status"] == "ZLE")
    return {"po_terminie": po_terminie, "blisko": len(wiersze) - po_terminie,
            "pierwsze": [f"{t['pojazd']}: {t['chip']}" for t in wiersze[:3]], "wiecej": max(0, len(wiersze) - 3)}


def cykl_terminu(t):
    """„co 12 mies. od wykonania”, „co 15 000 km lub 12 mies.”."""
    jedn = JEDNOSTKI.get(t.get("licznik") or "KM", "")
    czesci = []
    if t.get("co_licznik"):
        czesci.append(f"co {ile(t['co_licznik'], jedn)}")
    if t.get("co_miesiecy"):
        czesci.append(f"co {t['co_miesiecy']} mies.")
    tekst = " lub ".join(czesci)
    if t["rodzaj"] in ("OC", "BADANIE"):
        return "zawsze rok od dnia wykonania"
    return tekst


# --- uprawnienia ---------------------------------------------------------------------

def _rola(request):
    return (zalogowany(request) or {}).get("rola")


DODAJACY = ("DODAWANIE", "EDYCJA", "ADMIN")


def _uprawnienia(request):
    rola = _rola(request)
    return {"rola": rola, "admin": rola == "ADMIN", "moze_zmieniac": rola in ("EDYCJA", "ADMIN"),
            "moze_dodawac": rola in DODAJACY}


def _wymaga(request, *role):
    if _rola(request) not in role:
        raise PermissionDenied("Ta zmiana wymaga innej roli w aplikacji.")


# --- lista ---------------------------------------------------------------------------

def _rok(request):
    r = _int(request.GET.get("rok") or request.POST.get("rok"))
    dzis = timezone.localdate()
    return r if r and 2000 <= r <= dzis.year + 1 else dzis.year


def _lata(rok):
    lata = {r["rok"] for r in db.zapytanie("SELECT DISTINCT rok FROM rpt.v_PojazdyKoszty")}
    lata |= {r["rok"] for r in db.zapytanie("SELECT DISTINCT rok FROM rpt.v_PojazdyPrzebiegMiesiac")}
    lata |= {timezone.localdate().year, rok}
    return sorted(lata)


def _nawigacja_roku(rok, lata):
    return {"rok": rok, "rok_poprzedni": rok - 1 if rok - 1 >= min(lata) else None,
            "rok_nastepny": rok + 1 if rok + 1 <= max(lata) else None}


def _teksty_licznika(p, rok, dzis):
    """Wiersz przebiegu na liście: etykieta, wartość, opis odczytu (z ostrzeżeniem, gdy brak w tym miesiącu)."""
    okres = "od stycznia" if rok == dzis.year else f"w {rok}"
    if p["licznik"] == "BRAK":
        return {"przej_etykieta": "Bez licznika", "przej_tekst": "—",
                "licznik_tekst": "terminy liczone w miesiącach", "licznik_uwaga": False}
    etykieta = ("Przepracowane " if p["licznik"] == "MTH" else "Przejechane ") + okres
    przej = ile(p["przejechane"], p["jedn"]) if p.get("przejechane") is not None else "—"
    if p["licznik_stan"] is None:
        return {"przej_etykieta": etykieta, "przej_tekst": przej,
                "licznik_tekst": "brak odczytu licznika — wpisz stan", "licznik_uwaga": True}
    odczyt = f"licznik {ile(p['licznik_stan'], p['jedn'])} · "
    if p["wpisany_w_miesiacu"]:
        odczyt += f"wpisany {data_krotka(p['licznik_data'], dzis)}"
    else:
        odczyt += f"ostatnio {data_krotka(p['licznik_data'], dzis)}, brak za {MIESIACE[dzis.month - 1]}"
    return {"przej_etykieta": etykieta, "przej_tekst": przej, "licznik_tekst": odczyt,
            "licznik_uwaga": not p["wpisany_w_miesiacu"]}


def kontekst_listy(rok, komunikat=None, blad=None, wyroznij=None):
    dzis = timezone.localdate()
    pojazdy = db.zapytanie(f"SELECT {KOLUMNY_POJAZDU} FROM rpt.v_Pojazdy ORDER BY nazwa")
    koszty = db.zapytanie(
        "SELECT obiekt_id, rola, SUM(kwota_budzetowa) AS budzet, SUM(kwota_brutto) AS brutto, COUNT(*) AS ile "
        "FROM rpt.v_PojazdyKoszty WHERE rok = ? GROUP BY obiekt_id, rola", rok)
    przejechane = {r["obiekt_id"]: r["przejechane"] or 0 for r in db.zapytanie(
        "SELECT obiekt_id, SUM(przejechane) AS przejechane FROM rpt.v_PojazdyPrzebiegMiesiac WHERE rok = ? "
        "GROUP BY obiekt_id", rok)}
    terminy = db.zapytanie(f"SELECT {KOLUMNY_TERMINU} FROM rpt.v_PojazdyTerminy")
    for t in terminy:
        t.update(opis_terminu(t, dzis))

    suma_paliwo = suma_koszty = Decimal("0")
    aktywne, nieaktywne = [], []
    for p in pojazdy:
        k = [x for x in koszty if x["obiekt_id"] == p["obiekt_id"]]
        pal = [x for x in k if x["rola"] == "PALIWO"]
        p["paliwo"] = sum((x["budzet"] for x in pal), start=Decimal("0"))
        p["paliwo_brutto"] = sum((x["brutto"] for x in pal), start=Decimal("0"))
        p["tankowan"] = sum(x["ile"] for x in pal)
        p["koszty"] = sum((x["budzet"] for x in k), start=Decimal("0"))
        p["firmowy"] = bool(p["firma_id"])
        p["jedn"] = JEDNOSTKI.get(p["licznik"], "")
        p["przejechane"] = przejechane.get(p["obiekt_id"])
        p["rodzaj_nazwa"] = RODZAJE_POJAZDU.get(p["rodzaj_pojazdu"], "")
        p["brak_rej"] = p["firmowy"] and p["rodzaj_pojazdu"] != "MASZYNA" and not p["nr_rejestracyjny"]
        moje = sorted((t for t in terminy if t["obiekt_id"] == p["obiekt_id"]), key=lambda t: t["pilnosc"])
        p["chipy"] = moje[:3]
        p["chipow_wiecej"] = max(0, len(moje) - 3)
        p.update(_teksty_licznika(p, rok, dzis))
        p["tank_tekst"] = (odmiana(p["tankowan"], "tankowanie,tankowania,tankowań")
                           + (f" · brutto {zl(p['paliwo_brutto'])}" if p["paliwo_brutto"] != p["paliwo"] else "")
                           if p["tankowan"] else "bez tankowań w tym okresie")
        p["meta"] = " · ".join(x for x in (p["nr_rejestracyjny"], f"{p['firma']} · VAT {p['vat_odliczenie_proc']}%"
                                           if p["firmowy"] else ("prywatna" if p["rodzaj_pojazdu"] == "MASZYNA" else "prywatny"))
                               if x)
        if p["aktywny"]:
            aktywne.append(p)
            suma_paliwo += p["paliwo"]
            suma_koszty += p["koszty"]
        else:
            nieaktywne.append(p)

    grupy = []
    for kod, nazwa in GRUPY:
        items = [p for p in aktywne if p["rodzaj_pojazdu"] == kod]
        if items:
            grupy.append({"nazwa": nazwa, "pojazdy": items, "paliwo": sum((p["paliwo"] for p in items), start=Decimal("0"))})

    ids = {p["obiekt_id"] for p in aktywne}
    aktywne_terminy = sorted((t for t in terminy if t["obiekt_id"] in ids), key=lambda t: t["pilnosc"])
    pilne = [t for t in aktywne_terminy if t["status"] != "OK"]
    najblizsze = (pilne + [t for t in aktywne_terminy if t["status"] == "OK"])[:max(5, len(pilne))]

    z_licznikiem = [p for p in aktywne if p["licznik"] in ("KM", "MTH")]
    brak = [p["nazwa"] for p in z_licznikiem if not p["wpisany_w_miesiacu"]]
    lata = _lata(rok)
    return {
        "aktywna": "pojazdy", **_nawigacja_roku(rok, lata), "biezacy_rok": rok == dzis.year,
        "grupy": grupy, "nieaktywne": nieaktywne, "najblizsze": najblizsze,
        "po_terminie": sum(1 for t in aktywne_terminy if t["status"] == "ZLE"),
        "blisko": sum(1 for t in aktywne_terminy if t["status"] == "BLISKO"),
        "paliwo": suma_paliwo, "koszty": suma_koszty, "dzis": dzis,
        "miesiac_nazwa": MIESIACE[dzis.month - 1], "z_licznikiem": len(z_licznikiem),
        "wpisane": len(z_licznikiem) - len(brak), "brak": brak,
        "komunikat": komunikat, "blad": blad, "wyroznij": wyroznij,
    }


def _bezpiecznie(funkcja, *args, **kwargs):
    """Baza bez wersji 20 (aktualizacja nie przeszła) → czytelny komunikat zamiast strony błędu."""
    try:
        return funkcja(*args, **kwargs), None
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        if e.numer == 208 or "v_Pojazd" in e.komunikat:
            return None, ("Zakładka Pojazdy potrzebuje bazy w wersji 20 — uruchom na NAS-ie menu „Aktualizacja” "
                          "(skrypt 20_pojazdy.sql).")
        raise


@login_required
@require_GET
def strona(request):
    ktx, brak_bazy = _bezpiecznie(kontekst_listy, _rok(request))
    if brak_bazy:
        return render(request, "budzet/pojazdy.html", {"aktywna": "pojazdy", "brak_bazy": brak_bazy})
    ktx.update(_uprawnienia(request))
    return _pokaz(request, "budzet/pojazdy.html", ktx, "budzet/_pojazdy.html")


def _lista(request, rok, **kw):
    ktx = kontekst_listy(rok, **kw)
    ktx.update(_uprawnienia(request))
    return render(request, "budzet/_pojazdy.html", ktx)


# --- karta pojazdu -------------------------------------------------------------------

def _pojazd(obiekt_id):
    p = db.jeden(f"SELECT {KOLUMNY_POJAZDU} FROM rpt.v_Pojazdy WHERE obiekt_id = ?", obiekt_id)
    if not p:
        raise Http404("Nie ma takiego pojazdu.")
    p["jedn"] = JEDNOSTKI.get(p["licznik"], "")
    p["firmowy"] = bool(p["firma_id"])
    p["rodzaj_nazwa"] = RODZAJE_POJAZDU.get(p["rodzaj_pojazdu"], "")
    return p


def _miesiace_roku(rok, dzis):
    """Miesiące roku, za które liczymy średnią: od startu bazy (gdy w tym roku) do bieżącego miesiąca."""
    u = ustawienia.ustawienia()
    start = u.get("start_bazy") or u.get("data_startu_budzetu") or date(rok, 1, 1)
    od = max(1, start.month) if start.year == rok else (1 if start.year < rok else 13)
    do = dzis.month if rok == dzis.year else (12 if rok < dzis.year else 0)
    return max(0, do - od + 1)


def filtr_wpisu(rodzaje, filtr):
    if filtr == "wszystko":
        return True
    znane = set().union(*(f[2] for f in FILTRY if f[2]))
    if filtr == "inne":
        return not (set(rodzaje) & znane)
    zbior = next((f[2] for f in FILTRY if f[0] == filtr), None)
    return bool(zbior and set(rodzaje) & zbior)


def kontekst_karty(obiekt_id, rok, filtr="wszystko", komunikat=None, blad=None, wyroznij=None):
    dzis = timezone.localdate()
    p = _pojazd(obiekt_id)
    terminy = db.zapytanie(f"SELECT {KOLUMNY_TERMINU} FROM rpt.v_PojazdyTerminy WHERE obiekt_id = ?", obiekt_id)
    for t in terminy:
        t.update(opis_terminu(t, dzis))
        t["cykl"] = cykl_terminu(t)
        t["pasek"] = min(100, max(0, int(round(t["zuzycie_proc"])))) if t.get("zuzycie_proc") is not None else None
    terminy.sort(key=lambda t: t["pilnosc"])

    koszty = db.zapytanie(
        "SELECT miesiac, kategoria, rola, kwota_budzetowa, kwota_brutto, vat_odliczony "
        "FROM rpt.v_PojazdyKoszty WHERE obiekt_id = ? AND rok = ?", obiekt_id, rok)
    paliwo_m = [Decimal("0")] * 12
    kategorie = {}
    for k in koszty:
        if k["rola"] == "PALIWO":
            paliwo_m[k["miesiac"].month - 1] += k["kwota_budzetowa"]
        w = kategorie.setdefault(k["kategoria"], {"nazwa": k["kategoria"], "rola": k["rola"],
                                                  "budzet": Decimal("0"), "brutto": Decimal("0"), "ile": 0})
        w["budzet"] += k["kwota_budzetowa"]
        w["brutto"] += k["kwota_brutto"]
        w["ile"] += 1
    paliwo = [k for k in koszty if k["rola"] == "PALIWO"]
    pal_budzet = sum((k["kwota_budzetowa"] for k in paliwo), start=Decimal("0"))
    pal_brutto = sum((k["kwota_brutto"] for k in paliwo), start=Decimal("0"))
    lista_kosztow = sorted(kategorie.values(), key=lambda w: (w["rola"] != "PALIWO", -w["budzet"]))
    razem = sum((w["budzet"] for w in lista_kosztow), start=Decimal("0"))
    razem_brutto = sum((w["brutto"] for w in lista_kosztow), start=Decimal("0"))
    vat_odliczony = sum((k["vat_odliczony"] for k in koszty), start=Decimal("0"))

    km = {r["mc"]: r for r in db.zapytanie(
        "SELECT mc, przejechane, ma_odczyt FROM rpt.v_PojazdyPrzebiegMiesiac WHERE obiekt_id = ? AND rok = ?",
        obiekt_id, rok)}
    km_m = [km[m]["przejechane"] if m in km else None for m in range(1, 13)]
    przejechane = sum(x or 0 for x in km_m)
    miesiecy = _miesiace_roku(rok, dzis)
    biezacy = dzis.month - 1 if rok == dzis.year else None

    def slupki(wartosci, wysokosc=72):
        mx = max([float(v or 0) for v in wartosci] + [0.0])
        wynik = []
        for i, v in enumerate(wartosci):
            h = int(round(float(v) / mx * wysokosc)) if v and mx else 0
            przyszly = rok > dzis.year or (rok == dzis.year and i > dzis.month - 1)
            wynik.append({"lbl": LBL[i], "h": max(h, 3), "pusty": v is None or przyszly or not v,
                          "biezacy": i == biezacy, "wartosc": v})
        return wynik

    odczyty = db.zapytanie(
        "SELECT TOP (12) przebieg_id, data, stan, roznica, wprowadzil FROM rpt.v_PojazdyPrzebiegi "
        "WHERE obiekt_id = ? ORDER BY data DESC", obiekt_id)
    wpisy = db.zapytanie(
        "SELECT TOP (200) wpis_id, data, licznik, tytul, opis, wykonal, operacja_id, koszt_brutto, zrodlo_kosztu, "
        "       wydatek_anulowany, wydatek_z_wpisu, rodzaje, wprowadzil "
        "FROM rpt.v_PojazdyKartoteka WHERE obiekt_id = ? ORDER BY data DESC, wpis_id DESC", obiekt_id)
    filtr = filtr if filtr in {f[0] for f in FILTRY} else "wszystko"
    for w in wpisy:
        kody = [r for r in (w["rodzaje"] or "").split(",") if r]
        w["kody"] = kody
        w["tagi"] = [NAZWY_PRAC.get(r, r) for r, _ in RODZAJE_PRAC if r in kody]
        w["zrodlo_nazwa"], w["zrodlo_klasa"] = ZRODLA_KOSZTU.get(w["zrodlo_kosztu"], ("", ""))
    widoczne = [w for w in wpisy if filtr_wpisu(w["kody"], filtr)]

    lata = _lata(rok)
    na_100 = None
    if pal_budzet and przejechane and p["licznik"] == "KM":
        na_100 = pal_budzet * 100 / przejechane
    if p["firmowy"]:
        meta = f"{p['firma']} · odliczasz {p['vat_odliczenie_proc']}% VAT"
    else:
        meta = "prywatna" if p["rodzaj_pojazdu"] == "MASZYNA" else "prywatny"
    meta = " · ".join(x for x in (p["nr_rejestracyjny"], p["rodzaj_nazwa"] if p["rodzaj_pojazdu"] == "MASZYNA" else "", meta) if x)
    kat_paliwo = db.jeden("SELECT TOP (1) kategoria_id FROM rpt.v_PojazdyKategorie WHERE rola = 'PALIWO' AND aktywna = 1 "
                          "ORDER BY kolejnosc, nazwa")
    return {
        "aktywna": "pojazdy", "p": p, **_nawigacja_roku(rok, lata), "dzis": dzis, "meta": meta,
        "biezacy_rok": rok == dzis.year, "kat_paliwo": (kat_paliwo or {}).get("kategoria_id"),
        "terminy": terminy, "lista_kosztow": lista_kosztow, "razem": razem, "razem_brutto": razem_brutto,
        "vat_odliczony": vat_odliczony, "pal_budzet": pal_budzet, "pal_brutto": pal_brutto, "tankowan": len(paliwo),
        "pal_srednio": (pal_budzet / miesiecy) if miesiecy and pal_budzet else None,
        "pal_slupki": slupki(paliwo_m), "km_slupki": slupki(km_m, 56), "przejechane": przejechane,
        "km_srednio": (Decimal(przejechane) / miesiecy) if miesiecy and przejechane else None,
        "na_100": na_100, "odczyty": odczyty, "wpisy": widoczne, "wpisow": len(wpisy),
        "filtry": [(k, n) for k, n, _ in FILTRY], "filtr": filtr,
        "komunikat": komunikat, "blad": blad, "wyroznij": wyroznij,
        "slupki_opis": "Paliwo w miesiącach: " + ", ".join(f"{LBL[i]} {zl(v)}" for i, v in enumerate(paliwo_m) if v),
        "km_opis": f"Przejechane w miesiącach ({p['jedn']}): " + ", ".join(
            f"{LBL[i]} {tys(v)}" for i, v in enumerate(km_m) if v is not None),
    }


@login_required
@require_GET
def karta(request, obiekt_id):
    ktx = kontekst_karty(obiekt_id, _rok(request), request.GET.get("filtr", "wszystko"))
    ktx.update(_uprawnienia(request))
    return _pokaz(request, "budzet/pojazd.html", ktx, "budzet/_pojazd.html")


def _karta(request, obiekt_id, **kw):
    ktx = kontekst_karty(obiekt_id, _rok(request), **kw)
    ktx.update(_uprawnienia(request))
    return render(request, "budzet/_pojazd.html", ktx)


def _po_zapisie(request, obiekt_id=None, **kw):
    """Odśwież listę albo kartę (pole „wroc” w formularzu panelu) i zamknij panel."""
    if request.POST.get("wroc") == "karta" and obiekt_id:
        return zamknij(_karta(request, obiekt_id, **kw))
    return zamknij(_lista(request, _rok(request), **{k: v for k, v in kw.items() if k != "filtr"}))


# --- przebiegi ------------------------------------------------------------------------

def _stan_z_tekstu(tekst):
    """„84 230” → 84230; puste → None; błędne → False."""
    t = re.sub(r"[\s ]", "", str(tekst or ""))
    if not t:
        return None
    return int(t) if t.isdigit() and len(t) <= 9 else False


def _panel_przebiegow(request, obiekt_id=None, blad=None):
    wpisane = request.POST if z_panelu(request) else {}
    pojazdy = db.zapytanie(
        f"SELECT {KOLUMNY_POJAZDU} FROM rpt.v_Pojazdy WHERE aktywny = 1 AND licznik IN ('KM', 'MTH') "
        "ORDER BY CASE rodzaj_pojazdu WHEN 'SAMOCHOD' THEN 1 WHEN 'MOTOCYKL' THEN 2 ELSE 3 END, nazwa")
    if obiekt_id:
        pojazdy = [p for p in pojazdy if p["obiekt_id"] == obiekt_id]
        if not pojazdy:
            raise Http404("Ten pojazd nie ma licznika.")
    for p in pojazdy:
        p["jedn"] = JEDNOSTKI.get(p["licznik"], "")
        p["wartosc"] = wpisane.get(f"stan_{p['obiekt_id']}", "")
    dzis = timezone.localdate()
    odpowiedz = render(request, "budzet/_panel_przebiegi.html", {
        "pojazdy": pojazdy, "jeden": bool(obiekt_id), "obiekt_id": obiekt_id, "blad": blad,
        "data": wpisane.get("data") or dzis.isoformat(), "miesiac_nazwa": MIESIACE[dzis.month - 1],
        "wroc": "karta" if obiekt_id else "lista", "rok": _rok(request),
    })
    return do_panelu(odpowiedz) if blad else odpowiedz


@login_required
@require_GET
def przebiegi_formularz(request):
    _wymaga(request, *DODAJACY)
    return _panel_przebiegow(request, _int(request.GET.get("obiekt")))


@login_required
@require_POST
def przebiegi_zapisz(request):
    _wymaga(request, *DODAJACY)
    obiekt_id = _int(request.POST.get("obiekt_id"))
    data = _data(request.POST.get("data")) or timezone.localdate()
    if data > timezone.localdate():
        return _panel_przebiegow(request, obiekt_id, "Data odczytu nie może być z przyszłości.")
    odczyty = []
    for klucz, wartosc in request.POST.items():
        if not klucz.startswith("stan_"):
            continue
        stan = _stan_z_tekstu(wartosc)
        if stan is False:
            return _panel_przebiegow(request, obiekt_id, "Stan licznika wpisz cyframi, np. 84 230.")
        if stan is not None:
            odczyty.append({"obiekt_id": _int(klucz[5:]), "stan": stan})
    if not odczyty:
        return _panel_przebiegow(request, obiekt_id, "Wpisz stan co najmniej jednego licznika.")
    try:
        db.procedura("app.usp_ZapiszPrzebiegi", login=request.user.username, json=json.dumps(odczyty), data=data)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        return _panel_przebiegow(request, obiekt_id, e.komunikat)
    n = len(odczyty)
    komunikat = "Zapisano stan licznika." if n == 1 else f"Zapisano stany liczników: {n}."
    return _po_zapisie(request, obiekt_id, komunikat=komunikat)


@login_required
@require_POST
def przebieg_usun(request, przebieg_id):
    _wymaga(request, "EDYCJA", "ADMIN")
    obiekt_id = _int(request.POST.get("obiekt_id"))
    try:
        db.procedura("app.usp_UsunPrzebieg", login=request.user.username, przebieg_id=przebieg_id)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        return _karta(request, obiekt_id, blad=e.komunikat)
    return _karta(request, obiekt_id, komunikat="Odczyt usunięty.")


# --- pojazd: nowy i zmiana (ADMIN) --------------------------------------------------

def _terminy_startowe(obiekt_id):
    wynik = {}
    for t in db.zapytanie(f"SELECT {KOLUMNY_TERMINU} FROM rpt.v_PojazdyTerminy WHERE obiekt_id = ? "
                          "AND rodzaj IN ('OC', 'BADANIE', 'OLEJ') ORDER BY termin_id", obiekt_id):
        wynik.setdefault(t["rodzaj"], t)
    return wynik


def _panel_pojazdu(request, obiekt_id=None, blad=None):
    p = _pojazd(obiekt_id) if obiekt_id else None
    t = _terminy_startowe(obiekt_id) if obiekt_id else {}
    firmy = db.zapytanie("SELECT firma_id, nazwa FROM rpt.v_Firmy WHERE aktywna = 1 ORDER BY nazwa")
    w = request.POST if z_panelu(request) else {}

    def pole(nazwa, domyslnie=""):
        return w.get(nazwa, domyslnie) if w else domyslnie

    def iso(d):
        return d.isoformat() if d else ""

    olej = t.get("OLEJ") or {}
    odpowiedz = render(request, "budzet/_panel_pojazd.html", {
        "p": p, "blad": blad, "firmy": firmy, "rodzaje": list(RODZAJE_POJAZDU.items()),
        "nazwa": pole("nazwa", p["nazwa"] if p else ""),
        "rodzaj": pole("rodzaj_pojazdu", p["rodzaj_pojazdu"] if p else "SAMOCHOD"),
        "licznik": pole("licznik", p["licznik"] if p and p["licznik"] != "KM" else "MTH"),
        "rejestracja": pole("nr_rejestracyjny", (p or {}).get("nr_rejestracyjny") or ""),
        "firma_id": _int(pole("firma_id", (p or {}).get("firma_id") or "")),
        "odliczenie": _int(pole("vat_odliczenie_proc", (p or {}).get("vat_odliczenie_proc") or 50)),
        "licznik_stan": pole("licznik_stan", ""),
        "licznik_teraz": (p or {}).get("licznik_stan"),
        "oc_do": pole("oc_do", iso((t.get("OC") or {}).get("nastepny_data"))),
        "badanie_do": pole("badanie_do", iso((t.get("BADANIE") or {}).get("nastepny_data"))),
        "olej_co_licznik": pole("olej_co_licznik", tys(olej["co_licznik"]) if olej.get("co_licznik") else ""),
        "olej_co_miesiecy": pole("olej_co_miesiecy", olej.get("co_miesiecy") or ""),
        "olej_ostatnio_licznik": pole("olej_ostatnio_licznik",
                                      tys(olej["ostatnio_licznik"]) if olej.get("ostatnio_licznik") is not None else ""),
        "olej_ostatnio_data": pole("olej_ostatnio_data", iso(olej.get("ostatnio_data"))),
        "aktywny": (w.get("aktywny") == "1") if w else (bool(p["aktywny"]) if p else True),
        "wroc": request.GET.get("wroc") or w.get("wroc") or ("karta" if p else "lista"), "rok": _rok(request),
    })
    return do_panelu(odpowiedz) if blad else odpowiedz


@login_required
@require_GET
def pojazd_nowy(request):
    _wymaga(request, "ADMIN")
    return _panel_pojazdu(request)


@login_required
@require_GET
def pojazd_edycja(request, obiekt_id):
    _wymaga(request, "ADMIN")
    return _panel_pojazdu(request, obiekt_id)


@login_required
@require_POST
def pojazd_zapisz(request):
    _wymaga(request, "ADMIN")
    p = request.POST
    obiekt_id = _int(p.get("obiekt_id"))
    if obiekt_id:
        _pojazd(obiekt_id)

    def blad(tekst):
        return _panel_pojazdu(request, obiekt_id, tekst)

    nazwa = " ".join((p.get("nazwa") or "").split())
    rodzaj = p.get("rodzaj_pojazdu") if p.get("rodzaj_pojazdu") in RODZAJE_POJAZDU else None
    if not nazwa:
        return blad("Podaj nazwę pojazdu albo maszyny.")
    if len(nazwa) > 100:
        return blad("Nazwa może mieć najwyżej 100 znaków.")
    if not rodzaj:
        return blad("Wybierz: samochód, motocykl albo maszyna.")
    maszyna = rodzaj == "MASZYNA"
    licznik = (p.get("licznik") if p.get("licznik") in ("MTH", "BRAK") else "MTH") if maszyna else "KM"
    firma_id = _int(p.get("firma_id"))
    odliczenie = _int(p.get("vat_odliczenie_proc")) if firma_id else None
    if firma_id and odliczenie not in (50, 100):
        return blad("Odliczenie VAT pojazdu firmowego: 50% albo 100%.")

    liczby = {}
    for pole_ in ("licznik_stan", "olej_co_licznik", "olej_ostatnio_licznik", "olej_co_miesiecy"):
        v = _stan_z_tekstu(p.get(pole_))
        if v is False:
            return blad("Liczby (licznik, co ile) wpisz cyframi, np. 15 000.")
        liczby[pole_] = v
    if licznik == "BRAK":
        liczby["licznik_stan"] = liczby["olej_co_licznik"] = liczby["olej_ostatnio_licznik"] = None
    if liczby["olej_co_miesiecy"] is not None and not 1 <= liczby["olej_co_miesiecy"] <= 120:
        return blad("Wymiana oleju: co 1–120 miesięcy.")
    if liczby["olej_co_licznik"] == 0:
        return blad("Wymiana oleju: co ile — liczba większa od zera.")
    oc_do, badanie_do = (None, None) if maszyna else (_data(p.get("oc_do")), _data(p.get("badanie_do")))
    olej_data = _data(p.get("olej_ostatnio_data"))
    if olej_data and olej_data > timezone.localdate():
        return blad("Ostatnia wymiana oleju nie może być w przyszłości.")

    if obiekt_id:
        # olej bez zmian w formularzu → nie przeliczamy terminu (zachowuje ręcznie ustawiony następny licznik)
        stary = _terminy_startowe(obiekt_id).get("OLEJ") or {}
        if ((stary.get("co_licznik"), stary.get("co_miesiecy"), stary.get("ostatnio_licznik"), stary.get("ostatnio_data"))
                == (liczby["olej_co_licznik"], liczby["olej_co_miesiecy"], liczby["olej_ostatnio_licznik"], olej_data)):
            liczby["olej_co_licznik"] = liczby["olej_co_miesiecy"] = liczby["olej_ostatnio_licznik"] = olej_data = None

    parametry = {"login": request.user.username, "obiekt_id": obiekt_id, "nazwa": nazwa, "rodzaj_pojazdu": rodzaj,
                 "licznik": licznik,
                 "nr_rejestracyjny": None if maszyna else ((p.get("nr_rejestracyjny") or "").strip() or None),
                 "firma_id": firma_id, "vat_odliczenie_proc": odliczenie,
                 "aktywny": 1 if (p.get("aktywny") == "1" or not obiekt_id) else 0,
                 "licznik_stan": liczby["licznik_stan"], "oc_do": oc_do, "badanie_do": badanie_do,
                 "olej_co_licznik": liczby["olej_co_licznik"], "olej_co_miesiecy": liczby["olej_co_miesiecy"],
                 "olej_ostatnio_licznik": liczby["olej_ostatnio_licznik"], "olej_ostatnio_data": olej_data}
    try:
        wynik = db.procedura("app.usp_ZapiszPojazd", **parametry)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        return blad(e.komunikat)
    nowe_id = (wynik[0].get("obiekt_id") if wynik else None) or obiekt_id
    komunikat = f"Zapisano „{nazwa}”." if obiekt_id else f"Dodano „{nazwa}”."
    return _po_zapisie(request, nowe_id, komunikat=komunikat, wyroznij=nowe_id)


# --- terminy: definicja (EDYCJA), „Zrobione”, cofnięcie ----------------------------

def _termin(termin_id):
    t = db.jeden(f"SELECT {KOLUMNY_TERMINU} FROM rpt.v_PojazdyTerminy WHERE termin_id = ?", termin_id)
    if not t:
        raise Http404("Nie ma takiego terminu.")
    return t


def _panel_terminu(request, obiekt_id, termin=None, blad=None):
    p = _pojazd(obiekt_id)
    w = request.POST if z_panelu(request) else {}

    def pole(nazwa, domyslnie=""):
        return w.get(nazwa, domyslnie) if w else domyslnie

    t = termin or {}
    odpowiedz = render(request, "budzet/_panel_termin_pojazdu.html", {
        "p": p, "t": termin, "blad": blad, "rodzaje": RODZAJE_TERMINU,
        "rodzaj": pole("rodzaj", t.get("rodzaj", "INNE")),
        "nazwa": pole("nazwa", t.get("nazwa", "")),
        "co_miesiecy": pole("co_miesiecy", t.get("co_miesiecy") or ""),
        "co_licznik": pole("co_licznik", tys(t["co_licznik"]) if t.get("co_licznik") else ""),
        "nastepny_data": pole("nastepny_data", t["nastepny_data"].isoformat() if t.get("nastepny_data") else ""),
        "nastepny_licznik": pole("nastepny_licznik", tys(t["nastepny_licznik"]) if t.get("nastepny_licznik") else ""),
        "aktywny": (w.get("aktywny") == "1") if w else True, "rok": _rok(request),
    })
    return do_panelu(odpowiedz) if blad else odpowiedz


@login_required
@require_GET
def termin_nowy(request, obiekt_id):
    _wymaga(request, "EDYCJA", "ADMIN")
    return _panel_terminu(request, obiekt_id)


@login_required
@require_GET
def termin_edycja(request, termin_id):
    _wymaga(request, "EDYCJA", "ADMIN")
    t = _termin(termin_id)
    return _panel_terminu(request, t["obiekt_id"], t)


@login_required
@require_POST
def termin_zapisz(request):
    _wymaga(request, "EDYCJA", "ADMIN")
    p = request.POST
    obiekt_id = _int(p.get("obiekt_id"))
    termin_id = _int(p.get("termin_id"))
    termin = _termin(termin_id) if termin_id else None
    poj = _pojazd(obiekt_id)

    def blad(tekst):
        return _panel_terminu(request, obiekt_id, termin, tekst)

    rodzaj = p.get("rodzaj") if p.get("rodzaj") in dict(RODZAJE_TERMINU) else None
    if not rodzaj:
        return blad("Wybierz rodzaj terminu.")
    nazwa = " ".join((p.get("nazwa") or "").split()) or dict(RODZAJE_TERMINU)[rodzaj]
    liczby = {k: _stan_z_tekstu(p.get(k)) for k in ("co_miesiecy", "co_licznik", "nastepny_licznik")}
    if False in liczby.values():
        return blad("Liczby wpisz cyframi, np. 15 000.")
    if poj["licznik"] == "BRAK" or rodzaj in ("OC", "BADANIE"):
        liczby["co_licznik"] = liczby["nastepny_licznik"] = None
    if rodzaj in ("OC", "BADANIE"):
        liczby["co_miesiecy"] = 12
        if not _data(p.get("nastepny_data")):
            return blad("OC i badanie: podaj datę ważności.")
    try:
        db.procedura("app.usp_ZapiszTermin", login=request.user.username, termin_id=termin_id, obiekt_id=obiekt_id,
                     rodzaj=rodzaj, nazwa=nazwa[:100], co_miesiecy=liczby["co_miesiecy"], co_licznik=liczby["co_licznik"],
                     nastepny_data=_data(p.get("nastepny_data")), nastepny_licznik=liczby["nastepny_licznik"],
                     aktywny=1 if (p.get("aktywny") == "1" or not termin_id) else 0)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        return blad(e.komunikat)
    return zamknij(_karta(request, obiekt_id, komunikat=f"Zapisano termin „{nazwa}”."))


def plus_miesiecy(d, n):
    """31.01 + 1 mies. → 28/29.02 (jak DATEADD(MONTH) w SQL Server)."""
    m = d.month - 1 + n
    rok, mies = d.year + m // 12, m % 12 + 1
    return date(rok, mies, min(d.day, calendar.monthrange(rok, mies)[1]))


def _panel_wykonania(request, termin, blad=None):
    w = request.POST if z_panelu(request) else {}
    licznikowy = termin["licznik"] in ("KM", "MTH") and termin["rodzaj"] != "OC"
    data = _data(w.get("data")) or timezone.localdate()
    odpowiedz = render(request, "budzet/_panel_wykonaj.html", {
        "t": termin, "blad": blad, "licznikowy": licznikowy, "jedn": JEDNOSTKI.get(termin["licznik"], ""),
        "data": data.isoformat(),
        "nastepny": plus_miesiecy(data, termin["co_miesiecy"]) if termin.get("co_miesiecy") else None,
        "licznik": w.get("licznik", tys(termin["licznik_stan"]) if termin.get("licznik_stan") is not None else ""),
        "opis": w.get("opis", ""), "klucz": w.get("klucz") or str(uuid.uuid4()), "cykl": cykl_terminu(termin),
        "rok": _rok(request),
    })
    return do_panelu(odpowiedz) if blad else odpowiedz


@login_required
@require_GET
def wykonaj_formularz(request, termin_id):
    _wymaga(request, *DODAJACY)
    return _panel_wykonania(request, _termin(termin_id))


@login_required
@require_POST
def wykonaj_zapisz(request, termin_id):
    _wymaga(request, *DODAJACY)
    t = _termin(termin_id)
    data = _data(request.POST.get("data"))
    if not data or data > timezone.localdate():
        return _panel_wykonania(request, t, "Podaj datę wykonania (nie z przyszłości).")
    licznik = _stan_z_tekstu(request.POST.get("licznik")) if t["licznik"] in ("KM", "MTH") else None
    if licznik is False:
        return _panel_wykonania(request, t, "Stan licznika wpisz cyframi, np. 84 230.")
    try:
        wynik = db.procedura("app.usp_WykonajTermin", login=request.user.username,
                             klucz_zadania=request.POST.get("klucz") or str(uuid.uuid4()), termin_id=termin_id,
                             data=data, licznik=licznik, opis=(request.POST.get("opis") or "").strip()[:1000] or None)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        return _panel_wykonania(request, t, e.komunikat)
    nastepny = wynik[0] if wynik else {}
    czesci = []
    if nastepny.get("nastepny_data"):
        czesci.append(f"do {nastepny['nastepny_data']:%d.%m.%Y}")
    if nastepny.get("nastepny_licznik") is not None:
        czesci.append(f"przy {ile(nastepny['nastepny_licznik'], JEDNOSTKI.get(t['licznik'], ''))}")
    komunikat = f"{t['nazwa']}: zrobione {data:%d.%m.%Y}." + (f" Następny termin {' albo '.join(czesci)}." if czesci else "")
    return zamknij(_karta(request, t["obiekt_id"], komunikat=komunikat))


@login_required
@require_POST
def wykonaj_cofnij(request, termin_id):
    t = _termin(termin_id)
    try:
        db.procedura("app.usp_CofnijWykonanieTerminu", login=request.user.username, termin_id=termin_id)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        return _karta(request, t["obiekt_id"], blad=e.komunikat)
    return _karta(request, t["obiekt_id"], komunikat=f"{t['nazwa']}: cofnięto ostatnie „Zrobione”.")


# --- kartoteka ------------------------------------------------------------------------

def _zrodla(ja, p):
    """Karty i gotówka do nowego wydatku: osoby zalogowanego najpierw; przy pojeździe firmowym — karta firmowa."""
    warunek = "AND osoba_id = ?" if ja.get("zakres") == "WLASNE" else ""
    parametry = [ja.get("osoba_id")] if warunek else []
    zrodla = db.zapytanie(
        "SELECT zrodlo_id, osoba_id, osoba, nazwa, typ, konto_id, czy_domyslne, kolejnosc FROM rpt.v_ZrodlaPlatnosci "
        f"WHERE aktywne = 1 {warunek} ORDER BY CASE WHEN osoba_id = ? THEN 0 ELSE 1 END, osoba, kolejnosc, nazwa",
        *parametry, ja.get("osoba_id"))
    firmowe = set()
    if p["firma_id"]:
        firmowe = {k["konto_id"] for k in db.zapytanie(
            "SELECT konto_id FROM rpt.v_Konta WHERE firma_id = ? AND aktywne = 1", p["firma_id"])}
    domyslne = next((z["zrodlo_id"] for z in zrodla if z["konto_id"] in firmowe and z["osoba_id"] == ja.get("osoba_id")),
                    None)
    domyslne = domyslne or next((z["zrodlo_id"] for z in zrodla
                                 if z["czy_domyslne"] and z["osoba_id"] == ja.get("osoba_id")), None)
    return zrodla, domyslne or (zrodla[0]["zrodlo_id"] if zrodla else None)


def _panel_wpisu(request, obiekt_id, blad=None):
    ja = zalogowany(request) or {}
    p = _pojazd(obiekt_id)
    w = request.POST if z_panelu(request) else {}
    kategorie = db.zapytanie(
        "SELECT kategoria_id, nazwa, rola FROM rpt.v_PojazdyKategorie WHERE aktywna = 1 "
        "AND ISNULL(rola, '') NOT IN ('PALIWO', 'POMIN') ORDER BY kolejnosc, nazwa")
    domyslna = next((k["kategoria_id"] for k in kategorie if k["rola"] == "SERWIS"),
                    kategorie[0]["kategoria_id"] if kategorie else None)
    zrodla, zrodlo_domyslne = _zrodla(ja, p)
    od = timezone.localdate().toordinal() - 120
    wydatki = db.zapytanie(
        "SELECT TOP (20) operacja_id, data_operacji, kategoria, kwota_brutto, opis, osoba, z_infakt "
        "FROM rpt.v_PojazdyWydatkiBezWpisu WHERE obiekt_id = ? AND data_operacji >= ? "
        "ORDER BY data_operacji DESC, operacja_id DESC", obiekt_id, date.fromordinal(od))
    olej = db.jeden(f"SELECT TOP (1) {KOLUMNY_TERMINU} FROM rpt.v_PojazdyTerminy WHERE obiekt_id = ? AND rodzaj = 'OLEJ' "
                    "ORDER BY termin_id", obiekt_id)
    wybrane = w.getlist("rodzaje") if w else []
    tryb = w.get("koszt_tryb") if w.get("koszt_tryb") in dict(TRYBY_KOSZTU) else ("NOWY" if kategorie else "BRAK")
    odpowiedz = render(request, "budzet/_panel_wpis.html", {
        "p": p, "blad": blad, "rodzaje_prac": RODZAJE_PRAC, "wybrane": wybrane,
        "data": w.get("data") or timezone.localdate().isoformat(),
        "licznik": w.get("licznik", tys(p["licznik_stan"]) if p["licznik_stan"] is not None else ""),
        "tytul": w.get("tytul", ""), "opis": w.get("opis", ""), "wykonal": w.get("wykonal", ""),
        "tryby": TRYBY_KOSZTU, "tryb": tryb, "kwota": w.get("kwota", ""),
        "kategorie": kategorie, "kategoria_id": _int(w.get("kategoria_id")) or domyslna,
        "zrodla": zrodla, "zrodlo_id": _int(w.get("zrodlo_id")) or zrodlo_domyslne,
        "wydatki": wydatki, "operacja_id": _int(w.get("operacja_id")) or (wydatki[0]["operacja_id"] if wydatki else None),
        "koszt": w.get("koszt", ""), "olej": dict(olej, cykl=cykl_terminu(olej)) if olej else None,
        "przesun_olej": (w.get("termin_id") == str(olej["termin_id"])) if (w and olej) else True,
        "klucz": w.get("klucz") or str(uuid.uuid4()), "rok": _rok(request),
    })
    return do_panelu(odpowiedz) if blad else odpowiedz


@login_required
@require_GET
def wpis_formularz(request, obiekt_id):
    _wymaga(request, *DODAJACY)
    return _panel_wpisu(request, obiekt_id)


def tytul_z_rodzajow(kody):
    if {"OLEJ", "FILTRY"} <= set(kody):
        reszta = [NAZWY_PRAC[k].lower() for k, _ in RODZAJE_PRAC if k in kody and k not in ("OLEJ", "FILTRY")]
        return "Wymiana oleju i filtrów" + (", " + ", ".join(reszta) if reszta else "")
    nazwy = [NAZWY_PRAC[k] for k, _ in RODZAJE_PRAC if k in kody]
    if not nazwy:
        return ""
    tekst = ", ".join(n.lower() for n in nazwy)
    return tekst[0].upper() + tekst[1:]


@login_required
@require_POST
def wpis_zapisz(request, obiekt_id):
    _wymaga(request, *DODAJACY)
    p = request.POST
    poj = _pojazd(obiekt_id)

    def blad(tekst):
        return _panel_wpisu(request, obiekt_id, tekst)

    data = _data(p.get("data"))
    if not data or data > timezone.localdate():
        return blad("Podaj datę (nie z przyszłości).")
    kody = [k for k in p.getlist("rodzaje") if k in NAZWY_PRAC]
    tytul = " ".join((p.get("tytul") or "").split()) or tytul_z_rodzajow(kody)
    if not tytul:
        return blad("Zaznacz, co zostało zrobione, albo wpisz tytuł.")
    licznik = _stan_z_tekstu(p.get("licznik")) if poj["licznik"] != "BRAK" else None
    if licznik is False:
        return blad("Stan licznika wpisz cyframi, np. 84 230.")
    tryb = p.get("koszt_tryb") if p.get("koszt_tryb") in dict(TRYBY_KOSZTU) else "BRAK"
    parametry = {"login": request.user.username, "klucz_zadania": p.get("klucz") or str(uuid.uuid4()),
                 "obiekt_id": obiekt_id, "data": data, "tytul": tytul[:150], "licznik": licznik,
                 "opis": (p.get("opis") or "").strip()[:1000] or None,
                 "wykonal": (p.get("wykonal") or "").strip()[:150] or None,
                 "rodzaje": ",".join(kody) or None, "koszt_tryb": tryb}
    if tryb == "NOWY":
        kwota = kwota_z_tekstu(p.get("kwota"))
        if kwota is None or kwota <= 0:
            return blad("Podaj kwotę brutto z dokumentu, np. 1 186,00.")
        parametry.update(kwota_brutto=kwota, zrodlo_id=_int(p.get("zrodlo_id")), kategoria_id=_int(p.get("kategoria_id")))
    elif tryb == "ISTN":
        operacja_id = _int(p.get("operacja_id"))
        if not operacja_id:
            return blad("Wybierz wydatek z listy.")
        parametry["operacja_id"] = operacja_id
    else:
        koszt = kwota_z_tekstu(p.get("koszt")) if (p.get("koszt") or "").strip() else None
        if koszt is not None and koszt < 0:
            return blad("Koszt nie może być ujemny.")
        parametry["koszt"] = koszt
    termin_id = _int(p.get("termin_id"))
    if termin_id and "OLEJ" in kody:
        parametry["termin_id"] = termin_id
    try:
        db.procedura("app.usp_ZapiszWpisPojazdu", **parametry)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        return blad(e.komunikat)
    komunikat = f"Dodano do kartoteki: {tytul}" + (f" · {zl(parametry['kwota_brutto'])}" if tryb == "NOWY" else "") + "."
    return zamknij(_karta(request, obiekt_id, komunikat=komunikat))


@login_required
@require_POST
def wpis_anuluj(request, wpis_id):
    obiekt_id = _int(request.POST.get("obiekt_id"))
    try:
        db.procedura("app.usp_AnulujWpisPojazdu", login=request.user.username, wpis_id=wpis_id)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        return _karta(request, obiekt_id, blad=e.komunikat)
    return _karta(request, obiekt_id, komunikat="Wpis anulowany.")
