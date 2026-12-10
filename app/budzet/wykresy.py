"""Zakładka Wykresy (Przegląd → Wykresy): wykresy z widoków SQL, bez Power BI.

Dane: rpt.v_TrendMiesieczny, v_FaktyMiesieczne, v_BudzetNarastajaco, v_PorownanieOkresow,
v_SaldaOszczednosciMiesiac, v_Wydarzenia, v_WydarzeniaKategorie. Wykresy rysuje Chart.js
(static/budzet/chart.min.js + wykresy.js) z danych w <script type="application/json">.

Użytkownik z zakresem WLASNE widzi tylko własne przychody i wydatki; budżet (limity wspólne)
i oszczędności wspólne są ogólne — tak samo jak w Przeglądzie.
Porównania z rokiem wcześniej działają dopiero, gdy baza obejmuje cały tamten okres (decyzja D17:
bez historii sprzed startu) — widok zwraca wtedy NULL i ekran pisze „brak danych”, nie zero.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.views.decorators.http import require_GET

from . import db
from .context_processors import zalogowany
from .dodaj import _int
from .views import MIESIACE, _pokaz

ZAKRESY = (("WSZYSTKO", "Wszystko", None), ("DOMOWE", "Domowe", 0), ("FIRMOWE", "Firmowe", 1))
POZIOMY = (("YTD", "Od początku roku"), ("MIESIAC", "Miesiąc"), ("KWARTAL", "Kwartał"))
TYPY_WYDARZEN = {"WAKACJE": "wakacje", "URODZINY": "urodziny", "SWIETA": "święta", "REMONT": "remont", "INNE": "inne"}
RZYMSKIE = ("I", "II", "III", "IV")
TOP_KATEGORII = 8


def _f(x):
    """Decimal/None → float/None (JSON i wykresy)."""
    return None if x is None else float(x)


def _r(x):
    return None if x is None else round(float(x), 2)


# --- filtry --------------------------------------------------------------------------

def lata_kalendarza():
    wiersze = db.zapytanie("SELECT DISTINCT YEAR(miesiac) AS rok FROM rpt.v_Kalendarz ORDER BY rok")
    return [w["rok"] for w in wiersze] or [timezone.localdate().year]


def filtry(parametry, ja, lata):
    """Stan filtrów z parametrów GET (błędne wartości → domyślne)."""
    dzis = timezone.localdate()
    rok = _int(parametry.get("rok"))
    if rok not in lata:
        rok = dzis.year if dzis.year in lata else lata[-1]
    mc = _int(parametry.get("mc"))
    if mc not in range(1, 13):
        mc = dzis.month if rok == dzis.year else (12 if rok < dzis.year else 1)
    zakres = parametry.get("zakres") if parametry.get("zakres") in {z[0] for z in ZAKRESY} else "WSZYSTKO"
    poziom = parametry.get("poziom") if parametry.get("poziom") in {p[0] for p in POZIOMY} else "YTD"
    wlasne = (ja or {}).get("zakres") == "WLASNE"
    osoba_id = (ja or {}).get("osoba_id") if wlasne else _int(parametry.get("osoba"))
    return {
        "rok": rok, "mc": mc, "zakres": zakres, "poziom": poziom, "osoba_id": osoba_id, "wlasne": wlasne,
        "firmowe": next(z[2] for z in ZAKRESY if z[0] == zakres),
        "bez_wydarzen": parametry.get("bez_wydarzen") == "1",
    }


def _warunki(f):
    """Fragment WHERE dla widoków z kolumnami osoba_id i czy_firmowe."""
    sql, par = "", []
    if f["osoba_id"]:
        sql += " AND osoba_id = ?"
        par.append(f["osoba_id"])
    if f["firmowe"] is not None:
        sql += " AND czy_firmowe = ?"
        par.append(f["firmowe"])
    return sql, par


# --- dane wykresów ---------------------------------------------------------------------

def dane_trend(f):
    """12 miesięcy roku: przychody, wydatki (bez wydarzeń i wydarzenia), plan (niezapłacone terminy), wynik."""
    w, par = _warunki(f)
    wiersze = db.zapytanie(
        "SELECT miesiac, SUM(przychody) AS przychody, SUM(wydatki) AS wydatki, SUM(wydatki_wydarzenia) AS wydarzenia, "
        "       SUM(plan_przychody) AS plan_przychody, SUM(plan_wydatki) AS plan_wydatki "
        "FROM rpt.v_TrendMiesieczny WHERE rok = ?" + w + " GROUP BY miesiac", f["rok"], *par)
    po_mc = {x["miesiac"].month: x for x in wiersze}
    seria = {k: [] for k in ("przychody", "przychody_plan", "wydatki", "wydarzenia", "wydatki_plan", "wynik")}
    for m in range(1, 13):
        x = po_mc.get(m, {})
        g = lambda k: Decimal(str(x.get(k) or 0))  # noqa: E731
        wydatki, wydarzenia = g("wydatki"), g("wydarzenia")
        seria["przychody"].append(_r(g("przychody")))
        seria["przychody_plan"].append(_r(g("plan_przychody")))
        seria["wydatki"].append(_r(wydatki - wydarzenia))
        seria["wydarzenia"].append(_r(wydarzenia))
        seria["wydatki_plan"].append(_r(g("plan_wydatki")))
        seria["wynik"].append(_r(g("przychody") - wydatki))
    ma_dane = any(any(v) for v in seria.values())
    return {"etykiety": [m[:3] for m in MIESIACE], **seria, "ma_dane": ma_dane,
            "tabela": _tabela(["Miesiąc", "Przychody", "Wydatki", "w tym wydarzenia", "Wynik", "Plan: wpływy", "Plan: wydatki"],
                              [[MIESIACE[i].capitalize(), seria["przychody"][i],
                                _r(Decimal(str(seria["wydatki"][i])) + Decimal(str(seria["wydarzenia"][i]))),
                                seria["wydarzenia"][i], seria["wynik"][i], seria["przychody_plan"][i], seria["wydatki_plan"][i]]
                               for i in range(12)])}


def dane_struktura(f):
    """Wydatki wg kategorii głównych od stycznia do wybranego miesiąca (top N + „Pozostałe”)."""
    w, par = _warunki(f)
    wiersze = db.zapytanie(
        "SELECT kategoria_glowna, SUM(kwota) AS kwota, SUM(kwota_wydarzenia) AS wydarzenia "
        "FROM rpt.v_FaktyMiesieczne WHERE rodzaj = 'WYDATEK' AND miesiac >= ? AND miesiac <= ?" + w +
        " GROUP BY kategoria_glowna", date(f["rok"], 1, 1), date(f["rok"], f["mc"], 1), *par)
    pozycje = []
    for x in wiersze:
        kwota = Decimal(str(x["kwota"] or 0))
        if f["bez_wydarzen"]:
            kwota -= Decimal(str(x["wydarzenia"] or 0))
        if kwota > 0:
            pozycje.append((x["kategoria_glowna"], kwota))
    pozycje.sort(key=lambda p: p[1], reverse=True)
    razem = sum((p[1] for p in pozycje), Decimal("0"))
    glowne, reszta = pozycje[:TOP_KATEGORII], pozycje[TOP_KATEGORII:]
    if reszta:
        glowne.append(("Pozostałe", sum((p[1] for p in reszta), Decimal("0"))))
    procenty = [_r(p[1] * 100 / razem) if razem else 0 for p in glowne]
    return {"etykiety": [p[0] for p in glowne], "wartosci": [_r(p[1]) for p in glowne], "procenty": procenty,
            "razem": _r(razem), "ma_dane": bool(glowne), "wysokosc": max(160, 34 * len(glowne) + 56),
            "tabela": _tabela(["Kategoria", "Wydatki", "Udział"],
                              [[p[0], _r(p[1]), f"{procenty[i]:.1f}".replace(".", ",") + " %"] for i, p in enumerate(glowne)])}


def dane_budzet(f):
    """Wydane narastająco a limit narastająco (kategorie z limitem albo wydatkiem), z rokiem wcześniej, jeśli jest."""
    wiersze = db.zapytanie(
        "SELECT kategoria, wydane_ytd, limit_ytd, wydane_ytd_rok_wczesniej "
        "FROM rpt.v_BudzetNarastajaco WHERE miesiac = ? AND (limit_ytd > 0 OR wydane_ytd > 0) ORDER BY kolejnosc",
        date(f["rok"], f["mc"], 1))
    ma_rok = any(x["wydane_ytd_rok_wczesniej"] is not None for x in wiersze)
    wydane = [_r(x["wydane_ytd"]) for x in wiersze]
    limit = [_r(x["limit_ytd"]) for x in wiersze]

    def proc(i):
        return f"{wydane[i] * 100 / limit[i]:.0f}".replace(".", ",") + " %" if limit[i] else "—"

    return {"etykiety": [x["kategoria"] for x in wiersze], "wydane": wydane, "limit": limit,
            "rok_wczesniej": [_r(x["wydane_ytd_rok_wczesniej"]) for x in wiersze] if ma_rok else None,
            "ma_dane": bool(wiersze), "wysokosc": max(160, 56 * len(wiersze) + 56),
            "przekroczone": [x["kategoria"] for i, x in enumerate(wiersze) if limit[i] and wydane[i] > limit[i]],
            "tabela": _tabela(["Kategoria", "Wydane", "Limit", "Wykonanie"] + (["Rok wcześniej"] if ma_rok else []),
                              [[x["kategoria"], wydane[i], limit[i], proc(i)]
                               + ([_r(x["wydane_ytd_rok_wczesniej"])] if ma_rok else []) for i, x in enumerate(wiersze)])}


def _okres_porownania(f):
    if f["poziom"] == "KWARTAL":
        return date(f["rok"], 3 * ((f["mc"] - 1) // 3) + 1, 1)
    return date(f["rok"], f["mc"], 1)


def _nazwa_okresu(poziom, okres, do_mc=None):
    """„marzec 2028” / „II kwartał 2028” / „styczeń–marzec 2028”."""
    if poziom == "KWARTAL":
        return f"{RZYMSKIE[(okres.month - 1) // 3]} kwartał {okres.year}"
    if poziom == "YTD" and okres.month > 1:
        return f"styczeń–{MIESIACE[okres.month - 1]} {okres.year}"
    return f"{MIESIACE[okres.month - 1]} {okres.year}"


def _przesun(okres, miesiace):
    m = okres.year * 12 + okres.month - 1 + miesiace
    return date(m // 12, m % 12 + 1, 1)


def dane_porownanie(f):
    """Bieżący okres a ten sam okres rok wcześniej i poprzedni okres. Brak historii = „brak danych”, nie zero."""
    w, par = _warunki(f)
    okres = _okres_porownania(f)
    wiersze = db.zapytanie(
        "SELECT rodzaj, kategoria_glowna, MIN(kolejnosc) AS kolejnosc, SUM(kwota) AS kwota, SUM(kwota_wydarzenia) AS wydarzenia, "
        "       SUM(kwota_rok_wczesniej) AS rok_wczesniej, SUM(kwota_wydarzenia_rok_wczesniej) AS wydarzenia_rok, "
        "       SUM(kwota_poprzedni) AS poprzedni, MIN(CAST(ma_rok_wczesniej AS INT)) AS ma_rok, "
        "       MIN(CAST(ma_poprzedni AS INT)) AS ma_poprzedni, MIN(CAST(okres_zakonczony AS INT)) AS zakonczony "
        "FROM rpt.v_PorownanieOkresow WHERE poziom = ? AND okres = ?" + w + " GROUP BY rodzaj, kategoria_glowna",
        f["poziom"], okres, *par)
    nazwa = _nazwa_okresu(f["poziom"], okres)
    wynik = {"nazwa": nazwa, "poziom": f["poziom"], "ma_dane": bool(wiersze), "ma_rok": False, "ma_poprzedni": False,
             "zakonczony": True, "nazwa_rok": _nazwa_okresu(f["poziom"], _przesun(okres, -12)),
             "nazwa_poprzedni": _nazwa_okresu("MIESIAC" if f["poziom"] == "MIESIAC" else "KWARTAL", _przesun(okres, -3 if f["poziom"] == "KWARTAL" else -1)),
             "bez_wydarzen": f["bez_wydarzen"]}
    if not wiersze:
        return wynik
    wynik["ma_rok"] = all(x["ma_rok"] for x in wiersze)
    # poprzedni okres nie ma wariantu bez wydarzeń — przy filtrze „bez wydarzeń” go nie pokazujemy
    wynik["ma_poprzedni"] = all(x["ma_poprzedni"] for x in wiersze) and f["poziom"] != "YTD" and not f["bez_wydarzen"]
    wynik["zakonczony"] = all(x["zakonczony"] for x in wiersze)

    def kw(x, pole):
        """Kwota z uwzględnieniem filtra „bez wydarzeń” (tylko dla wydatków)."""
        if x[pole] is None:
            return None
        v = Decimal(str(x[pole]))
        if f["bez_wydarzen"] and x["rodzaj"] == "WYDATEK":
            odejmij = x["wydarzenia"] if pole == "kwota" else x["wydarzenia_rok"] if pole == "rok_wczesniej" else None
            v -= Decimal(str(odejmij or 0))
        return v

    def suma(rodzaj, pole):
        dane = [kw(x, pole) for x in wiersze if x["rodzaj"] == rodzaj]
        return sum((d for d in dane if d is not None), Decimal("0")) if any(d is not None for d in dane) else None

    def wynik_z(a, b):
        return None if a is None or b is None else a - b

    kolumny = {}
    for pole in ("kwota", "rok_wczesniej", "poprzedni"):
        p, wd = suma("PRZYCHOD", pole), suma("WYDATEK", pole)
        kolumny[pole] = [_r(p if p is not None else (Decimal("0") if wd is not None else None)),
                         _r(wd if wd is not None else (Decimal("0") if p is not None else None)), None]
        kolumny[pole][2] = _r(wynik_z(Decimal(str(kolumny[pole][0])) if kolumny[pole][0] is not None else None,
                                      Decimal(str(kolumny[pole][1])) if kolumny[pole][1] is not None else None))
    wynik["etykiety"] = ["Przychody", "Wydatki", "Wynik"]
    wynik["biezacy"] = kolumny["kwota"]
    wynik["rok"] = kolumny["rok_wczesniej"] if wynik["ma_rok"] else None
    wynik["poprzedni"] = kolumny["poprzedni"] if wynik["ma_poprzedni"] else None
    # kategorie wydatków: kwota, rok wcześniej, zmiana
    kategorie = []
    for x in sorted((x for x in wiersze if x["rodzaj"] == "WYDATEK"), key=lambda x: (x["kolejnosc"] or 0, x["kategoria_glowna"])):
        teraz, rok = kw(x, "kwota"), kw(x, "rok_wczesniej")
        if not teraz and not rok:
            continue
        zmiana = (teraz - rok) if rok is not None and teraz is not None else None
        kategorie.append({"nazwa": x["kategoria_glowna"], "kwota": _r(teraz), "rok": _r(rok) if wynik["ma_rok"] else None,
                          "zmiana": _r(zmiana) if wynik["ma_rok"] else None,
                          "zmiana_proc": (_r(zmiana * 100 / rok) if wynik["ma_rok"] and rok else None)})
    wynik["kategorie"] = kategorie
    # podsumowanie (przychody / wydatki / wynik): bieżący, rok wcześniej, zmiana
    podsumowanie = []
    for i, etykieta in enumerate(wynik["etykiety"]):
        teraz = wynik["biezacy"][i]
        rok = wynik["rok"][i] if wynik["rok"] else None
        zmiana = None if teraz is None or rok is None else round(teraz - rok, 2)
        podsumowanie.append({"etykieta": etykieta, "kwota": teraz, "rok": rok, "zmiana": zmiana,
                             "zmiana_proc": round(zmiana * 100 / abs(rok), 1) if zmiana is not None and rok else None,
                             "poprzedni": wynik["poprzedni"][i] if wynik["poprzedni"] else None})
    wynik["podsumowanie"] = podsumowanie
    return wynik


def dane_salda(f):
    """Saldo kont oszczędnościowych na koniec każdego miesiąca roku (kropki tylko tam, gdzie konto już istniało)."""
    sql = ("SELECT konto_id, konto, miesiac, saldo FROM rpt.v_SaldaOszczednosciMiesiac "
           "WHERE miesiac >= ? AND miesiac <= ?")
    par = [date(f["rok"], 1, 1), date(f["rok"], 12, 1)]
    if f["wlasne"]:
        sql += " AND (wlasciciel_osoba_id = ? OR wlasciciel_osoba_id IS NULL)"
        par.append(f["osoba_id"])
    wiersze = db.zapytanie(sql + " ORDER BY konto_id, miesiac", *par)
    konta = {}
    for x in wiersze:
        konta.setdefault(x["konto"], [None] * 12)[x["miesiac"].month - 1] = _r(x["saldo"])
    serie = [{"nazwa": n, "wartosci": v} for n, v in konta.items()]
    return {"etykiety": [m[:3] for m in MIESIACE], "serie": serie, "ma_dane": bool(serie),
            "tabela": _tabela(["Miesiąc"] + [s["nazwa"] for s in serie],
                              [[MIESIACE[i].capitalize()] + [s["wartosci"][i] for s in serie] for i in range(12)
                               if any(s["wartosci"][i] is not None for s in serie)])}


def dane_wydarzenia(f):
    wydarzenia = db.zapytanie(
        "SELECT wydarzenie_id, nazwa, typ, data_od, data_do, dni, aktywne, liczba_operacji, koszt_lacznie "
        "FROM rpt.v_Wydarzenia WHERE rok = ? AND (aktywne = 1 OR liczba_operacji > 0) ORDER BY koszt_lacznie DESC, data_od", f["rok"])
    kategorie = db.zapytanie(
        "SELECT k.wydarzenie_id, k.kategoria_glowna, k.kwota FROM rpt.v_WydarzeniaKategorie k "
        "JOIN rpt.v_Wydarzenia w ON w.wydarzenie_id = k.wydarzenie_id WHERE w.rok = ? ORDER BY k.kwota DESC", f["rok"])
    po_id = {}
    for k in kategorie:
        po_id.setdefault(k["wydarzenie_id"], []).append(k)
    for w in wydarzenia:
        w["typ_nazwa"] = TYPY_WYDARZEN.get(w["typ"], w["typ"].lower())
        w["kategorie"] = po_id.get(w["wydarzenie_id"], [])
    z_kosztem = [w for w in wydarzenia if w["koszt_lacznie"]]
    return {"lista": wydarzenia, "ma_dane": bool(wydarzenia),
            "etykiety": [w["nazwa"] for w in z_kosztem], "wartosci": [_r(w["koszt_lacznie"]) for w in z_kosztem],
            "wysokosc": max(140, 34 * len(z_kosztem) + 56)}


def _tabela(naglowki, wiersze):
    return {"naglowki": naglowki, "wiersze": wiersze}


# --- ekran -------------------------------------------------------------------------------

def kontekst_wykresy(ja, parametry):
    lata = lata_kalendarza()
    f = filtry(parametry, ja, lata)
    osoby = [] if f["wlasne"] else db.zapytanie(
        "SELECT DISTINCT osoba_id, osoba FROM rpt.v_TrendMiesieczny WHERE rok = ? ORDER BY osoba", f["rok"])
    trend, struktura, budzet = dane_trend(f), dane_struktura(f), dane_budzet(f)
    porownanie, salda, wydarzenia = dane_porownanie(f), dane_salda(f), dane_wydarzenia(f)
    dane_js = {
        "trend": trend, "struktura": struktura, "budzet": budzet, "salda": salda,
        "porownanie": {k: porownanie.get(k) for k in ("etykiety", "biezacy", "rok", "poprzedni", "nazwa", "nazwa_rok", "nazwa_poprzedni")},
        "wydarzenia": {k: wydarzenia[k] for k in ("etykiety", "wartosci", "wysokosc")},
    }
    for sekcja in ("trend", "struktura", "budzet", "salda"):   # tabele zostają w kontekście szablonu, nie w JSON
        dane_js[sekcja] = {k: v for k, v in dane_js[sekcja].items() if k != "tabela"}
    return {
        "aktywna": "przeglad", "podmenu": "wykresy", "f": f, "lata": lata, "miesiace": list(enumerate(MIESIACE, 1)),
        "zakresy": [(z[0], z[1]) for z in ZAKRESY], "poziomy": POZIOMY, "osoby": osoby,
        "trend": trend, "struktura": struktura, "budzet": budzet, "porownanie": porownanie, "salda": salda,
        "wydarzenia": wydarzenia, "dane_js": dane_js,
        "moze_edytowac": (ja or {}).get("rola") in ("EDYCJA", "ADMIN"),
        "miesiac_nazwa": MIESIACE[f["mc"] - 1],
    }


@login_required
@require_GET
def strona(request):
    ja = zalogowany(request)
    return _pokaz(request, "budzet/wykresy.html", kontekst_wykresy(ja, request.GET), "budzet/_wykresy.html")
