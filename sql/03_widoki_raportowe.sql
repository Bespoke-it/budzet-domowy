/* =====================================================================
   03_widoki_raportowe.sql — warstwa raportowa (schemat rpt) dla Power BI
   Projekt: Budżet domowy (SQL Server 2017+)

   Wymaga: 01_baza.sql, 02_tabele.sql. Skrypt można uruchamiać wielokrotnie
   (CREATE OR ALTER). Nie zawiera żadnych danych.

   Zawartość: widoki rpt.* używane przez model Power BI (folder powerbi/)
   i funkcje, z których korzystają, oraz rola rola_raporty (tylko odczyt rpt).
   To podzbiór widoków aplikacji — te same definicje, z których czytają
   ekrany aplikacji, więc liczby w raportach i w aplikacji są identyczne.

   Kolejność obiektów wynika z zależności (widok może czytać inny widok).

   Zasady liczenia (wspólne dla aplikacji i raportów):
   - kwota_budzetowa: prywatne brutto; wydatek firmowy brutto − VAT odliczony;
     przychód firmowy netto; bez części wydatku, którą ktoś odda,
   - zakup kartą kredytową liczy się w miesiącu zakupu; spłata karty, zapłata
     VAT i wpłata na oszczędności nie są wydatkami,
   - plan = terminy „do zapłaty”; zapłacony termin staje się operacją.
   ===================================================================== */
SET NOCOUNT ON;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

USE budzet_dom;
GO

/* =====================================================================
   1. FUNKCJE
   ===================================================================== */

/* Dzisiejsza data w Polsce (serwer może działać w UTC) */
CREATE OR ALTER FUNCTION app.fn_Dzis()
RETURNS DATE
AS
BEGIN
    RETURN CAST(SYSDATETIMEOFFSET() AT TIME ZONE 'Central European Standard Time' AS DATE);
END;
GO

/* Dzień @dzien w miesiącu daty @miesiac; 31 w lutym = ostatni dzień lutego */
CREATE OR ALTER FUNCTION app.fn_DzienWMiesiacu (@miesiac DATE, @dzien TINYINT)
RETURNS DATE
AS
BEGIN
    DECLARE @m DATE = DATEFROMPARTS(YEAR(@miesiac), MONTH(@miesiac), 1);
    DECLARE @ostatni TINYINT = DAY(EOMONTH(@m));
    RETURN DATEADD(DAY, CASE WHEN @dzien > @ostatni THEN @ostatni ELSE @dzien END - 1, @m);
END;
GO

/* =====================================================================
   2. USTAWIENIA I SŁOWNIKI (wymiary)
   ===================================================================== */

/* Ustawienia budżetu jako jeden wiersz z typami (daty w formacie RRRR-MM-DD) */
CREATE OR ALTER VIEW rpt.v_Ustawienia
AS
SELECT TRY_CONVERT(DATE, MAX(CASE WHEN u.klucz = 'DATA_STARTU_BUDZETU' THEN u.wartosc END), 23) AS data_startu_budzetu,
       COALESCE(TRY_CONVERT(DATE, MAX(CASE WHEN u.klucz = 'START_BAZY' THEN u.wartosc END), 23),
                TRY_CONVERT(DATE, MAX(CASE WHEN u.klucz = 'DATA_STARTU_BUDZETU' THEN u.wartosc END), 23)) AS start_bazy,
       TRY_CONVERT(DATE, MAX(CASE WHEN u.klucz = 'TERMINY_DO' THEN u.wartosc END), 23)          AS terminy_do,
       ISNULL(TRY_CONVERT(INT, MAX(CASE WHEN u.klucz = 'MIESIECY_DO_PRZODU' THEN u.wartosc END)), 13) AS miesiecy_do_przodu,
       CAST(ISNULL(TRY_CONVERT(INT, MAX(CASE WHEN u.klucz = 'BAZA_TESTOWA' THEN u.wartosc END)), 0) AS BIT) AS baza_testowa,
       ISNULL(MAX(CASE WHEN u.klucz = 'NAZWA_BUDZETU' THEN u.wartosc END), N'Budżet domowy')   AS nazwa_budzetu,
       (SELECT MAX(w.wersja) FROM audit.wersja_schematu w)                                     AS wersja_bazy,
       (SELECT COUNT(*) FROM cfg.ustawienie)                                                    AS ustawien
FROM cfg.ustawienie u;
GO

CREATE OR ALTER VIEW rpt.v_Osoby
AS
SELECT o.osoba_id, o.imie, o.aktywna, u.uzytkownik_id, u.login, u.rola, u.zakres, u.aktywny AS uzytkownik_aktywny
FROM cfg.osoba o
LEFT JOIN cfg.uzytkownik u ON u.osoba_id = o.osoba_id;
GO

CREATE OR ALTER VIEW rpt.v_Kategorie
AS
SELECT k.kategoria_id,
       k.nazwa,
       k.rodzaj,
       k.rodzic_id,
       ISNULL(g.nazwa, k.nazwa)                      AS kategoria_glowna,
       ISNULL(g.kolejnosc, k.kolejnosc)              AS kolejnosc_glownej,
       k.kolejnosc,
       CAST(CASE WHEN k.rodzic_id IS NULL THEN 0 ELSE 1 END AS BIT) AS czy_podkategoria,
       CAST(CASE WHEN EXISTS (SELECT 1 FROM cfg.kategoria d WHERE d.rodzic_id = k.kategoria_id) THEN 0 ELSE 1 END AS BIT) AS czy_lisc,
       k.aktywna
FROM cfg.kategoria k
LEFT JOIN cfg.kategoria g ON g.kategoria_id = k.rodzic_id;
GO

CREATE OR ALTER VIEW rpt.v_Firmy
AS
SELECT f.firma_id, f.nazwa, f.wlasciciel_osoba_id, o.imie AS wlasciciel, f.nip, f.czy_vat, f.okres_vat, f.aktywna
FROM cfg.firma f
JOIN cfg.osoba o ON o.osoba_id = f.wlasciciel_osoba_id;
GO

CREATE OR ALTER VIEW rpt.v_Obiekty
AS
SELECT b.obiekt_id, b.nazwa, b.typ, b.firma_id, f.nazwa AS firma, b.vat_odliczenie_proc, b.aktywny, b.nr_rejestracyjny,
       b.rodzaj_pojazdu, b.licznik
FROM cfg.obiekt b
LEFT JOIN cfg.firma f ON f.firma_id = b.firma_id;
GO

CREATE OR ALTER VIEW rpt.v_Kontrahenci
AS
SELECT k.kontrahent_id, k.nazwa, k.nip, k.domyslna_kategoria_id, c.nazwa AS domyslna_kategoria, k.aktywny
FROM cfg.kontrahent k
LEFT JOIN cfg.kategoria c ON c.kategoria_id = k.domyslna_kategoria_id;
GO

CREATE OR ALTER VIEW rpt.v_Konta
AS
SELECT k.konto_id, k.nazwa, k.typ, k.bank, k.wlasciciel_osoba_id, ISNULL(o.imie, N'wspólne') AS wlasciciel,
       k.firma_id, f.nazwa AS firma, k.aktywne
FROM fin.konto k
LEFT JOIN cfg.osoba o ON o.osoba_id = k.wlasciciel_osoba_id
LEFT JOIN cfg.firma f ON f.firma_id = k.firma_id;
GO

CREATE OR ALTER VIEW rpt.v_ZrodlaPlatnosci
AS
SELECT z.zrodlo_id, z.osoba_id, o.imie AS osoba, z.nazwa, z.typ, z.konto_id, k.nazwa AS konto,
       z.dzien_zamkniecia, z.dni_do_splaty, z.limit_kredytu, z.czy_domyslne, z.kolejnosc, z.aktywne
FROM fin.zrodlo_platnosci z
JOIN cfg.osoba o      ON o.osoba_id = z.osoba_id
LEFT JOIN fin.konto k ON k.konto_id = z.konto_id;
GO

/* =====================================================================
   3. OPERACJE (wydatki i przychody, bez anulowanych)
   kwota_budzetowa i kwota_wynik bez części do zwrotu („Ktoś mi to odda”);
   pełna kwota w kwota_budzetowa_pelna.
   ===================================================================== */
CREATE OR ALTER VIEW rpt.v_Operacje
AS
SELECT o.operacja_id,
       o.rodzaj,
       o.data_operacji,
       DATEFROMPARTS(YEAR(o.data_operacji), MONTH(o.data_operacji), 1) AS miesiac,
       o.kategoria_id,
       k.nazwa                AS kategoria,
       COALESCE(k.rodzic_id, k.kategoria_id) AS kategoria_glowna_id,
       ISNULL(kg.nazwa, k.nazwa)             AS kategoria_glowna,
       o.osoba_id,
       os.imie                AS osoba,
       o.odbiorca_osoba_id,
       od.imie                AS odbiorca,
       o.obiekt_id,
       ob.nazwa               AS obiekt,
       o.kontrahent_id,
       kn.nazwa               AS kontrahent,
       o.czy_firmowe,
       o.firma_id,
       f.nazwa                AS firma,
       o.kwota_brutto,
       o.kwota_netto,
       o.stawka_vat,
       o.kwota_vat,
       o.vat_odliczenie_proc,
       o.vat_odliczony,
       CAST(o.kwota_budzetowa - zw.kwota_do_zwrotu AS DECIMAL(19,2)) AS kwota_budzetowa,
       CAST(CASE o.rodzaj WHEN 'PRZYCHOD' THEN o.kwota_budzetowa
                 ELSE -(o.kwota_budzetowa - zw.kwota_do_zwrotu) END AS DECIMAL(19,2)) AS kwota_wynik,
       o.zrodlo_id,
       zp.nazwa               AS zrodlo_platnosci,
       zp.typ                 AS zrodlo_typ,
       o.konto_id,
       ko.nazwa               AS konto,
       o.termin_splaty_karty,
       o.opis,
       o.nr_dokumentu,
       o.paragon_id,
       o.zrodlo_wpisu,
       u.login                AS wprowadzil,
       o.utworzono,
       o.wydarzenie_id,
       we.nazwa               AS wydarzenie,
       we.typ                 AS wydarzenie_typ,
       CAST(CASE WHEN o.infakt_uuid IS NOT NULL THEN 1 ELSE 0 END AS BIT) AS z_infakt,
       zw.kwota_do_zwrotu,
       o.kwota_budzetowa      AS kwota_budzetowa_pelna,
       CASE WHEN zw.kwota_do_zwrotu > 0 THEN nz.dluznik_id END AS dluznik_id,
       CASE WHEN zw.kwota_do_zwrotu > 0 THEN dl.nazwa END      AS zwrot_od
FROM fin.operacja o
LEFT JOIN naleznosc.naleznosc nz ON nz.operacja_id = o.operacja_id
CROSS APPLY (SELECT CAST(CASE WHEN nz.kwota IS NULL OR o.czy_firmowe = 1 OR o.rodzaj <> 'WYDATEK' THEN 0
                              WHEN nz.kwota > o.kwota_brutto THEN o.kwota_brutto
                              ELSE nz.kwota END AS DECIMAL(19,2)) AS kwota_do_zwrotu) zw
LEFT JOIN naleznosc.dluznik dl      ON dl.dluznik_id    = nz.dluznik_id
JOIN cfg.kategoria k             ON k.kategoria_id   = o.kategoria_id
LEFT JOIN cfg.kategoria kg       ON kg.kategoria_id  = k.rodzic_id
JOIN cfg.osoba os                ON os.osoba_id      = o.osoba_id
LEFT JOIN cfg.osoba od           ON od.osoba_id      = o.odbiorca_osoba_id
LEFT JOIN cfg.obiekt ob          ON ob.obiekt_id     = o.obiekt_id
LEFT JOIN cfg.kontrahent kn      ON kn.kontrahent_id = o.kontrahent_id
LEFT JOIN cfg.firma f            ON f.firma_id       = o.firma_id
LEFT JOIN fin.zrodlo_platnosci zp ON zp.zrodlo_id    = o.zrodlo_id
LEFT JOIN fin.konto ko           ON ko.konto_id      = o.konto_id
JOIN cfg.uzytkownik u            ON u.uzytkownik_id  = o.wprowadzil_id
LEFT JOIN cfg.wydarzenie we      ON we.wydarzenie_id = o.wydarzenie_id
WHERE o.czy_anulowana = 0;
GO

/* =====================================================================
   4. PLAN: TERMINY I UMOWY
   ===================================================================== */

/* Terminy stałych pozycji i rat. ukryta = termin zastąpiony po nadpłacie albo zamknięty spłatą
   przed terminem w miesiącu wcześniejszym niż jego własny. */
CREATE OR ALTER VIEW rpt.v_Harmonogram
AS
SELECT h.harmonogram_id,
       h.zobowiazanie_id,
       z.nazwa,
       z.typ,
       CASE WHEN z.typ IN ('RATY', 'LEASING', 'KREDYT') THEN 'RATY' ELSE 'STALE' END AS zakladka,
       z.rodzaj,
       COALESCE(k.rodzic_id, k.kategoria_id) AS grupa_id,
       ISNULL(kg.nazwa, k.nazwa)             AS grupa,
       ISNULL(kg.kolejnosc, k.kolejnosc)     AS grupa_kolejnosc,
       z.kategoria_id,
       k.nazwa                AS kategoria,
       z.osoba_id,
       os.imie                AS osoba,
       z.odbiorca_osoba_id,
       od.imie                AS odbiorca,
       z.obiekt_id,
       ob.nazwa               AS obiekt,
       z.czy_firmowe,
       z.firma_id,
       f.nazwa                AS firma,
       z.czy_szacunkowa,
       z.co_ile_miesiecy,
       h.termin,
       h.miesiac,
       h.nr_raty,
       z.liczba_rat,
       h.kwota_brutto,
       h.kwota_netto,
       CASE WHEN h.kwota_netto IS NOT NULL THEN h.kwota_brutto - h.kwota_netto END AS kwota_vat,
       z.stawka_vat,
       z.vat_odliczenie_proc,
       CAST(CASE WHEN z.czy_firmowe = 1 AND z.rodzaj = 'PRZYCHOD' THEN h.kwota_netto
                 WHEN z.czy_firmowe = 1
                      THEN h.kwota_brutto - ROUND((h.kwota_brutto - h.kwota_netto) * z.vat_odliczenie_proc / 100.0, 2)
                 ELSE h.kwota_brutto END AS DECIMAL(19,2)) AS kwota_budzetowa,
       h.status,
       CAST(CASE WHEN h.status = 'DO_ZAPLATY' AND h.termin < app.fn_Dzis() THEN 1 ELSE 0 END AS BIT) AS po_terminie,
       DATEDIFF(DAY, app.fn_Dzis(), h.termin) AS dni_do_terminu,
       CASE WHEN z.liczba_rat IS NOT NULL
            THEN z.liczba_rat - h.nr_raty + CASE WHEN h.status = 'DO_ZAPLATY' THEN 1 ELSE 0 END END AS pozostalo_rat,
       h.operacja_id,
       z.domyslne_zrodlo_id,
       z.domyslne_konto_id,
       z.aktywne,
       CAST(CASE WHEN z.wykup_netto IS NOT NULL AND h.nr_raty = z.liczba_rat THEN 1 ELSE 0 END AS BIT) AS czy_wykup,
       h.splata_id,
       CAST(CASE WHEN h.splata_id IS NOT NULL AND h.status = 'ZAPLACONA' THEN 1 ELSE 0 END AS BIT) AS zbiorcza,
       op.data_operacji       AS data_zaplaty,
       CAST(CASE WHEN h.status = 'ZASTAPIONA' THEN 1
                 WHEN h.splata_id IS NOT NULL AND h.status = 'ZAPLACONA'
                      AND h.miesiac > DATEFROMPARTS(YEAR(op.data_operacji), MONTH(op.data_operacji), 1) THEN 1
                 ELSE 0 END AS BIT) AS ukryta
FROM planowanie.harmonogram h
JOIN planowanie.zobowiazanie z ON z.zobowiazanie_id = h.zobowiazanie_id
JOIN cfg.kategoria k           ON k.kategoria_id   = z.kategoria_id
LEFT JOIN cfg.kategoria kg     ON kg.kategoria_id  = k.rodzic_id
JOIN cfg.osoba os              ON os.osoba_id      = z.osoba_id
LEFT JOIN cfg.osoba od         ON od.osoba_id      = z.odbiorca_osoba_id
LEFT JOIN cfg.obiekt ob        ON ob.obiekt_id     = z.obiekt_id
LEFT JOIN cfg.firma f          ON f.firma_id       = z.firma_id
LEFT JOIN fin.operacja op      ON op.operacja_id   = h.operacja_id;
GO

/* Pozycje planu — podsumowanie. do_splaty: niezapłacone terminy (bez pominiętych) + raty poza horyzontem
   harmonogramu × aktualna rata + wykup, gdy jeszcze nie ma go w harmonogramie. */
CREATE OR ALTER VIEW rpt.v_Zobowiazania
AS
SELECT z.zobowiazanie_id,
       z.nazwa,
       z.typ,
       CASE WHEN z.typ IN ('RATY', 'LEASING', 'KREDYT') THEN 'RATY' ELSE 'STALE' END AS zakladka,
       z.rodzaj,
       COALESCE(k.rodzic_id, k.kategoria_id) AS grupa_id,
       ISNULL(kg.nazwa, k.nazwa)             AS grupa,
       ISNULL(kg.kolejnosc, k.kolejnosc)     AS grupa_kolejnosc,
       z.kategoria_id,
       k.nazwa                AS kategoria,
       z.osoba_id,
       os.imie                AS osoba,
       z.obiekt_id,
       ob.nazwa               AS obiekt,
       z.czy_firmowe,
       z.firma_id,
       f.nazwa                AS firma,
       x.rata_brutto,
       z.kwota_netto,
       z.stawka_vat,
       z.vat_odliczenie_proc,
       z.czy_szacunkowa,
       z.co_ile_miesiecy,
       z.dzien_platnosci,
       z.data_pierwszej_platnosci,
       CASE WHEN z.liczba_rat IS NOT NULL
            THEN COALESCE(h.termin_ostatniej,
                          z.wykup_data,
                          app.fn_DzienWMiesiacu(DATEADD(MONTH, (z.liczba_rat - z.nr_pierwszej_raty) * z.co_ile_miesiecy,
                                                        z.data_pierwszej_platnosci), z.dzien_platnosci))
            ELSE z.data_konca END AS ostatni_termin,
       z.liczba_rat,
       CASE WHEN z.liczba_rat IS NOT NULL THEN z.nr_pierwszej_raty - 1 + ISNULL(h.zaplacone, 0) END AS zaplacono_rat,
       r.pozostalo_rat,
       r.do_splaty            AS pozostalo_kwota,
       r.do_splaty,
       z.wykup_netto,
       z.wykup_data,
       w.wykup_brutto,
       ISNULL(zk.kwota, 0) AS zaplacono_w_systemie,
       nt.termin              AS nastepny_termin,
       nt.kwota_brutto        AS nastepna_kwota,
       nt.harmonogram_id      AS nastepny_harmonogram_id,
       ISNULL(h.zalegle, 0)   AS zalegle_terminy,
       z.domyslne_zrodlo_id,
       z.domyslne_konto_id,
       z.aktywne,
       CAST(CASE WHEN sp.splata_id IS NOT NULL THEN 1 ELSE 0 END AS BIT) AS splacona_przed_terminem,
       sp.data_splaty         AS splata_data
FROM planowanie.zobowiazanie z
JOIN cfg.kategoria k       ON k.kategoria_id  = z.kategoria_id
LEFT JOIN cfg.kategoria kg ON kg.kategoria_id = k.rodzic_id
JOIN cfg.osoba os          ON os.osoba_id     = z.osoba_id
LEFT JOIN cfg.obiekt ob    ON ob.obiekt_id    = z.obiekt_id
LEFT JOIN cfg.firma f      ON f.firma_id      = z.firma_id
CROSS APPLY (SELECT CAST(CASE WHEN z.czy_firmowe = 1
                              THEN z.kwota_netto + ROUND(z.kwota_netto * z.stawka_vat / 100.0, 2)
                              ELSE z.kwota_brutto END AS DECIMAL(19,2)) AS rata_brutto) x
CROSS APPLY (SELECT CAST(CASE WHEN z.wykup_netto IS NOT NULL
                              THEN z.wykup_netto + ROUND(z.wykup_netto * z.stawka_vat / 100.0, 2) END AS DECIMAL(19,2)) AS wykup_brutto) w
/* czy_ostatnia liczona w tabeli pochodnej: agregat nie może mieszać kolumny zewnętrznej
   (z.liczba_rat) z kolumnami harmonogramu (błąd 8124) */
OUTER APPLY (SELECT SUM(CASE WHEN hh.status = 'ZAPLACONA' THEN 1 ELSE 0 END)                AS zaplacone,
                    SUM(CASE WHEN hh.status IN ('ZAPLACONA', 'POMINIETA') THEN 1 ELSE 0 END) AS zamkniete,
                    SUM(CASE WHEN hh.status = 'DO_ZAPLATY' THEN 1 ELSE 0 END)                AS do_zaplaty_ile,
                    SUM(CASE WHEN hh.status = 'DO_ZAPLATY' THEN hh.kwota_brutto ELSE 0 END)  AS do_zaplaty_kwota,
                    SUM(CASE WHEN hh.status = 'DO_ZAPLATY' AND hh.czy_ostatnia = 1 THEN 1 ELSE 0 END) AS ostatnia_otwarta,
                    SUM(CASE WHEN hh.status IN ('ZAPLACONA', 'POMINIETA') AND hh.czy_ostatnia = 1 THEN 1 ELSE 0 END) AS ostatnia_zamknieta,
                    MAX(CASE WHEN hh.czy_ostatnia = 1 AND hh.status <> 'ZASTAPIONA' THEN hh.termin END) AS termin_ostatniej,
                    SUM(CASE WHEN hh.status = 'DO_ZAPLATY' AND hh.termin < app.fn_Dzis() THEN 1 ELSE 0 END) AS zalegle
             FROM (SELECT h1.status, h1.kwota_brutto, h1.termin,
                          CASE WHEN h1.nr_raty = z.liczba_rat THEN 1 ELSE 0 END AS czy_ostatnia
                   FROM planowanie.harmonogram h1
                   WHERE h1.zobowiazanie_id = z.zobowiazanie_id) hh) h
OUTER APPLY (SELECT SUM(o.kwota_brutto) AS kwota
             FROM fin.operacja o
             WHERE o.czy_anulowana = 0
               AND o.operacja_id IN (SELECT h2.operacja_id FROM planowanie.harmonogram h2
                                     WHERE h2.zobowiazanie_id = z.zobowiazanie_id AND h2.status = 'ZAPLACONA')) zk
CROSS APPLY (SELECT CASE WHEN z.liczba_rat IS NOT NULL
                         THEN CASE WHEN z.liczba_rat - (z.nr_pierwszej_raty - 1) - ISNULL(h.zamkniete, 0) > 0
                                   THEN z.liczba_rat - (z.nr_pierwszej_raty - 1) - ISNULL(h.zamkniete, 0) ELSE 0 END
                    END AS pozostalo_rat,
                    /* wykup, którego nie ma jeszcze w harmonogramie (poza horyzontem) liczymy osobno */
                    CAST(CASE WHEN z.wykup_netto IS NOT NULL AND ISNULL(h.ostatnia_otwarta, 0) = 0 AND ISNULL(h.ostatnia_zamknieta, 0) = 0
                              THEN 1 ELSE 0 END AS INT) AS wykup_poza_harmonogramem) q
CROSS APPLY (SELECT q.pozostalo_rat,
                    CASE WHEN z.liczba_rat IS NOT NULL
                         THEN ISNULL(h.do_zaplaty_kwota, 0)
                              + CASE WHEN q.pozostalo_rat - ISNULL(h.do_zaplaty_ile, 0) - q.wykup_poza_harmonogramem > 0
                                     THEN q.pozostalo_rat - ISNULL(h.do_zaplaty_ile, 0) - q.wykup_poza_harmonogramem ELSE 0 END * x.rata_brutto
                              + CASE WHEN q.wykup_poza_harmonogramem = 1 THEN ISNULL(w.wykup_brutto, 0) ELSE 0 END
                    END AS do_splaty) r
OUTER APPLY (SELECT TOP (1) hn.harmonogram_id, hn.termin, hn.kwota_brutto
             FROM planowanie.harmonogram hn
             WHERE hn.zobowiazanie_id = z.zobowiazanie_id AND hn.status = 'DO_ZAPLATY'
             ORDER BY hn.termin) nt
OUTER APPLY (SELECT TOP (1) s.splata_id, s.data_splaty
             FROM planowanie.splata_przed_terminem s
             WHERE s.zobowiazanie_id = z.zobowiazanie_id AND s.czy_cofnieta = 0
             ORDER BY s.splata_id DESC) sp;
GO

/* =====================================================================
   5. KALENDARZ, LIMITY, WYDARZENIA
   ===================================================================== */

/* Kolejne miesiące od startu bazy (albo najwcześniejszej operacji / ruchu) do końca horyzontu planu.
   Power BI buduje z niego tabelę dat (pełne lata). */
CREATE OR ALTER VIEW rpt.v_Kalendarz
AS
WITH c AS (
    SELECT v FROM (VALUES (0), (1), (2), (3), (4), (5), (6), (7), (8), (9)) d(v)
),
n AS (
    SELECT a.v * 100 + b.v * 10 + e.v AS k
    FROM c a CROSS JOIN c b CROSS JOIN c e
    WHERE a.v < 3
),
g AS (
    SELECT p.pierwszy, p.ostatni
    FROM rpt.v_Ustawienia u
    CROSS APPLY (SELECT MIN(d) AS m
                 FROM (VALUES (u.start_bazy),
                              ((SELECT MIN(o.data_operacji) FROM fin.operacja o)),
                              ((SELECT MIN(r.data) FROM fin.ruch_oszczednosci r)),
                              (app.fn_Dzis())) v(d)) mn
    CROSS APPLY (SELECT MAX(d) AS m
                 FROM (VALUES (EOMONTH(app.fn_Dzis(), 13)),
                              ((SELECT MAX(o.data_operacji) FROM fin.operacja o)),
                              ((SELECT MAX(h.termin) FROM planowanie.harmonogram h WHERE h.status = 'DO_ZAPLATY'))) v(d)) mx
    CROSS APPLY (SELECT DATEFROMPARTS(YEAR(mn.m), MONTH(mn.m), 1) AS pierwszy,
                        DATEFROMPARTS(YEAR(mx.m), MONTH(mx.m), 1) AS ostatni) p
)
SELECT DATEADD(MONTH, n.k, g.pierwszy) AS miesiac
FROM g
CROSS JOIN n
WHERE n.k <= DATEDIFF(MONTH, g.pierwszy, g.ostatni);
GO

/* Budżet a wydane: wiersz dla każdego miesiąca kalendarza i każdej kategorii głównej, która w danym roku
   miała wydatek, limit albo plan. Limity całego gospodarstwa (osoba pusta); limit na podkategorii liczy się
   do jej kategorii głównej. */
CREATE OR ALTER VIEW rpt.v_BudzetWykonanie
AS
WITH wyd AS (
    SELECT miesiac, kategoria_glowna_id AS kategoria_id, SUM(kwota_budzetowa) AS wydane
    FROM rpt.v_Operacje
    WHERE rodzaj = 'WYDATEK'
    GROUP BY miesiac, kategoria_glowna_id
),
lim AS (
    SELECT b.miesiac, COALESCE(k.rodzic_id, k.kategoria_id) AS kategoria_id, SUM(b.kwota_limitu) AS kwota_limitu
    FROM planowanie.budzet b
    JOIN cfg.kategoria k ON k.kategoria_id = b.kategoria_id
    WHERE b.osoba_id IS NULL AND k.rodzaj = 'WYDATEK'
    GROUP BY b.miesiac, COALESCE(k.rodzic_id, k.kategoria_id)
),
pl AS (
    SELECT miesiac, grupa_id AS kategoria_id, SUM(kwota_budzetowa) AS zaplanowane
    FROM rpt.v_Harmonogram
    WHERE rodzaj = 'WYDATEK' AND status = 'DO_ZAPLATY'
    GROUP BY miesiac, grupa_id
),
kl AS (
    SELECT miesiac, kategoria_id FROM wyd
    UNION SELECT miesiac, kategoria_id FROM lim
    UNION SELECT miesiac, kategoria_id FROM pl
),
kr AS (
    SELECT DISTINCT YEAR(miesiac) AS rok, kategoria_id FROM kl
),
sk AS (
    SELECT c.miesiac, kr.kategoria_id
    FROM rpt.v_Kalendarz c
    JOIN kr ON kr.rok = YEAR(c.miesiac)
    UNION
    SELECT miesiac, kategoria_id FROM kl
),
x AS (
    SELECT sk.miesiac,
           sk.kategoria_id,
           l.kwota_limitu,
           ISNULL(w.wydane, 0)      AS wydane,
           ISNULL(p.zaplanowane, 0) AS zaplanowane,
           CAST(CASE WHEN kl.kategoria_id IS NOT NULL THEN 1 ELSE 0 END AS BIT) AS ma_pozycje
    FROM sk
    LEFT JOIN kl         ON kl.miesiac = sk.miesiac AND kl.kategoria_id = sk.kategoria_id
    LEFT JOIN wyd w      ON w.miesiac  = sk.miesiac AND w.kategoria_id  = sk.kategoria_id
    LEFT JOIN lim l      ON l.miesiac  = sk.miesiac AND l.kategoria_id  = sk.kategoria_id
    LEFT JOIN pl  p      ON p.miesiac  = sk.miesiac AND p.kategoria_id  = sk.kategoria_id
),
y AS (
    SELECT x.*,
           SUM(x.wydane) OVER (PARTITION BY YEAR(x.miesiac), x.kategoria_id ORDER BY x.miesiac ROWS UNBOUNDED PRECEDING) AS wydane_ytd,
           SUM(ISNULL(x.kwota_limitu, 0)) OVER (PARTITION BY YEAR(x.miesiac), x.kategoria_id ORDER BY x.miesiac ROWS UNBOUNDED PRECEDING) AS limit_ytd
    FROM x
)
SELECT y.miesiac,
       y.kategoria_id,
       k.nazwa                                AS kategoria,
       k.kolejnosc,
       y.kwota_limitu,
       y.wydane,
       y.zaplanowane                          AS zaplanowane_do_zaplaty,
       y.kwota_limitu - y.wydane              AS pozostalo,
       CASE WHEN y.kwota_limitu > 0
            THEN CAST(ROUND(y.wydane * 100.0 / y.kwota_limitu, 1) AS DECIMAL(9,1)) END AS wykonanie_proc,
       CAST(CASE WHEN y.wydane > y.kwota_limitu THEN 1 ELSE 0 END AS BIT) AS czy_przekroczony,
       y.wydane_ytd,
       y.limit_ytd,
       y.limit_ytd - y.wydane_ytd             AS pozostalo_ytd,
       CASE WHEN y.limit_ytd > 0
            THEN CAST(ROUND(y.wydane_ytd * 100.0 / y.limit_ytd, 1) AS DECIMAL(9,1)) END AS wykonanie_ytd_proc,
       CAST(CASE WHEN y.limit_ytd > 0 AND y.wydane_ytd > y.limit_ytd THEN 1 ELSE 0 END AS BIT) AS czy_przekroczony_ytd,
       YEAR(y.miesiac)                        AS rok,
       y.ma_pozycje
FROM y
JOIN cfg.kategoria k ON k.kategoria_id = y.kategoria_id;
GO

/* Wydarzenia z kosztem (wydatki w kwocie budżetowej), liczbą operacji i rokiem */
CREATE OR ALTER VIEW rpt.v_Wydarzenia
AS
SELECT w.wydarzenie_id,
       w.nazwa,
       w.typ,
       w.data_od,
       w.data_do,
       YEAR(w.data_od)             AS rok,
       DATEDIFF(DAY, w.data_od, w.data_do) + 1 AS dni,
       w.aktywne,
       ISNULL(x.liczba, 0)         AS liczba_operacji,
       ISNULL(x.koszt, 0)          AS koszt_lacznie
FROM cfg.wydarzenie w
OUTER APPLY (SELECT COUNT(*) AS liczba, SUM(o.kwota_budzetowa) AS koszt
             FROM rpt.v_Operacje o
             WHERE o.wydarzenie_id = w.wydarzenie_id AND o.rodzaj = 'WYDATEK') x;
GO

/* =====================================================================
   6. OSZCZĘDNOŚCI, VAT, KARTY KREDYTOWE
   ===================================================================== */

/* Saldo kont oszczędnościowych i odłożonej gotówki na koniec każdego miesiąca
   (od miesiąca otwarcia albo pierwszego ruchu do bieżącego miesiąca) */
CREATE OR ALTER VIEW rpt.v_SaldaOszczednosciMiesiac
AS
SELECT k.konto_id,
       k.nazwa                AS konto,
       k.wlasciciel_osoba_id,
       ISNULL(os.imie, N'wspólne') AS wlasciciel,
       c.miesiac,
       EOMONTH(c.miesiac)     AS stan_na_dzien,
       k.saldo_otwarcia + ISNULL(r.suma, 0) AS saldo
FROM fin.konto k
LEFT JOIN cfg.osoba os ON os.osoba_id = k.wlasciciel_osoba_id
CROSS APPLY (SELECT MIN(d) AS pierwsza_data
             FROM (VALUES (k.data_otwarcia),
                          ((SELECT MIN(r0.data) FROM fin.ruch_oszczednosci r0
                            WHERE r0.konto_id = k.konto_id AND r0.czy_anulowany = 0))) v(d)) po
JOIN rpt.v_Kalendarz c
     ON c.miesiac >= DATEFROMPARTS(YEAR(po.pierwsza_data), MONTH(po.pierwsza_data), 1)
    AND c.miesiac <= DATEFROMPARTS(YEAR(app.fn_Dzis()), MONTH(app.fn_Dzis()), 1)
OUTER APPLY (SELECT SUM(CASE x.typ WHEN 'WYPLATA' THEN -x.kwota ELSE x.kwota END) AS suma
             FROM fin.ruch_oszczednosci x
             WHERE x.konto_id = k.konto_id AND x.czy_anulowany = 0 AND x.data <= EOMONTH(c.miesiac)) r
WHERE k.typ IN ('OSZCZEDNOSCIOWY', 'ODLOZONA_GOTOWKA') AND k.aktywne = 1;
GO

CREATE OR ALTER VIEW rpt.v_RuchyOszczednosci
AS
SELECT r.ruch_id,
       r.konto_id,
       k.nazwa                    AS konto,
       r.data,
       r.typ,
       r.kwota,
       CASE r.typ WHEN 'WYPLATA' THEN -r.kwota ELSE r.kwota END AS kwota_ze_znakiem,
       r.konto_powiazane_id,
       kp.nazwa                   AS konto_powiazane,
       r.opis,
       u.login                    AS wprowadzil,
       os.imie                    AS wprowadzil_osoba,
       r.utworzono
FROM fin.ruch_oszczednosci r
JOIN fin.konto k          ON k.konto_id  = r.konto_id
LEFT JOIN fin.konto kp    ON kp.konto_id = r.konto_powiazane_id
JOIN cfg.uzytkownik u     ON u.uzytkownik_id = r.wprowadzil_id
JOIN cfg.osoba os         ON os.osoba_id = u.osoba_id
WHERE r.czy_anulowany = 0;
GO

/* VAT per firma i okres (miesiąc albo kwartał). Okresy: te z operacjami, te z rozliczeniami i bieżący okres
   każdej firmy. Okres zamknięty pokazuje kwotę z zamknięcia; zmiana_po_zamknieciu = 1, jeśli operacje zmieniły
   się po zamknięciu. */
CREATE OR ALTER VIEW rpt.v_VatFirmy
AS
WITH ops AS (
    SELECT o.firma_id, p.okres,
           SUM(CASE WHEN o.rodzaj = 'PRZYCHOD' THEN o.kwota_vat ELSE 0 END) AS nalezny,
           SUM(CASE WHEN o.rodzaj = 'WYDATEK'  THEN o.vat_odliczony ELSE 0 END) AS odliczony
    FROM fin.operacja o
    JOIN cfg.firma f ON f.firma_id = o.firma_id
    CROSS APPLY (SELECT CASE WHEN f.okres_vat = 'KWARTALNY'
                             THEN DATEFROMPARTS(YEAR(o.data_operacji), ((MONTH(o.data_operacji) - 1) / 3) * 3 + 1, 1)
                             ELSE DATEFROMPARTS(YEAR(o.data_operacji), MONTH(o.data_operacji), 1) END AS okres) p
    WHERE o.czy_firmowe = 1 AND o.czy_anulowana = 0
    GROUP BY o.firma_id, p.okres
),
okresy AS (
    SELECT firma_id, okres FROM ops
    UNION
    SELECT firma_id, okres FROM fin.rozliczenie_vat
    UNION
    SELECT f.firma_id,
           CASE WHEN f.okres_vat = 'KWARTALNY'
                THEN DATEFROMPARTS(YEAR(app.fn_Dzis()), ((MONTH(app.fn_Dzis()) - 1) / 3) * 3 + 1, 1)
                ELSE DATEFROMPARTS(YEAR(app.fn_Dzis()), MONTH(app.fn_Dzis()), 1) END
    FROM cfg.firma f
    WHERE f.czy_vat = 1 AND f.aktywna = 1
)
SELECT f.firma_id,
       f.nazwa                                   AS firma,
       os.imie                                   AS wlasciciel,
       f.okres_vat,
       p.okres,
       DATEADD(DAY, -1, x.koniec)                AS okres_do,
       DATEADD(DAY, 24, x.koniec)                AS termin,
       ISNULL(ops.nalezny, 0)                    AS vat_nalezny,
       ISNULL(ops.odliczony, 0)                  AS vat_odliczony,
       x.nadwyzka                                AS nadwyzka_z_poprzedniego,
       CASE WHEN r.status IN ('ZAMKNIETE', 'ZAPLACONE') THEN r.do_zaplaty
            ELSE ISNULL(ops.nalezny, 0) - ISNULL(ops.odliczony, 0) - x.nadwyzka END AS do_zaplaty,
       ISNULL(r.status, 'OTWARTE')               AS status,
       r.data_zaplaty,
       CAST(CASE WHEN r.status IN ('ZAMKNIETE', 'ZAPLACONE')
                  AND (r.vat_nalezny <> ISNULL(ops.nalezny, 0) OR r.vat_odliczony <> ISNULL(ops.odliczony, 0))
                 THEN 1 ELSE 0 END AS BIT)       AS zmiana_po_zamknieciu
FROM okresy p
JOIN cfg.firma f       ON f.firma_id = p.firma_id
JOIN cfg.osoba os      ON os.osoba_id = f.wlasciciel_osoba_id
LEFT JOIN ops          ON ops.firma_id = p.firma_id AND ops.okres = p.okres
LEFT JOIN fin.rozliczenie_vat r ON r.firma_id = p.firma_id AND r.okres = p.okres
OUTER APPLY (SELECT TOP (1) r2.do_zaplaty
             FROM fin.rozliczenie_vat r2
             WHERE r2.firma_id = p.firma_id AND r2.okres < p.okres
             ORDER BY r2.okres DESC) prev
CROSS APPLY (SELECT DATEADD(MONTH, CASE WHEN f.okres_vat = 'KWARTALNY' THEN 3 ELSE 1 END, p.okres) AS koniec,
                    COALESCE(r.nadwyzka_z_poprzedniego,
                             CASE WHEN prev.do_zaplaty < 0 THEN -prev.do_zaplaty END,
                             0) AS nadwyzka) x;
GO

/* Zakupy kartą kredytową per termin spłaty minus spłaty */
CREATE OR ALTER VIEW rpt.v_KartyDoSplaty
AS
WITH zakupy AS (
    SELECT zrodlo_id, termin_splaty_karty AS termin,
           SUM(kwota_brutto) AS zakupy, COUNT(*) AS liczba_zakupow
    FROM fin.operacja
    WHERE czy_anulowana = 0 AND termin_splaty_karty IS NOT NULL
    GROUP BY zrodlo_id, termin_splaty_karty
)
SELECT zp.zrodlo_id,
       zp.nazwa                               AS karta,
       zp.osoba_id,
       os.imie                                AS posiadacz,
       zp.limit_kredytu,
       z.termin,
       z.zakupy,
       z.liczba_zakupow,
       ISNULL(s.kwota, 0)                     AS splacono,
       CASE WHEN z.zakupy - ISNULL(s.kwota, 0) > 0 THEN z.zakupy - ISNULL(s.kwota, 0) ELSE 0 END AS do_splaty,
       s.data_splaty,
       CASE WHEN ISNULL(s.kwota, 0) >= z.zakupy THEN 'SPLACONA'
            WHEN ISNULL(s.kwota, 0) > 0         THEN 'CZESCIOWO'
            ELSE 'DO_SPLATY' END              AS status,
       CAST(CASE WHEN ISNULL(s.kwota, 0) < z.zakupy AND z.termin < app.fn_Dzis() THEN 1 ELSE 0 END AS BIT) AS po_terminie,
       DATEDIFF(DAY, app.fn_Dzis(), z.termin) AS dni_do_terminu
FROM zakupy z
JOIN fin.zrodlo_platnosci zp ON zp.zrodlo_id = z.zrodlo_id
JOIN cfg.osoba os            ON os.osoba_id  = zp.osoba_id
LEFT JOIN fin.splata_karty s ON s.zrodlo_id  = z.zrodlo_id AND s.termin = z.termin;
GO

/* =====================================================================
   7. PODATKI
   ===================================================================== */

/* Zdarzenia istotne podatkowo: wykonane (operacje) i planowane (niezapłacone terminy).
   typ: PRZYCHOD_JDG (netto), ZASILEK (brutto na skali), KOSZT, ZUS_SPOLECZNE (też koszt),
        ZDROWOTNA (zapłacona składka), PIT_ZALICZKA (zapłacona zaliczka),
        WYKUP (wykup leasingu: środek trwały, nie koszt jednorazowy — poza kosztami).
   osoba_id = właściciel firmy (zdarzenia firmowe) albo osoba z operacji (zasiłek, zaliczka).
   rok = rok podatkowy; składka zdrowotna płacona w miesiącu M dotyczy M−1. */
CREATE OR ALTER VIEW rpt.v_ZdarzeniaPodatkowe
AS
SELECT 'WYKONANE'              AS zrodlo,
       o.miesiac,
       c.rok,
       c.osoba_id,
       o.firma_id,
       c.typ,
       d.kwota,
       d.zaliczka_u_zrodla,
       o.operacja_id           AS id,
       o.opis
FROM rpt.v_Operacje o
LEFT JOIN cfg.firma f                  ON f.firma_id = o.firma_id
LEFT JOIN cfg.kategoria_podatkowa kp   ON kp.kategoria_id = o.kategoria_id
LEFT JOIN cfg.obiekt ob                ON ob.obiekt_id = o.obiekt_id
OUTER APPLY (SELECT TOP (1) p.proc_kosztow_auta FROM cfg.parametr_podatkowy p
             WHERE p.rok <= YEAR(o.data_operacji) ORDER BY p.rok DESC) pp
OUTER APPLY (SELECT TOP (1) CAST(1 AS BIT) AS czy_wykup
             FROM planowanie.harmonogram hw
             JOIN planowanie.zobowiazanie zw ON zw.zobowiazanie_id = hw.zobowiazanie_id
             WHERE hw.operacja_id = o.operacja_id AND zw.wykup_netto IS NOT NULL AND hw.nr_raty = zw.liczba_rat) wk
CROSS APPLY (SELECT CASE WHEN o.czy_firmowe = 1 THEN f.wlasciciel_osoba_id ELSE o.osoba_id END AS osoba_id,
                    CASE WHEN o.rodzaj = 'PRZYCHOD' AND o.czy_firmowe = 1 THEN 'PRZYCHOD_JDG'
                         WHEN o.rodzaj = 'WYDATEK' AND o.czy_firmowe = 1 AND wk.czy_wykup = 1 THEN 'WYKUP'
                         WHEN o.rodzaj = 'PRZYCHOD' AND kp.rola = 'PRZYCHOD_SKALA' THEN 'ZASILEK'
                         WHEN o.rodzaj = 'WYDATEK' AND kp.rola = 'PIT_ZALICZKA' THEN 'PIT_ZALICZKA'
                         WHEN o.rodzaj = 'WYDATEK' AND o.czy_firmowe = 1 AND kp.rola = 'ZDROWOTNA' THEN 'ZDROWOTNA'
                         WHEN o.rodzaj = 'WYDATEK' AND o.czy_firmowe = 1 AND kp.rola = 'ZUS_SPOLECZNE' THEN 'ZUS_SPOLECZNE'
                         WHEN o.rodzaj = 'WYDATEK' AND o.czy_firmowe = 1 THEN 'KOSZT'
                    END AS typ,
                    CASE WHEN kp.rola = 'ZDROWOTNA' THEN YEAR(DATEADD(MONTH, -1, o.miesiac)) ELSE YEAR(o.miesiac) END AS rok) c
CROSS APPLY (SELECT CAST(CASE WHEN c.typ = 'PRZYCHOD_JDG' THEN o.kwota_budzetowa
                              WHEN c.typ = 'ZASILEK' THEN ROUND(o.kwota_brutto / (1 - ISNULL(kp.zaliczka_proc, 0) / 100.0), 2)
                              WHEN c.typ IN ('ZDROWOTNA', 'PIT_ZALICZKA') THEN o.kwota_brutto
                              ELSE o.kwota_budzetowa
                                   * CASE WHEN ob.typ = 'POJAZD' AND o.vat_odliczenie_proc = 50
                                          THEN ISNULL(pp.proc_kosztow_auta, 75) / 100.0 ELSE 1 END
                         END AS DECIMAL(19,2)) AS kwota,
                    CAST(CASE WHEN c.typ = 'ZASILEK'
                              THEN ROUND(o.kwota_brutto / (1 - ISNULL(kp.zaliczka_proc, 0) / 100.0), 2) - o.kwota_brutto
                         END AS DECIMAL(19,2)) AS zaliczka_u_zrodla) d
WHERE c.typ IS NOT NULL
UNION ALL
SELECT 'PLAN',
       h.miesiac,
       c.rok,
       c.osoba_id,
       h.firma_id,
       c.typ,
       d.kwota,
       d.zaliczka_u_zrodla,
       h.harmonogram_id,
       h.nazwa
FROM rpt.v_Harmonogram h
LEFT JOIN cfg.firma f                  ON f.firma_id = h.firma_id
LEFT JOIN cfg.kategoria_podatkowa kp   ON kp.kategoria_id = h.kategoria_id
LEFT JOIN cfg.obiekt ob                ON ob.obiekt_id = h.obiekt_id
OUTER APPLY (SELECT TOP (1) p.proc_kosztow_auta FROM cfg.parametr_podatkowy p
             WHERE p.rok <= YEAR(h.termin) ORDER BY p.rok DESC) pp
CROSS APPLY (SELECT CASE WHEN h.czy_firmowe = 1 THEN f.wlasciciel_osoba_id ELSE h.osoba_id END AS osoba_id,
                    CASE WHEN h.rodzaj = 'PRZYCHOD' AND h.czy_firmowe = 1 THEN 'PRZYCHOD_JDG'
                         WHEN h.rodzaj = 'WYDATEK' AND h.czy_firmowe = 1 AND h.czy_wykup = 1 THEN 'WYKUP'
                         WHEN h.rodzaj = 'PRZYCHOD' AND kp.rola = 'PRZYCHOD_SKALA' THEN 'ZASILEK'
                         WHEN h.rodzaj = 'WYDATEK' AND kp.rola = 'PIT_ZALICZKA' THEN 'PIT_ZALICZKA'
                         WHEN h.rodzaj = 'WYDATEK' AND h.czy_firmowe = 1 AND kp.rola = 'ZDROWOTNA' THEN 'ZDROWOTNA'
                         WHEN h.rodzaj = 'WYDATEK' AND h.czy_firmowe = 1 AND kp.rola = 'ZUS_SPOLECZNE' THEN 'ZUS_SPOLECZNE'
                         WHEN h.rodzaj = 'WYDATEK' AND h.czy_firmowe = 1 THEN 'KOSZT'
                    END AS typ,
                    CASE WHEN kp.rola = 'ZDROWOTNA' THEN YEAR(DATEADD(MONTH, -1, h.miesiac)) ELSE YEAR(h.miesiac) END AS rok) c
CROSS APPLY (SELECT CAST(CASE WHEN c.typ = 'PRZYCHOD_JDG' THEN h.kwota_budzetowa
                              WHEN c.typ = 'ZASILEK' THEN ROUND(h.kwota_brutto / (1 - ISNULL(kp.zaliczka_proc, 0) / 100.0), 2)
                              WHEN c.typ IN ('ZDROWOTNA', 'PIT_ZALICZKA') THEN h.kwota_brutto
                              ELSE h.kwota_budzetowa
                                   * CASE WHEN ob.typ = 'POJAZD' AND h.vat_odliczenie_proc = 50
                                          THEN ISNULL(pp.proc_kosztow_auta, 75) / 100.0 ELSE 1 END
                         END AS DECIMAL(19,2)) AS kwota,
                    CAST(CASE WHEN c.typ = 'ZASILEK'
                              THEN ROUND(h.kwota_brutto / (1 - ISNULL(kp.zaliczka_proc, 0) / 100.0), 2) - h.kwota_brutto
                         END AS DECIMAL(19,2)) AS zaliczka_u_zrodla) d
WHERE h.status = 'DO_ZAPLATY' AND h.aktywne = 1 AND c.typ IS NOT NULL;
GO

/* Per rok podatkowy × miesiąc × osoba: wykonane i plan osobno. Dochód JDG = przychód − koszty
   (koszty obejmują ZUS społeczne). */
CREATE OR ALTER VIEW rpt.v_PodatkiOsobaMiesiac
AS
SELECT z.rok,
       z.miesiac,
       z.osoba_id,
       os.imie                AS osoba,
       SUM(CASE WHEN z.zrodlo = 'WYKONANE' AND z.typ = 'PRZYCHOD_JDG' THEN z.kwota ELSE 0 END) AS przychod_jdg_wykonane,
       SUM(CASE WHEN z.zrodlo = 'PLAN'     AND z.typ = 'PRZYCHOD_JDG' THEN z.kwota ELSE 0 END) AS przychod_jdg_plan,
       SUM(CASE WHEN z.zrodlo = 'WYKONANE' AND z.typ IN ('KOSZT', 'ZUS_SPOLECZNE') THEN z.kwota ELSE 0 END) AS koszty_wykonane,
       SUM(CASE WHEN z.zrodlo = 'PLAN'     AND z.typ IN ('KOSZT', 'ZUS_SPOLECZNE') THEN z.kwota ELSE 0 END) AS koszty_plan,
       SUM(CASE WHEN z.zrodlo = 'WYKONANE' AND z.typ = 'WYKUP' THEN z.kwota ELSE 0 END) AS wykup_wykonane,
       SUM(CASE WHEN z.zrodlo = 'PLAN'     AND z.typ = 'WYKUP' THEN z.kwota ELSE 0 END) AS wykup_plan,
       SUM(CASE WHEN z.zrodlo = 'WYKONANE' AND z.typ = 'ZUS_SPOLECZNE' THEN z.kwota ELSE 0 END) AS zus_spoleczne_wykonane,
       SUM(CASE WHEN z.zrodlo = 'PLAN'     AND z.typ = 'ZUS_SPOLECZNE' THEN z.kwota ELSE 0 END) AS zus_spoleczne_plan,
       SUM(CASE WHEN z.zrodlo = 'WYKONANE' AND z.typ = 'ZASILEK' THEN z.kwota ELSE 0 END) AS zasilek_brutto_wykonane,
       SUM(CASE WHEN z.zrodlo = 'PLAN'     AND z.typ = 'ZASILEK' THEN z.kwota ELSE 0 END) AS zasilek_brutto_plan,
       SUM(CASE WHEN z.zrodlo = 'WYKONANE' AND z.typ = 'ZASILEK' THEN ISNULL(z.zaliczka_u_zrodla, 0) ELSE 0 END) AS zaliczka_zasilek_wykonane,
       SUM(CASE WHEN z.zrodlo = 'PLAN'     AND z.typ = 'ZASILEK' THEN ISNULL(z.zaliczka_u_zrodla, 0) ELSE 0 END) AS zaliczka_zasilek_plan,
       SUM(CASE WHEN z.zrodlo = 'WYKONANE' AND z.typ = 'ZDROWOTNA' THEN z.kwota ELSE 0 END) AS zdrowotna_zaplacona,
       SUM(CASE WHEN z.zrodlo = 'PLAN'     AND z.typ = 'ZDROWOTNA' THEN z.kwota ELSE 0 END) AS zdrowotna_plan,
       SUM(CASE WHEN z.zrodlo = 'WYKONANE' AND z.typ = 'PIT_ZALICZKA' THEN z.kwota ELSE 0 END) AS pit_zaliczki_wykonane,
       SUM(CASE WHEN z.zrodlo = 'PLAN'     AND z.typ = 'PIT_ZALICZKA' THEN z.kwota ELSE 0 END) AS pit_zaliczki_plan
FROM rpt.v_ZdarzeniaPodatkowe z
JOIN cfg.osoba os ON os.osoba_id = z.osoba_id
GROUP BY z.rok, z.miesiac, z.osoba_id, os.imie;
GO

/* =====================================================================
   8. POJAZDY
   ===================================================================== */

/* Koszty pojazdów: wydatki z pojazdem jako obiektem, bez leasingu, rat i spłat przed terminem.
   rola: PALIWO, SERWIS, PRZEGLAD albo INNE. Kwota bez części do zwrotu. */
CREATE OR ALTER VIEW rpt.v_PojazdyKoszty
AS
SELECT o.obiekt_id,
       ob.nazwa                                AS pojazd,
       o.operacja_id,
       o.data_operacji,
       YEAR(o.data_operacji)                   AS rok,
       DATEFROMPARTS(YEAR(o.data_operacji), MONTH(o.data_operacji), 1) AS miesiac,
       o.kategoria_id,
       k.nazwa                                 AS kategoria,
       ISNULL(kg.nazwa, k.nazwa)               AS kategoria_glowna,
       ISNULL(r.rola, 'INNE')                  AS rola,
       o.kwota_brutto,
       o.vat_odliczony,
       CAST(o.kwota_budzetowa - zw.kwota_do_zwrotu AS DECIMAL(19,2)) AS kwota_budzetowa,
       o.czy_firmowe,
       o.osoba_id,
       os.imie                                 AS osoba,
       o.opis,
       o.zrodlo_wpisu,
       CAST(CASE WHEN o.infakt_uuid IS NOT NULL THEN 1 ELSE 0 END AS BIT) AS z_infakt
FROM fin.operacja o
LEFT JOIN naleznosc.naleznosc nz ON nz.operacja_id = o.operacja_id
CROSS APPLY (SELECT CAST(CASE WHEN nz.kwota IS NULL OR o.czy_firmowe = 1 OR o.rodzaj <> 'WYDATEK' THEN 0
                              WHEN nz.kwota > o.kwota_brutto THEN o.kwota_brutto
                              ELSE nz.kwota END AS DECIMAL(19,2)) AS kwota_do_zwrotu) zw
JOIN cfg.obiekt ob             ON ob.obiekt_id = o.obiekt_id AND ob.typ = 'POJAZD'
JOIN cfg.kategoria k           ON k.kategoria_id = o.kategoria_id
LEFT JOIN cfg.kategoria kg     ON kg.kategoria_id = k.rodzic_id
LEFT JOIN pojazd.kategoria_rola r ON r.kategoria_id = o.kategoria_id
JOIN cfg.osoba os              ON os.osoba_id = o.osoba_id
WHERE o.czy_anulowana = 0 AND o.rodzaj = 'WYDATEK'
  AND ISNULL(r.rola, '') <> 'POMIN'
  AND NOT EXISTS (SELECT 1 FROM planowanie.harmonogram h
                  JOIN planowanie.zobowiazanie z ON z.zobowiazanie_id = h.zobowiazanie_id
                  WHERE h.operacja_id = o.operacja_id AND z.typ IN ('RATY', 'LEASING', 'KREDYT'))
  AND NOT EXISTS (SELECT 1 FROM planowanie.splata_przed_terminem s
                  WHERE s.operacja_id = o.operacja_id AND s.czy_cofnieta = 0);
GO

/* Przejechane (km) albo przepracowane (mth) w miesiącu: stan na koniec miesiąca − stan na koniec poprzedniego;
   w pierwszym miesiącu odczytów — od pierwszego odczytu. Miesiąc bez odczytu = 0 (różnica wpada do następnego). */
CREATE OR ALTER VIEW rpt.v_PojazdyPrzebiegMiesiac
AS
WITH c AS (
    SELECT v FROM (VALUES (0), (1), (2), (3), (4), (5), (6), (7), (8), (9)) d (v)
),
n AS (
    SELECT a.v * 100 + b.v * 10 + e.v AS k FROM c a CROSS JOIN c b CROSS JOIN c e
),
zakres AS (
    SELECT obiekt_id, DATEFROMPARTS(YEAR(MIN(data)), MONTH(MIN(data)), 1) AS od
    FROM pojazd.przebieg
    GROUP BY obiekt_id
),
m AS (
    SELECT z.obiekt_id, DATEADD(MONTH, n.k, z.od) AS miesiac
    FROM zakres z
    CROSS JOIN n
    WHERE DATEADD(MONTH, n.k, z.od) <= app.fn_Dzis()
)
SELECT m.obiekt_id,
       o.nazwa                AS pojazd,
       ISNULL(o.licznik, 'KM') AS licznik,
       m.miesiac,
       YEAR(m.miesiac)        AS rok,
       MONTH(m.miesiac)       AS mc,
       k.stan                 AS stan_koniec,
       ISNULL(pp.stan, f.stan) AS stan_poczatek,
       k.stan - ISNULL(pp.stan, f.stan) AS przejechane,
       CAST(CASE WHEN EXISTS (SELECT 1 FROM pojazd.przebieg x
                              WHERE x.obiekt_id = m.obiekt_id AND x.data >= m.miesiac AND x.data <= EOMONTH(m.miesiac))
                 THEN 1 ELSE 0 END AS BIT) AS ma_odczyt
FROM m
JOIN cfg.obiekt o ON o.obiekt_id = m.obiekt_id
OUTER APPLY (SELECT TOP (1) x.stan FROM pojazd.przebieg x
             WHERE x.obiekt_id = m.obiekt_id AND x.data <= EOMONTH(m.miesiac) ORDER BY x.data DESC) k
OUTER APPLY (SELECT TOP (1) x.stan FROM pojazd.przebieg x
             WHERE x.obiekt_id = m.obiekt_id AND x.data < m.miesiac ORDER BY x.data DESC) pp
OUTER APPLY (SELECT TOP (1) x.stan FROM pojazd.przebieg x
             WHERE x.obiekt_id = m.obiekt_id ORDER BY x.data ASC) f;
GO

/* =====================================================================
   9. MAJĄTEK: KREDYTY, NIERUCHOMOŚCI, KOLEKCJA, NALEŻNOŚCI
   ===================================================================== */

/* Ostatni stan kredytu wg banku (jeden wiersz na umowę) */
CREATE OR ALTER VIEW rpt.v_StanKredytow
AS
SELECT s.zobowiazanie_id,
       z.nazwa,
       s.data          AS stan_na,
       s.kapital,
       s.rata,
       s.pozostalo_rat,
       s.nastepna_rata,
       u.login         AS wprowadzil,
       DATEDIFF(DAY, s.data, app.fn_Dzis()) AS dni_od_stanu
FROM planowanie.stan_kredytu s
JOIN planowanie.zobowiazanie z ON z.zobowiazanie_id = s.zobowiazanie_id
LEFT JOIN cfg.uzytkownik u     ON u.uzytkownik_id   = s.wprowadzil_id
WHERE s.stan_id = (SELECT TOP (1) s2.stan_id FROM planowanie.stan_kredytu s2
                   WHERE s2.zobowiazanie_id = s.zobowiazanie_id ORDER BY s2.data DESC, s2.stan_id DESC);
GO

/* Nieruchomości z ostatnią wyceną. wartosc = ostatnia wycena, a bez wyceny — cena zakupu.
   status_wyceny: BRAK, DO_AKTUALIZACJI (12 miesięcy lub starsza), AKTUALNA.
   kredyt_do_splaty = kapitał wg banku, gdy jest; bez niego — suma pozostałych rat. */
CREATE OR ALTER VIEW rpt.v_Nieruchomosci
AS
SELECT n.nieruchomosc_id,
       n.rodzaj,
       n.nazwa,
       n.adres,
       n.rok_budowy,
       n.powierzchnia,
       n.data_zakupu,
       n.cena_zakupu,
       n.rodzic_id,
       r.nazwa                               AS rodzic,
       n.obiekt_id,
       ob.nazwa                              AS obiekt,
       n.zobowiazanie_id,
       zb.nazwa                              AS zobowiazanie,
       COALESCE(sk.kapital, zb.do_splaty)    AS kredyt_do_splaty,
       n.uwagi,
       n.aktywna,
       w.wycena_id,
       w.kwota                               AS wycena_kwota,
       w.data                                AS wycena_data,
       w.zrodlo                              AS wycena_zrodlo,
       pw.kwota                              AS wycena_poprzednia,
       pw.data                               AS wycena_poprzednia_data,
       COALESCE(w.kwota, n.cena_zakupu)      AS wartosc,
       CASE WHEN w.kwota IS NOT NULL AND n.cena_zakupu IS NOT NULL THEN w.kwota - n.cena_zakupu END AS zmiana_kwota,
       CASE WHEN w.kwota IS NOT NULL AND n.cena_zakupu > 0
            THEN CAST(ROUND((w.kwota - n.cena_zakupu) * 100.0 / n.cena_zakupu, 1) AS DECIMAL(9,1)) END AS zmiana_proc,
       CASE WHEN w.data IS NULL THEN 'BRAK'
            WHEN DATEADD(MONTH, 12, w.data) <= app.fn_Dzis() THEN 'DO_AKTUALIZACJI'
            ELSE 'AKTUALNA' END              AS status_wyceny,
       DATEDIFF(DAY, w.data, app.fn_Dzis())  AS dni_od_wyceny,
       ISNULL(p.liczba, 0)                   AS liczba_przynaleznosci,
       ISNULL(p.wartosc, 0)                  AS wartosc_przynaleznosci,
       ISNULL(p.zakup, 0)                    AS zakup_przynaleznosci,
       n.utworzono,
       sk.stan_na                            AS kredyt_stan_na
FROM nieruchomosc.nieruchomosc n
LEFT JOIN nieruchomosc.nieruchomosc r ON r.nieruchomosc_id = n.rodzic_id
LEFT JOIN cfg.obiekt ob               ON ob.obiekt_id = n.obiekt_id
LEFT JOIN rpt.v_Zobowiazania zb       ON zb.zobowiazanie_id = n.zobowiazanie_id
LEFT JOIN rpt.v_StanKredytow sk       ON sk.zobowiazanie_id = n.zobowiazanie_id
OUTER APPLY (SELECT TOP (1) x.wycena_id, x.kwota, x.data, x.zrodlo FROM nieruchomosc.wycena x
             WHERE x.nieruchomosc_id = n.nieruchomosc_id ORDER BY x.data DESC) w
OUTER APPLY (SELECT TOP (1) x.kwota, x.data FROM nieruchomosc.wycena x
             WHERE x.nieruchomosc_id = n.nieruchomosc_id AND x.data < w.data ORDER BY x.data DESC) pw
OUTER APPLY (SELECT COUNT(*) AS liczba,
                    SUM(COALESCE(cw.kwota, c.cena_zakupu)) AS wartosc,
                    SUM(c.cena_zakupu)                     AS zakup
             FROM nieruchomosc.nieruchomosc c
             OUTER APPLY (SELECT TOP (1) x.kwota FROM nieruchomosc.wycena x
                          WHERE x.nieruchomosc_id = c.nieruchomosc_id ORDER BY x.data DESC) cw
             WHERE c.rodzic_id = n.nieruchomosc_id AND c.aktywna = 1) p;
GO

/* Historia wycen ze zmianą do poprzedniej */
CREATE OR ALTER VIEW rpt.v_NieruchomosciWyceny
AS
SELECT w.wycena_id,
       w.nieruchomosc_id,
       n.nazwa                 AS nieruchomosc,
       w.data,
       w.kwota,
       w.zrodlo,
       LAG(w.kwota) OVER (PARTITION BY w.nieruchomosc_id ORDER BY w.data) AS poprzednia,
       w.kwota - LAG(w.kwota) OVER (PARTITION BY w.nieruchomosc_id ORDER BY w.data) AS zmiana,
       os.imie                 AS wprowadzil,
       w.utworzono
FROM nieruchomosc.wycena w
JOIN nieruchomosc.nieruchomosc n ON n.nieruchomosc_id = w.nieruchomosc_id
LEFT JOIN cfg.uzytkownik u       ON u.uzytkownik_id = w.wprowadzil_id
LEFT JOIN cfg.osoba os           ON os.osoba_id = u.osoba_id;
GO

/* Kolekcja z najnowszą ceną rynkową: „najniżej teraz” = najniższa cena z ostatniego dnia, w którym jakaś była;
   cena poprzednia = z wcześniejszego dnia (trend). Wartości = cena × ilość. Sztuki zbudowane i na firmie
   nie większe niż ilość. */
CREATE OR ALTER VIEW rpt.v_LegoZestawy
AS
SELECT z.zestaw_id,
       z.numer,
       z.nazwa,
       z.seria,
       z.rok_wydania,
       z.ilosc,
       z.cena_katalogowa,
       z.czy_gratis,
       z.cena_zakupu,
       z.url_zdjecia,
       z.fraza_allegro,
       z.uwagi,
       z.utworzono,
       z.zmieniono,
       c1.cena_id,
       c1.cena               AS cena_rynkowa,
       c1.cena_z_dostawa,
       c1.data               AS cena_data,
       c1.zrodlo             AS cena_zrodlo,
       c1.sprzedawca         AS cena_sprzedawca,
       c1.url                AS cena_url,
       c1.ofert              AS cena_ofert,
       c2.cena               AS cena_poprzednia,
       c2.data               AS cena_poprzednia_data,
       s.sprawdzono,
       CAST(z.cena_katalogowa * z.ilosc AS DECIMAL(19,2)) AS wartosc_katalogowa,
       CAST(z.cena_zakupu * z.ilosc AS DECIMAL(19,2))     AS zaplacono_razem,
       CAST(c1.cena * z.ilosc AS DECIMAL(19,2))           AS wartosc_rynkowa,
       st.ile_zbudowanych,
       CAST(z.ilosc - st.ile_zbudowanych AS SMALLINT)     AS ile_w_pudelku,
       st.ile_firma,
       CASE WHEN st.ile_firma > 0 THEN z.firma_id END     AS firma_id,
       CASE WHEN st.ile_firma > 0 THEN f.nazwa END        AS firma
FROM lego.zestaw z
LEFT JOIN cfg.firma f ON f.firma_id = z.firma_id
CROSS APPLY (SELECT CAST(CASE WHEN z.ile_zbudowanych > z.ilosc THEN z.ilosc ELSE z.ile_zbudowanych END AS SMALLINT) AS ile_zbudowanych,
                    CAST(CASE WHEN z.firma_id IS NULL THEN 0 WHEN z.ile_firma > z.ilosc THEN z.ilosc ELSE z.ile_firma END AS SMALLINT) AS ile_firma) st
OUTER APPLY (SELECT TOP (1) c.cena_id, c.cena, c.cena_z_dostawa, c.data, c.zrodlo, c.sprzedawca, c.url, c.ofert
             FROM lego.cena_rynkowa c
             WHERE c.zestaw_id = z.zestaw_id AND c.cena IS NOT NULL
             ORDER BY c.data DESC, c.cena ASC, c.cena_id DESC) c1
OUTER APPLY (SELECT TOP (1) c.cena, c.data
             FROM lego.cena_rynkowa c
             WHERE c.zestaw_id = z.zestaw_id AND c.cena IS NOT NULL AND c.data < c1.data
             ORDER BY c.data DESC, c.cena ASC) c2
OUTER APPLY (SELECT MAX(c.data) AS sprawdzono
             FROM lego.cena_rynkowa c
             WHERE c.zestaw_id = z.zestaw_id) s;
GO

/* Historia cen zestawów */
CREATE OR ALTER VIEW rpt.v_LegoCeny
AS
SELECT c.cena_id,
       c.zestaw_id,
       z.numer,
       z.nazwa,
       c.data,
       c.zrodlo,
       c.cena,
       c.cena_z_dostawa,
       c.ofert,
       c.sprzedawca,
       c.tytul,
       c.url,
       os.imie AS wprowadzil,
       c.utworzono
FROM lego.cena_rynkowa c
JOIN lego.zestaw z         ON z.zestaw_id = c.zestaw_id
LEFT JOIN cfg.uzytkownik u ON u.uzytkownik_id = c.wprowadzil_id
LEFT JOIN cfg.osoba os     ON os.osoba_id = u.osoba_id;
GO

/* Wydatki do zwrotu: jeden wiersz na wydatek. Status: OTWARTA / ROZLICZONA. */
CREATE OR ALTER VIEW rpt.v_Naleznosci
AS
SELECT n.operacja_id,
       n.dluznik_id,
       d.nazwa                 AS dluznik,
       o.data_operacji,
       o.osoba_id,
       os.imie                 AS osoba,
       o.kategoria_id,
       k.nazwa                 AS kategoria,
       ISNULL(kg.nazwa, k.nazwa) AS kategoria_glowna,
       o.opis,
       kn.nazwa                AS kontrahent,
       zp.nazwa                AS zrodlo_platnosci,
       o.kwota_brutto,
       zw.kwota_do_zwrotu,
       z.oddano,
       CAST(CASE WHEN zw.kwota_do_zwrotu > z.oddano THEN zw.kwota_do_zwrotu - z.oddano ELSE 0 END AS DECIMAL(19,2)) AS pozostalo,
       z.ostatni_zwrot,
       z.liczba_zwrotow,
       CASE WHEN zw.kwota_do_zwrotu > z.oddano THEN 'OTWARTA' ELSE 'ROZLICZONA' END AS status,
       DATEDIFF(DAY, o.data_operacji, app.fn_Dzis()) AS dni_od_zakupu,
       u.login                 AS wprowadzil
FROM naleznosc.naleznosc n
JOIN fin.operacja o              ON o.operacja_id   = n.operacja_id
JOIN naleznosc.dluznik d         ON d.dluznik_id    = n.dluznik_id
JOIN cfg.osoba os                ON os.osoba_id     = o.osoba_id
JOIN cfg.kategoria k             ON k.kategoria_id  = o.kategoria_id
LEFT JOIN cfg.kategoria kg       ON kg.kategoria_id = k.rodzic_id
LEFT JOIN cfg.kontrahent kn      ON kn.kontrahent_id = o.kontrahent_id
LEFT JOIN fin.zrodlo_platnosci zp ON zp.zrodlo_id   = o.zrodlo_id
JOIN cfg.uzytkownik u            ON u.uzytkownik_id = o.wprowadzil_id
CROSS APPLY (SELECT CAST(CASE WHEN n.kwota > o.kwota_brutto THEN o.kwota_brutto ELSE n.kwota END AS DECIMAL(19,2)) AS kwota_do_zwrotu) zw
CROSS APPLY (SELECT CAST(ISNULL(SUM(x.kwota), 0) AS DECIMAL(19,2)) AS oddano, MAX(x.data) AS ostatni_zwrot,
                    COUNT(*) AS liczba_zwrotow
             FROM naleznosc.zwrot x
             WHERE x.operacja_id = n.operacja_id) z
WHERE o.czy_anulowana = 0 AND o.czy_firmowe = 0 AND o.rodzaj = 'WYDATEK';
GO

/* =====================================================================
   10. ROLA RAPORTÓW
   Power BI łączy się loginem z tą rolą: tylko odczyt widoków rpt.*. Widoki i tabele mają
   tego samego właściciela (dbo), więc odczyt tabel przez widoki działa bez dostępu do tabel.

   Login (jako sa, z własnym hasłem — nie zapisuj go w repozytorium):
     CREATE LOGIN rpt_reader WITH PASSWORD = '<hasło>', DEFAULT_DATABASE = budzet_dom, CHECK_POLICY = ON;
     USE budzet_dom;
     CREATE USER rpt_reader FOR LOGIN rpt_reader;
     ALTER ROLE rola_raporty ADD MEMBER rpt_reader;
   ===================================================================== */
IF DATABASE_PRINCIPAL_ID(N'rola_raporty') IS NULL
    CREATE ROLE rola_raporty AUTHORIZATION dbo;
GO
GRANT SELECT ON SCHEMA::rpt TO rola_raporty;
GO

/* =====================================================================
   SPRAWDZENIE: 2 funkcje, 28 widoków
   ===================================================================== */
SELECT s.name AS schemat, o.name AS obiekt, o.type_desc AS typ
FROM sys.objects o
JOIN sys.schemas s ON s.schema_id = o.schema_id
WHERE (s.name = N'rpt' AND o.type = 'V') OR (s.name = N'app' AND o.type = 'FN')
ORDER BY s.name, o.name;
GO
