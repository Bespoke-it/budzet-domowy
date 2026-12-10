"""Zadanie nocne: dopisuje terminy harmonogramu na kolejne miesiące i (opcjonalnie) importuje dane z inFakt.

1. Uruchamia planowanie.usp_GenerujHarmonogram (D11/D44). Działa w osobnym kontenerze
   budzet_zadania z loginem budzet_zadania — rola_zadania ma prawo tylko do generatora, procedur
   importu stg.* i odczytu rpt.v_InfaktKonta.
2. Dla każdej firmy z włączonym importem (cfg.infakt_konto.aktywne = 1) pobiera z inFakt koszty,
   składki ZUS, PIT i JPK (tylko odczyt, klucz INFAKT_KLUCZ_<firma_id> z zadania.env) i przekazuje je
   procedurom stg.usp_ImportujKosztyInfakt / usp_ZapiszSkladkiInfakt / usp_ZapiszPitInfakt /
   usp_ZapiszJpkInfakt. Brak aktywnych firm = krok pomijany. Błąd inFakt nie unieważnia generatora.
3. „Pobierz teraz” z aplikacji: aplikacja zapisuje zlecenie (cfg.infakt_konto.zlecono), pętla sprawdza
   zlecenia co ZLECENIA_CO i od razu importuje te firmy (bez generatora). Klucz zostaje tylko tu.

- codziennie o ZADANIA_GODZINA (domyślnie 03:30 czasu polskiego — poza godziną zmiany czasu),
- po starcie kontenera nadrabia, jeśli od ostatniego udanego przebiegu minęło ponad 24 godziny,
- przy błędzie (np. SQL Server niedostępny) próbuje ponownie co 15 minut, najwyżej 8 razy,
- wynik zapisuje w DANE_DIR/zadania.json (czyta go ekran Status) i w logach kontenera.
"""
import json
import os
from datetime import datetime, time as godzina_dnia, timedelta

from django.conf import settings
from django.utils import timezone

from . import db, infakt

PLIK = "zadania.json"
PONOW_CO = timedelta(minutes=15)
PROB_MAKS = 8
NADROB_PO = timedelta(hours=24)
NIEAKTUALNE_PO = timedelta(hours=36)
ZLECENIA_CO = 30                      # sekundy między sprawdzeniami zleceń „Pobierz teraz”
OD_DLA_PROBY = 3                      # --sucho --firma bez włączonego importu: ostatnie 3 miesiące

NAZWY_WYNIKOW = (("NOWY", "nowe"), ("POLACZONY", "połączone"), ("ZAKTUALIZOWANY", "zaktualizowane"),
                 ("ANULOWANY", "anulowane"), ("ODLACZONY", "odłączone"), ("POMINIETY", "pominięte"),
                 ("BLAD", "błędy"))


def _plik():
    return settings.DANE_DIR / PLIK


def godzina_uruchomienia():
    tekst = settings.ZADANIA["GODZINA"]
    try:
        g, m = (int(x) for x in tekst.split(":"))
        return godzina_dnia(g, m)
    except (ValueError, TypeError):
        raise ValueError(f"ZADANIA_GODZINA ma mieć postać GG:MM, jest „{tekst}”.")


def nastepne_uruchomienie(teraz, godzina):
    """Najbliższa godzina uruchomienia po `teraz` (czas polski, świadomy strefy)."""
    lokalnie = timezone.localtime(teraz)
    kandydat = timezone.make_aware(datetime.combine(lokalnie.date(), godzina))
    if kandydat <= lokalnie:
        kandydat = timezone.make_aware(datetime.combine(lokalnie.date() + timedelta(days=1), godzina))
    return kandydat


def wczytaj_stan():
    """Zawartość zadania.json z datami jako datetime; {} gdy pliku nie ma lub jest uszkodzony."""
    try:
        stan = json.loads(_plik().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    for pole in ("ostatnie", "ostatni_sukces", "nastepne"):
        if stan.get(pole):
            try:
                stan[pole] = datetime.fromisoformat(stan[pole])
            except ValueError:
                stan[pole] = None
    if isinstance(stan.get("infakt"), dict) and stan["infakt"].get("ostatnie"):
        try:
            stan["infakt"]["ostatnie"] = datetime.fromisoformat(stan["infakt"]["ostatnie"])
        except ValueError:
            stan["infakt"]["ostatnie"] = None
    return stan


def zapisz_stan(stan):
    plik = _plik()
    tymczasowy = plik.with_suffix(".tmp")
    tymczasowy.write_text(
        json.dumps(stan, ensure_ascii=False, indent=2,
                   default=lambda o: o.isoformat() if hasattr(o, "isoformat") else str(o)),
        encoding="utf-8")
    os.replace(tymczasowy, plik)


def czy_nadrobic(stan, teraz):
    sukces = stan.get("ostatni_sukces")
    return sukces is None or teraz - sukces > NADROB_PO


def czy_nieaktualne(stan, teraz):
    """Dla ekranu Status: brak udanego przebiegu od ponad 36 godzin."""
    sukces = stan.get("ostatni_sukces")
    return sukces is None or teraz - sukces > NIEAKTUALNE_PO


def terminy_slownie(n):
    if n == 1:
        return "1 termin"
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return f"{n} terminy"
    return f"{n} terminów"


def generuj_harmonogram(miesiecy):
    """EXEC planowanie.usp_GenerujHarmonogram → (dodane, baza, login). Błędy jako db.BladBazy."""
    pyodbc = db._odbc()
    with db.polaczenie() as cn:
        try:
            k = cn.cursor()
            k.execute("SET NOCOUNT ON; EXEC planowanie.usp_GenerujHarmonogram @miesiecy_do_przodu = ?;", miesiecy)
            while k.description is None and k.nextset():
                pass
            dodane = k.fetchone()[0] if k.description else 0
            k.execute("SELECT DB_NAME(), SUSER_SNAME()")
            baza, login = k.fetchone()
        except pyodbc.Error as e:
            raise db._przetlumacz(e) from e
    return int(dodane or 0), baza, login


def czy_ponowic(stan):
    """Pętla ponawia przebieg po błędzie generatora albo importu inFakt."""
    return stan.get("wynik") != "OK" or (stan.get("infakt") or {}).get("wynik") == "BLAD"


# ------------------------------------------------------------------ import z inFakt

def klucz_infakt(firma_id):
    return os.environ.get(f"INFAKT_KLUCZ_{firma_id}", "").strip()


def adres_infakt():
    return os.environ.get("INFAKT_URL", "").strip() or infakt.URL_DOMYSLNY


def _wykonaj(cn, nazwa, **parametry):
    """EXEC stg.usp_* (nazwy tylko z kodu) → wiersze pierwszego zestawu wyników z kolumnami."""
    pyodbc = db._odbc()
    przypisania = ", ".join(f"@{p} = ?" for p in parametry)
    try:
        k = cn.cursor()
        k.execute(f"SET NOCOUNT ON; EXEC {nazwa} {przypisania};", *parametry.values())
        while k.description is None and k.nextset():
            pass
        return db._wiersze(k)
    except pyodbc.Error as e:
        raise db._przetlumacz(e) from e


def _zapytaj(cn, sql, *parametry):
    pyodbc = db._odbc()
    try:
        k = cn.cursor()
        k.execute(sql, *parametry)
        return db._wiersze(k)
    except pyodbc.Error as e:
        raise db._przetlumacz(e) from e


def _json(rekordy):
    return json.dumps(rekordy, ensure_ascii=False)


def importuj_firme(cn, konto, klient, stan_firmy, sucho=False, pelny=False):
    """Koszty, składki, PIT i JPK jednej firmy → (wynik, nowe odciski). `sucho` = tylko pobranie i liczenie.
    JPK jest dodatkiem: błąd pobrania JPK trafia do ostrzeżeń i nie zatrzymuje kosztów."""
    od = konto["od_daty"]
    ostrzezenia, bledy = [], []

    def czesc(nazwa, pobierz, puste):
        """Każdy zasób osobno: brak uprawnień (403) albo adresu do jednego nie zatrzymuje pozostałych."""
        try:
            return pobierz()
        except infakt.BladInfakt as e:
            if e.kod is None or e.kod == 401:       # brak połączenia albo zły klucz — cała firma
                raise
            bledy.append(e)
            ostrzezenia.append(f"{nazwa}: {e}")
            return puste

    znane = (stan_firmy or {}).get("odciski")
    koszty, odciski, pominiete, widziano = czesc(
        "Koszty", lambda: infakt.pobierz_koszty(klient, od, znane, pelny=pelny), ([], None, {}, 0))
    skladki = czesc("Składki", lambda: infakt.pobierz_skladki(klient, od), [])
    pit = czesc("PIT", lambda: infakt.pobierz_pit(klient, od), [])
    jpk = czesc("JPK", lambda: infakt.pobierz_jpk(klient, od), [])
    if len(bledy) == 4:                             # nic nie przeszło — to błąd firmy, nie ostrzeżenie
        raise bledy[0]
    z_pojazdem = sum(1 for r in koszty if r.get("pojazd"))
    wynik = {"od": str(od), "koszty_widziane": widziano, "koszty_do_wyslania": len(koszty),
             "koszty_pominiete": pominiete, "skladki": len(skladki), "pit": len(pit), "jpk": len(jpk),
             "z_pojazdem": z_pojazdem, "wyniki": {}, "ostrzezenia": ostrzezenia}
    if sucho:
        wynik["netto_do_wyslania"] = round(sum(r["netto"] for r in koszty), 2)
        wynik["przyklady"] = [f"{r['data']} {r['numer'] or '—'} {r['netto']:.2f} netto ({r['ksiegowanie']}/{r['platnosc']})"
                              + (f" · pojazd: {r['pojazd']}" if r.get("pojazd") else "")
                              + (f" · odliczenie {r['odliczenie']}%" if r.get("odliczenie") is not None else "")
                              for r in koszty[:3]]
        return wynik, None
    firma_id = konto["firma_id"]
    if koszty:
        for w in _wykonaj(cn, "stg.usp_ImportujKosztyInfakt", firma_id=firma_id, json=_json(koszty)):
            wynik["wyniki"][w["wynik"]] = w["ile"]
    if skladki:
        _wykonaj(cn, "stg.usp_ZapiszSkladkiInfakt", firma_id=firma_id, json=_json(skladki))
    if pit:
        _wykonaj(cn, "stg.usp_ZapiszPitInfakt", firma_id=firma_id, json=_json(pit))
    if jpk:
        zaplacone = _wykonaj(cn, "stg.usp_ZapiszJpkInfakt", firma_id=firma_id, json=_json(jpk))
        wynik["vat_zaplacone"] = (zaplacone[0].get("zaplacone_okresy") if zaplacone else 0) or 0
    # odciski zapamiętujemy tylko po przebiegu bez błędów wierszy — inaczej rekordy wrócą jutro
    nowe = odciski if odciski is not None and not wynik["wyniki"].get("BLAD") else (stan_firmy or {}).get("odciski", {})
    return wynik, nowe


def wynik_slownie(w):
    """Podsumowanie przebiegu firmy dla aplikacji: „nowe 3 · połączone 1 · JPK 2”."""
    czesci = [f"{nazwa} {w['wyniki'][kod]}" for kod, nazwa in NAZWY_WYNIKOW if w.get("wyniki", {}).get(kod)]
    if not czesci and not any(o.startswith("Koszty:") for o in w.get("ostrzezenia") or []):
        czesci.append("bez nowych kosztów")
    if w.get("vat_zaplacone"):
        czesci.append(f"VAT zapłacony: {w['vat_zaplacone']} okr.")
    czesci.extend(w.get("ostrzezenia") or [])
    return " · ".join(czesci)[:500]


def _konta(cn, firmy=None, tylko_aktywne=True):
    """Ustawienia importu (rpt.v_InfaktKonta) wszystkich aktywnych firm albo wskazanych.
    Firma bez ustawień (tylko --sucho --firma) dostaje „od” = początek miesiąca sprzed OD_DLA_PROBY."""
    warunki, parametry = [], []
    if tylko_aktywne:
        warunki.append("aktywne = 1")
    if firmy:
        warunki.append("firma_id IN (" + ", ".join("?" for _ in firmy) + ")")
        parametry.extend(int(f) for f in firmy)
    sql = "SELECT firma_id, firma, od_daty, zlecono FROM rpt.v_InfaktKonta"
    if warunki:
        sql += " WHERE " + " AND ".join(warunki)
    konta = _zapytaj(cn, sql + " ORDER BY firma_id", *parametry)
    if firmy and not tylko_aktywne:
        znane = {k["firma_id"] for k in konta}
        dzis = timezone.localdate()
        miesiac = dzis.month - OD_DLA_PROBY
        od = dzis.replace(year=dzis.year + (miesiac - 1) // 12, month=(miesiac - 1) % 12 + 1, day=1)
        konta += [{"firma_id": int(f), "firma": f"firma {f}", "od_daty": od, "zlecono": None}
                  for f in firmy if int(f) not in znane]
    return konta


def zlecenia():
    """Firmy ze zleceniem „Pobierz teraz” → [firma_id]. Błąd bazy = [] (pętla spróbuje za chwilę)."""
    try:
        with db.polaczenie() as cn:
            return [k["firma_id"] for k in _zapytaj(
                cn, "SELECT firma_id FROM rpt.v_InfaktKonta WHERE aktywne = 1 AND zlecono IS NOT NULL ORDER BY firma_id")]
    except (db.BladBazy, db.BrakPolaczenia):
        return []


def przebieg_zlecen(stan, teraz, firmy, fabryka_klienta=None):
    """Import inFakt tylko dla firm ze zleceniem (bez generatora) → (nowy stan, linia do logu)."""
    wynik, linie = importuj_infakt(stan, teraz, firmy=firmy, fabryka_klienta=fabryka_klienta)
    stan = dict(stan)
    stan["infakt"] = wynik
    return stan, "Pobieranie na żądanie: " + ("; ".join(linie) if linie else "bez zmian")


def importuj_infakt(stan, teraz, sucho=False, pelny=False, fabryka_klienta=None, firmy=None):
    """Import dla aktywnych firm (albo tylko `firmy`) → (stan["infakt"], linie do logu). Nie rzuca wyjątków.
    `sucho` z `firmy` sprawdza też firmy bez włączonego importu (pierwsza próba klucza)."""
    fabryka = fabryka_klienta or (lambda klucz: infakt.Klient(klucz, adres_infakt()))
    poprzedni = stan.get("infakt") or {}
    wynik = {"ostatnie": teraz, "wynik": "OK", "komunikat": None, "sucho": bool(sucho),
             "firmy": dict(poprzedni.get("firmy") or {}) if firmy else {},
             "odciski": dict(poprzedni.get("odciski") or {})}
    linie = []
    try:
        with db.polaczenie() as cn:
            konta = _konta(cn, firmy, tylko_aktywne=not (sucho and firmy))
            if not konta:
                wynik["wynik"] = "BRAK_KONT"
                return wynik, ["inFakt: brak firm z włączonym importem — pomijam"]
            for konto in konta:
                nazwa, firma_id = konto["firma"], konto["firma_id"]
                klucz = klucz_infakt(firma_id)
                blad = None
                try:
                    if not klucz:
                        raise infakt.BladInfakt(f"Brak INFAKT_KLUCZ_{firma_id} w zadania.env.")
                    znane = {"odciski": (poprzedni.get("odciski") or {}).get(str(firma_id), {})}
                    w, odciski = importuj_firme(cn, konto, fabryka(klucz), znane, sucho, pelny)
                    if odciski is not None:
                        wynik["odciski"][str(firma_id)] = odciski
                    wynik["firmy"][str(firma_id)] = dict(w, firma=nazwa, wynik="OK")
                    linie.append(f"inFakt {nazwa}: " + _opis_firmy(w, sucho))
                    opis_wyniku = wynik_slownie(w)
                    for przyklad in w.get("przyklady", []):
                        linie.append(f"  · {przyklad}")
                except (infakt.BladInfakt, db.BladBazy) as e:
                    opis_wyniku = None
                    blad = (e.komunikat if isinstance(e, db.BladBazy) else str(e))[:500]
                    wynik["wynik"] = "BLAD"
                    wynik["firmy"][str(firma_id)] = {"firma": nazwa, "wynik": "BLAD", "komunikat": blad}
                    linie.append(f"BŁĄD inFakt {nazwa}: {blad}")
                if not sucho:
                    try:
                        _wykonaj(cn, "stg.usp_ZapiszWynikInfakt", firma_id=firma_id, blad=blad,
                                 wynik=opis_wyniku, zlecenie=konto.get("zlecono"))
                    except db.BladBazy as e:
                        linie.append(f"BŁĄD zapisu statusu inFakt: {e.komunikat}")
    except db.BladBazy as e:
        wynik.update(wynik="BLAD", komunikat=e.komunikat[:500])
        linie.append(f"BŁĄD inFakt (baza): {e.komunikat}")
    if wynik["wynik"] == "BLAD" and not wynik["komunikat"]:
        wynik["komunikat"] = "; ".join(f"{f['firma']}: {f['komunikat']}" for f in wynik["firmy"].values()
                                       if f.get("wynik") == "BLAD")[:500]
    return wynik, linie


def _opis_firmy(w, sucho):
    czesci = [f"od {w['od']}", f"koszty {w['koszty_widziane']} (do wysłania {w['koszty_do_wyslania']},"
              f" z pojazdem {w.get('z_pojazdem', 0)})", f"składki {w['skladki']}", f"PIT {w['pit']}",
              f"JPK {w.get('jpk', 0)}"]
    if w["koszty_pominiete"]:
        czesci.append("pominięte: " + ", ".join(f"{k} {v}" for k, v in sorted(w["koszty_pominiete"].items())))
    if w["wyniki"]:
        czesci.append("wynik: " + ", ".join(f"{k} {v}" for k, v in sorted(w["wyniki"].items())))
    if w.get("vat_zaplacone"):
        czesci.append(f"VAT oznaczony jako zapłacony: {w['vat_zaplacone']} okr.")
    czesci.extend(w.get("ostrzezenia") or [])
    return ("[na sucho, bez zapisu] " if sucho else "") + "; ".join(czesci)


def przebieg(stan, teraz, miesiecy, infakt_krok=True, sucho=False, pelny=False, fabryka_klienta=None, firmy=None):
    """Jedno uruchomienie: generator, potem import inFakt. Zwraca (nowy stan, linia do logu).
    Nie rzuca wyjątków bazy. W trybie `sucho` generator nie jest uruchamiany, a baza nie jest zmieniana."""
    stan = dict(stan, ostatnie=teraz)
    if sucho:
        stan["infakt"], linie = importuj_infakt(stan, teraz, sucho=True, pelny=pelny, fabryka_klienta=fabryka_klienta,
                                                firmy=firmy)
        return stan, "\n".join(linie)
    try:
        dodane, baza, login = generuj_harmonogram(miesiecy)
    except db.BrakPolaczenia as e:
        przyczyna = db._przetlumacz(e.__cause__).komunikat if e.__cause__ is not None else ""
        komunikat = ("Brak połączenia z bazą — sprawdź kontener mssql_server i hasło w zadania.env"
                     + (f". {przyczyna}" if przyczyna else "."))
        stan.update(wynik="BLAD", komunikat=komunikat[:500])
        return stan, f"BŁĄD: {komunikat}"
    except db.BladBazy as e:
        komunikat = e.komunikat + (f" (błąd {e.numer})" if e.numer else "")
        stan.update(wynik="BLAD", komunikat=komunikat[:500])
        return stan, f"BŁĄD: {komunikat}"
    stan.update(wynik="OK", komunikat=None, dodane_terminy=dodane, baza=baza, login=login,
                ostatni_sukces=teraz, miesiecy=miesiecy)
    linia = f"OK: dodano {terminy_slownie(dodane)} (baza {baza}, login {login}, {miesiecy} mies. do przodu)"
    if infakt_krok:
        stan["infakt"], linie = importuj_infakt(stan, teraz, pelny=pelny, fabryka_klienta=fabryka_klienta, firmy=firmy)
        linia += "".join("\n" + l for l in linie)
    return stan, linia
