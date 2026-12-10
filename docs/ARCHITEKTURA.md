# Architektura

## Przegląd

```mermaid
flowchart LR
    U["Przeglądarka<br/>(telefon, komputer)"] -->|HTTPS| W["Aplikacja Django + HTMX<br/>(kontener web)"]
    W -->|"EXEC app.usp_*<br/>SELECT rpt.v_*"| DB[("SQL Server<br/>baza budżetu")]
    Z["Zadanie w tle<br/>(kontener zadań)"] -->|"stg.usp_*, planowanie.usp_*"| DB
    Z -->|"GET (tylko odczyt)"| IF["API inFakt"]
    Z -->|"GET"| AL["API Allegro"]
    PBI["Power BI"] -->|"SELECT rpt.v_*"| DB
    I["Instalator<br/>python -m instalator"] -->|"struktura, dane z Excela,<br/>loginy techniczne"| DB
    X["Plik danych<br/>dane_startowe.xlsx"] --> I
```

Trzy procesy korzystają z tej samej bazy, każdy przez własny login i rolę z minimalnymi uprawnieniami:

| Proces | Login / rola bazy | Może |
|---|---|---|
| Aplikacja web | `app_frontend` / `rola_aplikacja` | wykonywać procedury `app.*`, czytać widoki `rpt.*` |
| Zadanie w tle | `budzet_zadania` / `rola_zadania` | generator harmonogramu, procedury importu `stg.*`, kopia bazy |
| Raporty | `rpt_reader` / `rola_raporty` | tylko czytać widoki `rpt.*` |

Żaden z tych loginów nie ma bezpośredniego dostępu do tabel.

## Zasady projektu

**1. Baza pilnuje reguł.** Reguły biznesowe są zapisane w strukturze, a nie tylko w aplikacji:

- operacja firmowa musi mieć firmę, kwotę netto, stawkę i VAT, a `netto + VAT = brutto` (`CK_operacja_firmowe`),
- kategoria operacji ma ten sam rodzaj (wydatek / przychód) co operacja — złożony klucz obcy
  `(kategoria_id, rodzaj) → cfg.kategoria (kategoria_id, rodzaj)`,
- wydatek ma źródło płatności, przychód — konto wpływu (`CK_operacja_platnosc`),
- leasing jest zawsze firmowy, raty / leasing / kredyt mają liczbę rat, wykup leasingu jest jego ostatnią ratą,
- kwota liczona do budżetu i VAT odliczony to kolumny wyliczane `PERSISTED` — jedna definicja dla aplikacji
  i raportów.

**2. Zapis przez procedury, odczyt przez widoki.** Procedury `app.*` sprawdzają użytkownika, rolę (`ADMIN`, `EDYCJA`,
`DODAWANIE`, `ODCZYT`) i zakres (`WSZYSTKIE` albo tylko własne wpisy), walidują dane i zapisują w transakcji.
Błędy biznesowe zgłaszają przez `THROW` z numerem 50000–50999 i polskim komunikatem, który aplikacja pokazuje
użytkownikowi; parametry nieudanego wywołania trafiają do `audit.blad`.

**3. Idempotencja.** Formularz generuje `klucz_zadania` (`UNIQUEIDENTIFIER`, unikalny w tabeli). Ponowne wysłanie
tego samego żądania zwraca istniejący wiersz zamiast tworzyć nowy.

**4. Historia zamiast kasowania.** Kategorie, operacje i pozycje planu są tabelami temporalnymi (`SYSTEM_VERSIONING`).
Operacje i ruchy się anuluje (`czy_anulowana`), a nie usuwa; terminy planu zastąpione po nadpłacie zostają ze
statusem `ZASTAPIONA`.

**5. Plan generuje harmonogram.** Pozycja planu (`planowanie.zobowiazanie`) opisuje cykl płatności; generator
dopisuje terminy (`planowanie.harmonogram`) na 13 miesięcy do przodu — przy zapisie pozycji i co noc. Kliknięcie
„zapłacone” tworzy operację i wiąże ją z terminem. Spłata przed terminem zapisuje stan umowy sprzed zmiany, więc
można ją cofnąć.

**6. Zasady budżetowe.**

- zakup kartą kredytową liczy się w miesiącu zakupu; spłata karty i zapłata VAT nie są wydatkami,
- płatność co kilka miesięcy obciąża tylko miesiąc, w którym wypada (bez rozkładania),
- wydatek firmowy liczy się do budżetu bez odliczonego VAT, przychód firmowy — netto,
- część wydatku, którą ktoś odda, nie jest wydatkiem, a jej zwrot nie jest przychodem.

**7. Import z systemu księgowego.** Zadanie w tle pobiera dane z API (wyłącznie `GET`) do tabel `stg.*`.
Koszt zaksięgowany jest łączony z istniejącą operacją (ta sama kwota netto ±1 gr, data ±7 dni), zamyka niezapłacony
termin planu (±10 dni) albo tworzy nową operację — tak, by nic nie liczyło się dwa razy. Cofnięcie księgowania
anuluje operację z importu. Plik JPK z kwotą do zapłaty służy do kontroli VAT liczonego przez aplikację.
Pobranie „teraz” z aplikacji to zlecenie zapisane w bazie — klucz API zna tylko zadanie w tle.

**8. Wersjonowanie schematu.** `audit.wersja_schematu` przechowuje zastosowane wersje; skrypty zmian są numerowane,
idempotentne i sprawdzają wersję poprzednią. Aplikacja porównuje wersję bazy z wymaganą i informuje o potrzebie
aktualizacji.

**9. Bezpieczeństwo.** Hasła i klucze API są tylko w plikach `.env` na serwerze (uprawnienia 600) — nigdy w bazie,
paczce wydania ani repozytorium. Hasła techniczne generuje instalator. Kopia bazy powstaje co tydzień, kopie
starsze niż 60 dni są usuwane.

## Moduły (zakładki aplikacji)

| Moduł | Co robi |
|---|---|
| Dodaj | wydatek albo przychód: prywatny brutto, firmowy netto + VAT, źródło płatności, obiekt, wydarzenie |
| Stałe i Raty | terminy planu w miesiącu: zapłacone, inna kwota, pominięcie, cofnięcie, spłata przed terminem |
| Przegląd | wynik miesiąca, kwartału i roku narastająco, budżet a wydane, spłaty kart, rozliczenie VAT |
| Wykresy | trendy, struktura wydatków, porównanie okresów rok do roku |
| Podatki | szacunek PIT i składki zdrowotnej, zgodność z systemem księgowym, symulacja „co jeśli” |
| Oszczędności | salda kont oszczędnościowych, wpłaty, wypłaty, odsetki |
| Pojazdy | przebiegi, terminy (OC, badanie, olej), koszty i paliwo per pojazd, kartoteka serwisowa |
| Wydarzenia | koszty wakacji, świąt, remontów przypisane do wydarzenia |
| Kategorie | drzewo kategorii, kolejność, wyłączanie (rola ADMIN) |
| Kolekcja, Nieruchomości, Do odzyskania | moduły z późniejszych wydań — w repozytorium ich tabele, widoki `rpt.*` i miary Power BI |

## Wdrożenie

- trzy kontenery Docker Compose: aplikacja (gunicorn + whitenoise), zadanie w tle, SQL Server,
- dostęp z zewnątrz przez HTTPS (reverse proxy) albo VPN,
- konta logowania aplikacji w lokalnej bazie SQLite (Django), powiązane z `cfg.uzytkownik` po loginie,
- Power BI łączy się bezpośrednio z widokami `rpt.*` loginem tylko do odczytu (tryb Import) — model opisany
  w [`powerbi/README.md`](../powerbi/README.md).
