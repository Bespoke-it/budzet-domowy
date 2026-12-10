"""Odczyt i sprawdzenie pliku danych (dane_startowe.xlsx).

Każdy arkusz ma tabelę Excela (tOsoby, tPlan, …): nagłówek w wierszu tabeli, dane pod nim.
Czytane są też wiersze dopisane pod tabelą (LibreOffice i Numbers nie zawsze ją powiększają).
Błędy: lista komunikatów „Arkusz, wiersz N (nazwa): co jest nie tak” — instalator nie zapisuje
niczego do bazy, dopóki lista nie jest pusta.
"""
import datetime as dt
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

ROLE = ("ADMIN", "EDYCJA", "DODAWANIE", "ODCZYT")
ZAKRESY = ("WSZYSTKIE", "WLASNE")
OKRESY_VAT = ("MIESIECZNY", "KWARTALNY")
TYPY_OBIEKTU = ("DOM", "DZIALKA", "POJAZD", "INNE")
TYPY_KONTA = ("BIEZACY", "GOTOWKA", "OSZCZEDNOSCIOWY", "ODLOZONA_GOTOWKA")
TYPY_KARTY = ("DEBETOWA", "KREDYTOWA", "GOTOWKA")
RODZAJE = ("WYDATEK", "PRZYCHOD")
TYPY_PLANU = ("OPLATA", "SUBSKRYPCJA", "PRZYCHOD", "RATY", "LEASING", "KREDYT")
TYPY_RAT = ("RATY", "LEASING", "KREDYT")
STAWKI = (0, 5, 8, 23)
ODLICZENIA = (0, 50, 100)
CYKLE = (1, 2, 3, 6, 12)

# arkusz → (tabela, nagłówki bez gwiazdek, w kolejności kolumn)
ARKUSZE = {
    "Ustawienia": ("tUstawienia", ["Ustawienie", "Wartość", "Opis"]),
    "Osoby": ("tOsoby", ["Imię", "Aktywna", "Login", "Rola", "Zakres", "Hasło do aplikacji", "Uwagi"]),
    "Firmy": ("tFirmy", ["Nazwa", "Właściciel", "NIP", "Podatnik VAT", "Okres VAT"]),
    "Obiekty": ("tObiekty", ["Nazwa", "Typ", "Firma", "Odliczenie VAT %"]),
    "Konta": ("tKonta", ["Nazwa", "Typ", "Bank", "Właściciel", "Firma", "Saldo otwarcia", "Data otwarcia"]),
    "Karty": ("tKarty", ["Osoba", "Nazwa", "Typ", "Konto", "Dzień zamknięcia", "Dni do spłaty", "Limit", "Domyślna",
                         "Kolejność"]),
    "Kategorie": ("tKategorie", ["Rodzaj", "Kategoria główna", "Podkategoria", "Kolejność", "Aktywna"]),
    "Kontrahenci": ("tKontrahenci", ["Nazwa", "NIP", "Kategoria główna", "Podkategoria"]),
    "Plan": ("tPlan", ["Nazwa", "Typ", "Osoba", "Kategoria główna", "Podkategoria", "Obiekt", "Firma", "Kwota",
                       "Stawka VAT", "Odliczenie VAT %", "Szacunkowa", "Co ile miesięcy", "Pierwsza płatność", "Koniec",
                       "Liczba rat", "Nr pierwszej raty", "Karta", "Konto wpływu", "Dla kogo"]),
    "Limity": ("tLimity", ["Kategoria główna", "Podkategoria", "Kwota na miesiąc", "Od miesiąca", "Do miesiąca"]),
}
# kolumny dodane później na końcu tabeli: stare pliki ich nie mają (wtedy puste), nowe mogą je mieć
# (wystarczy początek listy: plik z samym „Nr rejestracyjny” też jest poprawny)
OPCJONALNE = {"Plan": ["Wykup netto", "Data wykupu"], "Obiekty": ["Nr rejestracyjny", "Rodzaj pojazdu", "Licznik"]}
RODZAJE_POJAZDU = ("SAMOCHOD", "MOTOCYKL", "MASZYNA")      # wersja 20 (Pojazdy)
LICZNIKI = ("KM", "MTH", "BRAK")
KOLUMNA_HASEL = ("Osoby", "Hasło do aplikacji")


class BladPliku(Exception):
    pass


# --- dane po sprawdzeniu ---------------------------------------------------------

@dataclass
class Ustawienia:
    data_startu: dt.date
    start_bazy: dt.date | None = None
    terminy_do: dt.date | None = None
    miesiecy: int = 13
    testowa: bool = False
    nazwa: str = "Budżet domowy"

    @property
    def start(self):
        """Pierwszy dzień bazy: start bazy (test) albo data startu budżetu."""
        return self.start_bazy or self.data_startu


@dataclass
class Osoba:
    wiersz: int
    imie: str
    aktywna: bool = True
    login: str | None = None
    rola: str | None = None
    zakres: str = "WSZYSTKIE"
    haslo: str | None = None


@dataclass
class Firma:
    wiersz: int
    nazwa: str
    wlasciciel: str
    nip: str | None
    czy_vat: bool
    okres_vat: str


@dataclass
class Obiekt:
    wiersz: int
    nazwa: str
    typ: str
    firma: str | None
    odliczenie: int | None
    rejestracja: str | None = None        # numer rejestracyjny pojazdu (jak w inFakt; wersja 18)
    rodzaj_pojazdu: str | None = None     # SAMOCHOD / MOTOCYKL / MASZYNA (wersja 20)
    licznik: str | None = None            # KM / MTH / BRAK (wersja 20)


def rodzaj_pojazdu_z_nazwy(nazwa):
    """Bez kolumny „Rodzaj pojazdu”: jak skrypt 20 — nazwa z „motocykl” albo „motor” → MOTOCYKL, reszta SAMOCHOD."""
    return "MOTOCYKL" if re.search(r"motocykl|motor", nazwa or "", re.IGNORECASE) else "SAMOCHOD"


def rejestracja(tekst):
    """Numer rejestracyjny jak w app.fn_Rejestracja: wielkie litery, bez spacji, myślników, kropek, dwukropków."""
    return re.sub(r"[\s\-.:]", "", str(tekst or "")).upper() or None


@dataclass
class Konto:
    wiersz: int
    nazwa: str
    typ: str
    bank: str | None
    wlasciciel: str | None
    firma: str | None
    saldo: Decimal | None
    data_otwarcia: dt.date | None


@dataclass
class Karta:
    wiersz: int
    osoba: str
    nazwa: str
    typ: str
    konto: str | None
    dzien_zamkniecia: int | None
    dni_do_splaty: int | None
    limit: Decimal | None
    domyslna: bool
    kolejnosc: int


@dataclass
class Kategoria:
    wiersz: int
    rodzaj: str
    glowna: str
    pod: str
    kolejnosc: int
    aktywna: bool
    kolejnosc_glownej: int = 0


@dataclass
class Kontrahent:
    wiersz: int
    nazwa: str
    nip: str | None
    glowna: str | None
    pod: str | None


@dataclass
class Pozycja:
    wiersz: int
    nazwa: str
    typ: str
    osoba: str
    glowna: str
    pod: str
    obiekt: str | None
    firma: str | None
    kwota: Decimal
    stawka: int | None
    odliczenie: int | None
    szacunkowa: bool
    co_ile: int
    pierwsza: dt.date
    koniec: dt.date | None
    liczba_rat: int | None
    nr_pierwszej: int
    karta: str | None
    konto: str | None
    dla_kogo: str | None
    wykup_netto: Decimal | None = None     # leasing: wykup jako ostatnia rata (netto) ...
    wykup_data: dt.date | None = None      # ... i jej termin (pusty = zwykły dzień płatności)
    dzien: int = 0                         # dzień płatności = dzień pierwszej płatności z pliku
    pierwsza_w_pliku: dt.date | None = None
    nr_w_pliku: int | None = None

    @property
    def rodzaj(self):
        return "PRZYCHOD" if self.typ == "PRZYCHOD" else "WYDATEK"


@dataclass
class Limit:
    wiersz: int
    glowna: str
    pod: str | None
    kwota: Decimal
    od: dt.date
    do: dt.date


@dataclass
class Dane:
    ustawienia: Ustawienia
    osoby: list = field(default_factory=list)
    firmy: list = field(default_factory=list)
    obiekty: list = field(default_factory=list)
    konta: list = field(default_factory=list)
    karty: list = field(default_factory=list)
    kategorie: list = field(default_factory=list)
    kontrahenci: list = field(default_factory=list)
    plan: list = field(default_factory=list)
    limity: list = field(default_factory=list)
    przesuniete: list = field(default_factory=list)   # (pozycja, opis zmiany) — plan.dopasuj_do_startu
    pominiete: list = field(default_factory=list)     # (pozycja, powód)

    def podsumowanie(self):
        return (f"{len(self.osoby)} os., {len(self.firmy)} firm, {len(self.obiekty)} obiektów, {len(self.konta)} kont, "
                f"{len(self.karty)} kart, {len({(k.rodzaj, k.glowna) for k in self.kategorie})} kategorii głównych / "
                f"{len(self.kategorie)} podkategorii, {len(self.kontrahenci)} kontrahentów, {len(self.plan)} pozycji planu, "
                f"{len(self.limity)} limitów")


# --- odczyt ----------------------------------------------------------------------

def _openpyxl():
    try:
        import openpyxl
    except ImportError as e:   # poza Dockerem: pip install openpyxl
        raise BladPliku("Brak biblioteki openpyxl — zainstaluj: pip install -r requirements.txt") from e
    return openpyxl


def wiersze_arkusza(wb, arkusz):
    """[(nr wiersza Excela, [wartości kolumn tabeli])] bez pustych wierszy."""
    tabela, naglowki = ARKUSZE[arkusz]
    if arkusz not in wb.sheetnames:
        raise BladPliku(f"Brak arkusza „{arkusz}” — plik nie pochodzi z szablonu dane_startowe.xlsx.")
    ws = wb[arkusz]
    t = ws.tables.get(tabela)
    if t is None:
        raise BladPliku(f"Arkusz {arkusz}: brak tabeli {tabela} — nie usuwaj tabeli z arkusza (wstawiaj tylko wiersze).")
    from openpyxl.utils.cell import range_boundaries
    min_kol, min_w, max_kol, _ = range_boundaries(t.ref)
    znalezione = [ws.cell(row=min_w, column=c).value for c in range(min_kol, max_kol + 1)]
    oczyszczone = [re.sub(r"\*$", "", str(n or "")).strip() for n in znalezione]
    if oczyszczone[:len(naglowki)] != naglowki:
        for i, (jest, ma_byc) in enumerate(zip(oczyszczone, naglowki)):
            if jest != ma_byc:
                from openpyxl.utils import get_column_letter
                raise BladPliku(f"Arkusz {arkusz}: kolumna {get_column_letter(min_kol + i)} to „{jest}”, a powinna być "
                                f"„{ma_byc}” — nie przestawiaj ani nie usuwaj kolumn.")
        raise BladPliku(f"Arkusz {arkusz}: brakuje kolumn (powinno być {len(naglowki)}).")
    opcjonalne = OPCJONALNE.get(arkusz, [])
    ile_opcjonalnych = 0              # najdłuższy początek listy opcjonalnych kolumn, który jest w tabeli
    for i, nazwa_kol in enumerate(opcjonalne):
        if len(oczyszczone) > len(naglowki) + i and oczyszczone[len(naglowki) + i] == nazwa_kol:
            ile_opcjonalnych = i + 1
        else:
            break
    szerokosc = len(naglowki) + ile_opcjonalnych
    wynik = []
    for r in range(min_w + 1, ws.max_row + 1):
        wartosci = [ws.cell(row=r, column=c).value for c in range(min_kol, min_kol + szerokosc)]
        if all(v is None or (isinstance(v, str) and not v.strip()) for v in wartosci):
            continue
        wynik.append((r, wartosci + [None] * (len(naglowki) + len(opcjonalne) - len(wartosci))))
    return wynik


class Sprawdzanie:
    """Zbiera błędy; metody t_/d_/n_ zamieniają wartość komórki na typ albo zgłaszają błąd."""

    def __init__(self):
        self.bledy = []

    def blad(self, arkusz, wiersz, tekst, nazwa=None):
        gdzie = f"{arkusz}, wiersz {wiersz}" + (f" ({nazwa})" if nazwa else "")
        self.bledy.append(f"{gdzie}: {tekst}")

    # tekst
    @staticmethod
    def t(v):
        if v is None:
            return None
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        s = str(v).strip()
        return s or None

    def wybor(self, v, dozwolone, ark, w, kol, nazwa=None, domyslnie=None, wymagane=True):
        s = self.t(v)
        if s is None:
            if domyslnie is None and wymagane:
                self.blad(ark, w, f"{kol}: wybierz z listy ({' / '.join(map(str, dozwolone))}).", nazwa)
            return domyslnie
        s = s.upper()
        if s not in dozwolone:
            self.blad(ark, w, f"{kol}: „{s}” spoza listy ({' / '.join(map(str, dozwolone))}).", nazwa)
            return domyslnie
        return s

    def tak_nie(self, v, ark, w, kol, nazwa=None, domyslnie=False):
        s = self.t(v)
        if s is None:
            return domyslnie
        if s.upper() in ("TAK", "T", "1", "TRUE", "PRAWDA"):
            return True
        if s.upper() in ("NIE", "N", "0", "FALSE", "FAŁSZ"):
            return False
        self.blad(ark, w, f"{kol}: wpisz TAK albo NIE (jest „{s}”).", nazwa)
        return domyslnie

    def data(self, v, ark, w, kol, nazwa=None, wymagane=False):
        if v is None or (isinstance(v, str) and not v.strip()):
            if wymagane:
                self.blad(ark, w, f"{kol}: wpisz datę (dd.mm.rrrr).", nazwa)
            return None
        if isinstance(v, dt.datetime):
            return v.date()
        if isinstance(v, dt.date):
            return v
        s = str(v).strip()
        for wzor in ("%d.%m.%Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
            try:
                return dt.datetime.strptime(s, wzor).date()
            except ValueError:
                pass
        self.blad(ark, w, f"{kol}: „{s}” to nie data (dd.mm.rrrr).", nazwa)
        return None

    def liczba(self, v, ark, w, kol, nazwa=None, wymagane=False, calkowita=False, min_=None, max_=None):
        if v is None or (isinstance(v, str) and not v.strip()):
            if wymagane:
                self.blad(ark, w, f"{kol}: wpisz liczbę.", nazwa)
            return None
        try:
            if isinstance(v, (int, float, Decimal)) and not isinstance(v, bool):
                d = Decimal(str(v))
            else:
                d = Decimal(str(v).replace(" ", "").replace(" ", "").replace("zł", "").replace(",", "."))
        except InvalidOperation:
            self.blad(ark, w, f"{kol}: „{v}” to nie liczba.", nazwa)
            return None
        if calkowita:
            if d != d.to_integral_value():
                self.blad(ark, w, f"{kol}: wpisz liczbę całkowitą (jest {v}).", nazwa)
                return None
            d = int(d)
        else:
            d = d.quantize(Decimal("0.01"))
        if (min_ is not None and d < min_) or (max_ is not None and d > max_):
            zakres = f"od {min_}" if max_ is None else (f"do {max_}" if min_ is None else f"{min_}–{max_}")
            self.blad(ark, w, f"{kol}: {v} poza zakresem ({zakres}).", nazwa)
            return None
        return d


def _dlugosc(sp, ark, w, kol, wartosc, maks, nazwa=None):
    if wartosc is not None and len(wartosc) > maks:
        sp.blad(ark, w, f"{kol}: najwyżej {maks} znaków (jest {len(wartosc)}).", nazwa)


def _nip(s, sp, ark, w, nazwa):
    if s is None:
        return None
    cyfry = re.sub(r"[\s-]", "", s)
    if not re.fullmatch(r"\d{10}", cyfry):
        sp.blad(ark, w, f"NIP: 10 cyfr (jest „{s}”).", nazwa)
        return None
    return cyfry


def _pierwszy_dnia(d):
    return d.replace(day=1) if d else None


def _dodaj_miesiace(d, n):
    m = d.month - 1 + n
    return d.replace(year=d.year + m // 12, month=m % 12 + 1, day=1)


class Slownik:
    """Nazwy bez rozróżniania wielkości liter (jak w bazie: Polish_100_CI_AS) → nazwa z arkusza źródłowego."""

    def __init__(self):
        self._d = {}

    def dodaj(self, nazwa):
        if nazwa.casefold() in self._d:
            return False
        self._d[nazwa.casefold()] = nazwa
        return True

    def __contains__(self, nazwa):
        return nazwa is not None and nazwa.casefold() in self._d

    def __getitem__(self, nazwa):
        return self._d[nazwa.casefold()]

    def __len__(self):
        return len(self._d)


def wczytaj(sciezka):
    """Plik → (Dane, [błędy]). BladPliku = pliku nie da się w ogóle czytać (brak arkusza, zła kolumna)."""
    openpyxl = _openpyxl()
    try:
        wb = openpyxl.load_workbook(sciezka, data_only=True)
    except FileNotFoundError as e:
        raise BladPliku(f"Brak pliku {sciezka}.") from e
    except Exception as e:   # uszkodzony albo nie-xlsx
        raise BladPliku(f"Nie mogę otworzyć {sciezka} jako pliku Excel (.xlsx): {e}") from e
    sp = Sprawdzanie()
    t = sp.t

    # --- Ustawienia
    ust = {}
    for w, (nazwa, wartosc, _) in wiersze_arkusza(wb, "Ustawienia"):
        if t(nazwa):
            ust[t(nazwa)] = (w, wartosc)

    def u(klucz):
        return ust.get(klucz, (0, None))

    w, v = u("Data startu budżetu")
    data_startu = sp.data(v, "Ustawienia", w or "—", "Data startu budżetu", wymagane=True)
    if data_startu and data_startu.day != 1:
        sp.blad("Ustawienia", w, f"Data startu budżetu: pierwszy dzień miesiąca (jest {data_startu:%d.%m.%Y}).")
    w, v = u("Start bazy")
    start_bazy = sp.data(v, "Ustawienia", w, "Start bazy")
    if start_bazy and start_bazy.day != 1:
        sp.blad("Ustawienia", w, f"Start bazy: pierwszy dzień miesiąca (jest {start_bazy:%d.%m.%Y}).")
    if start_bazy and data_startu and start_bazy > data_startu:
        sp.blad("Ustawienia", w, "Start bazy później niż data startu budżetu — późniejszy start ustaw w „Data startu budżetu”.")
    w, v = u("Terminy do")
    terminy_do = sp.data(v, "Ustawienia", w, "Terminy do")
    if terminy_do and data_startu and terminy_do < data_startu:
        sp.blad("Ustawienia", w, "Terminy do: wcześniej niż data startu budżetu.")
    w, v = u("Miesiące terminów do przodu")
    miesiecy = sp.liczba(v, "Ustawienia", w, "Miesiące terminów do przodu", calkowita=True, min_=1, max_=60) or 13
    w, v = u("Baza testowa")
    testowa = sp.tak_nie(v, "Ustawienia", w, "Baza testowa")
    nazwa_budzetu = t(u("Nazwa budżetu")[1]) or "Budżet domowy"
    dane = Dane(Ustawienia(data_startu or dt.date(2000, 1, 1), start_bazy, terminy_do, miesiecy, testowa,
                           nazwa_budzetu[:200]))
    start = dane.ustawienia.start

    # --- Osoby
    osoby, loginy = Slownik(), Slownik()
    for w, (imie, aktywna, login, rola, zakres, haslo, _) in wiersze_arkusza(wb, "Osoby"):
        imie = t(imie)
        if not imie:
            sp.blad("Osoby", w, "Imię: wpisz imię.")
            continue
        if len(imie) > 50:
            sp.blad("Osoby", w, "Imię: najwyżej 50 znaków.", imie)
        if not osoby.dodaj(imie):
            sp.blad("Osoby", w, "Imię powtórzone — każdy domownik ma inne imię.", imie)
            continue
        o = Osoba(w, imie, sp.tak_nie(aktywna, "Osoby", w, "Aktywna", imie, True))
        o.login = (t(login) or "").lower() or None
        o.haslo = haslo if haslo not in (None, "") else None
        if o.haslo is not None and not isinstance(o.haslo, str):
            o.haslo = t(o.haslo)
        if o.login:
            if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{1,149}", o.login):
                sp.blad("Osoby", w, f"Login „{o.login}”: małe litery, cyfry, kropka, minus, podkreślnik (min. 2 znaki).", imie)
            elif not loginy.dodaj(o.login):
                sp.blad("Osoby", w, f"Login „{o.login}” powtórzony.", imie)
            o.rola = sp.wybor(rola, ROLE, "Osoby", w, "Rola", imie)
            o.zakres = sp.wybor(zakres, ZAKRESY, "Osoby", w, "Zakres", imie, domyslnie="WSZYSTKIE")
            if o.haslo is not None and len(o.haslo) < 8:
                sp.blad("Osoby", w, "Hasło do aplikacji: co najmniej 8 znaków.", imie)
        else:
            if t(rola):
                sp.blad("Osoby", w, "Rola bez loginu — wpisz login albo usuń rolę.", imie)
            if o.haslo is not None:
                sp.blad("Osoby", w, "Hasło bez loginu — wpisz login albo usuń hasło.", imie)
        dane.osoby.append(o)
    if not any(o.login and o.rola == "ADMIN" and o.aktywna for o in dane.osoby):
        sp.blad("Osoby", "—", "Nikt nie ma roli ADMIN z loginem — co najmniej jedna osoba musi zarządzać budżetem.")

    def osoba(nazwa, ark, w, kol, kto, wymagana=True):
        s = t(nazwa)
        if s is None:
            if wymagana:
                sp.blad(ark, w, f"{kol}: wybierz osobę z arkusza Osoby.", kto)
            return None
        if s not in osoby:
            sp.blad(ark, w, f"{kol}: „{s}” — nie ma takiej osoby w arkuszu Osoby.", kto)
            return None
        return osoby[s]

    # --- Firmy
    firmy = Slownik()
    for w, (nazwa, wlasciciel, nip, vat, okres) in wiersze_arkusza(wb, "Firmy"):
        nazwa = t(nazwa)
        if not nazwa:
            sp.blad("Firmy", w, "Nazwa: wpisz nazwę firmy.")
            continue
        if not firmy.dodaj(nazwa):
            sp.blad("Firmy", w, "Nazwa powtórzona.", nazwa)
            continue
        _dlugosc(sp, "Firmy", w, "Nazwa", nazwa, 100, nazwa)
        dane.firmy.append(Firma(w, nazwa, osoba(wlasciciel, "Firmy", w, "Właściciel", nazwa), _nip(t(nip), sp, "Firmy", w, nazwa),
                                sp.tak_nie(vat, "Firmy", w, "Podatnik VAT", nazwa, True),
                                sp.wybor(okres, OKRESY_VAT, "Firmy", w, "Okres VAT", nazwa)))

    def firma(nazwa, ark, w, kto):
        s = t(nazwa)
        if s is None:
            return None
        if s not in firmy:
            sp.blad(ark, w, f"Firma: „{s}” — nie ma takiej firmy w arkuszu Firmy.", kto)
            return None
        return firmy[s]

    # --- Obiekty
    obiekty = {}
    rejestracje = {}
    for w, (nazwa, typ, f, odl, rej, rodz, licz) in wiersze_arkusza(wb, "Obiekty"):
        nazwa = t(nazwa)
        if not nazwa:
            sp.blad("Obiekty", w, "Nazwa: wpisz nazwę obiektu.")
            continue
        if nazwa.casefold() in obiekty:
            sp.blad("Obiekty", w, "Nazwa powtórzona.", nazwa)
            continue
        _dlugosc(sp, "Obiekty", w, "Nazwa", nazwa, 100, nazwa)
        ob = Obiekt(w, nazwa, sp.wybor(typ, TYPY_OBIEKTU, "Obiekty", w, "Typ", nazwa), firma(f, "Obiekty", w, nazwa),
                    sp.liczba(odl, "Obiekty", w, "Odliczenie VAT %", nazwa, calkowita=True))
        if ob.odliczenie is not None and ob.odliczenie not in ODLICZENIA:
            sp.blad("Obiekty", w, "Odliczenie VAT %: 100, 50 albo 0.", nazwa)
        if ob.odliczenie is not None and not ob.firma:
            sp.blad("Obiekty", w, "Odliczenie VAT bez firmy — wpisz firmę albo usuń odliczenie.", nazwa)
        ob.rejestracja = rejestracja(rej)
        if ob.rejestracja:
            if ob.typ != "POJAZD":
                sp.blad("Obiekty", w, "Nr rejestracyjny tylko przy pojeździe.", nazwa)
            elif not re.fullmatch(r"[A-Z0-9]{4,15}", ob.rejestracja):
                sp.blad("Obiekty", w, "Nr rejestracyjny: 4–15 liter i cyfr.", nazwa)
            elif ob.rejestracja in rejestracje:
                sp.blad("Obiekty", w, f"Nr rejestracyjny powtórzony (jest już przy „{rejestracje[ob.rejestracja]}”).", nazwa)
            rejestracje.setdefault(ob.rejestracja, nazwa)
        rodz, licz = (t(str(x).replace("ó", "o").replace("Ó", "O")) if x is not None else None for x in (rodz, licz))
        if ob.typ == "POJAZD":
            ob.rodzaj_pojazdu = sp.wybor(rodz, RODZAJE_POJAZDU, "Obiekty", w, "Rodzaj pojazdu", nazwa,
                                         domyslnie=rodzaj_pojazdu_z_nazwy(nazwa))
            domyslny_licznik = "MTH" if ob.rodzaj_pojazdu == "MASZYNA" else "KM"
            ob.licznik = sp.wybor(licz, LICZNIKI, "Obiekty", w, "Licznik", nazwa, domyslnie=domyslny_licznik)
            if ob.rodzaj_pojazdu == "MASZYNA" and ob.licznik == "KM":
                sp.blad("Obiekty", w, "Licznik maszyny: MTH (motogodziny) albo BRAK.", nazwa)
            elif ob.rodzaj_pojazdu in ("SAMOCHOD", "MOTOCYKL") and ob.licznik != "KM":
                sp.blad("Obiekty", w, "Licznik samochodu i motocykla: KM.", nazwa)
            if ob.rodzaj_pojazdu == "MASZYNA" and ob.rejestracja:
                sp.blad("Obiekty", w, "Nr rejestracyjny nie dotyczy maszyny.", nazwa)
        elif rodz or licz:
            sp.blad("Obiekty", w, "Rodzaj pojazdu i licznik tylko przy pojeździe.", nazwa)
        obiekty[nazwa.casefold()] = ob
        dane.obiekty.append(ob)

    # --- Konta
    konta = Slownik()
    for w, (nazwa, typ, bank, wl, f, saldo, data) in wiersze_arkusza(wb, "Konta"):
        nazwa = t(nazwa)
        if not nazwa:
            sp.blad("Konta", w, "Nazwa: wpisz nazwę konta.")
            continue
        if not konta.dodaj(nazwa):
            sp.blad("Konta", w, "Nazwa powtórzona.", nazwa)
            continue
        _dlugosc(sp, "Konta", w, "Nazwa", nazwa, 100, nazwa)
        _dlugosc(sp, "Konta", w, "Bank", t(bank), 100, nazwa)
        k = Konto(w, nazwa, sp.wybor(typ, TYPY_KONTA, "Konta", w, "Typ", nazwa), t(bank),
                  osoba(wl, "Konta", w, "Właściciel", nazwa, wymagana=False), firma(f, "Konta", w, nazwa),
                  sp.liczba(saldo, "Konta", w, "Saldo otwarcia", nazwa), sp.data(data, "Konta", w, "Data otwarcia", nazwa))
        if k.typ in ("OSZCZEDNOSCIOWY", "ODLOZONA_GOTOWKA") and k.saldo is None:
            sp.blad("Konta", w, "Saldo otwarcia: wymagane przy koncie oszczędnościowym i odłożonej gotówce (może być 0).", nazwa)
        if k.typ in ("BIEZACY", "GOTOWKA") and k.saldo is not None:
            sp.blad("Konta", w, "Saldo otwarcia: rachunek bieżący i gotówka nie mają salda w aplikacji — usuń kwotę.", nazwa)
        dane.konta.append(k)

    def konto(nazwa, ark, w, kol, kto):
        s = t(nazwa)
        if s is None:
            return None
        if s not in konta:
            sp.blad(ark, w, f"{kol}: „{s}” — nie ma takiego konta w arkuszu Konta.", kto)
            return None
        return konta[s]

    # --- Karty
    karty = {}
    for w, (os_, nazwa, typ, kn, zamk, dni, limit, domyslna, kol) in wiersze_arkusza(wb, "Karty"):
        nazwa = t(nazwa)
        kto = osoba(os_, "Karty", w, "Osoba", nazwa)
        if not nazwa:
            sp.blad("Karty", w, "Nazwa: wpisz nazwę karty (np. Bank debetowa, Gotówka).")
            continue
        if kto and (kto.casefold(), nazwa.casefold()) in karty:
            sp.blad("Karty", w, f"{kto} ma już kartę o tej nazwie.", nazwa)
            continue
        _dlugosc(sp, "Karty", w, "Nazwa", nazwa, 100, nazwa)
        k = Karta(w, kto, nazwa, sp.wybor(typ, TYPY_KARTY, "Karty", w, "Typ", nazwa), konto(kn, "Karty", w, "Konto", nazwa),
                  sp.liczba(zamk, "Karty", w, "Dzień zamknięcia", nazwa, calkowita=True, min_=1, max_=31),
                  sp.liczba(dni, "Karty", w, "Dni do spłaty", nazwa, calkowita=True, min_=1, max_=60),
                  sp.liczba(limit, "Karty", w, "Limit", nazwa, min_=0),
                  sp.tak_nie(domyslna, "Karty", w, "Domyślna", nazwa),
                  sp.liczba(kol, "Karty", w, "Kolejność", nazwa, calkowita=True, min_=0, max_=255) or 0)
        if k.typ == "DEBETOWA" and not k.konto:
            sp.blad("Karty", w, "Karta debetowa: wybierz konto, z którego schodzą pieniądze.", nazwa)
        if k.typ == "KREDYTOWA" and (k.dzien_zamkniecia is None or k.dni_do_splaty is None):
            sp.blad("Karty", w, "Karta kredytowa: wpisz dzień zamknięcia cyklu i dni do spłaty.", nazwa)
        if k.typ != "KREDYTOWA" and (k.dzien_zamkniecia is not None or k.dni_do_splaty is not None or k.limit is not None):
            sp.blad("Karty", w, "Dzień zamknięcia, dni do spłaty i limit tylko przy karcie kredytowej — usuń je.", nazwa)
        if kto:
            karty[(kto.casefold(), nazwa.casefold())] = k
        dane.karty.append(k)
    for kto in {k.osoba for k in dane.karty if k.osoba}:
        domyslne = [k for k in dane.karty if k.osoba == kto and k.domyslna]
        if len(domyslne) > 1:
            sp.blad("Karty", domyslne[1].wiersz, f"{kto}: więcej niż jedna karta domyślna — zostaw TAK tylko przy jednej.")

    # --- Kategorie
    glowne = {}        # casefold → (rodzaj, nazwa)
    podkategorie = {}  # (glowna cf, pod cf) → Kategoria
    kol_glownej = {"WYDATEK": 0, "PRZYCHOD": 0}
    for w, (rodzaj, gl, pod, kol, akt) in wiersze_arkusza(wb, "Kategorie"):
        gl, pod = t(gl), t(pod)
        rodzaj = sp.wybor(rodzaj, RODZAJE, "Kategorie", w, "Rodzaj", pod)
        if not gl or not pod:
            sp.blad("Kategorie", w, "Wpisz kategorię główną i podkategorię.", pod or gl)
            continue
        if len(gl) > 100 or len(pod) > 100:
            sp.blad("Kategorie", w, "Nazwa kategorii: najwyżej 100 znaków.", pod)
        if gl.casefold() in glowne:
            jest_rodzaj, gl_nazwa = glowne[gl.casefold()]
            if rodzaj and jest_rodzaj != rodzaj:
                sp.blad("Kategorie", w, f"„{gl_nazwa}” jest już kategorią {jest_rodzaj.lower()}ów — kategoria główna "
                                        f"ma jeden rodzaj (nazwij ją inaczej, np. „{gl} – przychody”).", pod)
                continue
            gl = gl_nazwa
        elif rodzaj:
            kol_glownej[rodzaj] += 1
            glowne[gl.casefold()] = (rodzaj, gl)
        if (gl.casefold(), pod.casefold()) in podkategorie:
            sp.blad("Kategorie", w, f"Podkategoria powtórzona w „{gl}”.", pod)
            continue
        k = Kategoria(w, rodzaj, gl, pod, 0, sp.tak_nie(akt, "Kategorie", w, "Aktywna", pod, True))
        k.kolejnosc = sp.liczba(kol, "Kategorie", w, "Kolejność", pod, calkowita=True, min_=0, max_=32000) \
            or 1 + sum(1 for x in dane.kategorie if x.glowna == gl)
        k.kolejnosc_glownej = next((x.kolejnosc_glownej for x in dane.kategorie if x.glowna == gl), kol_glownej.get(rodzaj, 0))
        podkategorie[(gl.casefold(), pod.casefold())] = k
        dane.kategorie.append(k)

    def kategoria(gl, pod, ark, w, kto, rodzaj=None, wymagana=True):
        gl, pod = t(gl), t(pod)
        if not gl and not pod:
            if wymagana:
                sp.blad(ark, w, "Wybierz kategorię główną i podkategorię z arkusza Kategorie.", kto)
            return None
        if not gl or not pod:
            sp.blad(ark, w, "Kategoria: wpisz i główną, i podkategorię.", kto)
            return None
        k = podkategorie.get((gl.casefold(), pod.casefold()))
        if not k:
            sp.blad(ark, w, f"Kategoria „{gl} › {pod}” — nie ma jej w arkuszu Kategorie.", kto)
            return None
        if rodzaj and k.rodzaj != rodzaj:
            sp.blad(ark, w, f"Kategoria „{gl} › {pod}” to {'przychód' if k.rodzaj == 'PRZYCHOD' else 'wydatek'}, a pozycja to "
                            f"{'przychód' if rodzaj == 'PRZYCHOD' else 'wydatek'}.", kto)
            return None
        return k

    # --- Kontrahenci
    kontrahenci = Slownik()
    for w, (nazwa, nip, gl, pod) in wiersze_arkusza(wb, "Kontrahenci"):
        nazwa = t(nazwa)
        if not nazwa:
            sp.blad("Kontrahenci", w, "Nazwa: wpisz nazwę.")
            continue
        if not kontrahenci.dodaj(nazwa):
            sp.blad("Kontrahenci", w, "Nazwa powtórzona.", nazwa)
            continue
        _dlugosc(sp, "Kontrahenci", w, "Nazwa", nazwa, 150, nazwa)
        k = kategoria(gl, pod, "Kontrahenci", w, nazwa, wymagana=False)
        dane.kontrahenci.append(Kontrahent(w, nazwa, _nip(t(nip), sp, "Kontrahenci", w, nazwa),
                                           k.glowna if k else None, k.pod if k else None))

    # --- Plan
    nazwy_planu = Slownik()
    for w, wart in wiersze_arkusza(wb, "Plan"):
        (nazwa, typ, os_, gl, pod, ob, f, kwota, stawka, odl, szac, co_ile, pierwsza, koniec, lr, nr, karta_, kn, dla,
         wykup, wykup_dnia) = wart
        nazwa = t(nazwa)
        if not nazwa:
            sp.blad("Plan", w, "Nazwa: wpisz nazwę pozycji.")
            continue
        if len(nazwa) > 150:
            sp.blad("Plan", w, "Nazwa: najwyżej 150 znaków.", nazwa)
        if not nazwy_planu.dodaj(nazwa):
            sp.blad("Plan", w, "Nazwa powtórzona — każda pozycja planu ma inną nazwę.", nazwa)
            continue
        typ = sp.wybor(typ, TYPY_PLANU, "Plan", w, "Typ", nazwa)
        rodzaj = "PRZYCHOD" if typ == "PRZYCHOD" else "WYDATEK"
        kat = kategoria(gl, pod, "Plan", w, nazwa, rodzaj=rodzaj if typ else None)
        if kat and not kat.aktywna:
            sp.blad("Plan", w, f"Kategoria „{kat.glowna} › {kat.pod}” jest wyłączona (Aktywna = NIE).", nazwa)
        p = Pozycja(w, nazwa, typ, osoba(os_, "Plan", w, "Osoba", nazwa), kat.glowna if kat else None, kat.pod if kat else None,
                    None, firma(f, "Plan", w, nazwa),
                    sp.liczba(kwota, "Plan", w, "Kwota", nazwa, wymagane=True),
                    sp.liczba(stawka, "Plan", w, "Stawka VAT", nazwa, calkowita=True),
                    sp.liczba(odl, "Plan", w, "Odliczenie VAT %", nazwa, calkowita=True),
                    sp.tak_nie(szac, "Plan", w, "Szacunkowa", nazwa),
                    sp.liczba(co_ile, "Plan", w, "Co ile miesięcy", nazwa, wymagane=True, calkowita=True) or 1,
                    sp.data(pierwsza, "Plan", w, "Pierwsza płatność", nazwa, wymagane=True),
                    sp.data(koniec, "Plan", w, "Koniec", nazwa),
                    sp.liczba(lr, "Plan", w, "Liczba rat", nazwa, calkowita=True, min_=1, max_=32000),
                    sp.liczba(nr, "Plan", w, "Nr pierwszej raty", nazwa, calkowita=True, min_=1, max_=32000) or 1,
                    t(karta_), None, osoba(dla, "Plan", w, "Dla kogo", nazwa, wymagana=False))
        p.wykup_netto = sp.liczba(wykup, "Plan", w, "Wykup netto", nazwa)
        p.wykup_data = sp.data(wykup_dnia, "Plan", w, "Data wykupu", nazwa)
        if p.wykup_netto is not None and p.wykup_netto <= 0:
            sp.blad("Plan", w, "Wykup netto: większy od zera.", nazwa)
        if (p.wykup_netto is not None or p.wykup_data is not None) and (typ != "LEASING" or p.liczba_rat is None):
            sp.blad("Plan", w, "Wykup tylko przy leasingu z liczbą rat (wykup to ostatnia rata) — usuń kwotę i datę wykupu.", nazwa)
        elif p.wykup_data is not None and p.wykup_netto is None:
            sp.blad("Plan", w, "Data wykupu bez kwoty — wpisz też „Wykup netto”.", nazwa)
        s_ob = t(ob)
        if s_ob:
            if s_ob.casefold() not in obiekty:
                sp.blad("Plan", w, f"Obiekt: „{s_ob}” — nie ma go w arkuszu Obiekty.", nazwa)
            else:
                p.obiekt = obiekty[s_ob.casefold()].nazwa
        if p.kwota is not None and p.kwota <= 0:
            sp.blad("Plan", w, "Kwota: większa od zera (prywatne brutto, firmowe netto).", nazwa)
        if p.co_ile not in CYKLE:
            sp.blad("Plan", w, f"Co ile miesięcy: 1, 2, 3, 6 albo 12 (jest {p.co_ile}).", nazwa)
        if typ == "LEASING" and not p.firma:
            sp.blad("Plan", w, "Leasing jest zawsze firmowy — wpisz firmę.", nazwa)
        if p.firma:
            if p.stawka is not None and p.stawka not in STAWKI:
                sp.blad("Plan", w, "Stawka VAT: 23, 8, 5 albo 0.", nazwa)
            if rodzaj == "PRZYCHOD" and p.odliczenie is not None:
                sp.blad("Plan", w, "Odliczenie VAT tylko przy wydatku — przy przychodzie usuń.", nazwa)
            if p.odliczenie is not None and p.odliczenie not in ODLICZENIA:
                sp.blad("Plan", w, "Odliczenie VAT %: 100, 50 albo 0.", nazwa)
            if rodzaj == "WYDATEK" and p.odliczenie is None:   # jak app.usp_ZapiszZobowiazanie: z obiektu, potem 100
                ob_ = obiekty.get((p.obiekt or "").casefold())
                p.odliczenie = ob_.odliczenie if ob_ and ob_.odliczenie is not None else 100
            if p.stawka is None:
                p.stawka = 23
        elif p.stawka is not None or p.odliczenie is not None:
            sp.blad("Plan", w, "Stawka i odliczenie VAT tylko przy pozycji firmowej (z firmą) — usuń je albo wpisz firmę.", nazwa)
        if typ in TYPY_RAT and p.liczba_rat is None:
            sp.blad("Plan", w, "Raty, leasing i kredyt: wpisz liczbę rat.", nazwa)
        if p.liczba_rat is not None and p.nr_pierwszej > p.liczba_rat:
            sp.blad("Plan", w, f"Nr pierwszej raty ({p.nr_pierwszej}) większy niż liczba rat ({p.liczba_rat}).", nazwa)
        if p.koniec and p.pierwsza and p.koniec < p.pierwsza:
            sp.blad("Plan", w, "Koniec wcześniej niż pierwsza płatność.", nazwa)
        if rodzaj == "WYDATEK":
            if t(kn):
                sp.blad("Plan", w, "Konto wpływu tylko przy przychodzie — przy wydatku wybierz kartę.", nazwa)
            if p.karta and p.osoba:
                k = karty.get((p.osoba.casefold(), p.karta.casefold()))
                if not k:
                    sp.blad("Plan", w, f"Karta: {p.osoba} nie ma karty „{p.karta}” w arkuszu Karty.", nazwa)
                else:
                    p.karta = k.nazwa
        else:
            if p.karta:
                sp.blad("Plan", w, "Karta tylko przy wydatku — przy przychodzie wybierz konto wpływu.", nazwa)
            p.konto = konto(kn, "Plan", w, "Konto wpływu", nazwa)
        if p.pierwsza:
            p.dzien = p.pierwsza.day
            p.pierwsza_w_pliku, p.nr_w_pliku = p.pierwsza, p.nr_pierwszej
        dane.plan.append(p)

    # --- Limity
    klucze_limitow = set()
    for w, (gl, pod, kwota, od, do) in wiersze_arkusza(wb, "Limity"):
        gl, pod = t(gl), t(pod)
        if not gl:
            sp.blad("Limity", w, "Kategoria główna: wybierz kategorię wydatków.")
            continue
        if gl.casefold() not in glowne:
            sp.blad("Limity", w, f"Kategoria główna „{gl}” — nie ma jej w arkuszu Kategorie.", gl)
            continue
        rodzaj, gl = glowne[gl.casefold()]
        if rodzaj != "WYDATEK":
            sp.blad("Limity", w, "Limity są tylko dla wydatków.", gl)
            continue
        if pod:
            k = podkategorie.get((gl.casefold(), pod.casefold()))
            if not k:
                sp.blad("Limity", w, f"Podkategoria „{pod}” — nie ma jej w „{gl}”.", gl)
                continue
            pod = k.pod
        kw = sp.liczba(kwota, "Limity", w, "Kwota na miesiąc", gl, wymagane=True, min_=0)
        od_ = _pierwszy_dnia(sp.data(od, "Limity", w, "Od miesiąca", gl, wymagane=True))
        do_ = _pierwszy_dnia(sp.data(do, "Limity", w, "Do miesiąca", gl)) or (od_ and _dodaj_miesiace(od_, 11))
        if od_ and do_ and do_ < od_:
            sp.blad("Limity", w, "Do miesiąca wcześniej niż od miesiąca.", gl)
            continue
        if od_ and do_ and (do_.year - od_.year) * 12 + do_.month - od_.month >= 120:
            sp.blad("Limity", w, "Okres limitu najwyżej 10 lat.", gl)
            continue
        if kw is None or od_ is None:
            continue
        klucz = (gl.casefold(), (pod or "").casefold())
        m = od_
        while m <= do_:
            if (klucz, m) in klucze_limitow:
                sp.blad("Limity", w, f"Limit na {m:%m.%Y} dla „{gl}{' › ' + pod if pod else ''}” już jest w innym wierszu.", gl)
                break
            klucze_limitow.add((klucz, m))
            m = _dodaj_miesiace(m, 1)
        dane.limity.append(Limit(w, gl, pod, kw, od_, do_))

    # konta z datą otwarcia przed startem bazy — dopuszczalne (saldo z dnia otwarcia); puste = start bazy
    for k in dane.konta:
        if k.data_otwarcia is None:
            k.data_otwarcia = start
    return dane, sp.bledy


def wyczysc_hasla(sciezka):
    """Usuwa hasła z kolumny „Hasło do aplikacji” (po udanej instalacji). Zwraca liczbę wyczyszczonych komórek."""
    openpyxl = _openpyxl()
    wb = openpyxl.load_workbook(sciezka)
    ws = wb[KOLUMNA_HASEL[0]]
    t = ws.tables.get(ARKUSZE["Osoby"][0])
    from openpyxl.utils.cell import range_boundaries
    min_kol, min_w, max_kol, _ = range_boundaries(t.ref)
    kol = next(c for c in range(min_kol, max_kol + 1)
               if re.sub(r"\*$", "", str(ws.cell(row=min_w, column=c).value or "")).strip() == KOLUMNA_HASEL[1])
    ile = 0
    for r in range(min_w + 1, ws.max_row + 1):
        c = ws.cell(row=r, column=kol)
        if c.value not in (None, ""):
            c.value = None
            ile += 1
    if ile:
        wb.save(sciezka)
    return ile
