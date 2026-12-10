# Aplikacja

Projekt Django (`app/`) z jedną aplikacją `budzet`, instalatorem bazy i poleceniami dla zadań w tle.
Interfejs to szablony Django z HTMX — fragmenty stron (`templates/budzet/_*.html`) podmieniane bez przeładowania,
panel wysuwany od dołu do edycji, układ pod telefon. Wykresy: Chart.js na danych z widoków SQL.

## Dostęp do bazy — `budzet/db.py`

```python
wiersze = db.zapytanie("SELECT ... FROM rpt.v_Harmonogram WHERE miesiac = ?", miesiac)
wynik   = db.procedura("app.usp_DodajOperacje", login=..., klucz_zadania=..., ...)
```

- pyodbc i ODBC Driver 18 dla SQL Server; parametry wyłącznie przez `?` i nazwane parametry procedur,
- `procedura()` przyjmuje tylko nazwy `app.usp_*` i parametry zgodne ze wzorcem — bez sklejania SQL,
- błędy `THROW 50xxx` z procedur zamieniane na `BladBazy` z komunikatem dla użytkownika,
  brak połączenia — na `BrakPolaczenia` z czytelną stroną błędu (`middleware.py`).

## Moduły

| Plik | Odpowiedzialność |
|---|---|
| `views.py`, `urls.py` | ekrany i adresy (64 ścieżki) |
| `dodaj.py` | formularz wydatku / przychodu → `app.usp_DodajOperacje` |
| `plan.py`, `splata.py` | Stałe i Raty: zapłata terminu, inna kwota, pominięcie, cofnięcie, spłata przed terminem |
| `rozliczenia.py` | spłaty kart kredytowych i rozliczenie VAT w Przeglądzie |
| `oszczednosci.py` | salda i ruchy na kontach oszczędnościowych |
| `podatki.py`, `podatki_ekran.py` | rachunek PIT na skali (progi per rok, rozliczenie wspólne, ulga, składka zdrowotna), symulacja |
| `pojazdy.py` | pojazdy i maszyny: terminy, przebiegi, koszty, kartoteka |
| `wykresy.py`, `wydarzenia.py`, `kategorie.py` | wykresy, wydarzenia, drzewo kategorii |
| `infakt.py` | klient API inFakt v3 (tylko `GET`, ponawianie przy 429 i 5xx, pauza między zapytaniami) i mapowanie rekordów na JSON dla procedur `stg.*` |
| `infakt_ekran.py` | „Zgodność z inFakt” i pobranie na żądanie |
| `zadania.py` | zadanie w tle: harmonogram na kolejne miesiące, import z inFakt, obsługa zleceń „pobierz teraz” |
| `kopie.py` | kopia zapasowa bazy (`BACKUP DATABASE`) i danych aplikacji, rotacja |
| `context_processors.py`, `ustawienia.py`, `panel.py` | zalogowany użytkownik i jego rola, ustawienia z bazy, panel edycji |
| `management/commands/` | `zadania`, `kopia`, `wersja_bazy`, `sprawdz_baze`, `dodaj_uzytkownika`, diagnostyka API |

## Instalator — `instalator/`

```
python -m instalator sprawdz      sprawdzenie pliku danych (bez połączenia z serwerem)
python -m instalator instaluj     nowa baza: struktura, dane, loginy, pliki .env, konta aplikacji
python -m instalator sql          pliki .sql do uruchomienia ręcznie (np. SSMS)
python -m instalator aktualizuj   na istniejącej bazie: tylko brakujące wersje skryptów
python -m instalator konta        konta logowania do aplikacji
python -m instalator polacz       test połączenia
python -m instalator przywroc     baza z kopii .bak
```

- `excel.py` czyta tabele Excela po nazwach (`tOsoby`, `tPlan`, …) i sprawdza dane, podając arkusz i wiersz błędu,
- `plan.py` dopasowuje pozycje planu do dnia startu bazy (przesunięcie o pełne cykle, numer raty),
- `sqlgen.py` zamienia dane z pliku na jedną partię T-SQL w jednej transakcji — albo wszystko, albo nic,
- `serwer.py` zakłada bazę, wykonuje skrypty struktury (podział na partie `GO`), tworzy loginy i role,
- `hasla.py` generuje hasła techniczne (`secrets`), pokazywane raz.

Instalator oczekuje pełnych skryptów struktury w `instalator/sql/` (z procedurami `app.*`) — nie są częścią
repozytorium.

## Testy

```bash
cd app
python manage.py test budzet
```

226 testów (`SimpleTestCase`) bez bazy i bez sieci: zapytania do widoków podmienione danymi testowymi, klient API
na atrapie serwera HTTP. Sprawdzają wyliczenia (podatki, przebiegi, terminy), render szablonów, walidację
formularzy, parametry przekazywane do procedur, mapowanie odpowiedzi API, kopie zapasowe i polecenia instalatora.

| Plik | Zakres | Testów |
|---|---|---|
| `tests_ekrany.py` | Wykresy, Wydarzenia, Podatki | 40 |
| `tests_podatki.py` | skala, progi, rozliczenie wspólne, składka zdrowotna, symulacja | 20 |
| `tests_infakt.py`, `tests_infakt18.py` | klient API, import, pojazd i odliczenie VAT, JPK, zlecenia | 65 |
| `tests_kopie.py` | kopie zapasowe, polecenia, instalator | 25 |
| `tests_pojazdy.py` | zakładka Pojazdy | 76 |

## Narzędzia — `narzedzia/`

- `dane_startowe_xlsx.py` — generator pustego szablonu pliku danych: tabele Excela, listy rozwijane, opisy kolumn,
  domyślne kategorie i arkusz „Sprawdzenie” z kontrolami liczonymi formułami,
- `styl_tabel.py` — przywraca styl tabel po przeliczeniu formuł w LibreOffice,
- `buduj_wydanie.py` — buduje paczkę wydania (zip z atrybutami Unix, bez sekretów i plików systemowych).
