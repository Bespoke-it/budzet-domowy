"""Kopie zapasowe: baza budżetu (BACKUP DATABASE) i dane aplikacji (konta logowania) — raz w tygodniu.

Robi je zadanie nocne (kontener budzet_zadania; login budzet_zadania ma prawo BACKUP DATABASE od wersji 19
bazy) zaraz po przebiegu nocnym w dniu KOPIA_DZIEN, a ręcznie: python manage.py kopia (budzet.sh → Kopia).

1. BACKUP DATABASE <baza> TO DISK = '<KOPIA_SQL>/<baza>_RRRR-MM-DD_GGMM.bak' WITH CHECKSUM — KOPIA_SQL to folder
   kopii widziany przez SQL Server. budzet.sh zakłada go w danych kontenera SQL Servera (mssql_server) i podłącza
   ten sam folder do zadania jako /kopie_sql, więc hasło sa nie jest potrzebne.
2. Plik przenoszony do /kopie (= folder kopie/ obok aplikacji na NAS-ie), uprawnienia 600.
3. Obok: aplikacja_RRRR-MM-DD_GGMM.tar.gz — konta logowania i sesje (aplikacja.sqlite3), klucz sesji, stan zadania.
   Pliki .env (hasła, klucze inFakt) nie trafiają do kopii — przy odtwarzaniu instalator nadaje nowe hasła.
4. Porządki: kopie starsze niż KOPIA_DNI (60) dni są usuwane, ale zawsze zostają 3 najnowsze (gdyby kopie
   przestały się robić, stare nie znikną).

Bez KOPIA_SQL (SQL Server poza tym NAS-em) kopia zostaje w domyślnym folderze kopii SQL Servera pod jedną z 9 nazw
(rotacja tygodniowa, nic nie rośnie) — Status pokazuje wtedy, że kopia nie trafiła do folderu kopie/.
Wynik ostatniej kopii: DANE_DIR/kopie.json (czyta go ekran Status).
"""
import json
import logging
import os
import re
import shutil
import sqlite3
import tarfile
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from . import db

log = logging.getLogger("budzet")

PLIK_STANU = "kopie.json"
ROTACJA_SQL = 9                       # tygodnie w trybie bez folderu kopie/ (≈ 63 dni)
ZALEGLA_PO = timedelta(days=7, hours=12)
WZOR_BAZY = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,99}$")
WZOR_FOLDERU = re.compile(r"^[A-Za-z0-9_./\\: -]+$")
WZOR_PLIKU = re.compile(r"^(?P<baza>[A-Za-z][A-Za-z0-9_]*?)_(?P<data>\d{4}-\d{2}-\d{2})_(?P<godz>\d{4})"
                        r"(?:_(?P<powod>[a-z0-9-]+))?\.bak$")
WZOR_APLIKACJI = re.compile(r"^aplikacja_(?P<data>\d{4}-\d{2}-\d{2})_(?P<godz>\d{4})(?:_(?P<powod>[a-z0-9-]+))?\.tar\.gz$")
WZOR_POWODU = re.compile(r"^[a-z0-9-]{1,30}$")
DNI_TYGODNIA = ("", "poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela")


class BladKopii(Exception):
    pass


def ustawienia():
    return settings.KOPIE


def _q(nazwa):
    return "[" + nazwa.replace("]", "]]") + "]"


def _lit(tekst):
    return "N'" + str(tekst).replace("'", "''") + "'"


# ------------------------------------------------------------------ stan (kopie.json)

def _plik_stanu():
    return settings.DANE_DIR / PLIK_STANU


def wczytaj_stan():
    try:
        stan = json.loads(_plik_stanu().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    for pole in ("ostatnia", "ostatnia_udana", "najnowsza", "najstarsza"):
        if stan.get(pole):
            try:
                stan[pole] = datetime.fromisoformat(stan[pole])
            except ValueError:
                stan[pole] = None
    return stan


def zapisz_stan(stan):
    plik = _plik_stanu()
    tymczasowy = plik.with_suffix(".tmp")
    tymczasowy.write_text(json.dumps(stan, ensure_ascii=False, indent=2,
                                     default=lambda o: o.isoformat() if hasattr(o, "isoformat") else str(o)),
                          encoding="utf-8")
    os.replace(tymczasowy, plik)


def czy_pora(stan, teraz):
    """Kopia należy się w dniu KOPIA_DZIEN (raz), po zaległości ponad 7,5 dnia albo gdy jeszcze żadnej nie było."""
    dzien = ustawienia()["DZIEN"]
    if not dzien:
        return False
    ostatnia = stan.get("ostatnia_udana")
    if ostatnia is None:
        return True
    minelo = teraz - ostatnia
    if timezone.localtime(teraz).isoweekday() == dzien and minelo > timedelta(hours=20):
        return True
    return minelo > ZALEGLA_PO


def opis_harmonogramu():
    k = ustawienia()
    if not k["DZIEN"]:
        return "automatyczne kopie wyłączone (KOPIA_DZIEN=0)"
    dzien = DNI_TYGODNIA[k["DZIEN"]] if 1 <= k["DZIEN"] <= 7 else f"dzień {k['DZIEN']}"
    return f"co tydzień ({dzien}, po przebiegu nocnym), przechowywane {k['DNI']} dni"


# ------------------------------------------------------------------ lista i porządki

def _kiedy(m):
    return datetime.strptime(f"{m.group('data')} {m.group('godz')}", "%Y-%m-%d %H%M")


def lista(folder=None):
    """Kopie w folderze kopie/ od najnowszej: [{plik, rodzaj (baza|aplikacja), baza, kiedy, rozmiar, powod}]."""
    folder = Path(folder or ustawienia()["DIR"])
    wynik = []
    try:
        pliki = list(folder.iterdir())
    except OSError:
        return []
    for p in pliki:
        if not p.is_file():
            continue
        m = WZOR_PLIKU.match(p.name)
        if m:
            wynik.append({"plik": p.name, "rodzaj": "baza", "baza": m.group("baza"), "kiedy": _kiedy(m),
                          "rozmiar": p.stat().st_size, "powod": m.group("powod")})
            continue
        m = WZOR_APLIKACJI.match(p.name)
        if m:
            wynik.append({"plik": p.name, "rodzaj": "aplikacja", "baza": None, "kiedy": _kiedy(m),
                          "rozmiar": p.stat().st_size, "powod": m.group("powod")})
    return sorted(wynik, key=lambda k: (k["kiedy"], k["plik"]), reverse=True)


def porzadki(teraz, folder=None):
    """Usuwa kopie starsze niż KOPIA_DNI; w każdej grupie (baza / dane aplikacji) zostaje MINIMUM najnowszych."""
    k = ustawienia()
    folder = Path(folder or k["DIR"])
    granica = timezone.localtime(teraz).replace(tzinfo=None) - timedelta(days=k["DNI"])
    grupy = {}
    for kopia in lista(folder):
        grupy.setdefault((kopia["rodzaj"], kopia["baza"]), []).append(kopia)
    usuniete = []
    for kopie in grupy.values():                 # już od najnowszej
        for kopia in kopie[k["MINIMUM"]:]:
            if kopia["kiedy"] < granica:
                try:
                    (folder / kopia["plik"]).unlink()
                    usuniete.append(kopia["plik"])
                except OSError as e:
                    log.warning("Nie mogę usunąć starej kopii %s: %s", kopia["plik"], e)
    return usuniete


def podsumowanie(baza=None, folder=None):
    kopie = [k for k in lista(folder) if k["rodzaj"] == "baza" and (baza is None or k["baza"] == baza)]
    return {"kopii": len(kopie), "najnowsza": kopie[0]["kiedy"] if kopie else None,
            "najstarsza": kopie[-1]["kiedy"] if kopie else None,
            "rozmiar_razem": sum(k["rozmiar"] for k in lista(folder))}


# ------------------------------------------------------------------ wykonanie

def _backup(baza, sciezka, opis):
    """BACKUP DATABASE (bez transakcji — połączenie ma autocommit); komunikaty odbierane do końca,
    bo przerwanie odbioru może przerwać kopię."""
    pyodbc = db._odbc()
    with db.polaczenie() as cn:
        try:
            k = cn.cursor()
            k.execute("SELECT CAST(SERVERPROPERTY('EngineEdition') AS INT)")
            edycja = k.fetchone()[0]
            kompresja = ", COMPRESSION" if edycja not in (4,) else ""        # Express nie kompresuje kopii
            k.execute(f"BACKUP DATABASE {_q(baza)} TO DISK = {_lit(sciezka)} "
                      f"WITH FORMAT, INIT, CHECKSUM{kompresja}, NAME = {_lit(opis)};")
            while k.nextset():
                pass
        except pyodbc.Error as e:
            blad = db._przetlumacz(e)
            if blad.numer == 262 or "permission" in blad.komunikat.lower():
                raise BladKopii("Login zadania nie ma prawa BACKUP DATABASE — baza bez wersji 19 "
                                "(sudo sh budzet.sh → Aktualizacja).") from e
            raise BladKopii(f"SQL Server: {blad.komunikat}" + (f" (błąd {blad.numer})" if blad.numer else "")) from e


def _informacje_serwera():
    w = db.jeden("SELECT DB_NAME() AS baza, CAST(SERVERPROPERTY('InstanceDefaultBackupPath') AS NVARCHAR(400)) AS folder")
    return w["baza"], (w["folder"] or "/var/opt/mssql/data/")


def _kopia_aplikacji(cel):
    """aplikacja.sqlite3 (spójna kopia przez API SQLite), secret_key, zadania.json → tar.gz (600)."""
    dane = settings.DANE_DIR
    stara_maska = os.umask(0o077)
    try:
        with tempfile.TemporaryDirectory() as tmp, tarfile.open(cel, "w:gz") as tar:
            baza = dane / "aplikacja.sqlite3"
            if baza.is_file():
                kopia = Path(tmp) / "aplikacja.sqlite3"
                zrodlo, docel = sqlite3.connect(baza), sqlite3.connect(kopia)
                try:
                    zrodlo.backup(docel)
                finally:
                    docel.close()
                    zrodlo.close()
                tar.add(kopia, arcname="aplikacja.sqlite3")
            for nazwa in ("secret_key", "zadania.json"):
                if (dane / nazwa).is_file():
                    tar.add(dane / nazwa, arcname=nazwa)
        os.chmod(cel, 0o600)
    finally:
        os.umask(stara_maska)


def wykonaj(teraz=None, powod=None):
    """Kopia bazy i danych aplikacji teraz → wynik (słownik, zapisany też w kopie.json). Nie rzuca wyjątków."""
    teraz = teraz or timezone.now()
    k = ustawienia()
    lok = timezone.localtime(teraz)
    stan = wczytaj_stan()
    wynik = {"ostatnia": teraz, "ostatnia_udana": stan.get("ostatnia_udana"), "wynik": "OK", "komunikat": None,
             "powod": powod, "harmonogram": opis_harmonogramu()}
    try:
        if powod and not WZOR_POWODU.match(powod):
            raise BladKopii("Powód kopii: małe litery, cyfry i myślnik (np. przed-aktualizacja).")
        try:
            baza, folder_domyslny = _informacje_serwera()
        except db.BladBazy as e:
            raise BladKopii(f"Brak połączenia z bazą: {e.komunikat}") from e
        if not WZOR_BAZY.match(baza or ""):
            raise BladKopii(f"Nazwa bazy {baza!r} nie nadaje się na nazwę pliku kopii.")
        k["DIR"].mkdir(parents=True, exist_ok=True)
        folder_sql = k["SQL"] or folder_domyslny
        if not WZOR_FOLDERU.match(folder_sql):
            raise BladKopii(f"KOPIA_SQL={folder_sql!r}: niedozwolone znaki w ścieżce.")
        if k["SQL"]:
            nazwa = f"{baza}_{lok:%Y-%m-%d_%H%M}" + (f"_{powod}" if powod else "") + ".bak"
        else:                                    # bez wspólnego folderu: 9 nazw na zmianę, nic nie przybywa
            nazwa = f"{baza}_kopia_{(lok.date().toordinal() // 7) % ROTACJA_SQL}.bak"
        sep = "\\" if "\\" in folder_sql and "/" not in folder_sql else "/"
        sciezka_sql = folder_sql.rstrip("/\\") + sep + nazwa
        _backup(baza, sciezka_sql, f"budzet {baza} {lok:%Y-%m-%d %H:%M}" + (f" {powod}" if powod else ""))
        wynik.update(baza=baza, plik=nazwa, sciezka_sql=sciezka_sql)
        if k["SQL"]:
            zrodlo = Path(k["SQL_DIR"]) / nazwa
            if not zrodlo.is_file():
                raise BladKopii(f"SQL Server zapisał kopię w {sciezka_sql}, ale zadanie nie widzi jej w {k['SQL_DIR']} — "
                                "folder kopii SQL Servera nie jest podłączony (sudo sh budzet.sh → Kopia zapasowa teraz — "
                                "ustawi foldery).")
            cel = Path(k["DIR"]) / nazwa
            shutil.copyfile(zrodlo, cel)
            os.chmod(cel, 0o600)
            zrodlo.unlink()
            wynik.update(gdzie="kopie", rozmiar=cel.stat().st_size)
        else:
            wynik.update(gdzie="sql", rozmiar=None,
                         komunikat=f"Kopia bazy została w SQL Serverze ({sciezka_sql}) — folder kopii nie jest "
                                   "ustawiony (KOPIA_SQL), więc nie trafiła do folderu kopie/.")
        aplikacja = f"aplikacja_{lok:%Y-%m-%d_%H%M}" + (f"_{powod}" if powod else "") + ".tar.gz"
        _kopia_aplikacji(Path(k["DIR"]) / aplikacja)
        wynik["plik_aplikacji"] = aplikacja
        wynik["usuniete"] = porzadki(teraz)
        wynik.update(podsumowanie(baza))
        wynik["ostatnia_udana"] = teraz
    except (BladKopii, OSError, tarfile.TarError, sqlite3.Error) as e:
        wynik.update(wynik="BLAD", komunikat=str(e)[:500])
        log.error("Kopia zapasowa: %s", e)
    zapisz_stan(wynik)
    return wynik


def opis_wyniku(w):
    """Jedna linia do logu i dla budzet.sh."""
    if w["wynik"] != "OK":
        return f"BŁĄD kopii zapasowej: {w['komunikat']}"
    if w.get("gdzie") == "sql":
        return f"Kopia {w['plik']} — {w['komunikat']}"
    mb = (w.get("rozmiar") or 0) / 1024 / 1024
    tekst = f"Kopia zapasowa: {w['plik']} ({mb:.1f} MB) + {w['plik_aplikacji']}; w folderze kopie: {w['kopii']}"
    if w.get("usuniete"):
        tekst += f", usunięte stare: {len(w['usuniete'])}"
    return tekst
