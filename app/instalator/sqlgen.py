"""T-SQL z danymi z pliku: jedna partia, jedna transakcja (albo wszystko, albo nic).

Ten sam tekst wykonuje instalator i trafia do pliku .sql dla SSMS. Powiązania (osoba, firma, kategoria,
konto, karta) po nazwach — jak w dawnych skryptach 06 i 10; po każdej tabeli kontrola liczby wierszy.
Kolumny VALUES mają jawne typy w pierwszym wierszu (CAST), żeby kolumna z samymi NULL nie stała się INT.
"""
import datetime as dt
from decimal import Decimal

from .excel import rodzaj_pojazdu_z_nazwy
from .skrypty import STRUKTURA

ZRODLO = "instalator: dane_startowe.xlsx"
WERSJA_STRUKTURY = STRUKTURA[-1][0]      # dane wgrywa się po wszystkich skryptach struktury
T = "NVARCHAR(150)"   # nazwy
KW = "DECIMAL(19,2)"


def lit(v):
    """Wartość Pythona → literał T-SQL."""
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, Decimal):
        return format(v, "f")
    if isinstance(v, float):
        return format(Decimal(str(v)), "f")
    if isinstance(v, dt.datetime):
        v = v.date()
    if isinstance(v, dt.date):
        return f"'{v:%Y%m%d}'"
    return "N'" + str(v).replace("'", "''") + "'"


def wartosci(wiersze, typy, wciecie="        "):
    """Wiersze VALUES; pierwszy z CAST na podane typy."""
    linie = []
    for i, w in enumerate(wiersze):
        if i == 0:
            linie.append("(" + ", ".join(f"CAST({lit(x)} AS {t})" for x, t in zip(w, typy)) + ")")
        else:
            linie.append("(" + ", ".join(lit(x) for x in w) + ")")
    return (",\n" + wciecie).join(linie)


class Partia:
    def __init__(self):
        self.czesci = []

    def tekst(self, s):
        self.czesci.append(s)

    def wstaw(self, opis, insert, kolumny, wiersze, select, zlaczenia=""):
        """INSERT … SELECT … FROM (VALUES …) v (…) [JOIN …] + kontrola liczby wierszy."""
        if not wiersze:
            self.czesci.append(f"\n    /* --- {opis}: brak w pliku --- */\n")
            return
        nazwy = ", ".join(n for n, _ in kolumny)
        typy = [t for _, t in kolumny]
        self.czesci.append(
            f"\n    /* --- {opis}: {len(wiersze)} --- */\n    {insert}\n    {select}\n    FROM (VALUES\n        "
            f"{wartosci(wiersze, typy)}\n    ) v ({nazwy}){zlaczenia};\n"
            f"    IF @@ROWCOUNT <> {len(wiersze)}\n"
            f"        THROW 51101, N'{opis}: zapisano mniej wierszy niż w pliku (powiązanie po nazwie) — nic nie zapisano.', 1;\n")

    def __str__(self):
        return "".join(self.czesci)


def ustawienia_sql(u):
    pary = [("DATA_STARTU_BUDZETU", f"{u.data_startu:%Y-%m-%d}"),
            ("START_BAZY", f"{u.start_bazy:%Y-%m-%d}" if u.start_bazy else None),
            ("TERMINY_DO", f"{u.terminy_do:%Y-%m-%d}" if u.terminy_do else None),
            ("MIESIECY_DO_PRZODU", str(u.miesiecy)),
            ("BAZA_TESTOWA", "1" if u.testowa else "0"),
            ("NAZWA_BUDZETU", u.nazwa)]
    return ("\n    /* --- ustawienia --- */\n    MERGE cfg.ustawienie AS c\n    USING (VALUES\n        "
            + wartosci(pary, ["VARCHAR(30)", "NVARCHAR(200)"])
            + "\n    ) AS v (klucz, wartosc) ON c.klucz = v.klucz\n"
            "    WHEN MATCHED THEN UPDATE SET wartosc = v.wartosc, zmieniono = SYSUTCDATETIME()\n"
            "    WHEN NOT MATCHED THEN INSERT (klucz, wartosc) VALUES (v.klucz, v.wartosc);\n")


def _pojazd(obiekt):
    """(rodzaj_pojazdu, licznik) pojazdu — z pliku albo jak skrypt 20; inne obiekty: (NULL, NULL)."""
    if obiekt.typ != "POJAZD":
        return None, None
    rodzaj = getattr(obiekt, "rodzaj_pojazdu", None) or rodzaj_pojazdu_z_nazwy(obiekt.nazwa)
    licznik = getattr(obiekt, "licznik", None) or ("MTH" if rodzaj == "MASZYNA" else "KM")
    return rodzaj, licznik


def kategorie_glowne(dane):
    """[(nazwa, rodzaj, kolejność, aktywna)] w kolejności pierwszego wystąpienia; aktywna, gdy ma aktywną podkategorię."""
    wynik, widziane = [], set()
    for k in dane.kategorie:
        if (k.rodzaj, k.glowna) not in widziane:
            widziane.add((k.rodzaj, k.glowna))
            wynik.append((k.glowna, k.rodzaj, k.kolejnosc_glownej,
                          any(x.aktywna for x in dane.kategorie if x.glowna == k.glowna)))
    return wynik


def miesiace_limitow(dane):
    wynik = []
    for lm in dane.limity:
        m = lm.od
        while m <= lm.do:
            wynik.append((m, lm.glowna, lm.pod, lm.kwota))
            m = m.replace(year=m.year + m.month // 12, month=m.month % 12 + 1)
    return wynik


def dane_sql(dane, nazwa_pliku="dane_startowe.xlsx"):
    """Cała partia danych startowych (bez GO)."""
    u = dane.ustawienia
    glowne = kategorie_glowne(dane)
    p = Partia()
    p.tekst(f"""/* =====================================================================
   Dane startowe z pliku {nazwa_pliku}
   {dane.podsumowanie()}
   Start bazy {u.start:%d.%m.%Y}, start budżetu {u.data_startu:%d.%m.%Y}{', baza testowa' if u.testowa else ''}
   ===================================================================== */
SET NOCOUNT ON;
SET XACT_ABORT ON;

BEGIN TRY
    BEGIN TRANSACTION;

    IF EXISTS (SELECT 1 FROM cfg.osoba) OR EXISTS (SELECT 1 FROM audit.wersja_schematu WHERE wersja IN (6, 10))
        THROW 51100, N'W tej bazie są już dane startowe — instalator wgrywa je tylko do nowej, pustej bazy.', 1;
    IF NOT EXISTS (SELECT 1 FROM audit.wersja_schematu WHERE wersja = {WERSJA_STRUKTURY})
        THROW 51102, N'Brak struktury bazy (wersja {WERSJA_STRUKTURY}) — najpierw wszystkie skrypty struktury (instalator).', 1;
""")
    p.tekst(ustawienia_sql(u))

    p.wstaw("osoby", "INSERT cfg.osoba (imie, aktywna)", [("imie", "NVARCHAR(50)"), ("aktywna", "BIT")],
            [(o.imie, o.aktywna) for o in dane.osoby], "SELECT v.imie, v.aktywna")
    p.wstaw("użytkownicy aplikacji", "INSERT cfg.uzytkownik (osoba_id, login, rola, zakres, aktywny)",
            [("imie", "NVARCHAR(50)"), ("login", T), ("rola", "VARCHAR(10)"), ("zakres", "VARCHAR(9)"), ("aktywny", "BIT")],
            [(o.imie, o.login, o.rola, o.zakres, o.aktywna) for o in dane.osoby if o.login],
            "SELECT o.osoba_id, v.login, v.rola, v.zakres, v.aktywny", "\n    JOIN cfg.osoba o ON o.imie = v.imie")
    p.wstaw("firmy", "INSERT cfg.firma (nazwa, wlasciciel_osoba_id, nip, czy_vat, okres_vat)",
            [("nazwa", T), ("wlasciciel", "NVARCHAR(50)"), ("nip", "CHAR(10)"), ("czy_vat", "BIT"), ("okres_vat", "VARCHAR(10)")],
            [(f.nazwa, f.wlasciciel, f.nip, f.czy_vat, f.okres_vat) for f in dane.firmy],
            "SELECT v.nazwa, o.osoba_id, v.nip, v.czy_vat, v.okres_vat", "\n    JOIN cfg.osoba o ON o.imie = v.wlasciciel")
    p.wstaw("obiekty", "INSERT cfg.obiekt (nazwa, typ, firma_id, vat_odliczenie_proc, nr_rejestracyjny, rodzaj_pojazdu, licznik)",
            [("nazwa", T), ("typ", "VARCHAR(10)"), ("firma", T), ("odliczenie", "TINYINT"), ("rejestracja", "VARCHAR(15)"),
             ("rodzaj_pojazdu", "VARCHAR(10)"), ("licznik", "VARCHAR(4)")],
            [(b.nazwa, b.typ, b.firma, b.odliczenie, b.rejestracja, *_pojazd(b)) for b in dane.obiekty],
            "SELECT v.nazwa, v.typ, f.firma_id, v.odliczenie, v.rejestracja, v.rodzaj_pojazdu, v.licznik",
            "\n    LEFT JOIN cfg.firma f ON f.nazwa = v.firma")
    p.wstaw("kategorie główne", "INSERT cfg.kategoria (rodzic_id, nazwa, rodzaj, kolejnosc, aktywna)",
            [("nazwa", T), ("rodzaj", "VARCHAR(8)"), ("kolejnosc", "SMALLINT"), ("aktywna", "BIT")],
            glowne, "SELECT NULL, v.nazwa, v.rodzaj, v.kolejnosc, v.aktywna")
    p.wstaw("podkategorie", "INSERT cfg.kategoria (rodzic_id, nazwa, rodzaj, kolejnosc, aktywna)",
            [("glowna", T), ("nazwa", T), ("rodzaj", "VARCHAR(8)"), ("kolejnosc", "SMALLINT"), ("aktywna", "BIT")],
            [(k.glowna, k.pod, k.rodzaj, k.kolejnosc, k.aktywna) for k in dane.kategorie],
            "SELECT g.kategoria_id, v.nazwa, v.rodzaj, v.kolejnosc, v.aktywna",
            "\n    JOIN cfg.kategoria g ON g.rodzic_id IS NULL AND g.nazwa = v.glowna AND g.rodzaj = v.rodzaj")
    p.wstaw("kontrahenci", "INSERT cfg.kontrahent (nazwa, nip, domyslna_kategoria_id)",
            [("nazwa", T), ("nip", "CHAR(10)"), ("glowna", T), ("pod", T)],
            [(k.nazwa, k.nip, k.glowna, k.pod) for k in dane.kontrahenci],
            "SELECT v.nazwa, v.nip, c.kategoria_id",
            "\n    LEFT JOIN cfg.kategoria g ON g.rodzic_id IS NULL AND g.nazwa = v.glowna"
            "\n    LEFT JOIN cfg.kategoria c ON c.rodzic_id = g.kategoria_id AND c.nazwa = v.pod")
    p.wstaw("konta", "INSERT fin.konto (nazwa, typ, bank, wlasciciel_osoba_id, firma_id, saldo_otwarcia, data_otwarcia)",
            [("nazwa", T), ("typ", "VARCHAR(16)"), ("bank", T), ("wlasciciel", "NVARCHAR(50)"), ("firma", T), ("saldo", KW),
             ("data_otwarcia", "DATE")],
            [(k.nazwa, k.typ, k.bank, k.wlasciciel, k.firma, k.saldo, k.data_otwarcia) for k in dane.konta],
            "SELECT v.nazwa, v.typ, v.bank, o.osoba_id, f.firma_id, v.saldo, v.data_otwarcia",
            "\n    LEFT JOIN cfg.osoba o ON o.imie = v.wlasciciel\n    LEFT JOIN cfg.firma f ON f.nazwa = v.firma")
    p.wstaw("karty i gotówka",
            "INSERT fin.zrodlo_platnosci (osoba_id, nazwa, typ, konto_id, dzien_zamkniecia, dni_do_splaty, limit_kredytu,\n"
            "        czy_domyslne, kolejnosc)",
            [("osoba", "NVARCHAR(50)"), ("nazwa", T), ("typ", "VARCHAR(9)"), ("konto", T), ("dzien_zamkniecia", "TINYINT"),
             ("dni_do_splaty", "TINYINT"), ("limit_kredytu", KW), ("czy_domyslne", "BIT"), ("kolejnosc", "TINYINT")],
            [(k.osoba, k.nazwa, k.typ, k.konto, k.dzien_zamkniecia, k.dni_do_splaty, k.limit, k.domyslna, k.kolejnosc)
             for k in dane.karty],
            "SELECT o.osoba_id, v.nazwa, v.typ, k.konto_id, v.dzien_zamkniecia, v.dni_do_splaty, v.limit_kredytu,\n"
            "           v.czy_domyslne, v.kolejnosc",
            "\n    JOIN cfg.osoba o ON o.imie = v.osoba\n    LEFT JOIN fin.konto k ON k.nazwa = v.konto")

    # plan: kwoty jak w app.usp_ZapiszZobowiazanie (prywatne brutto, firmowe netto + stawka + odliczenie)
    plan = []
    for z in dane.plan:
        firmowa = z.firma is not None
        plan.append((z.nazwa, z.typ, z.rodzaj, z.osoba, z.glowna, z.pod, z.obiekt, z.firma, firmowa,
                     None if firmowa else z.kwota, z.kwota if firmowa else None,
                     z.stawka if firmowa else None, z.odliczenie if firmowa and z.rodzaj == "WYDATEK" else None,
                     z.szacunkowa, z.co_ile, z.pierwsza, z.dzien or z.pierwsza.day, z.koniec, z.liczba_rat, z.nr_pierwszej,
                     z.karta if z.rodzaj == "WYDATEK" else None, z.konto if z.rodzaj == "PRZYCHOD" else None, z.dla_kogo,
                     z.wykup_netto, z.wykup_data))
    p.wstaw("plan",
            "INSERT planowanie.zobowiazanie\n"
            "        (rodzaj, typ, nazwa, kategoria_id, osoba_id, odbiorca_osoba_id, obiekt_id, kontrahent_id,\n"
            "         czy_firmowe, firma_id, kwota_brutto, kwota_netto, stawka_vat, vat_odliczenie_proc, czy_szacunkowa,\n"
            "         co_ile_miesiecy, data_pierwszej_platnosci, dzien_platnosci, data_konca, liczba_rat, nr_pierwszej_raty,\n"
            "         domyslne_zrodlo_id, domyslne_konto_id, aktywne, wykup_netto, wykup_data)",
            [("nazwa", T), ("typ", "VARCHAR(11)"), ("rodzaj", "VARCHAR(8)"), ("osoba", "NVARCHAR(50)"), ("glowna", T),
             ("pod", T), ("obiekt", T), ("firma", T), ("czy_firmowe", "BIT"), ("brutto", KW), ("netto", KW),
             ("stawka", "TINYINT"), ("odliczenie", "TINYINT"), ("szacunkowa", "BIT"), ("co_ile", "TINYINT"),
             ("pierwsza", "DATE"), ("dzien", "TINYINT"), ("koniec", "DATE"), ("liczba_rat", "SMALLINT"),
             ("nr_pierwszej", "SMALLINT"), ("karta", T), ("konto", T), ("dla_kogo", "NVARCHAR(50)"),
             ("wykup_netto", KW), ("wykup_data", "DATE")],
            plan,
            "SELECT v.rodzaj, v.typ, v.nazwa, c.kategoria_id, o.osoba_id, d.osoba_id, b.obiekt_id, NULL,\n"
            "           v.czy_firmowe, f.firma_id, v.brutto, v.netto, v.stawka, v.odliczenie, v.szacunkowa,\n"
            "           v.co_ile, v.pierwsza, v.dzien, v.koniec, v.liczba_rat, v.nr_pierwszej,\n"
            "           z.zrodlo_id, k.konto_id, 1, v.wykup_netto, v.wykup_data",
            "\n    JOIN cfg.osoba o          ON o.imie = v.osoba"
            "\n    JOIN cfg.kategoria g      ON g.rodzic_id IS NULL AND g.nazwa = v.glowna AND g.rodzaj = v.rodzaj"
            "\n    JOIN cfg.kategoria c      ON c.rodzic_id = g.kategoria_id AND c.nazwa = v.pod"
            "\n    LEFT JOIN cfg.osoba d     ON d.imie = v.dla_kogo"
            "\n    LEFT JOIN cfg.obiekt b    ON b.nazwa = v.obiekt"
            "\n    LEFT JOIN cfg.firma f     ON f.nazwa = v.firma"
            "\n    LEFT JOIN fin.zrodlo_platnosci z ON z.osoba_id = o.osoba_id AND z.nazwa = v.karta"
            "\n    LEFT JOIN fin.konto k     ON k.nazwa = v.konto")
    p.wstaw("limity budżetu (miesiące)", "INSERT planowanie.budzet (miesiac, kategoria_id, osoba_id, kwota_limitu)",
            [("miesiac", "DATE"), ("glowna", T), ("pod", T), ("kwota", KW)], miesiace_limitow(dane),
            "SELECT v.miesiac, ISNULL(c.kategoria_id, g.kategoria_id), NULL, v.kwota",
            "\n    JOIN cfg.kategoria g ON g.rodzic_id IS NULL AND g.nazwa = v.glowna AND g.rodzaj = 'WYDATEK'"
            "\n    LEFT JOIN cfg.kategoria c ON c.rodzic_id = g.kategoria_id AND c.nazwa = v.pod")

    opis6 = (f"Dane startowe z pliku: {len(dane.osoby)} os., {len(dane.firmy)} firm, {len(dane.obiekty)} obiektów, "
             f"{len(glowne)}/{len(dane.kategorie)} kategorii, {len(dane.konta)} kont, {len(dane.karty)} kart")
    opis10 = (f"Plan z pliku: {len(dane.plan)} pozycji (dopasowane do startu bazy {u.start:%d.%m.%Y}: "
              f"{len(dane.przesuniete)}), limity: {len(dane.limity)}")
    terminy = (f"\n    DECLARE @do_terminu INT = DATEDIFF(MONTH, app.fn_Dzis(), {lit(u.terminy_do)});"
               f"\n    IF @do_terminu > @miesiecy SET @miesiecy = @do_terminu;") if u.terminy_do else ""
    do_kiedy = f", co najmniej do {u.terminy_do:%d.%m.%Y}" if u.terminy_do else ""
    p.tekst(f"""
    /* --- role podatkowe kategorii (ZUS, zdrowotna, PIT, zasiłek) — po wczytaniu kategorii --- */
    DECLARE @role TABLE (dodane_role INT);
    INSERT @role EXEC app.usp_UstawRolePodatkowe;

    /* --- role kategorii pojazdów (paliwo, serwis, przegląd; leasing pomijany w kosztach pojazdu) --- */
    DECLARE @role_pojazdow TABLE (dodane_role INT);
    INSERT @role_pojazdow EXEC pojazd.usp_UstawRoleKategorii;

    /* --- podkategorie firm „Firma (JDG) › <nazwa firmy>” (domyślne kategorie kosztów z inFakt) --- */
    DECLARE @kategorie_firm TABLE (dodane_kategorie INT);
    INSERT @kategorie_firm EXEC app.usp_KategorieFirm;

    /* --- rejestr wersji: dane (6) i plan (10) z pliku --- */
    INSERT audit.wersja_schematu (wersja, skrypt, opis) VALUES
        (6,  {lit(ZRODLO)}, {lit(opis6[:400])}),
        (10, {lit(ZRODLO)}, {lit(opis10[:400])});

    /* --- terminy planu: {u.miesiecy} mies. do przodu{do_kiedy} --- */
    DECLARE @miesiecy INT = {u.miesiecy};{terminy}
    EXEC planowanie.usp_GenerujHarmonogram @miesiecy_do_przodu = @miesiecy, @wewnetrzne = 1;

    COMMIT TRANSACTION;

    DECLARE @pozycji INT = (SELECT COUNT(*) FROM planowanie.zobowiazanie);   -- PRINT nie przyjmuje podzapytań
    DECLARE @terminow INT = (SELECT COUNT(*) FROM planowanie.harmonogram);
    PRINT N'Dane startowe zapisane: ' + CAST(@pozycji AS NVARCHAR(10)) + N' pozycji planu, '
        + CAST(@terminow AS NVARCHAR(10)) + N' terminów.';
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    THROW;
END CATCH;
""")
    return str(p)
