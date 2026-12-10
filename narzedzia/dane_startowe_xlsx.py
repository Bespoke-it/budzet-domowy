"""Buduje pusty szablon pliku danych startowych dla instalatora budżetu.

    python3 dane_startowe_xlsx.py   → dane_startowe_szablon.xlsx (folder wyjściowy: zmienna środowiskowa WYJSCIE)
    potem: przeliczenie formuł (np. LibreOffice) i styl_tabel.py (przywraca styl tabel po LibreOffice).

Plik zawiera domyślny zestaw kategorii, listy rozwijane, opisy kolumn i arkusz „Sprawdzenie” z kontrolami liczonymi
formułami. Wiersze danych są puste — użytkownik wypełnia je przed instalacją; szary wiersz nad każdą tabelą to
przykład formatu (fikcyjne wartości), którego instalator nie wczytuje.

Każdy arkusz danych: tytuł (w.1), opis (w.2), szary wiersz przykładu (w.3, nie jest wczytywany),
nagłówek tabeli Excela (w.4), dane od w.5. Instalator czyta tabele po nazwach (tOsoby, tFirmy, …).
"""
import os
from datetime import date

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.table import Table, TableStyleInfo

WYJSCIE = os.environ.get("WYJSCIE", ".")
MAX = 304          # ostatni wiersz z listami rozwijanymi i sprawdzeniami (300 wierszy danych)
MAX_KAT = 404      # kategorie: do 400 wierszy

FONT = "Arial"
GRANAT = "1F3A5F"
F_TYTUL = Font(name=FONT, size=14, bold=True, color=GRANAT)
F_OPIS = Font(name=FONT, size=10, color="3D444D")
F_PRZYKLAD = Font(name=FONT, size=10, italic=True, color="7A828B")
F_ZWYKLY = Font(name=FONT, size=10)
F_POGRUB = Font(name=FONT, size=10, bold=True)
TLO_PRZYKLAD = PatternFill("solid", fgColor="EEF0F2")
TLO_UZUPELNIJ = PatternFill("solid", fgColor="FFF2CC")
TLO_OK = PatternFill("solid", fgColor="DCFCE7")
TLO_BLAD = PatternFill("solid", fgColor="FEE2E2")
ZAWIJAJ = Alignment(wrap_text=True, vertical="top")
CIENKA = Side(style="thin", color="DDE1E6")


class Uzupelnij:
    """Komórka do uzupełnienia przed instalacją (żółta, z komentarzem)."""

    def __init__(self, wartosc=None, uwaga=""):
        self.wartosc, self.uwaga = wartosc, uwaga


# --- słowniki kodów (arkusz „Słowniki”) --------------------------------------------
SLOWNIKI = [
    ("TAK/NIE", "lista_taknie", [("TAK", ""), ("NIE", "")]),
    ("Rola w aplikacji", "lista_role", [
        ("ADMIN", "wszystko, także zmiany planu na stałe i korekty"),
        ("EDYCJA", "dodaje, poprawia, zamyka i opłaca VAT"),
        ("DODAWANIE", "dodaje wydatki i przychody, oznacza zapłacone"),
        ("ODCZYT", "tylko podgląd")]),
    ("Zakres", "lista_zakres", [
        ("WSZYSTKIE", "widzi i zapisuje za wszystkich domowników"),
        ("WLASNE", "zapisuje tylko własne wydatki i przychody")]),
    ("Okres VAT", "lista_okres_vat", [("MIESIECZNY", "deklaracja co miesiąc"), ("KWARTALNY", "deklaracja co kwartał")]),
    ("Typ obiektu", "lista_typ_obiektu", [("DOM", "dom, mieszkanie"), ("DZIALKA", "działka"), ("POJAZD", "samochód, motocykl"),
                                          ("INNE", "pozostałe")]),
    ("Typ konta", "lista_typ_konta", [
        ("BIEZACY", "rachunek bankowy (bez salda w aplikacji)"),
        ("GOTOWKA", "portfel (bez salda w aplikacji)"),
        ("OSZCZEDNOSCIOWY", "konto oszczędnościowe — wymaga salda otwarcia"),
        ("ODLOZONA_GOTOWKA", "odłożona gotówka (koperta) — wymaga salda otwarcia")]),
    ("Typ karty", "lista_typ_karty", [
        ("DEBETOWA", "karta do rachunku — wymaga konta"),
        ("KREDYTOWA", "karta kredytowa / odroczona płatność — dzień zamknięcia i dni do spłaty"),
        ("GOTOWKA", "płatność gotówką")]),
    ("Rodzaj", "lista_rodzaj", [("WYDATEK", ""), ("PRZYCHOD", "")]),
    ("Typ pozycji planu", "lista_typ_planu", [
        ("OPLATA", "stała opłata (czynsz, media, ZUS)"), ("SUBSKRYPCJA", "abonament, subskrypcja"),
        ("PRZYCHOD", "stały wpływ (faktura, świadczenie)"), ("RATY", "zakup na raty"),
        ("LEASING", "leasing (zawsze firmowy)"), ("KREDYT", "kredyt")]),
    ("Stawka VAT", "lista_stawka", [(23, ""), (8, ""), (5, ""), (0, "")]),
    ("Odliczenie VAT %", "lista_odliczenie", [(100, "pełne"), (50, "auto używane też prywatnie"), (0, "bez odliczenia")]),
    ("Co ile miesięcy", "lista_cykl", [(1, "co miesiąc"), (2, "co 2 miesiące"), (3, "co kwartał"), (6, "co pół roku"),
                                       (12, "raz w roku")]),
]


# --- domyślny zestaw kategorii (szablon dla nowego budżetu) --------------------------
KATEGORIE = [
    ("WYDATEK", "Jedzenie", ["zakupy spożywcze", "jedzenie na mieście"]),
    ("WYDATEK", "Dom i mieszkanie", ["czynsz", "prąd", "gaz", "woda i ścieki", "wywóz śmieci", "internet",
                                     "ubezpieczenie nieruchomości", "podatki i opłaty lokalne",
                                     "chemia i środki czystości", "wyposażenie i AGD", "narzędzia, ogród, remont",
                                     "usługi domowe"]),
    ("WYDATEK", "Pojazdy", ["paliwo", "ładowanie auta elektrycznego", "ubezpieczenie OC/AC", "przegląd techniczny",
                            "części i serwis", "myjnia", "parkingi i opłaty drogowe", "leasing"]),
    ("WYDATEK", "Transport", ["komunikacja miejska", "taksówki i przejazdy"]),
    ("WYDATEK", "Podróże i wakacje", ["noclegi", "bilety", "atrakcje i wycieczki", "jedzenie na wyjeździe"]),
    ("WYDATEK", "Zdrowie i uroda", ["apteka i leki", "lekarze i badania", "abonament medyczny", "drogeria i kosmetyki",
                                    "fryzjer i kosmetyczka"]),
    ("WYDATEK", "Ubrania i obuwie", ["ubrania i obuwie"]),
    ("WYDATEK", "Dzieci", ["artykuły dziecięce", "zabawki", "żłobek i przedszkole", "zajęcia dodatkowe",
                           "opieka i niania", "szkoła i wyprawka", "kieszonkowe"]),
    ("WYDATEK", "Zwierzęta", ["karma", "weterynarz"]),
    ("WYDATEK", "Hobby, sport i rozrywka", ["hobby i kolekcje", "sport", "wyjścia i rozrywka"]),
    ("WYDATEK", "Subskrypcje i łączność", ["telefon", "filmy, muzyka, książki", "gry", "oprogramowanie i AI"]),
    ("WYDATEK", "Edukacja", ["kursy i szkolenia"]),
    ("WYDATEK", "Finanse i opłaty", ["raty kredytów", "opłaty bankowe i prowizje", "kary i opłaty urzędowe",
                                     "ubezpieczenia osobowe"]),
    ("WYDATEK", "Firma (JDG)", ["ZUS społeczny", "składka zdrowotna", "PIT", "sprzęt i usługi firmowe",
                                "księgowość i oprogramowanie"]),
    ("WYDATEK", "Prezenty i rodzina", ["prezenty", "wsparcie rodziny", "darowizny i zbiórki"]),
    ("WYDATEK", "Inne", ["inne"]),
    ("PRZYCHOD", "Wynagrodzenie", ["pensja", "premie i nagrody"]),
    ("PRZYCHOD", "Działalność gospodarcza (JDG)", ["przychód z faktur", "premie"]),
    ("PRZYCHOD", "Działalność dodatkowa", ["zlecenia i umowy o dzieło"]),
    ("PRZYCHOD", "Świadczenia", ["800+", "zasiłek chorobowy", "zasiłek macierzyński", "zasiłek ojcowski", "kosiniakowe"]),
    ("PRZYCHOD", "Inne przychody", ["od rodziny", "zwrot podatku", "sprzedaż rzeczy", "zwroty i rabaty",
                                    "odsetki i inwestycje", "najem"]),
]


def kategorie():
    return [[r, g, p, i, "TAK"] for r, g, pod in KATEGORIE for i, p in enumerate(pod, start=1)]


# Ustawienia: kolejność wierszy = kolejność w arkuszu (instalator czyta po nazwie z kolumny A)
USTAWIENIA = ["Data startu budżetu", "Start bazy", "Terminy do", "Miesiące terminów do przodu", "Baza testowa", "Nazwa budżetu"]
USTAWIENIA_DATY = {"Data startu budżetu", "Start bazy", "Terminy do"}


def ustawienia(start=None, start_bazy=None, terminy_do=None, testowa=False):
    return [["Data startu budżetu", start], ["Start bazy", start_bazy], ["Terminy do", terminy_do],
            ["Miesiące terminów do przodu", 13], ["Baza testowa", "TAK" if testowa else "NIE"],
            ["Nazwa budżetu", "Budżet domowy"]]


# --- przykładowe wiersze (szare, nad tabelą, nie są wczytywane; wartości fikcyjne) -------
PRZYKLADY = {
    "Ustawienia": ["Data startu budżetu", date(2027, 1, 1), "pierwszy dzień miesiąca, od którego liczy się budżet"],
    "Osoby": ["Anna", "TAK", "anna", "ADMIN", "WSZYSTKIE", "min. 8 znaków", "domownik"],
    "Firmy": ["Studio Anna", "Anna", "1234567890", "TAK", "MIESIECZNY"],
    "Obiekty": ["Samochód", "POJAZD", "Studio Anna", 50, "WX1234A"],
    "Konta": ["Konto Anna", "BIEZACY", "Bank", "Anna", None, None, None],
    "Karty": ["Anna", "Karta kredytowa", "KREDYTOWA", "Konto Anna", 10, 25, 5000, "NIE", 2],
    "Kategorie": ["WYDATEK", "Jedzenie", "zakupy spożywcze", 1, "TAK"],
    "Kontrahenci": ["Sklep", None, "Jedzenie", "zakupy spożywcze"],
    "Plan": ["Czynsz", "OPLATA", "Anna", "Dom i mieszkanie", "czynsz", "Mieszkanie", None, 650, None, None, "NIE", 1,
             date(2027, 1, 10), None, None, None, "Karta debetowa", None, None, None, None],
    "Limity": ["Jedzenie", None, 2500, date(2027, 1, 1), None],
}

# --- arkusze: kolumny (nagłówek, szerokość, format, lista, opis) ----------------------
D = "dd.mm.yyyy"
ZL = "#,##0.00"
ARKUSZE = [
    dict(nazwa="Ustawienia", tabela="tUstawienia",
         tytul="Ustawienia budżetu",
         opis="Wartości ogólne. Data startu: od tego miesiąca liczą się salda otwarcia kont, budżet i plan.",
         kolumny=[("Ustawienie", 30, None, None, "Nazwa ustawienia — nie zmieniaj."),
                  ("Wartość", 22, None, None, "Wpisz wartość."),
                  ("Opis", 70, None, None, "")]),
    dict(nazwa="Osoby", tabela="tOsoby",
         tytul="Osoby — domownicy i loginy do aplikacji",
         opis="Każdy domownik osobno (także dzieci, bez loginu). Login, rola i hasło tylko dla osób, które logują się "
              "do aplikacji. Hasło: min. 8 znaków; puste = instalator nada je sam i pokaże raz. Po udanej instalacji "
              "instalator czyści kolumnę haseł w tym pliku.",
         kolumny=[("Imię*", 16, None, None, "Imię domownika — tak będzie widoczne w aplikacji. Musi być unikalne."),
                  ("Aktywna", 10, None, "lista_taknie", "TAK = domownik; NIE = dawny domownik (historia zostaje)."),
                  ("Login", 14, "@", None, "Login do aplikacji, małymi literami, bez spacji. Puste = bez logowania."),
                  ("Rola", 13, None, "lista_role", "ADMIN / EDYCJA / DODAWANIE / ODCZYT — opis w arkuszu Słowniki."),
                  ("Zakres", 13, None, "lista_zakres", "WSZYSTKIE = za wszystkich domowników; WLASNE = tylko własne."),
                  ("Hasło do aplikacji", 20, "@", None, "Min. 8 znaków. Puste = instalator nada hasło i pokaże je raz."),
                  ("Uwagi", 28, None, None, "Dowolny opis — nie trafia do bazy.")]),
    dict(nazwa="Firmy", tabela="tFirmy",
         tytul="Firmy (JDG) — rozliczenie VAT",
         opis="Działalności domowników. Każda firma ma osobne rozliczenie VAT w Przeglądzie.",
         kolumny=[("Nazwa*", 22, None, None, "Nazwa firmy, unikalna."),
                  ("Właściciel*", 14, None, "lista_osoby", "Osoba z arkusza Osoby."),
                  ("NIP", 14, "@", None, "10 cyfr bez kresek. Można uzupełnić później."),
                  ("Podatnik VAT", 13, None, "lista_taknie", "TAK = czynny podatnik VAT."),
                  ("Okres VAT", 14, None, "lista_okres_vat", "MIESIECZNY albo KWARTALNY.")]),
    dict(nazwa="Obiekty", tabela="tObiekty",
         tytul="Obiekty — czego dotyczą wydatki",
         opis="Domy, działki, pojazdy. Obiekt przypisany do firmy sam podpowiada w Dodaj wydatek firmowy z podanym odliczeniem VAT.",
         kolumny=[("Nazwa*", 20, None, None, "Nazwa obiektu, unikalna."),
                  ("Typ*", 12, None, "lista_typ_obiektu", "DOM / DZIALKA / POJAZD / INNE."),
                  ("Firma", 18, None, "lista_firmy", "Tylko gdy koszty obiektu idą do firmy."),
                  ("Odliczenie VAT %", 16, None, "lista_odliczenie", "100 / 50 / 0 — tylko przy obiekcie firmowym."),
                  ("Nr rejestracyjny", 16, "@", None, "Tylko pojazd: numer jak w systemie księgowym — import kosztów "
                   "rozpozna po nim pojazd i odliczenie VAT (50% / 100%). Można dopisać później w aplikacji.")]),
    dict(nazwa="Konta", tabela="tKonta",
         tytul="Konta — rachunki, gotówka, oszczędności",
         opis="Rachunki bieżące i gotówka nie mają salda w aplikacji. Konta oszczędnościowe i odłożona gotówka wymagają "
              "salda otwarcia na dzień startu budżetu.",
         kolumny=[("Nazwa*", 20, None, None, "Nazwa konta, unikalna."),
                  ("Typ*", 18, None, "lista_typ_konta", "BIEZACY / GOTOWKA / OSZCZEDNOSCIOWY / ODLOZONA_GOTOWKA."),
                  ("Bank", 12, None, None, "Opcjonalnie."),
                  ("Właściciel", 13, None, "lista_osoby", "Osoba; puste = wspólne."),
                  ("Firma", 16, None, "lista_firmy", "Tylko rachunek firmowy."),
                  ("Saldo otwarcia", 15, ZL, None, "Tylko oszczędnościowe i odłożona gotówka: stan na dzień startu."),
                  ("Data otwarcia", 14, D, None, "Puste = start bazy (arkusz Ustawienia).")]),
    dict(nazwa="Karty", tabela="tKarty",
         tytul="Karty i gotówka — czym kto płaci",
         opis="Źródła płatności każdej osoby. Karta kredytowa: dzień zamknięcia cyklu i liczba dni na spłatę — z nich "
              "aplikacja liczy termin spłaty. Jedno źródło na osobę jako domyślne.",
         kolumny=[("Osoba*", 13, None, "lista_osoby", "Kto płaci."),
                  ("Nazwa*", 18, None, None, "Nazwa karty — unikalna w obrębie osoby."),
                  ("Typ*", 13, None, "lista_typ_karty", "DEBETOWA / KREDYTOWA / GOTOWKA."),
                  ("Konto", 18, None, "lista_konta", "Konto, z którego schodzą pieniądze (debetowa: wymagane)."),
                  ("Dzień zamknięcia", 11, "0", None, "Kredytowa: dzień miesiąca zamknięcia cyklu (1–31)."),
                  ("Dni do spłaty", 11, "0", None, "Kredytowa: ile dni po zamknięciu jest termin spłaty (1–60)."),
                  ("Limit", 12, ZL, None, "Kredytowa: limit (opcjonalnie)."),
                  ("Domyślna", 10, None, "lista_taknie", "TAK = podpowiadana w Dodaj (jedna na osobę)."),
                  ("Kolejność", 10, "0", None, "Kolejność na liście w Dodaj.")]),
    dict(nazwa="Kategorie", tabela="tKategorie",
         tytul="Kategorie — główne i podkategorie",
         opis="Każdy wiersz to podkategoria w kategorii głównej. Kolejność kategorii głównych = kolejność pierwszego wystąpienia. "
              "Domyślny zestaw można zmieniać: dopisać, przemianować, wyłączyć (Aktywna = NIE). Po instalacji kategorie "
              "zmienisz też w aplikacji (Kategorie, rola ADMIN).",
         kolumny=[("Rodzaj*", 11, None, "lista_rodzaj", "WYDATEK albo PRZYCHOD."),
                  ("Kategoria główna*", 28, None, None, "Np. Jedzenie."),
                  ("Podkategoria*", 30, None, None, "Np. zakupy spożywcze."),
                  ("Kolejność", 10, "0", None, "Kolejność w kategorii głównej."),
                  ("Aktywna", 10, None, "lista_taknie", "NIE = niewidoczna w Dodaj.")]),
    dict(nazwa="Kontrahenci", tabela="tKontrahenci",
         tytul="Kontrahenci — komu płacisz albo od kogo dostajesz",
         opis="Opcjonalnie. Domyślna kategoria podpowiada się w Dodaj po wybraniu kontrahenta.",
         kolumny=[("Nazwa*", 22, None, None, "Nazwa, unikalna."),
                  ("NIP", 14, "@", None, "Opcjonalnie, 10 cyfr."),
                  ("Kategoria główna", 26, None, "lista_glowne", "Domyślna kategoria (opcjonalnie)."),
                  ("Podkategoria", 26, None, "lista_pod", "Domyślna podkategoria (razem z główną).")]),
    dict(nazwa="Plan", tabela="tPlan",
         tytul="Plan — stałe opłaty, wpływy, raty, leasing, kredyt",
         opis="Pozycje, które aplikacja pokazuje w Stałych i Ratach. Kwota: prywatne = brutto, firmowe = netto (VAT dolicza baza). "
              "Raty: liczba rat i numer pierwszej raty od dnia startu. Szacunkowe (TAK) przy kliknięciu pytają o kwotę. "
              "Leasing z wykupem: wpisz liczbę rat łącznie z wykupem (wykup to ostatnia rata) oraz kolumny „Wykup netto” "
              "i „Data wykupu” na końcu tabeli.",
         kolumny=[("Nazwa*", 26, None, None, "Np. Czynsz mieszkania."),
                  ("Typ*", 15, None, "lista_typ_planu", "OPLATA / SUBSKRYPCJA / PRZYCHOD / RATY / LEASING / KREDYT."),
                  ("Osoba*", 11, None, "lista_osoby", "Kto płaci albo czyj wpływ."),
                  ("Kategoria główna*", 28, None, "lista_glowne", "Z arkusza Kategorie."),
                  ("Podkategoria*", 26, None, "lista_pod", "Z arkusza Kategorie, z tej kategorii głównej."),
                  ("Obiekt", 15, None, "lista_obiekty", "Opcjonalnie."),
                  ("Firma", 14, None, "lista_firmy", "Wypełnione = pozycja firmowa (kwota netto)."),
                  ("Kwota*", 12, ZL, None, "Prywatne: brutto. Firmowe: netto."),
                  ("Stawka VAT", 10, "0", "lista_stawka", "Firmowe: 23 / 8 / 5 / 0 (puste = 23)."),
                  ("Odliczenie VAT %", 12, "0", "lista_odliczenie", "Firmowy wydatek: 100 / 50 / 0 (puste = jak w obiekcie, bez obiektu 100)."),
                  ("Szacunkowa", 11, None, "lista_taknie", "TAK = kwota przybliżona, przy zapłacie pyta o kwotę."),
                  ("Co ile miesięcy*", 11, "0", "lista_cykl", "1 / 2 / 3 / 6 / 12."),
                  ("Pierwsza płatność*", 13, D, None, "Data pierwszego terminu; dzień miesiąca = dzień płatności."),
                  ("Koniec", 12, D, None, "Ostatni termin (opcjonalnie)."),
                  ("Liczba rat", 10, "0", None, "Raty, leasing, kredyt: wszystkie raty umowy (leasing z wykupem: łącznie z wykupem)."),
                  ("Nr pierwszej raty", 11, "0", None, "Numer raty płaconej w pierwszym terminie (puste = 1)."),
                  ("Karta", 17, None, "lista_karty", "Wydatek: czym płaci osoba (z arkusza Karty). Puste = domyślna."),
                  ("Konto wpływu", 17, None, "lista_konta", "Wpływ: na które konto (puste = rachunek osoby)."),
                  ("Dla kogo", 11, None, "lista_osoby", "Opcjonalnie: kogo dotyczy (np. świadczenie na dziecko)."),
                  ("Wykup netto", 13, ZL, None, "Tylko leasing z liczbą rat: kwota wykupu netto — jest ostatnią ratą umowy (jej numer = liczba rat)."),
                  ("Data wykupu", 13, D, None, "Termin wykupu. Puste = zwykły dzień płatności w miesiącu ostatniej raty.")]),
    dict(nazwa="Limity", tabela="tLimity",
         tytul="Limity budżetu — ile miesięcznie na kategorię",
         opis="Opcjonalnie. Limit na kategorię główną (albo podkategorię — liczy się do głównej). Widoczne w Przeglądzie "
              "jako „wydane / limit”. Puste „Do miesiąca” = 12 miesięcy od „Od miesiąca”.",
         kolumny=[("Kategoria główna*", 26, None, "lista_glowne", "Kategoria wydatków."),
                  ("Podkategoria", 26, None, "lista_pod", "Opcjonalnie."),
                  ("Kwota na miesiąc*", 15, ZL, None, "Limit miesięczny."),
                  ("Od miesiąca*", 13, "mm.yyyy", None, "Pierwszy miesiąc (dowolny dzień tego miesiąca)."),
                  ("Do miesiąca", 13, "mm.yyyy", None, "Ostatni miesiąc (opcjonalnie).")]),
]
LISTY_ODWOLANIA = {   # listy z innych arkuszy (zakresy z pustymi na końcu — Excel je pomija w wyborze)
    "lista_osoby": f"'Osoby'!$A$5:$A${MAX}",
    "lista_firmy": f"'Firmy'!$A$5:$A${MAX}",
    "lista_obiekty": f"'Obiekty'!$A$5:$A${MAX}",
    "lista_konta": f"'Konta'!$A$5:$A${MAX}",
    "lista_karty": f"'Karty'!$B$5:$B${MAX}",
    "lista_pod": f"'Kategorie'!$C$5:$C${MAX_KAT}",
    "lista_glowne": "'Słowniki'!$L$2:$L$151",
}
OPISY_USTAWIEN = {
    "Data startu budżetu": "Pierwszy dzień miesiąca, od którego liczy się budżet (produkcja). Daty w arkuszu Plan są wpisane od tego dnia.",
    "Start bazy": "Opcjonalnie: pierwszy dzień bazy wcześniejszy niż data startu budżetu (rozruch przed pełnym rokiem albo "
                  "baza testowa). Stałe pozycje i raty trwające w dniu startu budżetu zaczną się od tej daty (raty z "
                  "odpowiednio mniejszym numerem); salda otwarcia kont to stan na początek tego dnia. Puste = data startu budżetu.",
    "Terminy do": "Opcjonalnie: do kiedy założyć terminy planu. Puste = tyle miesięcy do przodu, ile niżej.",
    "Miesiące terminów do przodu": "Ile miesięcy do przodu zadanie nocne trzyma terminy planu (zwykle 13).",
    "Baza testowa": "TAK = w aplikacji pasek „baza testowa” i domyślnie bieżący miesiąc; NIE = produkcja.",
    "Nazwa budżetu": "Nazwa widoczna w aplikacji.",
}


def zapisz_komorke(c, wartosc, format_=None, przyklad=False):
    if isinstance(wartosc, Uzupelnij):
        c.value = wartosc.wartosc
        c.fill = TLO_UZUPELNIJ
        c.comment = Comment(wartosc.uwaga, "Budżet")
        c.comment.width, c.comment.height = 320, 110
    else:
        c.value = wartosc
    c.font = F_PRZYKLAD if przyklad else F_ZWYKLY
    if przyklad:
        c.fill = TLO_PRZYKLAD
    if format_:
        c.number_format = format_


def arkusz_danych(wb, spec, dane, przyklad):
    ws = wb.create_sheet(spec["nazwa"])
    kol = spec["kolumny"]
    n = len(kol)
    ost = get_column_letter(n)
    ws["A1"] = spec["tytul"]; ws["A1"].font = F_TYTUL
    ws["A2"] = spec["opis"] + "  Kolumny z * są wymagane. Szary wiersz to przykład — nie jest wczytywany."
    ws["A2"].font = F_OPIS; ws["A2"].alignment = ZAWIJAJ
    ws.merge_cells(f"A2:{ost}2")
    ws.row_dimensions[2].height = 15 * max(2, min(5, len(spec["opis"]) // 110 + 2))
    for i, (naglowek, szer, fmt, lista, opis) in enumerate(kol, start=1):
        ws.column_dimensions[get_column_letter(i)].width = szer
        h = ws.cell(row=4, column=i, value=naglowek)
        h.font = Font(name=FONT, size=10, bold=True, color="FFFFFF")
        h.fill = PatternFill("solid", fgColor=GRANAT)   # jawnie: LibreOffice i Numbers nie pokazują stylu tabeli
        h.alignment = Alignment(wrap_text=True, vertical="center")
        if opis:
            h.comment = Comment(opis, "Budżet"); h.comment.width, h.comment.height = 300, 90
        zapisz_komorke(ws.cell(row=3, column=i), przyklad[i - 1] if przyklad and i <= len(przyklad) else None, fmt, przyklad=True)
    ws.row_dimensions[4].height = 30
    wiersze = dane or [[None] * n]
    for r, w in enumerate(wiersze, start=5):
        for i in range(1, n + 1):
            zapisz_komorke(ws.cell(row=r, column=i), w[i - 1] if i <= len(w) else None, kol[i - 1][2])
    for r in range(5 + len(wiersze), MAX + 1):     # formaty także pod tabelą — dopisywane wiersze
        for i, k in enumerate(kol, start=1):
            if k[2]:
                ws.cell(row=r, column=i).number_format = k[2]
    ostatni = 4 + len(wiersze)
    t = Table(displayName=spec["tabela"], ref=f"A4:{ost}{ostatni}")
    t.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    ws.add_table(t)
    # listy rozwijane (do wiersza MAX, żeby obejmowały dopisane wiersze)
    for i, k in enumerate(kol, start=1):
        if not k[3]:
            continue
        kod = k[3] in {s[1] for s in SLOWNIKI}
        dv = DataValidation(type="list", formula1=f"={k[3]}", allow_blank=True,
                            showErrorMessage=True, errorStyle="stop" if kod else "warning",
                            errorTitle="Spoza listy",
                            error=("Wybierz wartość z listy." if kod else
                                   "Tej nazwy nie ma w arkuszu źródłowym. Dopisz ją tam albo popraw."))
        dv.add(f"{get_column_letter(i)}5:{get_column_letter(i)}{MAX if spec['nazwa'] != 'Kategorie' else MAX_KAT}")
        ws.add_data_validation(dv)
    ws.freeze_panes = "A5"
    ws.sheet_view.zoomScale = 110
    wydruk(ws)
    return ws


def wydruk(ws):
    """Wydruk: poziomo, cała szerokość na stronie."""
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0


def arkusz_slownikow(wb):
    ws = wb.create_sheet("Słowniki")
    ws["A1"] = "Słowniki — dozwolone wartości list rozwijanych"; ws["A1"].font = F_TYTUL
    ws["L1"] = "Kategorie główne (z arkusza Kategorie, liczone)"; ws["L1"].font = F_POGRUB
    kolumna = 1
    for tytul, nazwa, wartosci in SLOWNIKI:
        lit = get_column_letter(kolumna)
        wiersz0 = 3 + sum(len(s[2]) + 3 for s in SLOWNIKI[:SLOWNIKI.index((tytul, nazwa, wartosci))])
        ws.cell(row=wiersz0, column=kolumna, value=tytul).font = F_POGRUB
        for j, (wart, opis) in enumerate(wartosci, start=1):
            ws.cell(row=wiersz0 + j, column=kolumna, value=wart).font = F_ZWYKLY
            ws.cell(row=wiersz0 + j, column=kolumna + 1, value=opis).font = F_OPIS
        zakres = f"'Słowniki'!${lit}${wiersz0 + 1}:${lit}${wiersz0 + len(wartosci)}"
        wb.defined_names[nazwa] = DefinedName(nazwa, attr_text=zakres)
    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 62
    ws.column_dimensions["L"].width = 34
    # unikalne kategorie główne: kolumna pomocnicza H w arkuszu Kategorie numeruje pierwsze wystąpienia
    for n in range(1, 151):
        c = ws.cell(row=n + 1, column=12,
                    value=f'=IFERROR(INDEX(Kategorie!$B$5:$B${MAX_KAT},MATCH({n},Kategorie!$H$5:$H${MAX_KAT},0)),"")')
        c.font = F_ZWYKLY
    for nazwa, zakres in LISTY_ODWOLANIA.items():
        wb.defined_names[nazwa] = DefinedName(nazwa, attr_text=zakres)
    return ws


def pomocnicza_kategorii(ws):
    ws["H4"] = "nr głównej (pomocnicza)"; ws["H4"].font = F_OPIS
    for r in range(5, MAX_KAT + 1):
        ws.cell(row=r, column=8, value=f'=IF(B{r}="","",IF(COUNTIF($B$5:B{r},B{r})=1,MAX($H$4:H{r - 1})+1,""))').font = F_OPIS
    ws.column_dimensions["H"].hidden = True


def arkusz_sprawdzenia(wb):
    ws = wb.create_sheet("Sprawdzenie", 1)
    ws["A1"] = "Sprawdzenie przed instalacją"; ws["A1"].font = F_TYTUL
    ws["A2"] = ("Liczby problemów liczone na bieżąco. Wszystko na zielono = plik gotowy. Instalator sprawdza to samo "
                "(i więcej) i przed zapisem do bazy podaje arkusz i wiersz.")
    ws["A2"].font = F_OPIS; ws["A2"].alignment = ZAWIJAJ; ws.merge_cells("A2:C2"); ws.row_dimensions[2].height = 30
    R = MAX
    O = f"Osoby!$A$5:$A${R}"
    K = f"Kategorie!$B$5:$B${MAX_KAT}", f"Kategorie!$C$5:$C${MAX_KAT}"

    def spoza(kolumna, lista):
        return f'SUMPRODUCT(({kolumna}<>"")*(COUNTIF({lista},{kolumna})=0))'

    def r_(ark, lit):
        return f"{ark}!${lit}$5:${lit}${R}"

    def ust(nazwa):   # wartość ustawienia po nazwie z kolumny A (kolejność wierszy dowolna)
        return f'INDEX(Ustawienia!$B$5:$B$30,MATCH("{nazwa}",Ustawienia!$A$5:$A$30,0))'

    start, start_bazy, terminy = ust("Data startu budżetu"), ust("Start bazy"), ust("Terminy do")
    kontrole = [
        ("Ustawienia", "Data startu budżetu: brak albo nie 1. dzień miesiąca",
         f'IFERROR(IF(OR({start}="",DAY({start})<>1),1,0),1)'),
        ("Ustawienia", "Start bazy: nie 1. dzień miesiąca albo później niż data startu",
         f'IFERROR(IF({start_bazy}="",0,IF(OR(DAY({start_bazy})<>1,{start_bazy}>{start}),1,0)),1)'),
        ("Ustawienia", "Terminy do: wcześniej niż data startu",
         f'IFERROR(IF({terminy}="",0,IF({terminy}<{start},1,0)),1)'),
        ("Osoby", "Powtórzone imiona", f'SUMPRODUCT(({O}<>"")*(COUNTIF({O},{O})>1))'),
        ("Osoby", "Brak osoby z rolą ADMIN", f'IF(COUNTIF({r_("Osoby", "D")},"ADMIN")>=1,0,1)'),
        ("Osoby", "Login bez roli albo rola bez loginu",
         f'COUNTIFS({r_("Osoby", "C")},"<>",{r_("Osoby", "D")},"")+COUNTIFS({r_("Osoby", "D")},"<>",{r_("Osoby", "C")},"")'),
        ("Osoby", "Powtórzone loginy", f'SUMPRODUCT(({r_("Osoby", "C")}<>"")*(COUNTIF({r_("Osoby", "C")},{r_("Osoby", "C")})>1))'),
        ("Osoby", "Hasło krótsze niż 8 znaków", f'SUMPRODUCT((LEN({r_("Osoby", "F")})>0)*(LEN({r_("Osoby", "F")})<8))'),
        ("Osoby", "Hasło bez loginu", f'COUNTIFS({r_("Osoby", "F")},"<>",{r_("Osoby", "C")},"")'),
        ("Firmy", "Właściciel spoza arkusza Osoby", spoza(r_("Firmy", "B"), O)),
        ("Firmy", "NIP nie ma 10 znaków", f'SUMPRODUCT(({r_("Firmy", "C")}<>"")*(LEN({r_("Firmy", "C")})<>10))'),
        ("Obiekty", "Firma spoza arkusza Firmy", spoza(r_("Obiekty", "C"), r_("Firmy", "A"))),
        ("Obiekty", "Odliczenie VAT bez firmy", f'COUNTIFS({r_("Obiekty", "D")},"<>",{r_("Obiekty", "C")},"")'),
        ("Obiekty", "Nr rejestracyjny przy obiekcie innym niż pojazd",
         f'COUNTIFS({r_("Obiekty", "E")},"<>",{r_("Obiekty", "B")},"<>POJAZD")'),
        ("Konta", "Właściciel spoza arkusza Osoby", spoza(r_("Konta", "D"), O)),
        ("Konta", "Firma spoza arkusza Firmy", spoza(r_("Konta", "E"), r_("Firmy", "A"))),
        ("Konta", "Oszczędnościowe / odłożona gotówka bez salda otwarcia",
         f'COUNTIFS({r_("Konta", "B")},"OSZCZEDNOSCIOWY",{r_("Konta", "F")},"")+COUNTIFS({r_("Konta", "B")},"ODLOZONA_GOTOWKA",{r_("Konta", "F")},"")'),
        ("Konta", "Bieżące / gotówka z saldem (nie wpisuj)",
         f'COUNTIFS({r_("Konta", "B")},"BIEZACY",{r_("Konta", "F")},"<>")+COUNTIFS({r_("Konta", "B")},"GOTOWKA",{r_("Konta", "F")},"<>")'),
        ("Karty", "Osoba spoza arkusza Osoby", spoza(r_("Karty", "A"), O)),
        ("Karty", "Konto spoza arkusza Konta", spoza(r_("Karty", "D"), r_("Konta", "A"))),
        ("Karty", "Debetowa bez konta", f'COUNTIFS({r_("Karty", "C")},"DEBETOWA",{r_("Karty", "D")},"")'),
        ("Karty", "Kredytowa bez dnia zamknięcia lub dni do spłaty",
         f'COUNTIFS({r_("Karty", "C")},"KREDYTOWA",{r_("Karty", "E")},"")+COUNTIFS({r_("Karty", "C")},"KREDYTOWA",{r_("Karty", "F")},"")'),
        ("Karty", "Więcej niż jedna domyślna u osoby",
         f'SUMPRODUCT(({r_("Karty", "H")}="TAK")*(COUNTIFS({r_("Karty", "A")},{r_("Karty", "A")},{r_("Karty", "H")},"TAK")>1))'),
        ("Kategorie", "Powtórzona podkategoria w tej samej kategorii głównej",
         f'SUMPRODUCT(({K[1]}<>"")*(COUNTIFS({K[0]},{K[0]},{K[1]},{K[1]})>1))'),
        ("Kontrahenci", "Kategoria (główna + pod) spoza arkusza Kategorie",
         f'SUMPRODUCT(({r_("Kontrahenci", "D")}<>"")*(COUNTIFS({K[0]},{r_("Kontrahenci", "C")},{K[1]},{r_("Kontrahenci", "D")})=0))'),
        ("Plan", "Brak kwoty albo pierwszej płatności",
         f'COUNTIFS({r_("Plan", "A")},"<>",{r_("Plan", "H")},"")+COUNTIFS({r_("Plan", "A")},"<>",{r_("Plan", "M")},"")'),
        ("Plan", "Osoba spoza arkusza Osoby", spoza(r_("Plan", "C"), O)),
        ("Plan", "Kategoria (główna + pod) spoza arkusza Kategorie",
         f'SUMPRODUCT(({r_("Plan", "A")}<>"")*(COUNTIFS({K[0]},{r_("Plan", "D")},{K[1]},{r_("Plan", "E")})=0))'),
        ("Plan", "Obiekt spoza arkusza Obiekty", spoza(r_("Plan", "F"), r_("Obiekty", "A"))),
        ("Plan", "Firma spoza arkusza Firmy", spoza(r_("Plan", "G"), r_("Firmy", "A"))),
        ("Plan", "Raty, leasing lub kredyt bez liczby rat",
         "+".join(f'COUNTIFS({r_("Plan", "B")},"{t}",{r_("Plan", "O")},"")' for t in ("RATY", "LEASING", "KREDYT"))),
        ("Plan", "Leasing bez firmy", f'COUNTIFS({r_("Plan", "B")},"LEASING",{r_("Plan", "G")},"")'),
        ("Plan", "Karta, której ta osoba nie ma (arkusz Karty)",
         f'SUMPRODUCT(({r_("Plan", "Q")}<>"")*(COUNTIFS({r_("Karty", "A")},{r_("Plan", "C")},{r_("Karty", "B")},{r_("Plan", "Q")})=0))'),
        ("Plan", "Konto wpływu spoza arkusza Konta", spoza(r_("Plan", "R"), r_("Konta", "A"))),
        ("Plan", "Wykup poza leasingiem z liczbą rat albo data wykupu bez kwoty",
         f'SUMPRODUCT(({r_("Plan", "T")}<>"")*(({r_("Plan", "B")}<>"LEASING")+({r_("Plan", "O")}="")>0))'
         f'+COUNTIFS({r_("Plan", "U")},"<>",{r_("Plan", "T")},"")'),
        ("Limity", "Kategoria główna spoza arkusza Kategorie", spoza(r_("Limity", "A"), K[0])),
    ]
    for i, h in enumerate(("Arkusz", "Co sprawdzam", "Problemów"), start=1):
        c = ws.cell(row=4, column=i, value=h)
        c.font = Font(name=FONT, size=10, bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=GRANAT)
    for r, (ark, opis, wzor) in enumerate(kontrole, start=5):
        ws.cell(row=r, column=1, value=ark).font = F_ZWYKLY
        ws.cell(row=r, column=2, value=opis).font = F_ZWYKLY
        c = ws.cell(row=r, column=3, value=f"={wzor}"); c.font = F_POGRUB; c.alignment = Alignment(horizontal="center")
        for i in (1, 2, 3):
            ws.cell(row=r, column=i).border = Border(bottom=CIENKA)
    ost = 4 + len(kontrole)
    ws.cell(row=ost + 2, column=2, value="Razem problemów").font = F_POGRUB
    c = ws.cell(row=ost + 2, column=3, value=f"=SUM(C5:C{ost})"); c.font = F_POGRUB; c.alignment = Alignment(horizontal="center")
    ws.cell(row=ost + 3, column=2, value="Stan pliku").font = F_POGRUB
    c = ws.cell(row=ost + 3, column=3, value=f'=IF(C{ost + 2}=0,"gotowy","do poprawy")')
    c.font = F_POGRUB; c.alignment = Alignment(horizontal="center")
    zakres = f"C5:C{ost + 2}"
    ws.conditional_formatting.add(zakres, CellIsRule(operator="equal", formula=["0"], fill=TLO_OK))
    ws.conditional_formatting.add(zakres, CellIsRule(operator="greaterThan", formula=["0"], fill=TLO_BLAD))
    ws.conditional_formatting.add(f"C{ost + 3}", CellIsRule(operator="equal", formula=['"gotowy"'], fill=TLO_OK))
    ws.conditional_formatting.add(f"C{ost + 3}", CellIsRule(operator="equal", formula=['"do poprawy"'], fill=TLO_BLAD))
    ws.column_dimensions["A"].width = 14
    ws.column_dimensions["B"].width = 58
    ws.column_dimensions["C"].width = 14
    ws.freeze_panes = "A5"
    wydruk(ws)
    return ws


def arkusz_instrukcji(wb):
    ws = wb.active
    ws.title = "Instrukcja"
    linie = [
        ("Budżet domowy — dane startowe", F_TYTUL),
        ("Ten plik razem z instalacja.env wystarcza do założenia bazy budżetu jednym poleceniem — na dowolnym SQL Serverze "
         "2017 lub nowszym (Docker, NAS, Windows).", F_OPIS),
        ("", None),
        ("Kolejność wypełniania", F_POGRUB),
        ("1. Ustawienia — data startu budżetu (pierwszy dzień miesiąca); start bazy, gdy baza ma ruszyć wcześniej.", F_ZWYKLY),
        ("2. Osoby — domownicy; login, rola i hasło dla osób, które logują się do aplikacji.", F_ZWYKLY),
        ("3. Firmy — działalności (VAT).", F_ZWYKLY),
        ("4. Obiekty — domy, działki, pojazdy.", F_ZWYKLY),
        ("5. Konta — rachunki, gotówka, oszczędności z saldem otwarcia.", F_ZWYKLY),
        ("6. Karty — czym kto płaci.", F_ZWYKLY),
        ("7. Kategorie — domyślny zestaw, zmień według potrzeb.", F_ZWYKLY),
        ("8. Kontrahenci — opcjonalnie.", F_ZWYKLY),
        ("9. Plan — stałe opłaty, wpływy, raty (daty od dnia startu budżetu).", F_ZWYKLY),
        ("10. Limity — opcjonalnie.", F_ZWYKLY),
        ("11. Sprawdzenie — wszystkie liczby na zielono = plik gotowy.", F_ZWYKLY),
        ("", None),
        ("Daty startu", F_POGRUB),
        ("• Data startu budżetu — od tego miesiąca liczy się budżet; plan wpisujesz od tego dnia.", F_ZWYKLY),
        ("• Pozycje planu z pierwszą płatnością przed startem bazy instalator przesuwa na pierwszy termin od startu "
         "(raty z odpowiednio większym numerem; spłacone i zakończone przed startem pomija).", F_ZWYKLY),
        ("• Start bazy wcześniej niż data startu: stałe pozycje i raty trwające w dniu startu budżetu zaczną się od startu "
         "bazy (raty z odpowiednio mniejszym numerem).", F_ZWYKLY),
        ("• Terminy do — do kiedy założyć terminy; dalej dopisuje je co noc zadanie nocne.", F_ZWYKLY),
        ("• Historii sprzed startu nie wczytujemy (baza zaczyna od zera); porównania z rokiem wcześniejszym działają, "
         "gdy baza ma pełny okres sprzed roku.", F_ZWYKLY),
        ("", None),
        ("Oznaczenia", F_POGRUB),
        ("• Żółta komórka — do uzupełnienia przed instalacją (komentarz mówi co).", F_ZWYKLY),
        ("• Szary wiersz nad tabelą — przykład formatu, instalator go nie wczytuje.", F_ZWYKLY),
        ("• Nagłówek z * — kolumna wymagana. Najedź na nagłówek: opis kolumny.", F_ZWYKLY),
        ("• Listy rozwijane — wartości z arkusza Słowniki albo nazwy z innych arkuszy (osoby, firmy, konta, karty, kategorie).", F_ZWYKLY),
        ("• Nowy wiersz: wpisz pod ostatnim — tabela sama się powiększy.", F_ZWYKLY),
        ("", None),
        ("Zasady", F_POGRUB),
        ("• Nazwy muszą się zgadzać między arkuszami co do litery (np. imię osoby w Osobach i w Planie).", F_ZWYKLY),
        ("• Kwoty: prywatne brutto, firmowe netto — VAT dolicza baza. Daty: dd.mm.rrrr.", F_ZWYKLY),
        ("• Leasing z wykupem: liczba rat obejmuje wykup (jest ostatnią ratą); kwotę netto i datę wykupu wpisz w ostatnich "
         "dwóch kolumnach arkusza Plan.", F_ZWYKLY),
        ("• Hasła do aplikacji: min. 8 znaków; puste = instalator nada hasło i pokaże je raz (istniejące konto zostaje z dotychczasowym).", F_ZWYKLY),
        ("• Po udanej instalacji instalator czyści kolumnę haseł w tym pliku. Pliku z hasłami nie wysyłaj nikomu.", F_ZWYKLY),
        ("• Hasła techniczne bazy (aplikacja, zadanie nocne, raporty, administrator) instalator tworzy sam — nie wpisujesz ich nigdzie.", F_ZWYKLY),
        ("", None),
        ("Instalacja", F_POGRUB),
        ("• python -m instalator sprawdz --plik <plik> — sprawdzenie pliku bez łączenia z bazą.", F_ZWYKLY),
        ("• python -m instalator instaluj — baza, skrypty struktury, dane z pliku, loginy techniczne, konta aplikacji.", F_ZWYKLY),
        ("• python -m instalator sql — tylko pliki .sql do uruchomienia ręcznie (np. w SSMS).", F_ZWYKLY),
    ]
    for r, (tekst, font) in enumerate(linie, start=1):
        c = ws.cell(row=r, column=1, value=tekst or None)
        if font:
            c.font = font
        c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.column_dimensions["A"].width = 110
    ws.sheet_view.showGridLines = False
    wydruk(ws)


def zbuduj(sciezka):
    wb = Workbook()
    arkusz_instrukcji(wb)
    for spec in ARKUSZE:
        nazwa = spec["nazwa"]
        dane = {"Kategorie": kategorie(),
                "Ustawienia": [["Data startu budżetu", Uzupelnij(None, "Pierwszy dzień miesiąca startu budżetu.")]]
                              + ustawienia()[1:]}.get(nazwa, [])
        if nazwa == "Ustawienia":
            dane = [w + [OPISY_USTAWIEN.get(w[0], "")] for w in dane]
        ws = arkusz_danych(wb, spec, dane, PRZYKLADY.get(nazwa))
        if nazwa == "Ustawienia":
            for r in range(5, 5 + len(dane)):
                if ws.cell(row=r, column=1).value in USTAWIENIA_DATY:
                    ws.cell(row=r, column=2).number_format = D
                if ws.cell(row=r, column=1).value == "Baza testowa":
                    dv = DataValidation(type="list", formula1="=lista_taknie", allow_blank=True, showErrorMessage=True,
                                        errorTitle="Spoza listy", error="Wybierz TAK albo NIE.")
                    dv.add(f"B{r}"); ws.add_data_validation(dv)
        if nazwa == "Kategorie":
            pomocnicza_kategorii(ws)
    arkusz_sprawdzenia(wb)
    arkusz_slownikow(wb)
    wb.save(sciezka)


if __name__ == "__main__":
    zbuduj(os.path.join(WYJSCIE, "dane_startowe_szablon.xlsx"))
    print("OK")
