# Budżet domowy — SQL Server + Django

Aplikacja do prowadzenia budżetu domowego dla kilku domowników, z obsługą jednoosobowych działalności gospodarczych
(VAT, PIT, ZUS), planem stałych płatności, ratami i leasingiem, majątkiem (oszczędności, pojazdy, nieruchomości,
kolekcja) oraz integracją z systemem księgowym przez API. Projekt prywatny, rozwijany etapami i używany na co dzień,
wdrożony na domowym serwerze w kontenerach Docker.

Repozytorium jest pokazem kodu: zawiera model danych (T-SQL), widoki raportowe, model Power BI (Power Query i DAX),
kod aplikacji w Pythonie i dokumentację.
**Nie zawiera żadnych danych** — ani rzeczywistych, ani przykładowych kwot z budżetu.

## Najważniejsze cechy

- **Model danych w SQL Server** — 42 tabele w 9 schematach tematycznych, reguły biznesowe zapisane w ograniczeniach
  (`CHECK`, złożone klucze obce, kolumny wyliczane), tabele temporalne z historią zmian, indeksy filtrowane.
- **Baza jako API** — aplikacja nie ma dostępu do tabel: zapisuje wyłącznie przez procedury (`app.*`), czyta przez
  widoki (`rpt.*`). Te same widoki zasilają raporty Power BI. Osobne role bazy dla aplikacji, raportów i zadań w tle.
- **Idempotentny zapis** — każdy zapis z formularza niesie klucz żądania (`klucz_zadania`), więc podwójne kliknięcie
  albo ponowienie po błędzie sieci nie tworzy duplikatu.
- **Plan i harmonogram** — stałe opłaty, wpływy, raty, leasing i kredyt generują terminy na 13 miesięcy do przodu;
  zapłacenie terminu tworzy operację; spłata przed terminem i nadpłata z możliwością cofnięcia.
- **Podatki i VAT** — operacje firmowe netto + VAT z odliczeniem 0 / 50 / 100 %, rozliczenie VAT per firma
  i okres (miesiąc albo kwartał), szacunek PIT na skali z parametrami per rok, symulacja „co jeśli”.
- **Integracja z API systemu księgowego (inFakt)** — zadanie w tle pobiera koszty, składki ZUS, deklaracje PIT i pliki JPK,
  dopasowuje koszty do istniejących operacji i terminów planu (kwota, okno dat), a JPK służy do kontroli VAT.
- **Instalator** — z pliku Excel (szablon z listami rozwijanymi i kontrolami) zakłada bazę, dane startowe, loginy
  techniczne i konta aplikacji; wszystko w jednej transakcji.
- **Model Power BI** — gwiazda na widokach `rpt.*`: tabela dat, 8 wymiarów, 17 tabel faktów i stanów, 81 miar DAX
  (analiza w czasie, wykonanie planu i limitów, VAT, podatki JDG, koszty pojazdów, majątek netto).
- **Testy** — 226 testów jednostkowych aplikacji uruchamianych bez bazy i bez sieci (zapytania i API podmienione).

## Technologie

| Warstwa | Technologie |
|---|---|
| Baza danych | SQL Server 2017+, T-SQL (tabele temporalne, `OPENJSON`, indeksy filtrowane, kolumny `PERSISTED`) |
| Aplikacja | Python 3.12, Django 5.2, pyodbc, HTMX 2, Chart.js 4, whitenoise, gunicorn |
| Narzędzia | openpyxl (generator i odczyt pliku Excel), sqlfluff (kontrola składni T-SQL) |
| Integracje | REST API inFakt v3 (koszty, składki, PIT, JPK — tylko odczyt), REST API Allegro (ceny rynkowe) |
| Raporty | Power BI Desktop (Import), Power Query M, DAX — na widokach `rpt.*` |
| Wdrożenie | Docker Compose (aplikacja, zadanie w tle, SQL Server), kopie zapasowe co tydzień |

## Struktura repozytorium

```
README.md
requirements.txt
sql/
  01_baza.sql            baza i schematy
  02_tabele.sql          wszystkie tabele: klucze, ograniczenia, indeksy, historia zmian
  03_widoki_raportowe.sql widoki rpt.* dla raportów i rola tylko do odczytu
powerbi/
  zapytania/*.pq         zapytania Power Query: parametry, tabela dat, wymiary, fakty
  miary.dax              miary DAX
  README.md              budowa modelu, tabele, relacje
app/                     projekt Django
  config/                ustawienia, adresy, wersja
  budzet/                aplikacja: ekrany, dostęp do bazy, integracje, zadanie w tle, testy
    templates/, static/  szablony HTMX i style
    management/commands/ polecenia: zadanie w tle, kopie, diagnostyka
  instalator/            instalator bazy z pliku Excel (python -m instalator)
narzedzia/
  dane_startowe_xlsx.py  generator pustego szablonu pliku danych
  styl_tabel.py          poprawka stylu tabel po przeliczeniu w LibreOffice
  buduj_wydanie.py       budowanie paczki wydania (zip)
docs/
  ARCHITEKTURA.md        architektura, zasady i przepływ danych
  MODEL_DANYCH.md        schematy, tabele i diagram relacji
  APLIKACJA.md           moduły aplikacji, instalator, testy
```

## Uruchomienie

**Struktura bazy** (SQL Server 2017 lub nowszy):

```bash
sqlcmd -S localhost -U sa -i sql/01_baza.sql
sqlcmd -S localhost -U sa -i sql/02_tabele.sql
sqlcmd -S localhost -U sa -i sql/03_widoki_raportowe.sql
```

**Model Power BI** — instrukcja w [powerbi/README.md](powerbi/README.md).

**Testy aplikacji** (bez bazy danych):

```bash
pip install -r requirements.txt
cd app
python manage.py test budzet
```

**Pusty szablon pliku danych**:

```bash
pip install openpyxl
WYJSCIE=. python narzedzia/dane_startowe_xlsx.py
```

## Czego nie ma w repozytorium

- **Danych** — żadnych osób, kont, kwot, operacji ani planu; skrypty SQL tworzą wyłącznie strukturę.
- **Procedur składowanych** (`app.usp_*`) — logika zapisu zostaje poza repozytorium, więc aplikacja nie zapisze
  danych w bazie założonej tylko z tych skryptów; opis procedur jest w dokumentacji. Widoki `rpt.*` są w repozytorium
  w zakresie potrzebnym do raportów (`sql/03_widoki_raportowe.sql`).
- **Plików wdrożeniowych i sekretów** — Docker Compose, skryptów powłoki, plików `.env`, kluczy API.
- **Bibliotek JavaScript** — `htmx.min.js` (HTMX 2) i `chart.min.js` (Chart.js 4) trzeba pobrać z npm do
  `app/budzet/static/budzet/`.

Kod aplikacji pochodzi z wydania 1.1.0. Model danych odpowiada wersji schematu 24 — moduły kolekcji, nieruchomości
i należności dodały późniejsze wydania.

## Dokumentacja

- [Architektura](docs/ARCHITEKTURA.md)
- [Model danych](docs/MODEL_DANYCH.md)
- [Aplikacja](docs/APLIKACJA.md)
- [Model Power BI](powerbi/README.md)

## Autor

Maciej Chmiel
