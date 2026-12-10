"""Zakładka Podatki (Przegląd → Podatki): szacunek PIT i składki zdrowotnej, symulacja „Co jeśli”.

Podział pracy:
- baza (rpt.v_PodatkiOsoba, v_PodatkiPlatnosci, v_KosztyDoUzgodnienia, …) podaje sumy: przychód JDG,
  koszty (z ZUS społecznym), zasiłek na skali i zaliczki — osobno wykonane i planowane,
- ten moduł liczy podatek: skala z parametrów roku (cfg.parametr_podatkowy), rozliczenie wspólne
  (2 × podatek od połowy łącznej podstawy) albo osobne, ulga na dzieci, składka zdrowotna 9%.

To SZACUNEK do planowania, nie rozliczenie: nie zna ulg i odliczeń poza kwotą zmniejszającą i ulgą
na dzieci, ani minimalnej składki zdrowotnej. Prognoza roku = wykonane + niezapłacone terminy planu.
"""
from calendar import monthrange
from datetime import date, datetime, timezone as dt_timezone
from decimal import ROUND_HALF_UP, Decimal

from django.utils import timezone

from . import db

ZERO = Decimal("0")
STO = Decimal("100")


def _d(x):
    if x is None or x == "":
        return ZERO
    return x if isinstance(x, Decimal) else Decimal(str(x))


def r2(x):
    return _d(x).quantize(Decimal("0.01"), ROUND_HALF_UP)


# --- podatek ---------------------------------------------------------------------

def podatek_skala(podstawa, p):
    """Podatek od podstawy według skali z parametrów roku `p`, po odjęciu kwoty zmniejszającej (nie mniej niż 0).

    Dwie stawki: do prog1 stawka1, powyżej stawka2. Trzy (prog2 ustawiony): stawka2 do prog2, powyżej stawka3."""
    podstawa = max(_d(podstawa), ZERO)
    prog1 = _d(p["prog1"])
    s1, s2 = _d(p["stawka1"]) / STO, _d(p["stawka2"]) / STO
    if p.get("prog2") is None:
        brutto = s1 * min(podstawa, prog1) + s2 * max(podstawa - prog1, ZERO)
    else:
        prog2, s3 = _d(p["prog2"]), _d(p["stawka3"]) / STO
        brutto = (s1 * min(podstawa, prog1) + s2 * max(min(podstawa, prog2) - prog1, ZERO)
                  + s3 * max(podstawa - prog2, ZERO))
    return r2(max(brutto - _d(p["kwota_zmniejszajaca"]), ZERO))


def podatek_wspolny(podstawa_lacznie, p):
    """Rozliczenie wspólne małżonków: 2 × podatek od połowy łącznej podstawy."""
    return r2(2 * podatek_skala(max(_d(podstawa_lacznie), ZERO) / 2, p))


def podatek_gospodarstwa(podstawy, p, wspolnie):
    """Podatek całego gospodarstwa z listy podstaw (jedna na osobę)."""
    podstawy = [_d(x) for x in podstawy]
    if wspolnie:
        return podatek_wspolny(sum(podstawy, ZERO), p)
    return r2(sum((podatek_skala(x, p) for x in podstawy), ZERO))


def stawka_krancowa(podstawa, p):
    """Ile % z kolejnych 100 zł podstawy zabierze podatek (0 w strefie kwoty zmniejszającej)."""
    podstawa = max(_d(podstawa), ZERO)
    return (podatek_skala(podstawa + 100, p) - podatek_skala(podstawa, p)).quantize(Decimal("1"), ROUND_HALF_UP)


def podstawa_progu(osoby, wspolnie, pole="dochod_rok"):
    """Podstawa porównywana z progiem: połowa łącznego dochodu (wspólnie) albo największy dochód osoby."""
    if not osoby:
        return ZERO
    if wspolnie:
        return sum((o[pole] for o in osoby), ZERO) / 2
    return max(o[pole] for o in osoby)


# --- dane osób -----------------------------------------------------------------------

def osoby_z_wierszy(wiersze, koszty_infakt=None):
    """Wiersze rpt.v_PodatkiOsoba → słowniki z dochodem wykonanym i prognozą roku (wykonane + plan).

    `koszty_infakt` {osoba_id: wiersz rpt.v_PodatkiInfaktKoszty}: za miesiące rozliczone w inFakt koszty
    wykonane = koszty narastająco z deklaracji PIT w inFakt (z 75% przy aucie mieszanym itp.), a koszty
    z aplikacji za te miesiące wypadają; późniejsze miesiące i plan — jak dotąd."""
    wynik = []
    for w in wiersze:
        g = lambda k: _d(w.get(k))
        ki = (koszty_infakt or {}).get(w["osoba_id"])
        koszty_w = g("koszty_wykonane")
        if ki:
            koszty_w = koszty_w - _d(ki.get("koszty_aplikacja")) + _d(ki.get("koszty_infakt"))
        dochod_jdg_w = g("przychod_jdg_wykonane") - koszty_w
        dochod_jdg_rok = dochod_jdg_w + g("przychod_jdg_plan") - g("koszty_plan")
        zasilek_w, zasilek_rok = g("zasilek_brutto_wykonane"), g("zasilek_brutto_wykonane") + g("zasilek_brutto_plan")
        zaliczki_w = g("pit_zaliczki_wykonane") + g("zaliczka_zasilek_wykonane")
        zaliczki_rok = (zaliczki_w + g("pit_zaliczki_plan") + g("zaliczka_zasilek_plan"))
        wynik.append({
            "osoba_id": w["osoba_id"], "osoba": w["osoba"],
            "przychod_w": g("przychod_jdg_wykonane"), "przychod_rok": g("przychod_jdg_wykonane") + g("przychod_jdg_plan"),
            "koszty_w": koszty_w, "koszty_rok": koszty_w + g("koszty_plan"),
            "koszty_infakt_do": ki.get("okres_infakt") if ki else None,
            "koszty_roznica": r2(_d(ki.get("koszty_infakt")) - _d(ki.get("koszty_aplikacja"))) if ki else None,
            "zus_w": g("zus_spoleczne_wykonane"), "zus_rok": g("zus_spoleczne_wykonane") + g("zus_spoleczne_plan"),
            "zasilek_w": zasilek_w, "zasilek_rok": zasilek_rok,
            "dochod_jdg_w": dochod_jdg_w, "dochod_jdg_rok": dochod_jdg_rok,
            "dochod_w": dochod_jdg_w + zasilek_w, "dochod_rok": dochod_jdg_rok + zasilek_rok,
            "zaliczki_w": zaliczki_w, "zaliczki_rok": zaliczki_rok,
            "pit_zaliczki_rok": g("pit_zaliczki_wykonane") + g("pit_zaliczki_plan"),
            "zdrowotna_zaplacona": g("zdrowotna_zaplacona"),
            "zdrowotna_rok": g("zdrowotna_zaplacona") + g("zdrowotna_plan"),
            "wykup": g("wykup_wykonane") + g("wykup_plan"),
            "ma_jdg": bool(ki) or any(g(k) != 0 for k in ("przychod_jdg_wykonane", "przychod_jdg_plan", "koszty_wykonane",
                                                          "koszty_plan")),
        })
    return wynik


def pit_roczny(osoby, p, wspolnie):
    """Szacunek rocznego PIT: podatek − ulga na dzieci − zaliczki (wykonane i planowane) = dopłata (+) / zwrot (−)."""
    podstawy = [max(o["dochod_rok"], ZERO) for o in osoby]
    podatek = podatek_gospodarstwa(podstawy, p, wspolnie)
    ulga = min(podatek, _d(p.get("ulga_na_dzieci")))
    zaliczki = sum((o["zaliczki_rok"] for o in osoby), ZERO)
    zaliczki_wykonane = sum((o["zaliczki_w"] for o in osoby), ZERO)
    return {
        "podatek": podatek, "ulga": ulga, "po_uldze": podatek - ulga,
        "zaliczki": zaliczki, "zaliczki_wykonane": zaliczki_wykonane, "zaliczki_plan": zaliczki - zaliczki_wykonane,
        "doplata": r2(podatek - ulga - zaliczki),
        "brak_zaliczek_jdg": any(o["ma_jdg"] for o in osoby) and not any(o["pit_zaliczki_rok"] for o in osoby),
    }


def zdrowotna_roczna(o, p, rok):
    """Roczne rozliczenie składki zdrowotnej JDG: 9% dochodu z działalności za rok − składki miesięczne."""
    nalezna = r2(max(o["dochod_jdg_rok"], ZERO) * _d(p["zdrowotna_proc"]) / STO)
    return {
        "osoba_id": o["osoba_id"], "osoba": o["osoba"], "nalezna": nalezna, "skladki": o["zdrowotna_rok"],
        "zaplacone": o["zdrowotna_zaplacona"], "roznica": r2(nalezna - o["zdrowotna_rok"]),
        "termin": date(rok + 1, 5, 20),
    }


def pasek_progu(osoby, p, wspolnie):
    """Dane paska progów: podstawa wykonana i prognoza względem progów skali + ile brakuje do niższego progu."""
    prog1 = _d(p["prog1"])
    prog2 = _d(p["prog2"]) if p.get("prog2") is not None else None
    wykonane, rok = podstawa_progu(osoby, wspolnie, "dochod_w"), podstawa_progu(osoby, wspolnie, "dochod_rok")
    maks = max([prog2 or prog1 * Decimal("1.25"), rok * Decimal("1.05"), wykonane * Decimal("1.05"), prog1])
    mnoznik = 2 if wspolnie and len(osoby) > 1 else 1   # połowa podstawy → przeliczenie na łączny dochód/koszt
    ponad = rok - prog1
    pct = lambda x: int(max(0, min(100, (x * 100 / maks))) if maks else 0)
    return {
        "prog1": prog1, "prog2": prog2, "wykonane": wykonane, "rok": rok,
        "pct_wykonane": pct(wykonane), "pct_rok": pct(rok), "pct_prog1": pct(prog1),
        "pct_prog2": pct(prog2) if prog2 else None,
        "ponad_prog": ponad > 0, "brakuje_kosztow": r2(ponad * mnoznik) if ponad > 0 else ZERO,
        "zapas_dochodu": r2(-ponad * mnoznik) if ponad <= 0 else ZERO,
        "stawka_biezaca": stawka_krancowa(rok, p),
    }


# --- symulacja „Co jeśli” --------------------------------------------------------------

RODZAJE_SYM = (("JEDNORAZOWY", "Zakup jednorazowy"), ("LEASING", "Leasing"), ("RATY", "Raty"))


def _dodaj_miesiace(d, n):
    m = d.month - 1 + n
    rok, mies = d.year + m // 12, m % 12 + 1
    return date(rok, mies, min(d.day, monthrange(rok, mies)[1]))


def _udzial_auta(w, p):
    """Udział kosztów samochodu osobowego: limit wartości (150 / 225 tys.) × 75% kosztów eksploatacji."""
    if not w.get("auto"):
        return Decimal("1")
    limit = _d(p.get("limit_auta_elektryczne") if w.get("elektryczne") else p.get("limit_auta_spalinowe"))
    wartosc = _d(w.get("wartosc_auta"))
    limit_udzial = min(Decimal("1"), limit / wartosc) if limit and wartosc > 0 else Decimal("1")
    return limit_udzial * _d(p.get("proc_kosztow_auta", 75)) / STO


def platnosci_symulacji(w, p):
    """Lista płatności [(data, netto, koszt_podatkowy_netto, czy_koszt)] z danych formularza."""
    start, n = w["data"], max(int(w.get("liczba_rat") or 1), 1)
    netto = _d(w["kwota"])
    if w["rodzaj"] == "JEDNORAZOWY":
        return [(start, netto, netto, True)]
    oplata, wykup = _d(w.get("oplata_wstepna")), _d(w.get("wykup"))
    lista = []
    if oplata > 0:
        lista.append((start, oplata, ZERO, False))          # gotówka na starcie; koszt rozliczany z ratami
    for i in range(n):
        lista.append((_dodaj_miesiace(start, i), netto, netto + oplata / n, True))
    if w["rodzaj"] == "LEASING" and wykup > 0:
        lista.append((_dodaj_miesiace(start, n), wykup, ZERO, False))   # wykup = środek trwały, nie koszt
    return lista


def symuluj(w, osoby, rok, p_rok, p_nast, wspolnie):
    """Wpływ planowanego zakupu / leasingu / rat na podatek (rok bieżący i następny).

    Baza następnego roku = prognoza bieżącego (zakładamy podobne przychody i koszty).
    Zwraca słownik z wynikiem albo {"blad": tekst}."""
    osoba = next((o for o in osoby if o["osoba_id"] == w["osoba_id"]), None)
    if osoba is None:
        return {"blad": "Wybierz osobę, której firma poniesie wydatek."}
    kwota = _d(w.get("kwota"))
    if kwota <= 0:
        return {"blad": "Podaj kwotę netto większą od zera."}
    if w["rodzaj"] != "JEDNORAZOWY" and int(w.get("liczba_rat") or 0) < 1:
        return {"blad": "Podaj liczbę rat."}
    stawka = _d(w.get("stawka", 23))
    odliczenie = Decimal("50") if w.get("auto") else _d(w.get("odliczenie", 100))
    udzial = _udzial_auta(w, p_rok)

    wiersze_kosztow = {rok: ZERO, rok + 1: ZERO}
    gotowka = vat_odliczony = ZERO
    for data, netto, koszt_netto, jest_kosztem in platnosci_symulacji(w, p_rok):
        vat = r2(netto * stawka / STO)
        odl = r2(vat * odliczenie / STO)
        gotowka += netto + vat
        vat_odliczony += odl
        if jest_kosztem and data.year in wiersze_kosztow:
            wiersze_kosztow[data.year] += r2((koszt_netto + r2(koszt_netto * stawka / STO) * (STO - odliczenie) / STO) * udzial)

    lata = []
    for r, par in ((rok, p_rok), (rok + 1, p_nast or p_rok)):
        koszt = wiersze_kosztow[r]
        przed = [max(o["dochod_rok"], ZERO) for o in osoby]
        po = [max(o["dochod_rok"] - (koszt if o["osoba_id"] == osoba["osoba_id"] else ZERO), ZERO) for o in osoby]
        pit = r2(podatek_gospodarstwa(przed, par, wspolnie) - podatek_gospodarstwa(po, par, wspolnie))
        baza_zdr = max(osoba["dochod_jdg_rok"], ZERO)
        zdr = r2(min(koszt, baza_zdr) * _d(par["zdrowotna_proc"]) / STO)
        prog_przed, prog_po = podstawa_progu_z(przed, wspolnie), podstawa_progu_z(po, wspolnie)
        prog1 = _d(par["prog1"])
        lata.append({
            "rok": r, "koszt": koszt, "pit": pit, "zdrowotna": zdr, "razem": pit + zdr,
            "prog_przed": prog_przed, "prog_po": prog_po, "prog1": prog1,
            "zmienia_prog": (prog_przed > prog1) != (prog_po > prog1),
            "stawka": stawka_krancowa(prog_przed, par),
        })
    oszczednosc = sum((l["razem"] for l in lata), ZERO)
    pierwsza_rata = None
    if w["rodzaj"] != "JEDNORAZOWY":
        net = _d(w["kwota"])
        brutto = net + r2(net * stawka / STO)
        pierwsza_rata = {"brutto": brutto, "po_vat": brutto - r2(r2(net * stawka / STO) * odliczenie / STO),
                         "po_podatkach": brutto - r2(r2(net * stawka / STO) * odliczenie / STO)
                         - (oszczednosc / max(int(w.get("liczba_rat") or 1), 1))}
    return {
        "lata": lata, "gotowka": gotowka, "vat_odliczony": vat_odliczony, "oszczednosc": oszczednosc,
        "realny_koszt": gotowka - vat_odliczony - oszczednosc,
        "rata": pierwsza_rata, "udzial_auta": udzial, "odliczenie": odliczenie,
        "uwaga_wykup": w["rodzaj"] == "LEASING" and _d(w.get("wykup")) > 0,
    }


def podstawa_progu_z(podstawy, wspolnie):
    if not podstawy:
        return ZERO
    return sum(podstawy, ZERO) / 2 if wspolnie else max(podstawy)


# --- dane z bazy ----------------------------------------------------------------------

def parametry_roku(rok):
    """Parametry podatkowe obowiązujące w roku (ostatni wiersz z rok <= podany) albo None."""
    return db.jeden(
        "SELECT TOP (1) rok, prog1, prog2, stawka1, stawka2, stawka3, kwota_zmniejszajaca, ulga_na_dzieci, "
        "       zdrowotna_proc, proc_kosztow_auta, limit_auta_spalinowe, limit_auta_elektryczne, czy_potwierdzone, uwagi "
        "FROM rpt.v_ParametryPodatkowe WHERE rok <= ? ORDER BY rok DESC", rok)


def wiersze_osob(rok, osoba_id=None):
    sql = ("SELECT rok, osoba_id, osoba, przychod_jdg_wykonane, przychod_jdg_plan, koszty_wykonane, koszty_plan, "
           "       zus_spoleczne_wykonane, zus_spoleczne_plan, zasilek_brutto_wykonane, zasilek_brutto_plan, "
           "       zaliczka_zasilek_wykonane, zaliczka_zasilek_plan, zdrowotna_zaplacona, zdrowotna_plan, "
           "       pit_zaliczki_wykonane, pit_zaliczki_plan, wykup_wykonane, wykup_plan "
           "FROM rpt.v_PodatkiOsoba WHERE rok = ?")
    parametry = [rok]
    if osoba_id is not None:
        sql += " AND osoba_id = ?"
        parametry.append(osoba_id)
    return db.zapytanie(sql + " ORDER BY osoba", *parametry)


def platnosci(dzis):
    """Płatności podatkowe: zaległe niezapłacone oraz z terminem w bieżącym i następnym miesiącu."""
    pierwszy = dzis.replace(day=1)
    do = _dodaj_miesiace(pierwszy, 2)
    return db.zapytanie(
        "SELECT rodzaj, firma, osoba, okres, termin, kwota, status FROM rpt.v_PodatkiPlatnosci "
        "WHERE (termin >= ? AND termin < ?) OR (status = 'DO_ZAPLATY' AND termin < ?) ORDER BY termin, rodzaj",
        pierwszy, do, pierwszy)


def do_uzgodnienia():
    return db.zapytanie(
        "SELECT TOP (30) powod, firma, data, netto, brutto, opis, zrodlo_wpisu FROM rpt.v_KosztyDoUzgodnienia "
        "ORDER BY data DESC")


KONTA_SQL = ("SELECT f.firma_id, f.nazwa AS firma, CAST(ISNULL(k.aktywne, 0) AS INT) AS aktywne, k.od_daty, "
             "       k.ostatni_import, k.ostatni_blad{dodatki} "
             "FROM rpt.v_Firmy f LEFT JOIN rpt.v_InfaktKonta k ON k.firma_id = f.firma_id "
             "WHERE f.aktywna = 1{warunek} ORDER BY f.nazwa")
DODATKI_18 = ", k.ostatni_wynik, k.zlecono, k.zlecil, CAST(ISNULL(k.czy_zlecone, 0) AS INT) AS czy_zlecone"


def lokalnie(chwila):
    """Czas z bazy (SYSUTCDATETIME, bez strefy) → czas polski ze strefą; inne wartości bez zmian."""
    if isinstance(chwila, datetime) and timezone.is_naive(chwila):
        return timezone.localtime(timezone.make_aware(chwila, dt_timezone.utc))
    return chwila


def inFakt_konta(firma_id=None):
    """Firmy z ustawieniami importu; od wersji 18 także zlecenie „Pobierz teraz” i wynik przebiegu.
    Czasy (ostatni_import, zlecono) w czasie polskim."""
    warunek, parametry = ("", []) if firma_id is None else (" AND f.firma_id = ?", [firma_id])
    for dodatki in (DODATKI_18, ""):
        try:
            wiersze = db.zapytanie(KONTA_SQL.format(dodatki=dodatki, warunek=warunek), *parametry)
        except db.BladBazy:     # baza sprzed wersji 18 (bez kolumn zlecenia) albo 17 (bez importu)
            continue
        for w in wiersze:
            for pole in ("ostatni_import", "zlecono"):
                if pole in w:
                    w[pole] = lokalnie(w[pole])
        return wiersze
    return []


def koszty_infakt(rok):
    """{osoba_id: wiersz rpt.v_PodatkiInfaktKoszty} — koszty narastająco z PIT w inFakt (wersja 18)."""
    try:
        return {w["osoba_id"]: w for w in db.zapytanie(
            "SELECT rok, osoba_id, okres_infakt, koszty_infakt, koszty_aplikacja FROM rpt.v_PodatkiInfaktKoszty "
            "WHERE rok = ?", rok)}
    except db.BladBazy:
        return {}


def kontrola_vat(ile=6):
    """Ostatnie okresy VAT: do zapłaty w aplikacji a w JPK z inFakt (wersja 18)."""
    try:
        return db.zapytanie(
            "SELECT TOP (?) firma_id, firma, okres, okres_vat, termin, vat_aplikacja, vat_jpk, roznica, czy_zgodne, "
            "       jpk_zaplacone, status_aplikacji FROM rpt.v_InfaktVatKontrola ORDER BY okres DESC, firma", ile)
    except db.BladBazy:
        return []


def inFakt_pit(rok):
    try:
        return db.zapytanie(
            "SELECT firma, wlasciciel, okres, symbol, status, dochod_narastajaco, zus_narastajaco, zdrowotna_narastajaco, "
            "       podatek_zaplacony_w_roku, do_zaplaty FROM rpt.v_InfaktPit WHERE rok = ?", rok)
    except db.BladBazy:
        return []
