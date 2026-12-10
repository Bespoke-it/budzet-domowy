# Power BI — model budżetu domowego

Model w trybie **Import** na widokach `rpt.*` ([`sql/03_widoki_raportowe.sql`](../sql/03_widoki_raportowe.sql)),
logowanie loginem tylko do odczytu (`rpt_reader`, rola `rola_raporty`). Zasady liczenia są w SQL — te same widoki
czyta aplikacja, więc liczby w raportach i w aplikacji są identyczne. Power BI dokłada tylko kształt gwiazdy,
tabelę dat i miary.

| Plik | Zawartość |
|---|---|
| `zapytania/*.pq` | 29 zapytań Power Query (M): parametry, połączenie, tabela dat, 8 wymiarów, 17 tabel faktów i stanów, tabela miar |
| `miary.dax` | 81 miar w jednym zapytaniu DAX (`DEFINE MEASURE …`) |

## Budowa modelu w Power BI Desktop

1. **Baza:** uruchom `sql/01_baza.sql`, `02_tabele.sql`, `03_widoki_raportowe.sql`; utwórz login `rpt_reader`
   z własnym hasłem i dodaj go do roli `rola_raporty` (polecenia w komentarzu na końcu `03_widoki_raportowe.sql`).
2. **Opcje pliku:** Plik → Opcje → Bieżący plik → Ładowanie danych: wyłącz *Automatycznie wykrywaj nowe relacje*
   i *Automatyczna data/godzina* (relacje i tabela dat są zdefiniowane niżej).
3. **Parametry i połączenie:** Pobierz dane → Puste zapytanie → Edytor zaawansowany — wklej `Serwer.pq`,
   `Baza.pq`, `Zrodlo.pq` (nazwa zapytania = nazwa pliku). W `Zrodlo` wyłącz *Włącz ładowanie*. Dane logowania:
   *Baza danych*, login `rpt_reader`.
4. **Pozostałe zapytania:** tak samo, po jednym pustym zapytaniu na plik `.pq`, nazwa = nazwa pliku. Zapytania
   odwołują się do `Zrodlo`, więc filtry i wybór kolumn są składane do SQL (query folding).
5. **Tabela dat:** `Kalendarz` → Oznacz jako tabelę dat → kolumna `Data`. Sortowanie według kolumny:
   `Miesiąc` i `Miesiąc skrót` → `Miesiąc nr`; `Miesiąc i rok` → `Klucz miesiąca`; `Dzień tygodnia` →
   `Dzień tygodnia nr`. W `Kategorie`: `Kategoria główna` → `Sortowanie głównej`.
6. **Relacje:** według tabeli niżej — wszystkie *jeden do wielu*, filtr w jednym kierunku.
7. **Miary:** Widok zapytania DAX → wklej `miary.dax` → Uruchom → *Zaktualizuj model: dodaj nowe miary*.
   Ukryj kolumnę `Miary[Ukryj]` — tabela stanie się tabelą miar.
8. **Porządki:** ukryj kolumny kluczy (`*_id`), kolumny kwot i kodów pisane `snake_case` (używają ich miary)
   oraz kolumny dat w faktach (filtruje `Kalendarz`). Formaty: kwoty `#,0.00 zł`, procenty `0,0%`.

## Tabele

| Tabela | Widok | Rodzaj | Ziarno |
|---|---|---|---|
| `Kalendarz` | `rpt.v_Kalendarz` | wymiar (data) | dzień; pełne lata od startu bazy do końca horyzontu planu |
| `Osoby` | `rpt.v_Osoby` | wymiar | domownik |
| `Kategorie` | `rpt.v_Kategorie` | wymiar | kategoria główna albo podkategoria |
| `Firmy` | `rpt.v_Firmy` | wymiar | firma (JDG) |
| `Obiekty` | `rpt.v_Obiekty` | wymiar | dom, działka, pojazd, maszyna |
| `Kontrahenci` | `rpt.v_Kontrahenci` | wymiar | kontrahent |
| `Konta` | `rpt.v_Konta` | wymiar | rachunek, gotówka, konto oszczędnościowe |
| `ZrodlaPlatnosci` | `rpt.v_ZrodlaPlatnosci` | wymiar | karta albo gotówka osoby |
| `Wydarzenia` | `rpt.v_Wydarzenia` | wymiar | wydarzenie |
| `Operacje` | `rpt.v_Operacje` | fakt | wydatek albo przychód |
| `Plan` | `rpt.v_Harmonogram` | fakt | termin pozycji planu |
| `Limity` | `rpt.v_BudzetWykonanie` | fakt | miesiąc × kategoria główna z limitem |
| `Oszczednosci` | `rpt.v_SaldaOszczednosciMiesiac` | fakt (stan) | konto × koniec miesiąca |
| `RuchyOszczednosci` | `rpt.v_RuchyOszczednosci` | fakt | wpłata, wypłata, odsetki, korekta |
| `Vat` | `rpt.v_VatFirmy` | fakt | firma × okres VAT |
| `KartyKredytowe` | `rpt.v_KartyDoSplaty` | fakt | karta × termin spłaty |
| `Podatki` | `rpt.v_PodatkiOsobaMiesiac` | fakt | osoba × miesiąc × rok podatkowy |
| `PojazdyKoszty` | `rpt.v_PojazdyKoszty` | fakt | wydatek na pojazd |
| `PojazdyPrzebiegi` | `rpt.v_PojazdyPrzebiegMiesiac` | fakt | pojazd × miesiąc |
| `Zobowiazania` | `rpt.v_Zobowiazania` | stan na dziś | umowa: raty, leasing, kredyt |
| `Nieruchomosci` | `rpt.v_Nieruchomosci` | stan na dziś | nieruchomość z ostatnią wyceną |
| `NieruchomosciWyceny` | `rpt.v_NieruchomosciWyceny` | historia | wycena |
| `Lego` | `rpt.v_LegoZestawy` | stan na dziś | zestaw w kolekcji |
| `LegoCeny` | `rpt.v_LegoCeny` | historia | cena zestawu na dzień |
| `Naleznosci` | `rpt.v_Naleznosci` | stan na dziś | wydatek do zwrotu |
| `Miary` | — | tabela miar | — |

## Relacje

Wszystkie *jeden do wielu*, kierunek filtru: pojedynczy (od strony „jeden”). Tabele faktów nie są połączone
ze sobą, więc każdy wymiar ma do każdego faktu jedną ścieżkę — bez relacji niejednoznacznych i dwukierunkowych.

| Strona „jeden” | Strona „wiele” |
|---|---|
| `Kalendarz[Data]` | `Operacje[data_operacji]` |
| `Kalendarz[Data]` | `Plan[termin]` |
| `Kalendarz[Data]` | `Limity[miesiac]` |
| `Kalendarz[Data]` | `Oszczednosci[miesiac]` |
| `Kalendarz[Data]` | `RuchyOszczednosci[data]` |
| `Kalendarz[Data]` | `Vat[okres]` |
| `Kalendarz[Data]` | `KartyKredytowe[termin]` |
| `Kalendarz[Data]` | `Podatki[miesiac]` |
| `Kalendarz[Data]` | `PojazdyKoszty[data_operacji]` |
| `Kalendarz[Data]` | `PojazdyPrzebiegi[miesiac]` |
| `Kategorie[kategoria_id]` | `Operacje[kategoria_id]` |
| `Kategorie[kategoria_id]` | `Plan[kategoria_id]` |
| `Kategorie[kategoria_id]` | `Limity[kategoria_id]` |
| `Kategorie[kategoria_id]` | `Zobowiazania[kategoria_id]` |
| `Kategorie[kategoria_id]` | `PojazdyKoszty[kategoria_id]` |
| `Osoby[osoba_id]` | `Operacje[osoba_id]` |
| `Osoby[osoba_id]` | `Plan[osoba_id]` |
| `Osoby[osoba_id]` | `Zobowiazania[osoba_id]` |
| `Osoby[osoba_id]` | `Podatki[osoba_id]` |
| `Osoby[osoba_id]` | `PojazdyKoszty[osoba_id]` |
| `Osoby[osoba_id]` | `Naleznosci[osoba_id]` |
| `Firmy[firma_id]` | `Operacje[firma_id]` |
| `Firmy[firma_id]` | `Plan[firma_id]` |
| `Firmy[firma_id]` | `Zobowiazania[firma_id]` |
| `Firmy[firma_id]` | `Vat[firma_id]` |
| `Obiekty[obiekt_id]` | `Operacje[obiekt_id]` |
| `Obiekty[obiekt_id]` | `Plan[obiekt_id]` |
| `Obiekty[obiekt_id]` | `Zobowiazania[obiekt_id]` |
| `Obiekty[obiekt_id]` | `PojazdyKoszty[obiekt_id]` |
| `Obiekty[obiekt_id]` | `PojazdyPrzebiegi[obiekt_id]` |
| `Kontrahenci[kontrahent_id]` | `Operacje[kontrahent_id]` |
| `Konta[konto_id]` | `Operacje[konto_id]` |
| `Konta[konto_id]` | `Oszczednosci[konto_id]` |
| `Konta[konto_id]` | `RuchyOszczednosci[konto_id]` |
| `ZrodlaPlatnosci[zrodlo_id]` | `Operacje[zrodlo_id]` |
| `ZrodlaPlatnosci[zrodlo_id]` | `KartyKredytowe[zrodlo_id]` |
| `Wydarzenia[wydarzenie_id]` | `Operacje[wydarzenie_id]` |
| `Nieruchomosci[nieruchomosc_id]` | `NieruchomosciWyceny[nieruchomosc_id]` |
| `Lego[zestaw_id]` | `LegoCeny[zestaw_id]` |

```mermaid
flowchart LR
    KAL[Kalendarz] --> OP[Operacje]
    KAL --> PL[Plan]
    KAL --> LIM[Limity]
    KAL --> OSZ[Oszczednosci / RuchyOszczednosci]
    KAL --> VAT[Vat]
    KAL --> KK[KartyKredytowe]
    KAL --> POD[Podatki]
    KAL --> PK[PojazdyKoszty / PojazdyPrzebiegi]
    KAT[Kategorie] --> OP & PL & LIM & ZOB[Zobowiazania] & PK
    OS[Osoby] --> OP & PL & ZOB & POD & PK & NAL[Naleznosci]
    FI[Firmy] --> OP & PL & ZOB & VAT
    OB[Obiekty] --> OP & PL & ZOB & PK
    KO[Konta] --> OP & OSZ
    ZP[ZrodlaPlatnosci] --> OP & KK
    KON[Kontrahenci] --> OP
    WY[Wydarzenia] --> OP
    NR[Nieruchomosci] --> NRW[NieruchomosciWyceny]
    LG[Lego] --> LGC[LegoCeny]
```

## Miary (`miary.dax`)

| Grupa | Przykłady |
|---|---|
| Przychody, wydatki, wynik | `Przychody`, `Wydatki`, `Wynik`, `Stopa oszczędności %`, `Wydatki firmowe`, `Udział w wydatkach %` |
| Analiza w czasie | `Wydatki YTD`, `Wydatki QTD`, `Wydatki zmiana m/m %`, `Wydatki zmiana r/r %`, `Wydatki średnio z 3 miesięcy`, `Wydatki z 12 miesięcy` |
| Plan | `Plan wydatki`, `Plan przychody`, `Wynik prognozowany`, `Zaległe płatności`, `Wykonanie planu wydatków %` |
| Budżet | `Limit`, `Wykonanie limitu %`, `Pozostało z limitu`, `Wykonanie limitu YTD %` |
| Oszczędności | `Saldo oszczędności` (wartość stanu — ostatni miesiąc okresu), `Odłożone`, `Odsetki` |
| VAT, karty | `VAT do zapłaty`, `VAT niezapłacony`, `Karty do spłaty`, `Karty po terminie` |
| Podatki JDG | `Przychód JDG`, `Koszty JDG`, `Dochód JDG`, `ZUS społeczny`, `Składka zdrowotna`, `Zaliczki PIT` |
| Pojazdy | `Koszty pojazdów`, `Paliwo`, `Przejechane km`, `Koszt na km`, `Paliwo na 100 km` |
| Majątek | `Wartość nieruchomości`, `Kredyty na nieruchomościach`, `Wartość kolekcji`, `Zadłużenie`, `Majątek netto` |

## Uwagi do modelu

- **Porównanie z rokiem wcześniej** pokazuje się tylko wtedy, gdy baza obejmuje cały tamten okres (miara
  `Początek danych`) — baza startuje bez historii, więc pierwszy rok nie ma z czym się porównać.
- **Saldo oszczędności** to wartość stanu: miara bierze ostatni miesiąc w wybranym okresie zamiast sumować miesiące.
- **Limity** są ustawiane dla całego gospodarstwa na kategorię główną; `Wykonanie limitu %` liczy wydatki tylko
  w kategoriach, które mają limit.
- **Podatki** łączą się z `Kalendarzem` po miesiącu płatności. Składka zdrowotna zapłacona w styczniu dotyczy
  grudnia poprzedniego roku — do zestawień rocznych używaj kolumny `Podatki[Rok podatkowy]`.
- **Stany na dziś** (`Zobowiazania`, `Nieruchomosci`, `Lego`, `Naleznosci`) nie mają relacji z `Kalendarzem` —
  pokazują bieżący stan niezależnie od wybranego okresu.
- **Data „dziś”** w `Kalendarzu` (kolumny `Do dziś`, `Miesiące od dziś`) liczy się przy odświeżeniu; w usłudze
  Power BI czas lokalny to UTC.
