"""Buduje paczkę wydania budzet-X.Y.Z.zip z folderu źródłowego (wersja z app/config/wersja.py).

    python3 narzedzia/buduj_wydanie.py <folder źródłowy> <folder wyjściowy>
    np. w ~/Budzet/kod:  python3 narzedzia/buduj_wydanie.py . ../wydania
        → ../wydania/budzet-X.Y.Z/ (rozpakowane wydanie) i ../wydania/budzet-X.Y.Z.zip

Zawartość: aplikacja, instalator ze skryptami SQL, Docker, budzet.sh (NAS), „Zainstaluj na NAS.command” (Mac),
INSTRUKCJA.md, ZMIANY.md, wzory .env, pliki danych (pliki-danych/). Bez: __pycache__, sekretów (dane/secret_key,
*.sqlite3, *.env bez .przyklad), plików macOS. Skrypty .sh i .command z prawem wykonywania (zip z atrybutami Unix).
"""
import re
import shutil
import stat
import sys
import zipfile
from pathlib import Path

ZRODLO = Path(sys.argv[1])
DANE = Path(sys.argv[2])
WERSJA = re.search(r'WERSJA = "([0-9.]+)"', (ZRODLO / "app/config/wersja.py").read_text()).group(1)
NAZWA = f"budzet-{WERSJA}"
CEL = DANE

PLIKI = ["Zainstaluj na NAS.command", "budzet.sh", "INSTRUKCJA.md", "ZMIANY.md", "Dockerfile", "docker-compose.yml",
         "requirements.txt", "haslo.sh", "instaluj.sh", "budzet.env.przyklad", "zadania.env.przyklad",
         "instalacja.env.przyklad", "dane/README.txt", "sql-express/docker-compose.yml", "sql-express/sql.env.przyklad"]
DANE_PLIKI = ["dane_startowe.xlsx", "dane_startowe_test.xlsx", "dane_startowe_szablon.xlsx"]
POMIN = re.compile(r"(__pycache__|\.pyc$|\.DS_Store$|^\._|\.sqlite3$|secret_key$|\.env$)")
WYKONYWALNE = (".sh", ".command")


def kopiuj():
    folder = CEL / NAZWA
    if folder.resolve() == ZRODLO.resolve():
        sys.exit("Folder wyjściowy nie może być folderem źródłowym.")
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    for p in PLIKI:
        (folder / p).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ZRODLO / p, folder / p)
    for sciezka in sorted((ZRODLO / "app").rglob("*")):
        wzgl = sciezka.relative_to(ZRODLO)
        if any(POMIN.search(cz) for cz in wzgl.parts):
            continue
        if sciezka.is_dir():
            (folder / wzgl).mkdir(parents=True, exist_ok=True)
        else:
            (folder / wzgl).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(sciezka, folder / wzgl)
    (folder / "pliki-danych").mkdir()
    for p in DANE_PLIKI:
        shutil.copy2(ZRODLO / "pliki-danych" / p, folder / "pliki-danych" / p)
    (folder / "WERSJA").write_text(WERSJA + "\n")
    (folder / ".wydanie").write_text("Ten folder to wydanie (paczka) budżetu — instaluje się z niego, nie pracuje się w nim.\n")
    return folder


def spakuj(folder):
    zip_ = DANE / f"{NAZWA}.zip"
    zip_.unlink(missing_ok=True)
    with zipfile.ZipFile(zip_, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for sciezka in sorted(folder.rglob("*")):
            nazwa = f"{NAZWA}/{sciezka.relative_to(folder).as_posix()}"
            if sciezka.is_dir():
                info = zipfile.ZipInfo(nazwa + "/")
                info.external_attr = (stat.S_IFDIR | 0o755) << 16 | 0x10
                info.create_system = 3
                z.writestr(info, "")
                continue
            info = zipfile.ZipInfo.from_file(sciezka, nazwa)
            tryb = 0o755 if sciezka.name.endswith(WYKONYWALNE) else 0o644
            info.external_attr = (stat.S_IFREG | tryb) << 16
            info.create_system = 3
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, sciezka.read_bytes())
    return zip_


if __name__ == "__main__":
    folder = kopiuj()
    zip_ = spakuj(folder)
    plikow = sum(1 for p in folder.rglob("*") if p.is_file())
    print(f"{zip_} — {plikow} plików, {zip_.stat().st_size / 1024:.0f} KB, wersja {WERSJA}")
