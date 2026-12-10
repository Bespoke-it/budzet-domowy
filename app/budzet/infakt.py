"""Klient inFakt API v3 — wyłącznie odczyt (GET) — i mapowanie rekordów na JSON dla procedur stg.*.

Używany tylko przez zadanie nocne (kontener budzet_zadania). Klucz API (nagłówek X-inFakt-ApiKey)
pochodzi wyłącznie ze zmiennej INFAKT_KLUCZ_<firma_id> w zadania.env (uprawnienia 600) — nie trafia do
bazy, logów ani komunikatów o błędach. Klient nie ma żadnej metody zapisu: PUT/POST/DELETE nie istnieją.

Co robi:
  koszty    GET costs        → [{uuid, rodzaj, numer, data, netto, vat, brutto, ksiegowanie, platnosc, …}]
                               (netto i VAT tylko w szczegółach kosztu: GET costs/{uuid})
  składki   GET insurance_fees (+ szczegóły po id)  → stg.usp_ZapiszSkladkiInfakt
  PIT       GET income_taxes   (+ szczegóły po id)  → stg.usp_ZapiszPitInfakt
  JPK       GET saf_v7_files   (+ szczegóły po id)  → stg.usp_ZapiszJpkInfakt (kontrola i status zapłaty VAT)
            (MCP nazywa je jpk_files; w REST v3 to saf_v7_files — sprawdzone 2026-10-24)

Pojazd i odliczenie VAT kosztu (wersja 18): API nie ma rejestru VAT, a w odpowiedziach MCP nie widać
pojazdu, więc `pojazd_i_odliczenie()` szuka ich tolerancyjnie po nazwach pól (car/vehicle/pojazd,
deduction/odliczenie). Faktyczne nazwy pól pokaże `python manage.py infakt_pola` — wtedy zawęzić.

Format kwot bywa różny (REST: grosze jako liczba całkowita, MCP: tekst „58.73 PLN”), dlatego `kwota()`
przyjmuje oba. Nazwy pól są czytane tolerancyjnie (brakujące pole = NULL w bazie, nie błąd).
Ścieżki i nazwy pól zweryfikowano na odpowiedziach MCP inFakt; surowy REST należy sprawdzić przy pierwszym
uruchomieniu (`python manage.py zadania --raz --sucho`, które niczego nie zapisuje w bazie).
"""
import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from decimal import Decimal, InvalidOperation

URL_DOMYSLNY = "https://api.infakt.pl/api/v3"
NAGLOWEK_KLUCZA = "X-inFakt-ApiKey"
STRONA = 100
MAKS_STRON = 200
PROBY = 3

RODZAJE_KOSZTOW = ("cost", "internal_evidence")
_ZNACZNIKI = re.compile(r"\[/?UNTRUSTED_USER_DATA\]")
_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")

STATUSY_KSIEGOWANIA = ("cost_accounted", "autox_accounted", "cost_rejected", "to_clarify",
                       "cost_not_accounted", "cost_accounting_not_applicable")
STATUSY_PLATNOSCI = ("paid", "unpaid", "partial_payment", "payment_not_applicable")


class BladInfakt(Exception):
    """Błąd komunikacji z inFakt; komunikat jest bezpieczny do pokazania (bez klucza). `kod` = status HTTP albo None."""

    def __init__(self, komunikat, kod=None):
        super().__init__(komunikat)
        self.kod = kod


# ---------------------------------------------------------------- konwersje

def kwota(wartosc):
    """Kwota w zł jako Decimal albo None.

    int            → grosze (REST: 43254 = 432,54 zł)
    „58.73 PLN”    → złote (MCP); także „1 234,56 zł”
    „5873”         → grosze (liczba całkowita w tekście)
    float / Decimal → złote
    """
    if wartosc is None or isinstance(wartosc, bool):
        return None
    if isinstance(wartosc, int):
        return (Decimal(wartosc) / 100).quantize(Decimal("0.01"))
    if isinstance(wartosc, (float, Decimal)):
        return Decimal(str(wartosc)).quantize(Decimal("0.01"))
    tekst = str(wartosc).strip()
    if not tekst:
        return None
    czysty = re.sub(r"(?i)\s*(pln|zł|zl)\s*$", "", tekst).replace(" ", "").replace(" ", "")
    jednostka = czysty != tekst.replace(" ", "").replace(" ", "")
    czysty = czysty.replace(",", ".")
    try:
        liczba = Decimal(czysty)
    except InvalidOperation:
        return None
    if re.fullmatch(r"-?\d+", czysty) and not jednostka:
        return (liczba / 100).quantize(Decimal("0.01"))
    return liczba.quantize(Decimal("0.01"))


def tekst(wartosc, maks):
    """Tekst bez znaczników MCP, przycięty do długości kolumny; pusty → None."""
    if wartosc is None:
        return None
    t = _ZNACZNIKI.sub("", str(wartosc)).strip()
    return t[:maks] if t else None


def data_iso(wartosc):
    """„2027-01-05” albo „2027-01-05T10:00:00Z” → „2027-01-05”; inaczej None."""
    if not wartosc:
        return None
    t = str(wartosc)[:10]
    try:
        date.fromisoformat(t)
    except ValueError:
        return None
    return t


def liczba_json(d):
    """Decimal → liczba JSON bez utraty groszy (float z dwoma miejscami wystarcza do DECIMAL(19,2))."""
    return None if d is None else float(d)


# ---------------------------------------------------------------- klient HTTP

class Klient:
    """Cienki klient GET. `otworz(zadanie, timeout)` do podmiany w testach."""

    def __init__(self, klucz, url=URL_DOMYSLNY, timeout=30, pauza=0.3, otworz=None, spij=time.sleep):
        if not klucz:
            raise BladInfakt("Brak klucza API inFakt.")
        self._klucz = klucz
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.pauza = pauza
        self._otworz = otworz or urllib.request.urlopen
        self._spij = spij
        self.zapytan = 0

    def _adres(self, sciezka, parametry=None):
        adres = f"{self.url}/{sciezka.lstrip('/')}"
        if not adres.endswith(".json"):
            adres += ".json"
        if parametry:
            adres += "?" + urllib.parse.urlencode(parametry)
        return adres

    def get(self, sciezka, parametry=None):
        """GET → zdekodowany JSON. Ponawia 429/5xx; 401/403/404 zgłasza od razu, bez klucza w treści."""
        adres = self._adres(sciezka, parametry)
        ostatni = None
        for proba in range(1, PROBY + 1):
            zadanie = urllib.request.Request(adres, method="GET", headers={
                NAGLOWEK_KLUCZA: self._klucz, "Accept": "application/json", "User-Agent": "budzet-zadania"})
            try:
                self.zapytan += 1
                with self._otworz(zadanie, timeout=self.timeout) as odp:
                    surowe = odp.read()
                if self.pauza:
                    self._spij(self.pauza)
                return json.loads(surowe.decode("utf-8")) if surowe else {}
            except urllib.error.HTTPError as e:
                if e.code == 401:
                    raise BladInfakt("inFakt odrzucił klucz API (HTTP 401) — sprawdź INFAKT_KLUCZ_* w zadania.env.", 401)
                if e.code == 403:
                    raise BladInfakt(f"inFakt: brak uprawnień do {sciezka.split('/')[0]} (HTTP 403) — klucz API albo plan "
                                     "inFakt nie daje dostępu do tego zasobu.", 403)
                if e.code == 404:
                    raise BladInfakt(f"inFakt: nie znaleziono {sciezka} (HTTP 404).", 404)
                ostatni = f"HTTP {e.code}"
                if e.code not in (429, 500, 502, 503, 504):
                    raise BladInfakt(f"inFakt: {sciezka} zwrócił {ostatni}.")
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                ostatni = type(e).__name__ + (f": {e.reason}" if isinstance(e, urllib.error.URLError) else "")
            except ValueError:
                raise BladInfakt(f"inFakt: odpowiedź {sciezka} nie jest poprawnym JSON-em.")
            if proba < PROBY:
                self._spij(2 * proba)
        raise BladInfakt(f"Brak połączenia z inFakt ({ostatni}) — {sciezka}.")

    def strony(self, sciezka, parametry=None):
        """Wszystkie rekordy listy (limit/offset). Obsługuje koperty „entities”, „items” i gołą listę."""
        wynik = []
        for numer in range(MAKS_STRON):
            p = dict(parametry or {}, limit=STRONA, offset=numer * STRONA)
            odp = self.get(sciezka, p)
            porcja = lista_z_odpowiedzi(odp)
            wynik.extend(porcja)
            if len(porcja) < STRONA:
                return wynik
        raise BladInfakt(f"inFakt: {sciezka} zwraca ponad {MAKS_STRON * STRONA} rekordów — przerywam.")


def lista_z_odpowiedzi(odp):
    if isinstance(odp, list):
        return odp
    if isinstance(odp, dict):
        for klucz in ("entities", "items", "results", "data"):
            if isinstance(odp.get(klucz), list):
                return odp[klucz]
    return []


def szczegol_z_odpowiedzi(odp):
    """Szczegóły bywają w kopercie {"entity": {...}} / {"item": {...}}."""
    if isinstance(odp, dict):
        for klucz in ("entity", "item", "data"):
            if isinstance(odp.get(klucz), dict):
                return odp[klucz]
    return odp if isinstance(odp, dict) else {}


# ---------------------------------------------------------------- koszty

def statusy(rekord):
    """(księgowanie, płatność) z listy statuses [{symbol, group}] albo pól prostych."""
    ksiegowanie = platnosc = None
    for s in rekord.get("statuses") or []:
        symbol = s.get("symbol") if isinstance(s, dict) else str(s)
        grupa = s.get("group") if isinstance(s, dict) else None
        if grupa == "cost_accounting" or (grupa is None and symbol in STATUSY_KSIEGOWANIA):
            ksiegowanie = ksiegowanie or symbol
        elif grupa == "payment" or (grupa is None and symbol in STATUSY_PLATNOSCI):
            platnosc = platnosc or symbol
    ksiegowanie = ksiegowanie or tekst(rekord.get("accounting_status"), 40)
    platnosc = platnosc or tekst(rekord.get("payment_status"), 30)
    return ksiegowanie, platnosc


# ---------------------------------------------------------------- pojazd i odliczenie VAT

_SLOWA_POJAZDU = {"car", "cars", "vehicle", "vehicles", "pojazd", "pojazdy", "samochod"}
_SLOWA_ODLICZENIA = {"deduction", "deductible", "deductibility", "odliczenie", "odliczenia"}
_POLA_KWOT = {"price", "amount", "value", "kwota"}
_POMIJANE_POJAZDU = {"id", "uuid", "created_at", "updated_at", "user_id"}


def _slowa(klucz):
    return set(re.split(r"[_\W]+", str(klucz).lower())) - {""}


def _liscie(obj, sciezka=(), glebokosc=0):
    """(ścieżka kluczy, wartość) dla słowników i list (do 4 poziomów; z list pierwsze 50 elementów)."""
    if glebokosc > 4:
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield sciezka + (str(k),), v
            yield from _liscie(v, sciezka + (str(k),), glebokosc + 1)
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:50]):
            yield from _liscie(v, sciezka + (str(i),), glebokosc + 1)


def _tekst_pojazdu(v):
    if isinstance(v, str):
        return tekst(v, 100)
    if isinstance(v, dict):
        czesci = [tekst(x, 60) for k, x in v.items()
                  if isinstance(x, str) and str(k).lower() not in _POMIJANE_POJAZDU and tekst(x, 60)]
        return tekst(" ".join(c for c in czesci if c), 100)
    return None


def _procent(v, vat):
    """Wartość pola odliczenia → 0/50/100 albo None (niejednoznaczne pomijamy)."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, str):
        s = v.strip().lower()
        if any(x in s for x in ("mix", "miesz", "partial", "half", "50")):
            return 50
        if any(x in s for x in ("full", "pełn", "peln", "100", "total")):
            return 100
        if s in ("none", "no", "brak", "0", "0%"):
            return 0
        return None
    try:
        d = Decimal(str(v))
    except InvalidOperation:
        return None
    if d in (Decimal("0.5"), Decimal(50)):
        return 50
    if d in (Decimal(1), Decimal(100)):
        return 100
    if d == 0:
        return 0
    return None


def pojazd_i_odliczenie(rekord, vat=None):
    """(tekst pojazdu albo None, odliczenie VAT 0/50/100 albo None) z rekordu kosztu inFakt.

    Pojazd: pierwsze pole, którego nazwa zawiera car/vehicle/pojazd, z tekstem albo obiektem
    (wtedy łączymy jego teksty, np. „Fiat Doblo Cargo XYZ1234A”). Odliczenie: pole
    deduction/odliczenie jako procent, ułamek, opis („mixed”) albo kwota VAT do odliczenia
    (porównana z VAT dokumentu). Pozycje dokumentu: tylko gdy wszystkie mają to samo."""
    pojazdy, odliczenia = [], []
    for sciezka, v in _liscie(rekord):
        slowa = _slowa(sciezka[-1])
        if slowa & _SLOWA_POJAZDU and not (slowa & _SLOWA_ODLICZENIA):
            t = _tekst_pojazdu(v)
            if t:
                pojazdy.append(t)
        elif slowa & _SLOWA_ODLICZENIA:
            if slowa & _POLA_KWOT and vat:
                k = kwota(v)
                if k is not None and vat > 0:
                    udzial = k / vat
                    for proc in (0, 50, 100):
                        if abs(udzial - Decimal(proc) / 100) <= Decimal("0.02"):
                            odliczenia.append(proc)
                            break
                continue
            proc = _procent(v, vat)
            if proc is not None:
                odliczenia.append(proc)
    pojazd = pojazdy[0] if pojazdy and len(set(pojazdy)) == 1 else None
    odliczenie = odliczenia[0] if odliczenia and len(set(odliczenia)) == 1 else None
    return pojazd, odliczenie


def mapuj_koszt(lista, szczegol=None):
    """Rekord kosztu → słownik dla stg.usp_ImportujKosztyInfakt albo (None, powód).

    `szczegol` (GET costs/{uuid}) uzupełnia netto i VAT; bez nich rekord jest pomijany, bo
    stg.infakt_koszt wymaga kwot netto/VAT/brutto."""
    r = dict(lista or {})
    r.update({k: v for k, v in (szczegol or {}).items() if v is not None})
    uuid_ = tekst(r.get("uuid"), 40)
    if not uuid_ or not _UUID.match(uuid_):
        return None, "brak_uuid"
    rodzaj = tekst(r.get("kind"), 30)
    data = data_iso(r.get("issue_date"))
    if not data:
        return None, "brak_daty"
    brutto, netto, vat = kwota(r.get("gross_price")), kwota(r.get("net_price")), kwota(r.get("tax_price"))
    if brutto is None:
        return None, "brak_kwot"
    if netto is None and vat is not None:
        netto = brutto - vat
    elif vat is None and netto is not None:
        vat = brutto - netto
    if netto is None or vat is None:
        return None, "brak_netto"
    ksiegowanie, platnosc = statusy(r)
    pojazd, odliczenie = pojazd_i_odliczenie(r, vat)
    return {
        "uuid": uuid_.lower(), "rodzaj": rodzaj or "cost", "numer": tekst(r.get("number"), 100), "data": data,
        "netto": liczba_json(netto), "vat": liczba_json(vat), "brutto": liczba_json(brutto),
        "ksiegowanie": ksiegowanie, "platnosc": platnosc, "pojazd": pojazd, "odliczenie": odliczenie,
        "kontrahent": tekst(r.get("seller_name"), 200),
        "nip": tekst(r.get("seller_tax_code") or r.get("seller_nip"), 20),
        "opis": tekst(r.get("description") or r.get("notes"), 400),
    }, None


def odcisk_listy(rekord):
    """Skrót tego, co zmienia wynik importu (kwota, statusy, data) — wspólny dla pozycji z listy."""
    ksiegowanie, platnosc = statusy(rekord)
    material = "|".join(str(x) for x in (rekord.get("uuid"), rekord.get("kind"), rekord.get("issue_date"),
                                          rekord.get("gross_price"), ksiegowanie, platnosc))
    return hashlib.md5(material.encode("utf-8")).hexdigest()[:16]


def pobierz_koszty(klient, od_daty, znane=None, pelny=False):
    """Koszty z `od_daty` (włącznie). `znane` = {uuid: odcisk} z poprzednich udanych przebiegów.

    Zwraca (rekordy do wysłania, nowe odciski wszystkich widzianych, pominięte {powód: ile}, widziano).
    Szczegóły (osobne zapytanie) pobierane są tylko dla rekordów nowych lub zmienionych."""
    od = od_daty.isoformat() if isinstance(od_daty, date) else str(od_daty)
    znane = {} if pelny else (znane or {})
    lista = klient.strony("costs")
    do_wyslania, odciski, pominiete, wszystkie = [], {}, {}, set()
    widziano = 0
    for pozycja in lista:
        data = data_iso(pozycja.get("issue_date"))
        if not data or data < od:
            continue
        if (pozycja.get("kind") or "cost") not in RODZAJE_KOSZTOW:
            continue
        uuid_ = (pozycja.get("uuid") or "").lower()
        if uuid_ in wszystkie:          # lista bez stałego sortowania potrafi powtórzyć rekord między stronami
            continue
        wszystkie.add(uuid_)
        widziano += 1
        odcisk = odcisk_listy(pozycja)
        odciski[uuid_] = odcisk
        if znane.get(uuid_) == odcisk:
            continue
        # szczegóły zawsze dla nowych i zmienionych: tam bywa pojazd (odliczenie VAT 50/100%)
        szczegol = szczegol_z_odpowiedzi(klient.get(f"costs/{uuid_}"))
        rekord, powod = mapuj_koszt(pozycja, szczegol)
        if rekord is None:
            pominiete[powod] = pominiete.get(powod, 0) + 1
            odciski.pop(uuid_, None)
            continue
        do_wyslania.append(rekord)
    return do_wyslania, odciski, pominiete, widziano


# ---------------------------------------------------------------- składki ZUS i PIT

def mapuj_skladke(lista, szczegol=None):
    r = dict(lista or {})
    r.update({k: v for k, v in (szczegol or {}).items() if v is not None})
    okres = data_iso(r.get("period"))
    if not okres:
        return None
    korekta = r.get("correction_counter")
    if korekta is None:
        korekta = 1 if r.get("correction") is True else 0
    return {
        "id": r.get("id") if isinstance(r.get("id"), int) else None, "okres": okres, "korekta": int(korekta or 0),
        "termin": data_iso(r.get("payment_date")),
        "spoleczne": liczba_json(kwota(r.get("social_amount_price"))),
        "zdrowotna": liczba_json(kwota(r.get("health_amount_price"))),
        "fp": liczba_json(kwota(r.get("work_amount_price"))),
        "spoleczne_zaplacone": liczba_json(kwota(r.get("social_amount_paid"))),
        "zdrowotna_zaplacona": liczba_json(kwota(r.get("health_amount_paid"))),
        "fp_zaplacone": liczba_json(kwota(r.get("work_amount_paid"))),
        "roczne": liczba_json(kwota(r.get("annual_settlement_amount_price"))),
        "roczne_zaplacone": liczba_json(kwota(r.get("annual_settlement_amount_paid"))),
        "status": tekst(r.get("status"), 10),
    }


def mapuj_pit(lista, szczegol=None):
    r = dict(lista or {})
    r.update({k: v for k, v in (szczegol or {}).items() if v is not None})
    okres = data_iso(r.get("period"))
    if not okres:
        return None
    return {
        "id": r.get("id") if isinstance(r.get("id"), int) else None, "okres": okres,
        "korekta": int(r.get("correction_counter") or 0), "symbol": tekst(r.get("symbol"), 20),
        "status": tekst(r.get("status"), 10), "termin": data_iso(r.get("payment_date")),
        "przychod": liczba_json(kwota(r.get("incremental_proceeds_price"))),
        "koszty": liczba_json(kwota(r.get("incremental_cost_price"))),
        "dochod": liczba_json(kwota(r.get("incremental_income_price"))),
        "zus": liczba_json(kwota(r.get("incremental_social_insurance_price"))),
        "zdrowotna": liczba_json(kwota(r.get("incremental_health_insurance_price"))),
        "podatek_zaplacony": liczba_json(kwota(r.get("tax_paid_in_year_price"))),
        "do_zaplaty": liczba_json(kwota(r.get("to_pay_price"))),
    }


def _pobierz_z_szczegolami(klient, sciezka, od_daty, mapuj):
    od = od_daty.isoformat() if isinstance(od_daty, date) else str(od_daty)
    wynik, widziane = [], set()
    for pozycja in klient.strony(sciezka):
        okres = data_iso(pozycja.get("period"))
        if not okres or okres < od[:7] + "-01":
            continue
        klucz = (okres, pozycja.get("correction_counter") or 0)
        if klucz in widziane:
            continue
        widziane.add(klucz)
        id_ = pozycja.get("id")
        szczegol = szczegol_z_odpowiedzi(klient.get(f"{sciezka}/{id_}")) if isinstance(id_, int) else None
        rekord = mapuj(pozycja, szczegol)
        if rekord:
            wynik.append(rekord)
    return wynik


def mapuj_jpk(lista, szczegol=None):
    """Plik JPK (V7M miesięcznie, V7K — kwota w ostatnim miesiącu kwartału)."""
    r = dict(lista or {})
    r.update({k: v for k, v in (szczegol or {}).items() if v is not None})
    okres = data_iso(r.get("period"))
    if not okres:
        return None
    auto = r.get("automatically_paid")
    return {
        "id": r.get("id") if isinstance(r.get("id"), int) else None, "okres": okres[:8] + "01",
        "korekta": int(r.get("correction_counter") or 0), "symbol": tekst(r.get("symbol"), 20),
        "status": tekst(r.get("status"), 20), "do_zaplaty": liczba_json(kwota(r.get("tax_to_pay_price"))),
        "termin": data_iso(r.get("payment_date")), "automatycznie": auto if isinstance(auto, bool) else None,
        "zaplacono_dnia": data_iso(r.get("automatically_paid_on")),
    }


SCIEZKA_JPK = "saf_v7_files"


def pobierz_jpk(klient, od_daty):
    return _pobierz_z_szczegolami(klient, SCIEZKA_JPK, od_daty, mapuj_jpk)


# ---------------------------------------------------------------- diagnostyka (infakt_pola)

_POKAZ_WARTOSC = _SLOWA_POJAZDU | _SLOWA_ODLICZENIA | {"registration", "plate", "rejestracja", "symbol",
                                                         "status", "kind", "tax_symbol", "vat_rate", "rate"}


def struktura(obj, wciecie="  ", glebokosc=0, klucz=None):
    """Lista linii „pole: typ” bez wartości (wartość tylko dla pól pojazdu, odliczenia, stawek i statusów)."""
    linie = []
    if glebokosc > 5:
        return linie
    if isinstance(obj, dict):
        for k, v in obj.items():
            pref = wciecie * glebokosc + str(k)
            if isinstance(v, dict):
                linie.append(f"{pref}: obiekt")
                linie.extend(struktura(v, wciecie, glebokosc + 1))
            elif isinstance(v, list):
                linie.append(f"{pref}: lista[{len(v)}]")
                if v and isinstance(v[0], (dict, list)):
                    linie.append(f"{wciecie * (glebokosc + 1)}[0]:")
                    linie.extend(struktura(v[0], wciecie, glebokosc + 2))
                elif v:
                    linie.append(f"{wciecie * (glebokosc + 1)}[0]: {_typ(v[0])}")
            else:
                opis = _typ(v)
                if _slowa(k) & _POKAZ_WARTOSC and v is not None and not isinstance(v, (dict, list)):
                    opis += f" = {tekst(str(v), 60)!r}"
                linie.append(f"{pref}: {opis}")
    return linie


def _typ(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int):
        return "int"
    if isinstance(v, float):
        return "float"
    if isinstance(v, str):
        if data_iso(v) and len(v) >= 10:
            return "data"
        if kwota(v) is not None and re.search(r"(?i)pln|zł", v):
            return "kwota (tekst)"
        return "tekst"
    return type(v).__name__


def pobierz_skladki(klient, od_daty):
    return _pobierz_z_szczegolami(klient, "insurance_fees", od_daty, mapuj_skladke)


def pobierz_pit(klient, od_daty):
    return _pobierz_z_szczegolami(klient, "income_taxes", od_daty, mapuj_pit)
