"""Gdzie są pliki i jak połączyć się z serwerem (instalacja.env).

Folder budżetu (ten z docker-compose.yml):
- w kontenerze instalatora: /budzet (docker-compose.yml montuje tam cały folder),
- poza Dockerem: dwa poziomy nad tym plikiem (budzet/app/instalator → budzet),
- albo zmienna INSTALATOR_FOLDER.

Hasło loginu instalatora (sa): zmienna INSTALATOR_HASLO (budzet.sh podaje ją tylko na czas jednego
polecenia — hasło nie trafia do żadnego pliku) albo DB_PASSWORD w instalacja.env (sudo sh haslo.sh
instalacja.env; instalator usuwa je po udanym przebiegu). Brak instalacja.env, a jest budzet.env
(np. po przywróceniu z kopii) — serwer i baza z budzet.env.
"""
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

TUTAJ = Path(__file__).resolve().parent
SKRYPTY = TUTAJ / "sql"
DOMYSLNA_BAZA = "budzet_dom"


def folder_budzetu():
    if os.environ.get("INSTALATOR_FOLDER"):
        return Path(os.environ["INSTALATOR_FOLDER"])
    if Path("/budzet/docker-compose.yml").is_file():
        return Path("/budzet")
    return TUTAJ.parent.parent


class BladKonfiguracji(Exception):
    pass


_LINIA = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")


def czytaj_env(sciezka):
    """Plik KLUCZ=wartość jak w docker compose: # komentarz, wartość w '…' dosłownie, w "…" bez cudzysłowów."""
    wynik = {}
    for linia in Path(sciezka).read_text(encoding="utf-8").splitlines():
        if not linia.strip() or linia.lstrip().startswith("#"):
            continue
        m = _LINIA.match(linia)
        if not m:
            continue
        klucz, wartosc = m.groups()
        if len(wartosc) >= 2 and wartosc[0] == wartosc[-1] and wartosc[0] in "'\"":
            wartosc = wartosc[1:-1]
        else:
            wartosc = re.sub(r"\s+#.*$", "", wartosc)
        wynik[klucz] = wartosc
    return wynik


def zapisz_env(sciezka, zmiany, wzor=None, usun=()):
    """Zmienia albo dopisuje klucze w pliku .env (reszta linii bez zmian); hasła w apostrofach; uprawnienia 600.

    Gdy pliku nie ma, punktem wyjścia jest `wzor` (np. budzet.env.przyklad)."""
    sciezka = Path(sciezka)
    zrodlo = sciezka if sciezka.is_file() and sciezka.stat().st_size else (Path(wzor) if wzor and Path(wzor).is_file() else None)
    linie = zrodlo.read_text(encoding="utf-8").splitlines() if zrodlo else []
    zostalo = dict(zmiany)
    nowe = []
    for linia in linie:
        m = _LINIA.match(linia)
        if m and not linia.lstrip().startswith("#"):
            klucz = m.group(1)
            if klucz in usun:
                continue
            if klucz in zostalo:
                nowe.append(f"{klucz}={_wartosc_env(klucz, zostalo.pop(klucz))}")
                continue
        nowe.append(linia)
    for klucz, wartosc in zostalo.items():
        nowe.append(f"{klucz}={_wartosc_env(klucz, wartosc)}")
    tymczasowy = sciezka.with_name(sciezka.name + ".nowy")
    stara_maska = os.umask(0o077)
    try:
        tymczasowy.write_text("\n".join(nowe) + "\n", encoding="utf-8")
        os.chmod(tymczasowy, 0o600)
        os.replace(tymczasowy, sciezka)
    finally:
        os.umask(stara_maska)


def _wartosc_env(klucz, wartosc):
    wartosc = "" if wartosc is None else str(wartosc)
    if "PASSWORD" in klucz or "HASLO" in klucz:
        if "'" in wartosc:
            raise BladKonfiguracji(f"{klucz}: hasło nie może zawierać apostrofu.")
        return f"'{wartosc}'"
    return wartosc


@dataclass
class Konfiguracja:
    folder: Path
    plik_danych: Path
    plik_env: Path
    serwer: str = ""
    port: str = "1433"
    baza: str = DOMYSLNA_BAZA
    login: str = "sa"
    haslo: str = ""
    sterownik: str = "ODBC Driver 18 for SQL Server"
    zaufaj_certyfikatowi: bool = True
    serwer_aplikacji: str = ""          # adres serwera widziany z kontenera aplikacji (puste = jak serwer)
    port_aplikacji: str = ""
    przelacz_aplikacje: bool = True     # budzet.env i zadania.env wskażą nową bazę
    surowe: dict = field(default_factory=dict)

    @property
    def windows_auth(self):
        return not self.login

    def opis_serwera(self):
        return f"{self.serwer}{',' + self.port if self.port else ''}"


def _tak(tekst, domyslnie):
    if tekst is None or str(tekst).strip() == "":
        return domyslnie
    return str(tekst).strip().lower() in ("1", "tak", "true", "yes", "t")


def sprawdz_nazwe_bazy(baza):
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,99}", baza or ""):
        raise BladKonfiguracji(f"BAZA={baza}: nazwa bazy — litery, cyfry i podkreślnik, na początku litera.")
    if baza.lower() in ("master", "model", "msdb", "tempdb"):
        raise BladKonfiguracji(f"BAZA={baza}: to baza systemowa SQL Servera — wybierz inną nazwę, np. {DOMYSLNA_BAZA}.")


def wczytaj(plik_danych=None, plik_env=None, wymagaj_serwera=True, baza=None):
    folder = folder_budzetu()
    plik_danych = Path(plik_danych) if plik_danych else folder / "dane_startowe.xlsx"
    plik_env = Path(plik_env) if plik_env else folder / "instalacja.env"
    k = Konfiguracja(folder=folder, plik_danych=plik_danych, plik_env=plik_env)
    if plik_env.is_file():
        e = czytaj_env(plik_env)
        k.surowe = e
        k.serwer = e.get("SERWER", "").strip()
        k.port = e.get("PORT", "1433").strip()
        k.baza = e.get("BAZA", DOMYSLNA_BAZA).strip() or DOMYSLNA_BAZA
        k.login = e.get("DB_USER", "sa").strip()
        k.haslo = e.get("DB_PASSWORD", "")
        k.sterownik = e.get("DB_DRIVER", k.sterownik).strip() or k.sterownik
        k.zaufaj_certyfikatowi = _tak(e.get("DB_TRUST_CERT"), True)
        k.serwer_aplikacji = e.get("APLIKACJA_SERWER", "").strip()
        k.port_aplikacji = e.get("APLIKACJA_PORT", "").strip()
        k.przelacz_aplikacje = _tak(e.get("PRZELACZ_APLIKACJE"), True)
    elif (folder / "budzet.env").is_file() and (folder / "budzet.env").stat().st_size:
        e = czytaj_env(folder / "budzet.env")      # po przywróceniu z kopii albo gdy instalacja.env usunięto
        k.serwer = e.get("DB_HOST", "").strip()
        k.port = e.get("DB_PORT", "1433").strip()
        k.baza = e.get("DB_NAME", DOMYSLNA_BAZA).strip() or DOMYSLNA_BAZA
        k.zaufaj_certyfikatowi = _tak(e.get("DB_TRUST_CERT"), True)
        k.przelacz_aplikacje = False
    elif wymagaj_serwera:
        raise BladKonfiguracji(
            f"Brak pliku {plik_env}. Uruchom: sudo sh budzet.sh (sam go przygotuje) albo skopiuj "
            "instalacja.env.przyklad jako instalacja.env i wpisz serwer oraz nazwę bazy.")
    if baza:
        k.baza = baza
    if os.environ.get("INSTALATOR_HASLO"):
        k.haslo = os.environ["INSTALATOR_HASLO"]
    sprawdz_nazwe_bazy(k.baza)
    if wymagaj_serwera:
        if not k.serwer:
            raise BladKonfiguracji("instalacja.env: wpisz SERWER (np. 10.0.0.5, mssql albo localhost\\SQLEXPRESS).")
        if k.login and not k.haslo:
            raise BladKonfiguracji(
                f"Brak hasła loginu {k.login}. Najprościej: sudo sh budzet.sh (zapyta o nie). Ręcznie: "
                "sudo sh haslo.sh instalacja.env (poza Dockerem: linia DB_PASSWORD='…' w instalacja.env).")
    return k
