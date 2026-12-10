# Model danych

Baza `budzet_dom` (SQL Server 2017+, sortowanie `Polish_100_CI_AS`). Struktura: [`sql/01_baza.sql`](../sql/01_baza.sql)
i [`sql/02_tabele.sql`](../sql/02_tabele.sql) — 42 tabele, w tym 3 temporalne z tabelami historii. Widoki raportowe:
[`sql/03_widoki_raportowe.sql`](../sql/03_widoki_raportowe.sql) — 28 widoków `rpt.*` i 2 funkcje pomocnicze `app.*`.

## Schematy

| Schemat | Zawartość | Tabele |
|---|---|---|
| `cfg` | słowniki i konfiguracja | osoba, uzytkownik, firma, kategoria*, obiekt, kontrahent, ustawienie, wydarzenie, parametr_podatkowy, kategoria_podatkowa, infakt_konto |
| `fin` | pieniądze | konto, zrodlo_platnosci, operacja*, ruch_oszczednosci, splata_karty, rozliczenie_vat |
| `planowanie` | plan i limity | zobowiazanie*, harmonogram, splata_przed_terminem, budzet, stan_kredytu |
| `stg` | dane z API systemu księgowego | infakt_koszt, infakt_skladka, infakt_pit, infakt_jpk |
| `pojazd` | pojazdy i maszyny | przebieg, termin, wykonanie, wpis, wpis_rodzaj, kategoria_rola |
| `lego` | kolekcja | zestaw, cena_rynkowa, pobieranie_cen |
| `nieruchomosc` | majątek | nieruchomosc, wycena |
| `naleznosc` | wydatki do zwrotu | dluznik, naleznosc, zwrot |
| `audit` | techniczne | wersja_schematu, blad |
| `rpt` | widoki do odczytu: aplikacja i Power BI | — (widoki w `03_widoki_raportowe.sql`) |
| `app` | procedury (API zapisu) i funkcje pomocnicze | — (procedury poza repozytorium) |

\* tabela temporalna (`SYSTEM_VERSIONING`), historia w `<tabela>_historia`.

## Rdzeń: operacje, plan, harmonogram

```mermaid
erDiagram
    OSOBA ||--o| UZYTKOWNIK : "loguje się jako"
    OSOBA ||--o{ FIRMA : "jest właścicielem"
    OSOBA ||--o{ ZRODLO_PLATNOSCI : "płaci"
    KONTO ||--o{ ZRODLO_PLATNOSCI : "obciąża"
    KATEGORIA ||--o{ KATEGORIA : "podkategoria"
    KATEGORIA ||--o{ OPERACJA : "klasyfikuje"
    OSOBA ||--o{ OPERACJA : "kto płacił"
    ZRODLO_PLATNOSCI ||--o{ OPERACJA : "wydatek"
    KONTO ||--o{ OPERACJA : "przychód"
    FIRMA ||--o{ OPERACJA : "operacja firmowa"
    OBIEKT ||--o{ OPERACJA : "czego dotyczy"
    WYDARZENIE ||--o{ OPERACJA : "wydarzenie"
    UZYTKOWNIK ||--o{ OPERACJA : "wprowadził"
    KATEGORIA ||--o{ ZOBOWIAZANIE : "klasyfikuje"
    ZOBOWIAZANIE ||--o{ HARMONOGRAM : "terminy"
    OPERACJA ||--o{ HARMONOGRAM : "zapłata terminu"
    ZOBOWIAZANIE ||--o{ SPLATA_PRZED_TERMINEM : "spłata"
    SPLATA_PRZED_TERMINEM ||--o{ HARMONOGRAM : "zamknięte terminy"
    FIRMA ||--o{ ROZLICZENIE_VAT : "okres VAT"
    KONTO ||--o{ RUCH_OSZCZEDNOSCI : "ruchy"

    OPERACJA {
        bigint operacja_id PK
        varchar rodzaj "WYDATEK / PRZYCHOD"
        date data_operacji
        decimal kwota_brutto
        decimal kwota_netto "firmowe"
        tinyint stawka_vat
        tinyint vat_odliczenie_proc "0 / 50 / 100"
        decimal kwota_budzetowa "wyliczana"
        uniqueidentifier klucz_zadania UK
        bit czy_anulowana
    }
    ZOBOWIAZANIE {
        int zobowiazanie_id PK
        varchar typ "OPLATA, SUBSKRYPCJA, PRZYCHOD, RATY, LEASING, KREDYT"
        tinyint co_ile_miesiecy
        date data_pierwszej_platnosci
        smallint liczba_rat
        decimal wykup_netto "leasing"
    }
    HARMONOGRAM {
        bigint harmonogram_id PK
        date termin
        date miesiac "wyliczana"
        smallint nr_raty
        varchar status "DO_ZAPLATY, ZAPLACONA, POMINIETA, ZASTAPIONA"
    }
```

## Ważniejsze decyzje w modelu

**Kategorie dwupoziomowe z kontrolą rodzaju.** `cfg.kategoria` ma unikalną parę `(kategoria_id, rodzaj)`, do której
odwołują się: rodzic kategorii, operacja i pozycja planu. Dzięki temu baza sama odrzuci wydatek w kategorii
przychodów albo podkategorię przychodu pod kategorią wydatków.

**Operacja prywatna i firmowa w jednej tabeli.** Prywatna ma tylko kwotę brutto; firmowa — firmę, netto, stawkę,
VAT i procent odliczenia. Dwie kolumny wyliczane:

- `vat_odliczony` = VAT × procent odliczenia (tylko wydatek firmowy),
- `kwota_budzetowa` = brutto prywatnie, brutto − VAT odliczony przy wydatku firmowym, netto przy przychodzie firmowym.

**Źródło płatności zamiast konta przy wydatku.** Wydatek wskazuje kartę albo portfel osoby (`fin.zrodlo_platnosci`).
Karta kredytowa ma dzień zamknięcia cyklu i dni do spłaty, z których liczy się termin spłaty zakupu. Indeks
filtrowany pilnuje jednego domyślnego źródła na osobę.

**Harmonogram z jednym terminem na dzień.** Unikalny indeks filtrowany `(zobowiazanie_id, termin) WHERE status <> 'ZASTAPIONA'`
pozwala zachować historię terminów zastąpionych po nadpłacie i jednocześnie wygenerować nowy „ogon” rat
na te same daty. Ograniczenie `CK_harmonogram_operacja` wymusza operację przy terminie zapłaconym i brak operacji
przy pozostałych.

**Staging dla integracji.** Tabele `stg.*` przechowują rekordy z API z wynikiem przetworzenia
(`NOWY`, `POLACZONY`, `ZAKTUALIZOWANY`, `ANULOWANY`, `ODLACZONY`, `POMINIETY`, `BEZ_ZMIAN`, `BLAD`) i powiązaniem
z operacją. Unikalność `(firma_id, infakt_uuid)` w `stg.infakt_koszt` i indeks filtrowany w `fin.operacja`
gwarantują jedną operację na dokument.

**Pojazdy jako obiekty.** Pojazd to `cfg.obiekt` typu `POJAZD` z rodzajem, rodzajem licznika (km, motogodziny,
brak) i numerem rejestracyjnym, po którym import przypisuje koszty i procent odliczenia VAT. Terminy (OC, badanie,
olej) liczą się od dnia wykonania; `pojazd.wykonanie` zapamiętuje poprzedni stan terminu, żeby dało się cofnąć
„zrobione”.

**Nieruchomości z przynależnościami.** Garaż i komórka to osobne wiersze z własną ceną i wycenami, powiązane
z mieszkaniem przez `rodzic_id` (jeden poziom). Wartość = ostatnia wycena, a bez niej cena zakupu.

## Konwencje

- nazwy po polsku bez znaków diakrytycznych, `snake_case`; klucz główny `<tabela>_id`,
- prefiksy ograniczeń: `PK_`, `FK_`, `UQ_` / `UX_` (unikalne), `IX_` (indeksy), `CK_` (reguły), `DF_` (domyślne),
- kwoty `DECIMAL(19,2)`, daty `DATE`, znaczniki czasu `DATETIME2(0)` w UTC,
- kolumny `utworzono`, `wprowadzil_id`, `aktywny` / `czy_anulowana` w tabelach z danymi użytkownika.
