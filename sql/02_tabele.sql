/* =====================================================================
   02_tabele.sql — wszystkie tabele bazy (stan docelowy, wersja schematu 24)
   Projekt: Budżet domowy (SQL Server 2017+)

   Wymaga: 01_baza.sql. Uruchamiać na pustej bazie budzet_dom.
   Kolejność tabel wynika z kluczy obcych. Skrypt tworzy tylko strukturę:
   tabele, klucze, ograniczenia (CHECK, UNIQUE), indeksy i tabele
   temporalne (historia zmian). Nie wstawia żadnych danych.

   Konwencje:
   - nazwy po polsku, bez znaków diakrytycznych, snake_case,
   - klucze: PK_<tabela>, FK_<tabela>_<cel>, UQ_/UX_ unikalne, IX_ indeksy, CK_ reguły, DF_ wartości domyślne,
   - kwoty DECIMAL(19,2), czas UTC (SYSUTCDATETIME), daty bez czasu (DATE),
   - zapis z aplikacji idzie wyłącznie przez procedury (schemat app), odczyt przez widoki (schemat rpt);
     procedury i widoki nie są częścią tego repozytorium.
   ===================================================================== */
SET NOCOUNT ON;
SET XACT_ABORT ON;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

USE budzet_dom;
GO

IF OBJECT_ID(N'cfg.osoba', N'U') IS NOT NULL
BEGIN
    RAISERROR(N'Tabele już istnieją — skrypt jest przeznaczony dla pustej bazy.', 16, 1);
    SET NOEXEC ON;
END;
GO

BEGIN TRANSACTION;
GO

/* =====================================================================
   AUDIT — rejestr wersji schematu i log błędów procedur
   ===================================================================== */
CREATE TABLE audit.wersja_schematu
(
    wersja       INT            NOT NULL CONSTRAINT PK_wersja_schematu PRIMARY KEY,
    skrypt       NVARCHAR(100)  NOT NULL,
    opis         NVARCHAR(400)  NOT NULL,
    zastosowano  DATETIME2(0)   NOT NULL CONSTRAINT DF_wersja_schematu_zastosowano DEFAULT (SYSUTCDATETIME()),
    przez        SYSNAME        NOT NULL CONSTRAINT DF_wersja_schematu_przez       DEFAULT (SUSER_SNAME())
);

CREATE TABLE audit.blad
(
    blad_id      BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT PK_blad PRIMARY KEY,
    czas_utc     DATETIME2(3)      NOT NULL CONSTRAINT DF_blad_czas DEFAULT (SYSUTCDATETIME()),
    procedura    SYSNAME           NULL,
    uzytkownik   NVARCHAR(150)     NULL,
    numer_bledu  INT               NULL,
    komunikat    NVARCHAR(2000)    NULL,
    parametry    NVARCHAR(MAX)     NULL
);
CREATE INDEX IX_blad_czas ON audit.blad (czas_utc DESC);
GO

/* =====================================================================
   CFG — słowniki: domownicy, użytkownicy, firmy, kategorie, obiekty
   ===================================================================== */

/* Domownicy */
CREATE TABLE cfg.osoba
(
    osoba_id   INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_osoba PRIMARY KEY,
    imie       NVARCHAR(50)      NOT NULL CONSTRAINT UQ_osoba_imie UNIQUE,
    aktywna    BIT               NOT NULL CONSTRAINT DF_osoba_aktywna   DEFAULT (1),
    utworzono  DATETIME2(0)      NOT NULL CONSTRAINT DF_osoba_utworzono DEFAULT (SYSUTCDATETIME())
);

/* Użytkownicy aplikacji: rola (uprawnienia) i zakres (wszystkie / tylko własne wpisy) */
CREATE TABLE cfg.uzytkownik
(
    uzytkownik_id  INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_uzytkownik PRIMARY KEY,
    osoba_id       INT               NOT NULL CONSTRAINT FK_uzytkownik_osoba REFERENCES cfg.osoba (osoba_id),
    login          NVARCHAR(150)     NOT NULL CONSTRAINT UQ_uzytkownik_login UNIQUE,
    rola           VARCHAR(10)       NOT NULL
        CONSTRAINT CK_uzytkownik_rola CHECK (rola IN ('ADMIN', 'EDYCJA', 'DODAWANIE', 'ODCZYT')),
    zakres         VARCHAR(9)        NOT NULL CONSTRAINT DF_uzytkownik_zakres DEFAULT ('WSZYSTKIE')
        CONSTRAINT CK_uzytkownik_zakres CHECK (zakres IN ('WSZYSTKIE', 'WLASNE')),
    aktywny        BIT               NOT NULL CONSTRAINT DF_uzytkownik_aktywny   DEFAULT (1),
    utworzono      DATETIME2(0)      NOT NULL CONSTRAINT DF_uzytkownik_utworzono DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT UQ_uzytkownik_osoba UNIQUE (osoba_id)
);

/* Firmy (JDG) domowników — każda z osobnym rozliczeniem VAT */
CREATE TABLE cfg.firma
(
    firma_id             INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_firma PRIMARY KEY,
    nazwa                NVARCHAR(100)     NOT NULL CONSTRAINT UQ_firma_nazwa UNIQUE,
    wlasciciel_osoba_id  INT               NOT NULL CONSTRAINT FK_firma_osoba REFERENCES cfg.osoba (osoba_id),
    nip                  CHAR(10)          NULL
        CONSTRAINT CK_firma_nip CHECK (nip IS NULL OR (LEN(nip) = 10 AND nip NOT LIKE '%[^0-9]%')),
    czy_vat              BIT               NOT NULL CONSTRAINT DF_firma_czy_vat DEFAULT (1),
    okres_vat            VARCHAR(10)       NOT NULL
        CONSTRAINT CK_firma_okres_vat CHECK (okres_vat IN ('MIESIECZNY', 'KWARTALNY')),
    aktywna              BIT               NOT NULL CONSTRAINT DF_firma_aktywna   DEFAULT (1),
    utworzono            DATETIME2(0)      NOT NULL CONSTRAINT DF_firma_utworzono DEFAULT (SYSUTCDATETIME())
);

/* Kategorie: dwupoziomowe drzewo z historią zmian (tabela temporalna).
   Podkategoria ma ten sam rodzaj co rodzic: złożony klucz obcy (rodzic_id, rodzaj) → (kategoria_id, rodzaj). */
CREATE TABLE cfg.kategoria
(
    kategoria_id  INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_kategoria PRIMARY KEY,
    rodzic_id     INT               NULL,
    nazwa         NVARCHAR(100)     NOT NULL,
    rodzaj        VARCHAR(8)        NOT NULL
        CONSTRAINT CK_kategoria_rodzaj CHECK (rodzaj IN ('PRZYCHOD', 'WYDATEK')),
    kolejnosc     SMALLINT          NOT NULL CONSTRAINT DF_kategoria_kolejnosc DEFAULT (0),
    aktywna       BIT               NOT NULL CONSTRAINT DF_kategoria_aktywna   DEFAULT (1),
    waznosc_od    DATETIME2 GENERATED ALWAYS AS ROW START HIDDEN NOT NULL,
    waznosc_do    DATETIME2 GENERATED ALWAYS AS ROW END   HIDDEN NOT NULL,
    PERIOD FOR SYSTEM_TIME (waznosc_od, waznosc_do),
    CONSTRAINT UQ_kategoria_id_rodzaj     UNIQUE (kategoria_id, rodzaj),
    CONSTRAINT FK_kategoria_rodzic        FOREIGN KEY (rodzic_id, rodzaj) REFERENCES cfg.kategoria (kategoria_id, rodzaj),
    CONSTRAINT UQ_kategoria_nazwa         UNIQUE (rodzic_id, nazwa),
    CONSTRAINT CK_kategoria_nie_sam_sobie CHECK (rodzic_id <> kategoria_id)
)
WITH (SYSTEM_VERSIONING = ON (HISTORY_TABLE = cfg.kategoria_historia));

/* Obiekty, których dotyczą wydatki: domy, działki, pojazdy i maszyny */
CREATE TABLE cfg.obiekt
(
    obiekt_id            INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_obiekt PRIMARY KEY,
    nazwa                NVARCHAR(100)     NOT NULL CONSTRAINT UQ_obiekt_nazwa UNIQUE,
    typ                  VARCHAR(10)       NOT NULL
        CONSTRAINT CK_obiekt_typ CHECK (typ IN ('DOM', 'DZIALKA', 'POJAZD', 'INNE')),
    firma_id             INT               NULL CONSTRAINT FK_obiekt_firma REFERENCES cfg.firma (firma_id),
    vat_odliczenie_proc  TINYINT           NULL
        CONSTRAINT CK_obiekt_odliczenie CHECK (vat_odliczenie_proc IS NULL OR vat_odliczenie_proc IN (0, 50, 100)),
    nr_rejestracyjny     VARCHAR(15)       NULL,      -- pojazd: łączy koszty z systemu księgowego z obiektem
    rodzaj_pojazdu       VARCHAR(10)       NULL,
    licznik              VARCHAR(4)        NULL,      -- KM = kilometry, MTH = motogodziny, BRAK
    aktywny              BIT               NOT NULL CONSTRAINT DF_obiekt_aktywny   DEFAULT (1),
    utworzono            DATETIME2(0)      NOT NULL CONSTRAINT DF_obiekt_utworzono DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT CK_obiekt_rejestracja CHECK (nr_rejestracyjny IS NULL
        OR (typ = 'POJAZD' AND LEN(nr_rejestracyjny) >= 4 AND nr_rejestracyjny NOT LIKE '%[^A-Z0-9]%')),
    CONSTRAINT CK_obiekt_rodzaj_pojazdu CHECK (rodzaj_pojazdu IS NULL
        OR (typ = 'POJAZD' AND rodzaj_pojazdu IN ('SAMOCHOD', 'MOTOCYKL', 'MASZYNA'))),
    CONSTRAINT CK_obiekt_licznik CHECK (licznik IS NULL OR (typ = 'POJAZD' AND licznik IN ('KM', 'MTH', 'BRAK')))
);
CREATE UNIQUE INDEX UX_obiekt_rejestracja ON cfg.obiekt (nr_rejestracyjny) WHERE nr_rejestracyjny IS NOT NULL;

/* Kontrahenci z domyślną kategorią (podpowiedź w formularzu) */
CREATE TABLE cfg.kontrahent
(
    kontrahent_id          INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_kontrahent PRIMARY KEY,
    nazwa                  NVARCHAR(150)     NOT NULL CONSTRAINT UQ_kontrahent_nazwa UNIQUE,
    nip                    CHAR(10)          NULL
        CONSTRAINT CK_kontrahent_nip CHECK (nip IS NULL OR (LEN(nip) = 10 AND nip NOT LIKE '%[^0-9]%')),
    domyslna_kategoria_id  INT               NULL CONSTRAINT FK_kontrahent_kategoria REFERENCES cfg.kategoria (kategoria_id),
    aktywny                BIT               NOT NULL CONSTRAINT DF_kontrahent_aktywny   DEFAULT (1),
    utworzono              DATETIME2(0)      NOT NULL CONSTRAINT DF_kontrahent_utworzono DEFAULT (SYSUTCDATETIME())
);

/* Ustawienia budżetu (klucz → wartość), czytane przez widok jako jeden wiersz z typami */
CREATE TABLE cfg.ustawienie
(
    klucz      VARCHAR(30)    NOT NULL CONSTRAINT PK_ustawienie PRIMARY KEY,
    wartosc    NVARCHAR(200)  NULL,
    zmieniono  DATETIME2(0)   NOT NULL CONSTRAINT DF_ustawienie_zmieniono DEFAULT (SYSUTCDATETIME())
);

/* Wydarzenia (wakacje, święta, remont…) — operacja może mieć jedno wydarzenie */
CREATE TABLE cfg.wydarzenie
(
    wydarzenie_id  INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_wydarzenie PRIMARY KEY,
    nazwa          NVARCHAR(100)     NOT NULL,
    typ            VARCHAR(8)        NOT NULL
        CONSTRAINT CK_wydarzenie_typ CHECK (typ IN ('WAKACJE', 'URODZINY', 'SWIETA', 'REMONT', 'INNE')),
    data_od        DATE              NOT NULL,
    data_do        DATE              NOT NULL,
    aktywne        BIT               NOT NULL CONSTRAINT DF_wydarzenie_aktywne   DEFAULT (1),
    utworzono      DATETIME2(0)      NOT NULL CONSTRAINT DF_wydarzenie_utworzono DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT CK_wydarzenie_daty CHECK (data_do >= data_od),
    CONSTRAINT UQ_wydarzenie UNIQUE (nazwa, data_od)
);

/* Parametry podatkowe per rok: skala (dwa albo trzy progi), kwota zmniejszająca, ulga, składka zdrowotna */
CREATE TABLE cfg.parametr_podatkowy
(
    rok                     SMALLINT      NOT NULL CONSTRAINT PK_parametr_podatkowy PRIMARY KEY,
    prog1                   DECIMAL(19,2) NOT NULL CONSTRAINT CK_parametr_prog1 CHECK (prog1 > 0),
    prog2                   DECIMAL(19,2) NULL,
    stawka1                 DECIMAL(5,2)  NOT NULL CONSTRAINT CK_parametr_stawka1 CHECK (stawka1 BETWEEN 0 AND 100),
    stawka2                 DECIMAL(5,2)  NOT NULL CONSTRAINT CK_parametr_stawka2 CHECK (stawka2 BETWEEN 0 AND 100),
    stawka3                 DECIMAL(5,2)  NULL     CONSTRAINT CK_parametr_stawka3 CHECK (stawka3 IS NULL OR stawka3 BETWEEN 0 AND 100),
    kwota_zmniejszajaca     DECIMAL(19,2) NOT NULL CONSTRAINT CK_parametr_kwota CHECK (kwota_zmniejszajaca >= 0),
    ulga_na_dzieci          DECIMAL(19,2) NOT NULL CONSTRAINT DF_parametr_ulga DEFAULT (0),
    zdrowotna_proc          DECIMAL(5,2)  NOT NULL CONSTRAINT DF_parametr_zdrowotna DEFAULT (9),
    proc_kosztow_auta       DECIMAL(5,2)  NOT NULL CONSTRAINT DF_parametr_auta DEFAULT (75),
    limit_auta_spalinowe    DECIMAL(19,2) NULL,
    limit_auta_elektryczne  DECIMAL(19,2) NULL,
    czy_potwierdzone        BIT           NOT NULL CONSTRAINT DF_parametr_potwierdzone DEFAULT (0),
    uwagi                   NVARCHAR(400) NULL,
    zmieniono               DATETIME2(0)  NOT NULL CONSTRAINT DF_parametr_zmieniono DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT CK_parametr_progi CHECK ((prog2 IS NULL AND stawka3 IS NULL) OR (prog2 > prog1 AND stawka3 IS NOT NULL))
);

/* Rola kategorii w rachunku podatkowym (brak wiersza = zwykła kategoria) */
CREATE TABLE cfg.kategoria_podatkowa
(
    kategoria_id  INT           NOT NULL CONSTRAINT PK_kategoria_podatkowa PRIMARY KEY
                                CONSTRAINT FK_kategoria_podatkowa REFERENCES cfg.kategoria (kategoria_id),
    rola          VARCHAR(16)   NOT NULL
        CONSTRAINT CK_kategoria_podatkowa_rola CHECK (rola IN ('ZUS_SPOLECZNE', 'ZDROWOTNA', 'PIT_ZALICZKA', 'PRZYCHOD_SKALA')),
    zaliczka_proc DECIMAL(5,2)  NULL
        CONSTRAINT CK_kategoria_podatkowa_zaliczka CHECK (zaliczka_proc IS NULL OR (zaliczka_proc >= 0 AND zaliczka_proc < 100)),
    CONSTRAINT CK_kategoria_podatkowa_spojnosc CHECK (zaliczka_proc IS NULL OR rola = 'PRZYCHOD_SKALA')
);
GO

/* =====================================================================
   FIN — pieniądze: konta, źródła płatności, operacje, oszczędności, VAT
   ===================================================================== */

/* Rachunki, gotówka, oszczędności. Saldo prowadzone tylko dla oszczędności i odłożonej gotówki. */
CREATE TABLE fin.konto
(
    konto_id             INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_konto PRIMARY KEY,
    nazwa                NVARCHAR(100)     NOT NULL CONSTRAINT UQ_konto_nazwa UNIQUE,
    typ                  VARCHAR(16)       NOT NULL
        CONSTRAINT CK_konto_typ CHECK (typ IN ('BIEZACY', 'GOTOWKA', 'OSZCZEDNOSCIOWY', 'ODLOZONA_GOTOWKA')),
    bank                 NVARCHAR(100)     NULL,
    wlasciciel_osoba_id  INT               NULL CONSTRAINT FK_konto_osoba REFERENCES cfg.osoba (osoba_id),
    firma_id             INT               NULL CONSTRAINT FK_konto_firma REFERENCES cfg.firma (firma_id),
    saldo_otwarcia       DECIMAL(19,2)     NULL,
    data_otwarcia        DATE              NOT NULL CONSTRAINT DF_konto_data_otwarcia DEFAULT (CONVERT(DATE, SYSUTCDATETIME())),
    aktywne              BIT               NOT NULL CONSTRAINT DF_konto_aktywne   DEFAULT (1),
    utworzono            DATETIME2(0)      NOT NULL CONSTRAINT DF_konto_utworzono DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT CK_konto_saldo CHECK (
           (typ IN ('OSZCZEDNOSCIOWY', 'ODLOZONA_GOTOWKA') AND saldo_otwarcia IS NOT NULL)
        OR (typ IN ('BIEZACY', 'GOTOWKA') AND saldo_otwarcia IS NULL))
);

/* Źródła płatności każdej osoby: karta debetowa, kredytowa (cykl rozliczeniowy), gotówka */
CREATE TABLE fin.zrodlo_platnosci
(
    zrodlo_id         INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_zrodlo_platnosci PRIMARY KEY,
    osoba_id          INT               NOT NULL CONSTRAINT FK_zrodlo_osoba REFERENCES cfg.osoba (osoba_id),
    nazwa             NVARCHAR(100)     NOT NULL,
    typ               VARCHAR(9)        NOT NULL
        CONSTRAINT CK_zrodlo_typ CHECK (typ IN ('DEBETOWA', 'KREDYTOWA', 'GOTOWKA')),
    konto_id          INT               NULL CONSTRAINT FK_zrodlo_konto REFERENCES fin.konto (konto_id),
    dzien_zamkniecia  TINYINT           NULL,
    dni_do_splaty     TINYINT           NULL,
    limit_kredytu     DECIMAL(19,2)     NULL,
    czy_domyslne      BIT               NOT NULL CONSTRAINT DF_zrodlo_domyslne DEFAULT (0),
    kolejnosc         TINYINT           NOT NULL CONSTRAINT DF_zrodlo_kolejnosc DEFAULT (0),
    aktywne           BIT               NOT NULL CONSTRAINT DF_zrodlo_aktywne   DEFAULT (1),
    utworzono         DATETIME2(0)      NOT NULL CONSTRAINT DF_zrodlo_utworzono DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT UQ_zrodlo_osoba_nazwa UNIQUE (osoba_id, nazwa),
    CONSTRAINT CK_zrodlo_debetowa  CHECK (typ <> 'DEBETOWA' OR konto_id IS NOT NULL),
    CONSTRAINT CK_zrodlo_kredytowa CHECK (
           (typ = 'KREDYTOWA' AND dzien_zamkniecia BETWEEN 1 AND 31 AND dni_do_splaty BETWEEN 1 AND 60)
        OR (typ <> 'KREDYTOWA' AND dzien_zamkniecia IS NULL AND dni_do_splaty IS NULL AND limit_kredytu IS NULL))
);
/* jedno domyślne źródło na osobę */
CREATE UNIQUE INDEX UX_zrodlo_domyslne ON fin.zrodlo_platnosci (osoba_id) WHERE czy_domyslne = 1 AND aktywne = 1;

/* Operacje: każdy wydatek i przychód, z historią zmian (tabela temporalna).
   Prywatne: kwota brutto. Firmowe: netto + VAT = brutto, odliczenie VAT 0/50/100%.
   Kolumny wyliczane: VAT odliczony i kwota liczona do wyniku budżetu. */
CREATE TABLE fin.operacja
(
    operacja_id          BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT PK_operacja PRIMARY KEY,
    rodzaj               VARCHAR(8)        NOT NULL CONSTRAINT CK_operacja_rodzaj CHECK (rodzaj IN ('WYDATEK', 'PRZYCHOD')),
    data_operacji        DATE              NOT NULL,
    kategoria_id         INT               NOT NULL,
    osoba_id             INT               NOT NULL CONSTRAINT FK_operacja_osoba      REFERENCES cfg.osoba (osoba_id),
    odbiorca_osoba_id    INT               NULL     CONSTRAINT FK_operacja_odbiorca   REFERENCES cfg.osoba (osoba_id),
    obiekt_id            INT               NULL     CONSTRAINT FK_operacja_obiekt     REFERENCES cfg.obiekt (obiekt_id),
    kontrahent_id        INT               NULL     CONSTRAINT FK_operacja_kontrahent REFERENCES cfg.kontrahent (kontrahent_id),
    wydarzenie_id        INT               NULL     CONSTRAINT FK_operacja_wydarzenie REFERENCES cfg.wydarzenie (wydarzenie_id),
    opis                 NVARCHAR(400)     NULL,
    nr_dokumentu         NVARCHAR(50)      NULL,
    kwota_brutto         DECIMAL(19,2)     NOT NULL CONSTRAINT CK_operacja_brutto CHECK (kwota_brutto > 0),
    czy_firmowe          BIT               NOT NULL CONSTRAINT DF_operacja_firmowe DEFAULT (0),
    firma_id             INT               NULL     CONSTRAINT FK_operacja_firma REFERENCES cfg.firma (firma_id),
    kwota_netto          DECIMAL(19,2)     NULL,
    stawka_vat           TINYINT           NULL CONSTRAINT CK_operacja_stawka CHECK (stawka_vat IS NULL OR stawka_vat IN (0, 5, 8, 23)),
    kwota_vat            DECIMAL(19,2)     NULL,
    vat_odliczenie_proc  TINYINT           NULL,
    vat_odliczony AS CAST(
        CASE WHEN czy_firmowe = 1 AND rodzaj = 'WYDATEK'
             THEN ROUND(kwota_vat * vat_odliczenie_proc / 100.0, 2) ELSE 0 END AS DECIMAL(19,2)) PERSISTED,
    kwota_budzetowa AS CAST(
        CASE WHEN czy_firmowe = 1 AND rodzaj = 'PRZYCHOD' THEN kwota_netto
             WHEN czy_firmowe = 1 THEN kwota_brutto - ROUND(kwota_vat * vat_odliczenie_proc / 100.0, 2)
             ELSE kwota_brutto END AS DECIMAL(19,2)) PERSISTED,
    zrodlo_id            INT               NULL CONSTRAINT FK_operacja_zrodlo REFERENCES fin.zrodlo_platnosci (zrodlo_id),
    konto_id             INT               NULL CONSTRAINT FK_operacja_konto  REFERENCES fin.konto (konto_id),
    termin_splaty_karty  DATE              NULL,
    paragon_id           UNIQUEIDENTIFIER  NULL,
    infakt_uuid          UNIQUEIDENTIFIER  NULL,      -- para z kosztem w systemie księgowym (import)
    wprowadzil_id        INT               NOT NULL CONSTRAINT FK_operacja_wprowadzil REFERENCES cfg.uzytkownik (uzytkownik_id),
    klucz_zadania        UNIQUEIDENTIFIER  NOT NULL CONSTRAINT UQ_operacja_klucz UNIQUE,   -- idempotencja zapisu
    zrodlo_wpisu         VARCHAR(10)       NOT NULL CONSTRAINT DF_operacja_zrodlo_wpisu DEFAULT ('RECZNIE')
        CONSTRAINT CK_operacja_zrodlo_wpisu CHECK (zrodlo_wpisu IN ('RECZNIE', 'PLAN', 'IMPORT')),
    czy_anulowana        BIT               NOT NULL CONSTRAINT DF_operacja_anulowana DEFAULT (0),
    utworzono            DATETIME2(0)      NOT NULL CONSTRAINT DF_operacja_utworzono DEFAULT (SYSUTCDATETIME()),
    waznosc_od           DATETIME2 GENERATED ALWAYS AS ROW START HIDDEN NOT NULL,
    waznosc_do           DATETIME2 GENERATED ALWAYS AS ROW END   HIDDEN NOT NULL,
    PERIOD FOR SYSTEM_TIME (waznosc_od, waznosc_do),

    /* kategoria musi mieć ten sam rodzaj co operacja */
    CONSTRAINT FK_operacja_kategoria FOREIGN KEY (kategoria_id, rodzaj) REFERENCES cfg.kategoria (kategoria_id, rodzaj),

    /* prywatne: tylko brutto; firmowe: firma, netto, stawka, VAT i netto + VAT = brutto */
    CONSTRAINT CK_operacja_firmowe CHECK (
           (czy_firmowe = 0 AND firma_id IS NULL AND kwota_netto IS NULL AND stawka_vat IS NULL AND kwota_vat IS NULL)
        OR (czy_firmowe = 1 AND firma_id IS NOT NULL AND kwota_netto IS NOT NULL AND stawka_vat IS NOT NULL
            AND kwota_vat IS NOT NULL AND kwota_netto + kwota_vat = kwota_brutto)),

    /* % odliczenia tylko przy wydatku firmowym, i tam obowiązkowy */
    CONSTRAINT CK_operacja_odliczenie CHECK (
           (rodzaj = 'WYDATEK' AND czy_firmowe = 1 AND vat_odliczenie_proc IN (0, 50, 100))
        OR ((rodzaj = 'PRZYCHOD' OR czy_firmowe = 0) AND vat_odliczenie_proc IS NULL)),

    /* wydatek: czym zapłacono; przychód: na co wpłynęło */
    CONSTRAINT CK_operacja_platnosc CHECK (
           (rodzaj = 'WYDATEK'  AND zrodlo_id IS NOT NULL AND konto_id IS NULL)
        OR (rodzaj = 'PRZYCHOD' AND konto_id IS NOT NULL AND zrodlo_id IS NULL AND termin_splaty_karty IS NULL))
)
WITH (SYSTEM_VERSIONING = ON (HISTORY_TABLE = fin.operacja_historia));

CREATE INDEX IX_operacja_data       ON fin.operacja (data_operacji) INCLUDE (rodzaj, kategoria_id, kwota_budzetowa, czy_anulowana);
CREATE INDEX IX_operacja_kategoria  ON fin.operacja (kategoria_id, data_operacji);
CREATE INDEX IX_operacja_firma      ON fin.operacja (firma_id, data_operacji) WHERE czy_firmowe = 1;
CREATE INDEX IX_operacja_karta      ON fin.operacja (zrodlo_id, termin_splaty_karty) WHERE termin_splaty_karty IS NOT NULL;
CREATE INDEX IX_operacja_wydarzenie ON fin.operacja (wydarzenie_id) WHERE wydarzenie_id IS NOT NULL;
CREATE UNIQUE INDEX UX_operacja_infakt ON fin.operacja (firma_id, infakt_uuid) WHERE infakt_uuid IS NOT NULL;

/* Ruchy na kontach oszczędnościowych — nie są wydatkiem ani przychodem */
CREATE TABLE fin.ruch_oszczednosci
(
    ruch_id             BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT PK_ruch_oszczednosci PRIMARY KEY,
    konto_id            INT               NOT NULL CONSTRAINT FK_ruch_konto REFERENCES fin.konto (konto_id),
    data                DATE              NOT NULL,
    typ                 VARCHAR(8)        NOT NULL
        CONSTRAINT CK_ruch_typ CHECK (typ IN ('WPLATA', 'WYPLATA', 'ODSETKI', 'KOREKTA')),
    kwota               DECIMAL(19,2)     NOT NULL,
    konto_powiazane_id  INT               NULL CONSTRAINT FK_ruch_konto_powiazane REFERENCES fin.konto (konto_id),
    opis                NVARCHAR(400)     NULL,
    wprowadzil_id       INT               NOT NULL CONSTRAINT FK_ruch_wprowadzil REFERENCES cfg.uzytkownik (uzytkownik_id),
    klucz_zadania       UNIQUEIDENTIFIER  NOT NULL CONSTRAINT UQ_ruch_klucz UNIQUE,
    czy_anulowany       BIT               NOT NULL CONSTRAINT DF_ruch_anulowany DEFAULT (0),
    utworzono           DATETIME2(0)      NOT NULL CONSTRAINT DF_ruch_utworzono DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT CK_ruch_kwota CHECK ((typ = 'KOREKTA' AND kwota <> 0) OR (typ <> 'KOREKTA' AND kwota > 0)),
    CONSTRAINT CK_ruch_rozne_konta CHECK (konto_powiazane_id IS NULL OR konto_powiazane_id <> konto_id)
);
CREATE INDEX IX_ruch_konto_data ON fin.ruch_oszczednosci (konto_id, data);

/* Spłaty kart kredytowych (spłata nie jest wydatkiem — wydatkiem jest zakup) */
CREATE TABLE fin.splata_karty
(
    splata_id      INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_splata_karty PRIMARY KEY,
    zrodlo_id      INT               NOT NULL CONSTRAINT FK_splata_zrodlo REFERENCES fin.zrodlo_platnosci (zrodlo_id),
    termin         DATE              NOT NULL,
    kwota          DECIMAL(19,2)     NOT NULL CONSTRAINT CK_splata_kwota CHECK (kwota > 0),
    data_splaty    DATE              NOT NULL,
    wprowadzil_id  INT               NOT NULL CONSTRAINT FK_splata_wprowadzil REFERENCES cfg.uzytkownik (uzytkownik_id),
    utworzono      DATETIME2(0)      NOT NULL CONSTRAINT DF_splata_utworzono DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT UQ_splata_karta_termin UNIQUE (zrodlo_id, termin)
);

/* Rozliczenie VAT: osobno dla każdej firmy i okresu (miesiąc albo kwartał) */
CREATE TABLE fin.rozliczenie_vat
(
    rozliczenie_id            INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_rozliczenie_vat PRIMARY KEY,
    firma_id                  INT               NOT NULL CONSTRAINT FK_rozliczenie_firma REFERENCES cfg.firma (firma_id),
    okres                     DATE              NOT NULL CONSTRAINT CK_rozliczenie_okres CHECK (DAY(okres) = 1),
    vat_nalezny               DECIMAL(19,2)     NOT NULL CONSTRAINT DF_rozliczenie_nalezny  DEFAULT (0),
    vat_odliczony             DECIMAL(19,2)     NOT NULL CONSTRAINT DF_rozliczenie_odliczony DEFAULT (0),
    nadwyzka_z_poprzedniego   DECIMAL(19,2)     NOT NULL CONSTRAINT DF_rozliczenie_nadwyzka DEFAULT (0),
    do_zaplaty AS CAST(vat_nalezny - vat_odliczony - nadwyzka_z_poprzedniego AS DECIMAL(19,2)) PERSISTED,
    termin                    DATE              NOT NULL,
    status                    VARCHAR(10)       NOT NULL CONSTRAINT DF_rozliczenie_status DEFAULT ('OTWARTE')
        CONSTRAINT CK_rozliczenie_status CHECK (status IN ('OTWARTE', 'ZAMKNIETE', 'ZAPLACONE')),
    data_zaplaty              DATE              NULL,
    utworzono                 DATETIME2(0)      NOT NULL CONSTRAINT DF_rozliczenie_utworzono DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT UQ_rozliczenie_firma_okres UNIQUE (firma_id, okres),
    CONSTRAINT CK_rozliczenie_zaplata CHECK ((status = 'ZAPLACONE' AND data_zaplaty IS NOT NULL)
                                          OR (status <> 'ZAPLACONE' AND data_zaplaty IS NULL))
);
GO

/* Integracja z systemem księgowym per firma (klucz API nie jest przechowywany w bazie) */
CREATE TABLE cfg.infakt_konto
(
    firma_id              INT           NOT NULL CONSTRAINT PK_infakt_konto PRIMARY KEY
                                        CONSTRAINT FK_infakt_konto_firma REFERENCES cfg.firma (firma_id),
    aktywne               BIT           NOT NULL CONSTRAINT DF_infakt_konto_aktywne DEFAULT (0),
    domyslna_kategoria_id INT           NULL CONSTRAINT FK_infakt_konto_kategoria REFERENCES cfg.kategoria (kategoria_id),
    domyslne_zrodlo_id    INT           NULL CONSTRAINT FK_infakt_konto_zrodlo REFERENCES fin.zrodlo_platnosci (zrodlo_id),
    od_daty               DATE          NOT NULL CONSTRAINT DF_infakt_konto_od DEFAULT (CONVERT(DATE, SYSUTCDATETIME())),
    ostatni_import        DATETIME2(0)  NULL,
    ostatni_blad          NVARCHAR(500) NULL,
    ostatni_wynik         NVARCHAR(500) NULL,
    zlecono               DATETIME2(0)  NULL,      -- „Pobierz teraz” z aplikacji; zadanie w tle sprawdza zlecenia
    zlecil                NVARCHAR(150) NULL,
    utworzono             DATETIME2(0)  NOT NULL CONSTRAINT DF_infakt_konto_utworzono DEFAULT (SYSUTCDATETIME())
);
GO

/* =====================================================================
   PLANOWANIE — stałe opłaty, wpływy, raty, leasing, kredyt; harmonogram; limity
   ===================================================================== */

/* Pozycje planu (historia zmian). Leasing zawsze firmowy; wykup = ostatnia rata o innej kwocie. */
CREATE TABLE planowanie.zobowiazanie
(
    zobowiazanie_id           INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_zobowiazanie PRIMARY KEY,
    rodzaj                    VARCHAR(8)        NOT NULL
        CONSTRAINT CK_zobowiazanie_rodzaj CHECK (rodzaj IN ('WYDATEK', 'PRZYCHOD')),
    typ                       VARCHAR(11)       NOT NULL
        CONSTRAINT CK_zobowiazanie_typ CHECK (typ IN ('OPLATA', 'SUBSKRYPCJA', 'PRZYCHOD', 'RATY', 'LEASING', 'KREDYT')),
    nazwa                     NVARCHAR(150)     NOT NULL,
    kategoria_id              INT               NOT NULL,
    osoba_id                  INT               NOT NULL CONSTRAINT FK_zobowiazanie_osoba      REFERENCES cfg.osoba (osoba_id),
    odbiorca_osoba_id         INT               NULL     CONSTRAINT FK_zobowiazanie_odbiorca   REFERENCES cfg.osoba (osoba_id),
    obiekt_id                 INT               NULL     CONSTRAINT FK_zobowiazanie_obiekt     REFERENCES cfg.obiekt (obiekt_id),
    kontrahent_id             INT               NULL     CONSTRAINT FK_zobowiazanie_kontrahent REFERENCES cfg.kontrahent (kontrahent_id),
    czy_firmowe               BIT               NOT NULL CONSTRAINT DF_zobowiazanie_firmowe DEFAULT (0),
    firma_id                  INT               NULL     CONSTRAINT FK_zobowiazanie_firma      REFERENCES cfg.firma (firma_id),
    kwota_brutto              DECIMAL(19,2)     NULL,
    kwota_netto               DECIMAL(19,2)     NULL,
    stawka_vat                TINYINT           NULL
        CONSTRAINT CK_zobowiazanie_stawka CHECK (stawka_vat IS NULL OR stawka_vat IN (0, 5, 8, 23)),
    vat_odliczenie_proc       TINYINT           NULL,
    czy_szacunkowa            BIT               NOT NULL CONSTRAINT DF_zobowiazanie_szacunkowa DEFAULT (0),
    co_ile_miesiecy           TINYINT           NOT NULL CONSTRAINT DF_zobowiazanie_cykl DEFAULT (1)
        CONSTRAINT CK_zobowiazanie_cykl CHECK (co_ile_miesiecy IN (1, 2, 3, 6, 12)),
    data_pierwszej_platnosci  DATE              NOT NULL,
    dzien_platnosci           TINYINT           NOT NULL CONSTRAINT CK_zobowiazanie_dzien CHECK (dzien_platnosci BETWEEN 1 AND 31),
    data_konca                DATE              NULL,
    liczba_rat                SMALLINT          NULL CONSTRAINT CK_zobowiazanie_liczba_rat CHECK (liczba_rat IS NULL OR liczba_rat > 0),
    nr_pierwszej_raty         SMALLINT          NOT NULL CONSTRAINT DF_zobowiazanie_nr_pierwszej DEFAULT (1)
        CONSTRAINT CK_zobowiazanie_nr_pierwszej CHECK (nr_pierwszej_raty >= 1),
    wykup_netto               DECIMAL(19,2)     NULL,
    wykup_data                DATE              NULL,
    domyslne_zrodlo_id        INT               NULL CONSTRAINT FK_zobowiazanie_zrodlo REFERENCES fin.zrodlo_platnosci (zrodlo_id),
    domyslne_konto_id         INT               NULL CONSTRAINT FK_zobowiazanie_konto  REFERENCES fin.konto (konto_id),
    aktywne                   BIT               NOT NULL CONSTRAINT DF_zobowiazanie_aktywne DEFAULT (1),
    utworzono                 DATETIME2(0)      NOT NULL CONSTRAINT DF_zobowiazanie_utworzono DEFAULT (SYSUTCDATETIME()),
    waznosc_od                DATETIME2 GENERATED ALWAYS AS ROW START HIDDEN NOT NULL,
    waznosc_do                DATETIME2 GENERATED ALWAYS AS ROW END   HIDDEN NOT NULL,
    PERIOD FOR SYSTEM_TIME (waznosc_od, waznosc_do),

    CONSTRAINT FK_zobowiazanie_kategoria FOREIGN KEY (kategoria_id, rodzaj) REFERENCES cfg.kategoria (kategoria_id, rodzaj),
    /* typ PRZYCHOD = rodzaj PRZYCHOD, pozostałe typy to wydatki */
    CONSTRAINT CK_zobowiazanie_typ_rodzaj CHECK (
           (typ = 'PRZYCHOD' AND rodzaj = 'PRZYCHOD') OR (typ <> 'PRZYCHOD' AND rodzaj = 'WYDATEK')),
    CONSTRAINT CK_zobowiazanie_leasing CHECK (typ <> 'LEASING' OR czy_firmowe = 1),
    CONSTRAINT CK_zobowiazanie_raty CHECK (typ NOT IN ('RATY', 'LEASING', 'KREDYT') OR liczba_rat IS NOT NULL),
    /* prywatne: jedna kwota brutto; firmowe: firma, netto, stawka */
    CONSTRAINT CK_zobowiazanie_kwoty CHECK (
           (czy_firmowe = 0 AND kwota_brutto > 0 AND firma_id IS NULL AND kwota_netto IS NULL
            AND stawka_vat IS NULL AND vat_odliczenie_proc IS NULL)
        OR (czy_firmowe = 1 AND kwota_brutto IS NULL AND firma_id IS NOT NULL AND kwota_netto > 0 AND stawka_vat IS NOT NULL)),
    CONSTRAINT CK_zobowiazanie_odliczenie CHECK (
           (rodzaj = 'WYDATEK' AND czy_firmowe = 1 AND vat_odliczenie_proc IN (0, 50, 100))
        OR ((rodzaj = 'PRZYCHOD' OR czy_firmowe = 0) AND vat_odliczenie_proc IS NULL)),
    /* podpowiedź: wydatek → źródło płatności, przychód → konto */
    CONSTRAINT CK_zobowiazanie_podpowiedz CHECK (
           (rodzaj = 'WYDATEK' AND domyslne_konto_id IS NULL) OR (rodzaj = 'PRZYCHOD' AND domyslne_zrodlo_id IS NULL)),
    CONSTRAINT CK_zobowiazanie_okres CHECK (data_konca IS NULL OR data_konca >= data_pierwszej_platnosci),
    CONSTRAINT CK_zobowiazanie_wykup CHECK (
           (wykup_netto IS NULL AND wykup_data IS NULL)
        OR (wykup_netto > 0 AND typ = 'LEASING' AND czy_firmowe = 1 AND liczba_rat IS NOT NULL))
)
WITH (SYSTEM_VERSIONING = ON (HISTORY_TABLE = planowanie.zobowiazanie_historia));

/* Spłaty przed terminem: stan umowy sprzed spłaty (potrzebny do cofnięcia) */
CREATE TABLE planowanie.splata_przed_terminem
(
    splata_id           INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_splata_przed_terminem PRIMARY KEY,
    zobowiazanie_id     INT           NOT NULL CONSTRAINT FK_splata_zobowiazanie REFERENCES planowanie.zobowiazanie (zobowiazanie_id),
    operacja_id         BIGINT        NOT NULL CONSTRAINT FK_splata_operacja REFERENCES fin.operacja (operacja_id),
    rodzaj              VARCHAR(9)    NOT NULL CONSTRAINT CK_splata_rodzaj CHECK (rodzaj IN ('CALOSC', 'CZESCIOWA')),
    data_splaty         DATE          NOT NULL,
    kwota               DECIMAL(19,2) NOT NULL CONSTRAINT CK_splata_kwota CHECK (kwota > 0),
    rat_zamknietych     SMALLINT      NOT NULL,
    rat_zastapionych    SMALLINT      NOT NULL CONSTRAINT DF_splata_zastapionych DEFAULT (0),
    stara_liczba_rat    SMALLINT      NULL,
    stara_data_konca    DATE          NULL,
    stara_kwota_brutto  DECIMAL(19,2) NULL,
    stara_kwota_netto   DECIMAL(19,2) NULL,
    czy_cofnieta        BIT           NOT NULL CONSTRAINT DF_splata_cofnieta DEFAULT (0),
    wprowadzil_id       INT           NOT NULL CONSTRAINT FK_splata_wprowadzil REFERENCES cfg.uzytkownik (uzytkownik_id),
    utworzono           DATETIME2(0)  NOT NULL CONSTRAINT DF_splata_utworzono DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT UQ_splata_operacja UNIQUE (operacja_id)
);

/* Harmonogram: każdy termin płatności albo wpływu. Zapłata terminu tworzy operację. */
CREATE TABLE planowanie.harmonogram
(
    harmonogram_id   BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT PK_harmonogram PRIMARY KEY,
    zobowiazanie_id  INT               NOT NULL CONSTRAINT FK_harmonogram_zobowiazanie REFERENCES planowanie.zobowiazanie (zobowiazanie_id),
    termin           DATE              NOT NULL,
    miesiac AS DATEADD(DAY, 1 - DAY(termin), termin) PERSISTED,
    nr_raty          SMALLINT          NULL,
    kwota_brutto     DECIMAL(19,2)     NOT NULL CONSTRAINT CK_harmonogram_brutto CHECK (kwota_brutto > 0),
    kwota_netto      DECIMAL(19,2)     NULL,
    status           VARCHAR(10)       NOT NULL CONSTRAINT DF_harmonogram_status DEFAULT ('DO_ZAPLATY')
        CONSTRAINT CK_harmonogram_status CHECK (status IN ('DO_ZAPLATY', 'ZAPLACONA', 'POMINIETA', 'ZASTAPIONA')),
    operacja_id      BIGINT            NULL CONSTRAINT FK_harmonogram_operacja REFERENCES fin.operacja (operacja_id),
    splata_id        INT               NULL CONSTRAINT FK_harmonogram_splata REFERENCES planowanie.splata_przed_terminem (splata_id),
    utworzono        DATETIME2(0)      NOT NULL CONSTRAINT DF_harmonogram_utworzono DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT CK_harmonogram_operacja CHECK (
           (status = 'ZAPLACONA' AND operacja_id IS NOT NULL) OR (status <> 'ZAPLACONA' AND operacja_id IS NULL)),
    CONSTRAINT CK_harmonogram_splata CHECK (splata_id IS NULL OR status IN ('ZAPLACONA', 'ZASTAPIONA'))
);
/* termin unikalny w umowie; termin zastąpiony (po nadpłacie) nie blokuje nowego */
CREATE UNIQUE INDEX UX_harmonogram_termin ON planowanie.harmonogram (zobowiazanie_id, termin) WHERE status <> 'ZASTAPIONA';
CREATE INDEX IX_harmonogram_operacja ON planowanie.harmonogram (operacja_id) WHERE operacja_id IS NOT NULL;
CREATE INDEX IX_harmonogram_miesiac  ON planowanie.harmonogram (miesiac, status) INCLUDE (zobowiazanie_id, kwota_brutto);

/* Limity miesięczne na kategorię (opcjonalnie per osoba) */
CREATE TABLE planowanie.budzet
(
    budzet_id     INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_budzet PRIMARY KEY,
    miesiac       DATE              NOT NULL CONSTRAINT CK_budzet_miesiac CHECK (DAY(miesiac) = 1),
    kategoria_id  INT               NOT NULL CONSTRAINT FK_budzet_kategoria REFERENCES cfg.kategoria (kategoria_id),
    osoba_id      INT               NULL     CONSTRAINT FK_budzet_osoba     REFERENCES cfg.osoba (osoba_id),
    kwota_limitu  DECIMAL(19,2)     NOT NULL CONSTRAINT CK_budzet_kwota CHECK (kwota_limitu >= 0),
    utworzono     DATETIME2(0)      NOT NULL CONSTRAINT DF_budzet_utworzono DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT UQ_budzet UNIQUE (miesiac, kategoria_id, osoba_id)
);

/* Stan kredytu wg banku na dzień (kapitał do spłaty; jeden wpis na dzień) */
CREATE TABLE planowanie.stan_kredytu
(
    stan_id          INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_stan_kredytu PRIMARY KEY,
    zobowiazanie_id  INT            NOT NULL CONSTRAINT FK_stan_kredytu_zobowiazanie REFERENCES planowanie.zobowiazanie (zobowiazanie_id),
    data             DATE           NOT NULL,
    kapital          DECIMAL(19,2)  NOT NULL CONSTRAINT CK_stan_kredytu_kapital CHECK (kapital >= 0),
    rata             DECIMAL(19,2)  NULL,
    pozostalo_rat    SMALLINT       NULL,
    nastepna_rata    DATE           NULL,
    wprowadzil_id    INT            NULL     CONSTRAINT FK_stan_kredytu_wprowadzil REFERENCES cfg.uzytkownik (uzytkownik_id),
    utworzono        DATETIME2(0)   NOT NULL CONSTRAINT DF_stan_kredytu_utworzono DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT UQ_stan_kredytu UNIQUE (zobowiazanie_id, data)
);
GO

/* =====================================================================
   STG — dane pobrane z API systemu księgowego (koszty, składki, PIT, JPK)
   ===================================================================== */
CREATE TABLE stg.infakt_koszt
(
    stg_id            BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT PK_infakt_koszt PRIMARY KEY,
    firma_id          INT              NOT NULL CONSTRAINT FK_infakt_koszt_firma REFERENCES cfg.firma (firma_id),
    infakt_uuid       UNIQUEIDENTIFIER NOT NULL,
    rodzaj            VARCHAR(30)      NOT NULL,
    numer             NVARCHAR(100)    NULL,
    data_wystawienia  DATE             NOT NULL,
    netto             DECIMAL(19,2)    NOT NULL,
    vat               DECIMAL(19,2)    NOT NULL,
    brutto            DECIMAL(19,2)    NOT NULL,
    ksiegowanie       VARCHAR(40)      NULL,
    platnosc          VARCHAR(30)      NULL,
    kontrahent        NVARCHAR(200)    NULL,
    nip               VARCHAR(20)      NULL,
    opis              NVARCHAR(400)    NULL,
    pojazd            NVARCHAR(100)    NULL,
    odliczenie_proc   TINYINT          NULL
        CONSTRAINT CK_infakt_koszt_odliczenie CHECK (odliczenie_proc IS NULL OR odliczenie_proc IN (0, 50, 100)),
    pobrano           DATETIME2(0)     NOT NULL CONSTRAINT DF_infakt_koszt_pobrano DEFAULT (SYSUTCDATETIME()),
    partia            UNIQUEIDENTIFIER NULL,
    przetworzono      DATETIME2(0)     NULL,
    wynik             VARCHAR(14)      NULL
        CONSTRAINT CK_infakt_koszt_wynik CHECK (wynik IS NULL OR wynik IN
            ('NOWY', 'POLACZONY', 'ZAKTUALIZOWANY', 'ANULOWANY', 'ODLACZONY', 'POMINIETY', 'BEZ_ZMIAN', 'BLAD')),
    operacja_id       BIGINT           NULL CONSTRAINT FK_infakt_koszt_operacja REFERENCES fin.operacja (operacja_id),
    blad              NVARCHAR(500)    NULL,
    CONSTRAINT UQ_infakt_koszt UNIQUE (firma_id, infakt_uuid)
);

CREATE TABLE stg.infakt_skladka
(
    skladka_id                   BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT PK_infakt_skladka PRIMARY KEY,
    firma_id                     INT           NOT NULL CONSTRAINT FK_infakt_skladka_firma REFERENCES cfg.firma (firma_id),
    api_id                       BIGINT        NULL,
    okres                        DATE          NOT NULL,
    korekta                      SMALLINT      NOT NULL CONSTRAINT DF_infakt_skladka_korekta DEFAULT (0),
    termin                       DATE          NULL,
    spoleczne_nalezne            DECIMAL(19,2) NULL,
    zdrowotna_nalezna            DECIMAL(19,2) NULL,
    fp_nalezne                   DECIMAL(19,2) NULL,
    spoleczne_zaplacone          DECIMAL(19,2) NULL,
    zdrowotna_zaplacona          DECIMAL(19,2) NULL,
    fp_zaplacone                 DECIMAL(19,2) NULL,
    rozliczenie_roczne_nalezne   DECIMAL(19,2) NULL,
    rozliczenie_roczne_zaplacone DECIMAL(19,2) NULL,
    status                       VARCHAR(10)   NULL,
    pobrano                      DATETIME2(0)  NOT NULL CONSTRAINT DF_infakt_skladka_pobrano DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT UQ_infakt_skladka UNIQUE (firma_id, okres, korekta)
);

CREATE TABLE stg.infakt_pit
(
    pit_id                       BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT PK_infakt_pit PRIMARY KEY,
    firma_id                     INT           NOT NULL CONSTRAINT FK_infakt_pit_firma REFERENCES cfg.firma (firma_id),
    api_id                       BIGINT        NULL,
    okres                        DATE          NOT NULL,
    korekta                      SMALLINT      NOT NULL CONSTRAINT DF_infakt_pit_korekta DEFAULT (0),
    symbol                       VARCHAR(20)   NULL,
    status                       VARCHAR(10)   NULL,
    termin                       DATE          NULL,
    przychod_narastajaco         DECIMAL(19,2) NULL,
    koszty_narastajaco           DECIMAL(19,2) NULL,
    dochod_narastajaco           DECIMAL(19,2) NULL,
    zus_narastajaco              DECIMAL(19,2) NULL,
    zdrowotna_narastajaco        DECIMAL(19,2) NULL,
    podatek_zaplacony_w_roku     DECIMAL(19,2) NULL,
    do_zaplaty                   DECIMAL(19,2) NULL,
    pobrano                      DATETIME2(0)  NOT NULL CONSTRAINT DF_infakt_pit_pobrano DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT UQ_infakt_pit UNIQUE (firma_id, okres, korekta)
);

/* pliki JPK: miesięczne (V7M) albo miesiące kwartału (V7K — kwota w ostatnim miesiącu) */
CREATE TABLE stg.infakt_jpk
(
    jpk_id                   BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT PK_infakt_jpk PRIMARY KEY,
    firma_id                 INT           NOT NULL CONSTRAINT FK_infakt_jpk_firma REFERENCES cfg.firma (firma_id),
    api_id                   BIGINT        NULL,
    okres                    DATE          NOT NULL CONSTRAINT CK_infakt_jpk_okres CHECK (DAY(okres) = 1),
    korekta                  SMALLINT      NOT NULL CONSTRAINT DF_infakt_jpk_korekta DEFAULT (0),
    symbol                   VARCHAR(20)   NULL,
    status                   VARCHAR(20)   NULL,
    do_zaplaty               DECIMAL(19,2) NULL,
    termin                   DATE          NULL,
    automatycznie_zaplacono  BIT           NULL,
    zaplacono_dnia           DATE          NULL,
    pobrano                  DATETIME2(0)  NOT NULL CONSTRAINT DF_infakt_jpk_pobrano DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT UQ_infakt_jpk UNIQUE (firma_id, okres, korekta)
);
GO

/* =====================================================================
   POJAZD — przebiegi, terminy (OC, badanie, olej, opony), kartoteka serwisowa
   ===================================================================== */
CREATE TABLE pojazd.przebieg
(
    przebieg_id    INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_przebieg PRIMARY KEY,
    obiekt_id      INT           NOT NULL CONSTRAINT FK_przebieg_obiekt REFERENCES cfg.obiekt (obiekt_id),
    data           DATE          NOT NULL,
    stan           INT           NOT NULL CONSTRAINT CK_przebieg_stan CHECK (stan >= 0),
    wprowadzil_id  INT           NULL     CONSTRAINT FK_przebieg_wprowadzil REFERENCES cfg.uzytkownik (uzytkownik_id),
    utworzono      DATETIME2(0)  NOT NULL CONSTRAINT DF_przebieg_utworzono DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT UQ_przebieg_dzien UNIQUE (obiekt_id, data)
);

CREATE TABLE pojazd.termin
(
    termin_id         INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_termin PRIMARY KEY,
    obiekt_id         INT           NOT NULL CONSTRAINT FK_termin_obiekt REFERENCES cfg.obiekt (obiekt_id),
    rodzaj            VARCHAR(10)   NOT NULL CONSTRAINT CK_termin_rodzaj CHECK (rodzaj IN ('OC', 'BADANIE', 'OLEJ', 'OPONY', 'INNE')),
    nazwa             NVARCHAR(100) NOT NULL,
    co_miesiecy       TINYINT       NULL CONSTRAINT CK_termin_co_miesiecy CHECK (co_miesiecy IS NULL OR co_miesiecy BETWEEN 1 AND 120),
    co_licznik        INT           NULL CONSTRAINT CK_termin_co_licznik CHECK (co_licznik IS NULL OR co_licznik > 0),
    nastepny_data     DATE          NULL,
    nastepny_licznik  INT           NULL,
    ostatnio_data     DATE          NULL,
    ostatnio_licznik  INT           NULL,
    aktywny           BIT           NOT NULL CONSTRAINT DF_termin_aktywny   DEFAULT (1),
    utworzono         DATETIME2(0)  NOT NULL CONSTRAINT DF_termin_utworzono DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT CK_termin_cykl CHECK (co_miesiecy IS NOT NULL OR co_licznik IS NOT NULL
                                     OR nastepny_data IS NOT NULL OR nastepny_licznik IS NOT NULL)
);
/* jeden aktywny termin OC i jeden badania na pojazd */
CREATE UNIQUE INDEX UX_termin_oc_badanie ON pojazd.termin (obiekt_id, rodzaj) WHERE rodzaj IN ('OC', 'BADANIE') AND aktywny = 1;

CREATE TABLE pojazd.wpis
(
    wpis_id          INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_wpis PRIMARY KEY,
    obiekt_id        INT              NOT NULL CONSTRAINT FK_wpis_obiekt REFERENCES cfg.obiekt (obiekt_id),
    data             DATE             NOT NULL,
    licznik          INT              NULL CONSTRAINT CK_wpis_licznik CHECK (licznik IS NULL OR licznik >= 0),
    tytul            NVARCHAR(150)    NOT NULL,
    opis             NVARCHAR(1000)   NULL,
    wykonal          NVARCHAR(150)    NULL,
    operacja_id      BIGINT           NULL CONSTRAINT FK_wpis_operacja REFERENCES fin.operacja (operacja_id),
    wydatek_z_wpisu  BIT              NOT NULL CONSTRAINT DF_wpis_wydatek   DEFAULT (0),
    koszt            DECIMAL(19,2)    NULL CONSTRAINT CK_wpis_koszt CHECK (koszt IS NULL OR koszt >= 0),
    czy_anulowany    BIT              NOT NULL CONSTRAINT DF_wpis_anulowany DEFAULT (0),
    wprowadzil_id    INT              NOT NULL CONSTRAINT FK_wpis_wprowadzil REFERENCES cfg.uzytkownik (uzytkownik_id),
    klucz_zadania    UNIQUEIDENTIFIER NOT NULL CONSTRAINT UQ_wpis_klucz UNIQUE,
    utworzono        DATETIME2(0)     NOT NULL CONSTRAINT DF_wpis_utworzono DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT CK_wpis_koszt_albo_wydatek CHECK (operacja_id IS NULL OR koszt IS NULL)
);
CREATE UNIQUE INDEX UX_wpis_operacja ON pojazd.wpis (operacja_id) WHERE operacja_id IS NOT NULL AND czy_anulowany = 0;
CREATE INDEX IX_wpis_obiekt ON pojazd.wpis (obiekt_id, data);

CREATE TABLE pojazd.wpis_rodzaj
(
    wpis_id  INT         NOT NULL CONSTRAINT FK_wpis_rodzaj_wpis REFERENCES pojazd.wpis (wpis_id),
    rodzaj   VARCHAR(10) NOT NULL
        CONSTRAINT CK_wpis_rodzaj CHECK (rodzaj IN ('OLEJ', 'FILTRY', 'OPONY', 'HAMULCE', 'ROZRZAD', 'AKUMULATOR',
                                                    'PLYNY', 'PRZEGLAD', 'NAPRAWA', 'INNE')),
    CONSTRAINT PK_wpis_rodzaj PRIMARY KEY (wpis_id, rodzaj)
);

/* „Zrobione” przy terminie: poprzedni stan terminu zapamiętany do cofnięcia */
CREATE TABLE pojazd.wykonanie
(
    wykonanie_id                INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_wykonanie PRIMARY KEY,
    termin_id                   INT              NOT NULL CONSTRAINT FK_wykonanie_termin REFERENCES pojazd.termin (termin_id),
    data                        DATE             NOT NULL,
    licznik                     INT              NULL,
    wpis_id                     INT              NULL CONSTRAINT FK_wykonanie_wpis REFERENCES pojazd.wpis (wpis_id),
    wpis_automatyczny           BIT              NOT NULL CONSTRAINT DF_wykonanie_wpis_auto DEFAULT (0),
    poprzedni_nastepny_data     DATE             NULL,
    poprzedni_nastepny_licznik  INT              NULL,
    poprzedni_ostatnio_data     DATE             NULL,
    poprzedni_ostatnio_licznik  INT              NULL,
    czy_cofniete                BIT              NOT NULL CONSTRAINT DF_wykonanie_cofniete DEFAULT (0),
    klucz_zadania               UNIQUEIDENTIFIER NULL,
    wprowadzil_id               INT              NOT NULL CONSTRAINT FK_wykonanie_wprowadzil REFERENCES cfg.uzytkownik (uzytkownik_id),
    utworzono                   DATETIME2(0)     NOT NULL CONSTRAINT DF_wykonanie_utworzono DEFAULT (SYSUTCDATETIME())
);
CREATE UNIQUE INDEX UX_wykonanie_klucz ON pojazd.wykonanie (klucz_zadania) WHERE klucz_zadania IS NOT NULL;

/* rola kategorii w zakładce Pojazdy: paliwo, serwis, przegląd, pomijane (leasing) */
CREATE TABLE pojazd.kategoria_rola
(
    kategoria_id  INT         NOT NULL CONSTRAINT PK_kategoria_rola PRIMARY KEY
                              CONSTRAINT FK_kategoria_rola_kategoria REFERENCES cfg.kategoria (kategoria_id),
    rola          VARCHAR(10) NOT NULL CONSTRAINT CK_kategoria_rola CHECK (rola IN ('PALIWO', 'SERWIS', 'PRZEGLAD', 'POMIN'))
);
GO

/* =====================================================================
   LEGO — kolekcja zestawów i ceny rynkowe z historią
   ===================================================================== */
CREATE TABLE lego.zestaw
(
    zestaw_id        INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_lego_zestaw PRIMARY KEY,
    numer            VARCHAR(20)    NOT NULL CONSTRAINT UQ_lego_zestaw_numer UNIQUE,
    nazwa            NVARCHAR(200)  NOT NULL,
    seria            NVARCHAR(60)   NULL,
    rok_wydania      SMALLINT       NULL CONSTRAINT CK_lego_zestaw_rok CHECK (rok_wydania IS NULL OR rok_wydania BETWEEN 1949 AND 2100),
    ilosc            SMALLINT       NOT NULL CONSTRAINT DF_lego_zestaw_ilosc DEFAULT (1)
        CONSTRAINT CK_lego_zestaw_ilosc CHECK (ilosc BETWEEN 1 AND 999),
    cena_katalogowa  DECIMAL(19,2)  NULL CONSTRAINT CK_lego_zestaw_cena_kat CHECK (cena_katalogowa IS NULL OR cena_katalogowa >= 0),
    czy_gratis       BIT            NOT NULL CONSTRAINT DF_lego_zestaw_gratis DEFAULT (0),
    cena_zakupu      DECIMAL(19,2)  NULL CONSTRAINT CK_lego_zestaw_cena_zak CHECK (cena_zakupu IS NULL OR cena_zakupu >= 0),
    url_zdjecia      NVARCHAR(400)  NULL,
    fraza_allegro    NVARCHAR(150)  NULL,
    uwagi            NVARCHAR(500)  NULL,
    ile_zbudowanych  SMALLINT       NOT NULL CONSTRAINT DF_lego_zestaw_zbudowane DEFAULT (0)
        CONSTRAINT CK_lego_zestaw_zbudowane CHECK (ile_zbudowanych >= 0),
    ile_firma        SMALLINT       NOT NULL CONSTRAINT DF_lego_zestaw_ile_firma DEFAULT (0)
        CONSTRAINT CK_lego_zestaw_ile_firma CHECK (ile_firma >= 0),
    firma_id         INT            NULL CONSTRAINT FK_lego_zestaw_firma REFERENCES cfg.firma (firma_id),
    wprowadzil_id    INT            NULL CONSTRAINT FK_lego_zestaw_wprowadzil REFERENCES cfg.uzytkownik (uzytkownik_id),
    utworzono        DATETIME2(0)   NOT NULL CONSTRAINT DF_lego_zestaw_utworzono DEFAULT (SYSUTCDATETIME()),
    zmieniono        DATETIME2(0)   NULL,
    CONSTRAINT CK_lego_zestaw_numer CHECK (LEN(numer) >= 2 AND numer NOT LIKE '%[^0-9A-Za-z-]%')
);

/* najniższa cena nowego zestawu na dzień (z API sklepu albo wpisana ręcznie); pusta = brak ofert */
CREATE TABLE lego.cena_rynkowa
(
    cena_id          BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT PK_lego_cena PRIMARY KEY,
    zestaw_id        INT            NOT NULL CONSTRAINT FK_lego_cena_zestaw REFERENCES lego.zestaw (zestaw_id) ON DELETE CASCADE,
    data             DATE           NOT NULL,
    zrodlo           VARCHAR(10)    NOT NULL CONSTRAINT CK_lego_cena_zrodlo CHECK (zrodlo IN ('ALLEGRO', 'RECZNIE')),
    cena             DECIMAL(19,2)  NULL CONSTRAINT CK_lego_cena_cena CHECK (cena IS NULL OR cena >= 0),
    cena_z_dostawa   DECIMAL(19,2)  NULL CONSTRAINT CK_lego_cena_dostawa CHECK (cena_z_dostawa IS NULL OR cena_z_dostawa >= 0),
    ofert            INT            NULL,
    sprzedawca       NVARCHAR(100)  NULL,
    tytul            NVARCHAR(250)  NULL,
    url              NVARCHAR(400)  NULL,
    wprowadzil_id    INT            NULL CONSTRAINT FK_lego_cena_wprowadzil REFERENCES cfg.uzytkownik (uzytkownik_id),
    utworzono        DATETIME2(0)   NOT NULL CONSTRAINT DF_lego_cena_utworzono DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT UQ_lego_cena_dzien UNIQUE (zestaw_id, data, zrodlo)
);

/* stan cotygodniowego pobierania cen (jeden wiersz, id = 1) i zlecenie „Pobierz ceny teraz” */
CREATE TABLE lego.pobieranie_cen
(
    id              TINYINT        NOT NULL CONSTRAINT PK_lego_pobieranie PRIMARY KEY CONSTRAINT CK_lego_pobieranie_id CHECK (id = 1),
    stan            VARCHAR(12)    NULL
        CONSTRAINT CK_lego_pobieranie_stan CHECK (stan IS NULL OR stan IN ('OK', 'BRAK_KLUCZY', 'WERYFIKACJA', 'BLAD')),
    ostatnie        DATETIME2(0)   NULL,
    ostatnia_proba  DATETIME2(0)   NULL,
    ostatni_wynik   NVARCHAR(500)  NULL,
    ostatni_blad    NVARCHAR(500)  NULL,
    zlecono         DATETIME2(0)   NULL,
    zlecil          NVARCHAR(150)  NULL
);
GO

/* =====================================================================
   NIERUCHOMOSC — nieruchomości, przynależności (garaż, komórka), wyceny
   ===================================================================== */
CREATE TABLE nieruchomosc.nieruchomosc
(
    nieruchomosc_id  INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_nieruchomosc PRIMARY KEY,
    rodzaj           VARCHAR(10)    NOT NULL
        CONSTRAINT CK_nieruchomosc_rodzaj CHECK (rodzaj IN ('MIESZKANIE', 'DZIALKA', 'GARAZ', 'KOMORKA', 'USLUGOWA', 'KONTENER')),
    nazwa            NVARCHAR(100)  NOT NULL,
    adres            NVARCHAR(200)  NULL,
    rok_budowy       SMALLINT       NULL CONSTRAINT CK_nieruchomosc_rok CHECK (rok_budowy IS NULL OR rok_budowy BETWEEN 1800 AND 2100),
    powierzchnia     DECIMAL(9,2)   NULL CONSTRAINT CK_nieruchomosc_powierzchnia CHECK (powierzchnia IS NULL OR powierzchnia > 0),
    data_zakupu      DATE           NULL,
    cena_zakupu      DECIMAL(19,2)  NULL CONSTRAINT CK_nieruchomosc_cena CHECK (cena_zakupu IS NULL OR cena_zakupu >= 0),
    rodzic_id        INT            NULL CONSTRAINT FK_nieruchomosc_rodzic REFERENCES nieruchomosc.nieruchomosc (nieruchomosc_id),
    obiekt_id        INT            NULL CONSTRAINT FK_nieruchomosc_obiekt REFERENCES cfg.obiekt (obiekt_id),
    zobowiazanie_id  INT            NULL CONSTRAINT FK_nieruchomosc_zobowiazanie REFERENCES planowanie.zobowiazanie (zobowiazanie_id),
    uwagi            NVARCHAR(500)  NULL,
    aktywna          BIT            NOT NULL CONSTRAINT DF_nieruchomosc_aktywna   DEFAULT (1),
    wprowadzil_id    INT            NULL     CONSTRAINT FK_nieruchomosc_wprowadzil REFERENCES cfg.uzytkownik (uzytkownik_id),
    utworzono        DATETIME2(0)   NOT NULL CONSTRAINT DF_nieruchomosc_utworzono DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT CK_nieruchomosc_nie_swoja CHECK (rodzic_id IS NULL OR rodzic_id <> nieruchomosc_id)
);
/* jeden obiekt kosztowy = jedna nieruchomość */
CREATE UNIQUE INDEX UX_nieruchomosc_obiekt ON nieruchomosc.nieruchomosc (obiekt_id) WHERE obiekt_id IS NOT NULL;
CREATE INDEX IX_nieruchomosc_rodzic ON nieruchomosc.nieruchomosc (rodzic_id) WHERE rodzic_id IS NOT NULL;

CREATE TABLE nieruchomosc.wycena
(
    wycena_id        INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_wycena PRIMARY KEY,
    nieruchomosc_id  INT            NOT NULL
        CONSTRAINT FK_wycena_nieruchomosc REFERENCES nieruchomosc.nieruchomosc (nieruchomosc_id) ON DELETE CASCADE,
    data             DATE           NOT NULL,
    kwota            DECIMAL(19,2)  NOT NULL CONSTRAINT CK_wycena_kwota CHECK (kwota >= 0),
    zrodlo           NVARCHAR(200)  NULL,
    wprowadzil_id    INT            NULL     CONSTRAINT FK_wycena_wprowadzil REFERENCES cfg.uzytkownik (uzytkownik_id),
    utworzono        DATETIME2(0)   NOT NULL CONSTRAINT DF_wycena_utworzono DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT UQ_wycena_dzien UNIQUE (nieruchomosc_id, data)
);
GO

/* =====================================================================
   NALEZNOSC — wydatki, które ktoś spoza budżetu odda („Ktoś mi to odda”)
   ===================================================================== */
CREATE TABLE naleznosc.dluznik
(
    dluznik_id     INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_dluznik PRIMARY KEY,
    nazwa          NVARCHAR(80)   NOT NULL CONSTRAINT UQ_dluznik_nazwa UNIQUE,
    aktywny        BIT            NOT NULL CONSTRAINT DF_dluznik_aktywny   DEFAULT (1),
    wprowadzil_id  INT            NULL     CONSTRAINT FK_dluznik_wprowadzil REFERENCES cfg.uzytkownik (uzytkownik_id),
    utworzono      DATETIME2(0)   NOT NULL CONSTRAINT DF_dluznik_utworzono DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT CK_dluznik_nazwa CHECK (LEN(nazwa) >= 1)
);

/* część wydatku do zwrotu — jedna na operację */
CREATE TABLE naleznosc.naleznosc
(
    operacja_id    BIGINT         NOT NULL CONSTRAINT PK_naleznosc PRIMARY KEY
                                  CONSTRAINT FK_naleznosc_operacja REFERENCES fin.operacja (operacja_id),
    dluznik_id     INT            NOT NULL CONSTRAINT FK_naleznosc_dluznik REFERENCES naleznosc.dluznik (dluznik_id),
    kwota          DECIMAL(19,2)  NOT NULL CONSTRAINT CK_naleznosc_kwota CHECK (kwota > 0),
    wprowadzil_id  INT            NULL     CONSTRAINT FK_naleznosc_wprowadzil REFERENCES cfg.uzytkownik (uzytkownik_id),
    utworzono      DATETIME2(0)   NOT NULL CONSTRAINT DF_naleznosc_utworzono DEFAULT (SYSUTCDATETIME()),
    zmieniono      DATETIME2(0)   NULL
);
CREATE INDEX IX_naleznosc_dluznik ON naleznosc.naleznosc (dluznik_id);

/* oddane pieniądze (zwrot może być w ratach) */
CREATE TABLE naleznosc.zwrot
(
    zwrot_id       BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT PK_zwrot PRIMARY KEY,
    operacja_id    BIGINT         NOT NULL CONSTRAINT FK_zwrot_naleznosc REFERENCES naleznosc.naleznosc (operacja_id) ON DELETE CASCADE,
    data           DATE           NOT NULL,
    kwota          DECIMAL(19,2)  NOT NULL CONSTRAINT CK_zwrot_kwota CHECK (kwota > 0),
    wprowadzil_id  INT            NULL     CONSTRAINT FK_zwrot_wprowadzil REFERENCES cfg.uzytkownik (uzytkownik_id),
    utworzono      DATETIME2(0)   NOT NULL CONSTRAINT DF_zwrot_utworzono DEFAULT (SYSUTCDATETIME())
);
CREATE INDEX IX_zwrot_operacja ON naleznosc.zwrot (operacja_id);
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO

/* =====================================================================
   SPRAWDZENIE: 42 tabele + 3 tabele historii (kategoria, operacja, zobowiazanie)
   ===================================================================== */
SELECT s.name AS schemat,
       SUM(CASE WHEN t.temporal_type <> 1 THEN 1 ELSE 0 END) AS tabele,
       SUM(CASE WHEN t.temporal_type = 1  THEN 1 ELSE 0 END) AS tabele_historii
FROM sys.tables t
JOIN sys.schemas s ON s.schema_id = t.schema_id
GROUP BY s.name
ORDER BY s.name;
GO
