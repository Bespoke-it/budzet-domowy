"""Połączenie z SQL Serverem (pyodbc) i operacje instalatora: baza, skrypty, loginy.

Działa z każdym SQL Serverem 2017+: kontener Dockera (NAS, Mac, PC), Windows (Express, Developer),
nazwana instancja (SERWER=localhost\\SQLEXPRESS, PORT puste). Logowanie loginem SQL z rolą sysadmin
(zwykle sa) albo — na Windows — kontem Windows (DB_USER puste).
"""
import re

from . import skrypty

# login → (rola w bazie, plik .env aplikacji, do czego)
TECHNICZNE = {
    "app_frontend": ("rola_aplikacja", "budzet.env", "aplikacja"),
    "budzet_zadania": ("rola_zadania", "zadania.env", "zadanie nocne"),
    "rpt_reader": ("rola_raporty", None, "Power BI (tylko odczyt widoków rpt)"),
    "budzet_admin": ("db_owner", None, "SSMS — właściciel bazy (zmiany ręczne, skrypty)"),
}
MIN_WERSJA = 14   # SQL Server 2017: STRING_AGG, CREATE OR ALTER, tabele temporalne


class BladSerwera(Exception):
    pass


class BladLogowania(BladSerwera):
    """SQL Server odrzucił login lub hasło (budzet.sh pyta wtedy o hasło sa jeszcze raz)."""


def _odbc():
    try:
        import pyodbc
    except ImportError as e:
        raise BladSerwera("Brak biblioteki pyodbc — w Dockerze jest w obrazie; poza nim: pip install -r requirements.txt "
                          "i Microsoft ODBC Driver 18 for SQL Server.") from e
    return pyodbc


def q(nazwa):
    """[nazwa] dla T-SQL."""
    return "[" + nazwa.replace("]", "]]") + "]"


def _czysty(tekst):
    """„[Microsoft][ODBC Driver 18 for SQL Server][SQL Server]Treść (50000) (SQLExecDirectW)” → „Treść”."""
    t = tekst.split("]")[-1] if "]" in tekst else tekst
    return re.sub(r"\s*\((?:\d+|SQL\w+)\)\s*", " ", t).strip()


def tlumacz(blad):
    """pyodbc.Error → najważniejszy komunikat z SQL Servera (z numerem błędu, gdy jest)."""
    tekst = blad.args[1] if len(blad.args) > 1 else str(blad)
    znalezione = []
    for fragment in tekst.split("[SQL Server]")[1:]:
        fragment = fragment.split("[Microsoft]")[0]
        m = re.search(r"\((\d{3,6})\)", fragment)
        znalezione.append((int(m.group(1)) if m else None, _czysty(fragment)))
    for numer, t in znalezione:
        if numer and 50000 <= numer < 52000:
            return t
    if znalezione:
        numer, t = znalezione[0]
        return f"{t}" + (f" (błąd {numer})" if numer else "")
    return _czysty(tekst)


class Serwer:
    def __init__(self, konfiguracja, wypisz=print):
        self.k = konfiguracja
        self.wypisz = wypisz

    # --- połączenie -------------------------------------------------------------
    def _parametry(self, baza):
        k = self.k
        czesci = [f"DRIVER={{{k.sterownik}}}", f"SERVER={k.serwer}{',' + k.port if k.port else ''}",
                  f"DATABASE={baza}", "Encrypt=yes", "TrustServerCertificate=" + ("yes" if k.zaufaj_certyfikatowi else "no"),
                  "APP=budzet-instalator"]
        if k.windows_auth:
            czesci.append("Trusted_Connection=yes")
        else:
            czesci += [f"UID={k.login}", "PWD={" + k.haslo.replace("}", "}}") + "}"]
        return ";".join(czesci)

    def polacz(self, baza="master"):
        pyodbc = _odbc()
        try:
            return pyodbc.connect(self._parametry(baza), autocommit=True, timeout=15)
        except pyodbc.Error as e:
            t = " ".join(str(a) for a in e.args)
            if ("18456" in t or "Login failed" in t) and "Cannot open database" not in t:
                raise BladLogowania(self._opis_polaczenia(e, baza)) from e
            raise BladSerwera(self._opis_polaczenia(e, baza)) from e

    def _opis_polaczenia(self, e, baza):
        t = " ".join(str(a) for a in e.args)
        gdzie = self.k.opis_serwera()
        if "Can't open lib" in t or "Data source name not found" in t or "IM002" in t:
            return (f"Brak sterownika ODBC „{self.k.sterownik}”. Zainstaluj Microsoft ODBC Driver 18 for SQL Server "
                    "albo wpisz w instalacja.env DB_DRIVER z nazwą zainstalowanego sterownika.")
        if "18456" in t or "Login failed" in t:
            if baza != "master" and "Cannot open database" in t:
                return f"Login {self.k.login} nie ma dostępu do bazy {baza}."
            return (f"SQL Server odrzucił logowanie {self.k.login or '(konto Windows)'} na {gdzie} — sprawdź hasło "
                    "(budzet.sh zapyta o nie ponownie; ręcznie: sudo sh haslo.sh instalacja.env) oraz czy serwer "
                    "przyjmuje logowanie SQL (tryb mieszany).")
        if "4060" in t:
            return f"Nie mogę otworzyć bazy {baza} na {gdzie}."
        if "SSL" in t or "certificate" in t.lower():
            return (f"Połączenie szyfrowane z {gdzie} się nie udało (certyfikat). Przy własnym certyfikacie serwera "
                    "zostaw DB_TRUST_CERT=1 w instalacja.env.")
        if "08001" in t or "HYT00" in t or "timeout" in t.lower() or "TCP Provider" in t or "not found" in t.lower():
            return (f"Nie mogę połączyć się z SQL Serverem {gdzie}. Sprawdź SERWER i PORT w instalacja.env, czy serwer "
                    "działa (kontener / usługa SQL Server) i czy zapora przepuszcza port. Nazwana instancja "
                    "(np. localhost\\SQLEXPRESS): PORT zostaw pusty i włącz SQL Server Browser.")
        return f"Połączenie z {gdzie} się nie udało: {tlumacz(e)}"

    # --- wykonanie ---------------------------------------------------------------
    def wykonaj(self, cn, sql, opis=""):
        """Partia T-SQL → (pierwszy zestaw wierszy albo None, komunikaty PRINT). Błąd → BladSerwera."""
        pyodbc = _odbc()
        kursor = cn.cursor()
        komunikaty, wiersze = [], None
        try:
            kursor.execute(sql)
            while True:
                komunikaty += [_czysty(m[1]) for m in (getattr(kursor, "messages", None) or [])]
                if kursor.description is not None and wiersze is None:
                    wiersze = [tuple(w) for w in kursor.fetchall()]
                if not kursor.nextset():
                    break
        except pyodbc.Error as e:
            raise BladSerwera((f"{opis}: " if opis else "") + tlumacz(e)) from e
        finally:
            try:
                kursor.close()
            except Exception:
                pass
        return wiersze, komunikaty

    def wartosc(self, cn, sql):
        wiersze, _ = self.wykonaj(cn, sql)
        return wiersze[0][0] if wiersze else None

    # --- serwer i baza ---------------------------------------------------------------
    def sprawdz_serwer(self, cn):
        w, _ = self.wykonaj(cn, "SELECT CAST(SERVERPROPERTY('ProductVersion') AS NVARCHAR(40)), "
                                "CAST(SERVERPROPERTY('Edition') AS NVARCHAR(128)), IS_SRVROLEMEMBER('sysadmin'), "
                                "CAST(SERVERPROPERTY('IsIntegratedSecurityOnly') AS INT), SUSER_SNAME()")
        wersja, edycja, sysadmin, tylko_windows, kto = w[0]
        major = int(str(wersja).split(".")[0])
        if major < MIN_WERSJA:
            raise BladSerwera(f"SQL Server {wersja} jest za stary — potrzebny 2017 (14.x) lub nowszy.")
        if sysadmin != 1:
            raise BladSerwera(f"Login {kto} nie ma roli sysadmin — instalator zakłada bazę i loginy. Użyj sa "
                              "(albo innego loginu z rolą sysadmin) w instalacja.env.")
        if tylko_windows == 1:
            raise BladSerwera("Serwer przyjmuje tylko logowanie Windows. Aplikacja łączy się loginem SQL — w SSMS: "
                              "Właściwości serwera → Zabezpieczenia → „Tryb uwierzytelniania SQL Server i Windows”, "
                              "potem restart usługi SQL Server.")
        return {"wersja": wersja, "edycja": edycja, "login": kto}

    def baza_istnieje(self, cn, baza):
        return self.wartosc(cn, f"SELECT DB_ID(N'{baza}')") is not None

    def tabel_w_bazie(self, baza):
        cn = self.polacz(baza)
        try:
            return self.wartosc(cn, "SELECT COUNT(*) FROM sys.tables WHERE is_ms_shipped = 0")
        finally:
            cn.close()

    def utworz_baze(self, cn, baza):
        self.wykonaj(cn, f"CREATE DATABASE {q(baza)} COLLATE Polish_100_CI_AS;", f"Zakładanie bazy {baza}")
        self.wykonaj(cn, f"ALTER DATABASE {q(baza)} SET RECOVERY SIMPLE;", "Model odzyskiwania")

    def usun_baze(self, cn, baza):
        self.wykonaj(cn, f"IF DB_ID(N'{baza}') IS NOT NULL BEGIN ALTER DATABASE {q(baza)} SET SINGLE_USER WITH ROLLBACK "
                         f"IMMEDIATE; DROP DATABASE {q(baza)}; END;", f"Usuwanie bazy {baza}")

    def wersje(self, cn):
        if self.wartosc(cn, "SELECT OBJECT_ID(N'audit.wersja_schematu', N'U')") is None:
            return set()
        w, _ = self.wykonaj(cn, "SELECT wersja FROM audit.wersja_schematu")
        return {r[0] for r in w or []}

    # --- przywracanie z kopii ------------------------------------------------------
    def naglowek_kopii(self, cn, sciezka):
        """RESTORE HEADERONLY + FILELISTONLY → (opis kopii, [(nazwa logiczna, typ D/L)])."""
        z = lit_sciezki(sciezka)
        pyodbc = _odbc()
        k = cn.cursor()
        try:
            k.execute(f"RESTORE HEADERONLY FROM DISK = {z};")
            while k.description is None and k.nextset():
                pass
            kolumny = [c[0] for c in k.description]
            wiersze = [dict(zip(kolumny, w)) for w in k.fetchall()]
            while k.nextset():
                pass
            k.execute(f"RESTORE FILELISTONLY FROM DISK = {z};")
            while k.description is None and k.nextset():
                pass
            kolumny = [c[0] for c in k.description]
            pliki = [dict(zip(kolumny, w)) for w in k.fetchall()]
            while k.nextset():
                pass
        except pyodbc.Error as e:
            raise BladSerwera(f"Nie mogę odczytać kopii {sciezka}: {tlumacz(e)}") from e
        finally:
            k.close()
        pelne = [w for w in wiersze if w.get("BackupType") == 1]
        if not pelne:
            raise BladSerwera(f"{sciezka}: to nie jest pełna kopia bazy (BACKUP DATABASE).")
        if len(wiersze) > 1:
            raise BladSerwera(f"{sciezka}: plik zawiera {len(wiersze)} kopii — budzet.sh zapisuje jedną na plik.")
        return pelne[-1], [(p["LogicalName"], p["Type"]) for p in pliki]

    def pliki_bazy(self, cn, baza):
        """Fizyczne pliki istniejącej bazy: {'D': [ścieżki danych], 'L': [ścieżki logu]}."""
        w, _ = self.wykonaj(cn, f"SELECT type_desc, physical_name FROM sys.master_files "
                                f"WHERE database_id = DB_ID(N'{baza}') ORDER BY file_id")
        wynik = {"D": [], "L": []}
        for typ, sciezka in w or []:
            wynik["L" if typ == "LOG" else "D"].append(sciezka)
        return wynik

    def domyslne_foldery(self, cn):
        w, _ = self.wykonaj(cn, "SELECT CAST(SERVERPROPERTY('InstanceDefaultDataPath') AS NVARCHAR(400)), "
                                "CAST(SERVERPROPERTY('InstanceDefaultLogPath') AS NVARCHAR(400))")
        dane, logi = w[0] if w else (None, None)
        dane = dane or "/var/opt/mssql/data/"
        return dane, logi or dane

    def przywroc(self, cn, baza, sciezka, pliki_logiczne, z_suma_kontrolna):
        """RESTORE DATABASE baza z pliku; pliki fizyczne: istniejącej bazy albo nowe w folderach domyślnych."""
        obecne = self.pliki_bazy(cn, baza) if self.baza_istnieje(cn, baza) else {"D": [], "L": []}
        folder_d, folder_l = self.domyslne_foldery(cn)
        przesun, licznik = [], {"D": 0, "L": 0}
        for nazwa, typ in pliki_logiczne:
            t = "L" if typ == "L" else "D"
            i = licznik[t]
            licznik[t] += 1
            if i < len(obecne[t]):
                cel = obecne[t][i]
            elif t == "L":
                cel = _sciezka(folder_l, f"{baza}_log" + (f"_{i}" if i else "") + ".ldf")
            else:
                cel = _sciezka(folder_d, baza + (f"_{i}" if i else "") + (".mdf" if i == 0 else ".ndf"))
            przesun.append(f"MOVE N'{nazwa.replace(chr(39), chr(39) * 2)}' TO {lit_sciezki(cel)}")
        opcje = ["REPLACE", "RECOVERY"] + (["CHECKSUM"] if z_suma_kontrolna else []) + przesun
        if obecne["D"]:
            self.wykonaj(cn, f"ALTER DATABASE {q(baza)} SET SINGLE_USER WITH ROLLBACK IMMEDIATE;",
                         f"Odłączanie połączeń z bazą {baza}")
        try:
            self.wykonaj(cn, f"RESTORE DATABASE {q(baza)} FROM DISK = {lit_sciezki(sciezka)} WITH " + ", ".join(opcje) + ";",
                         f"Przywracanie bazy {baza}")
        except BladSerwera:
            if obecne["D"]:
                try:
                    self.wykonaj(cn, f"ALTER DATABASE {q(baza)} SET MULTI_USER;")
                except BladSerwera:
                    pass
            raise
        self.wykonaj(cn, f"ALTER DATABASE {q(baza)} SET MULTI_USER; ALTER DATABASE {q(baza)} SET RECOVERY SIMPLE;",
                     "Ustawienia przywróconej bazy")
        self.wykonaj(cn, f"DECLARE @sa SYSNAME = SUSER_SNAME(0x01); "
                         f"DECLARE @t NVARCHAR(400) = N'ALTER AUTHORIZATION ON DATABASE::{q(baza)} TO ' + QUOTENAME(@sa); "
                         f"EXEC (@t);", "Właściciel bazy")

    def skrypt(self, cn, wersja, plik, opis):
        """Wszystkie partie skryptu; potem sprawdza, czy wersja została zapisana."""
        self.wykonaj(cn, "SET NOEXEC OFF;")
        for i, partia in enumerate(skrypty.partie(skrypty.tekst(plik)), start=1):
            _, komunikaty = self.wykonaj(cn, partia, f"{plik}, partia {i}")
            for m in komunikaty:
                if m and not m.startswith("Changed database context"):
                    self.wypisz(f"      {m}")
        self.wykonaj(cn, "SET NOEXEC OFF;")
        if wersja not in self.wersje(cn):
            raise BladSerwera(f"{plik}: skrypt nie zapisał wersji {wersja} — przerwany w połowie (szczegóły wyżej).")


# --- loginy techniczne -------------------------------------------------------------

def login_sql(login, haslo, baza, tryb):
    """T-SQL dla loginu na serwerze. tryb: nowy | zmien | zostaw | nowy_lub_zmien | nowy_lub_zostaw."""
    h = f"'{haslo}'" if haslo else None          # hasła instalatora są w ASCII, bez apostrofu
    utworz = (f"CREATE LOGIN {q(login)} WITH PASSWORD = {h}, DEFAULT_DATABASE = {q(baza)}, "
              "CHECK_POLICY = ON, CHECK_EXPIRATION = OFF;") if h else None
    zmien = f"ALTER LOGIN {q(login)} WITH PASSWORD = {h}; ALTER LOGIN {q(login)} ENABLE;" if h else None
    if tryb == "nowy":
        return utworz
    if tryb == "zmien":
        return zmien
    if tryb == "nowy_lub_zmien":
        return f"IF SUSER_ID(N'{login}') IS NULL {utworz}\nELSE BEGIN {zmien} END;"
    if tryb == "nowy_lub_zostaw":
        return f"IF SUSER_ID(N'{login}') IS NULL {utworz}"
    return None


def uzytkownicy_sql(loginy):
    """T-SQL w bazie: użytkownik dla każdego loginu i jego rola.

    Użytkownik już jest (baza przywrócona z kopii, np. na nowym serwerze) → ALTER USER … WITH LOGIN
    łączy go z loginem o tej samej nazwie (inny SID = „osierocony” użytkownik)."""
    linie = []
    for login in loginy:
        rola = TECHNICZNE[login][0]
        linie.append(f"IF DATABASE_PRINCIPAL_ID(N'{login}') IS NULL CREATE USER {q(login)} FOR LOGIN {q(login)};")
        linie.append(f"ELSE ALTER USER {q(login)} WITH LOGIN = {q(login)};")
        linie.append(f"ALTER ROLE {q(rola)} ADD MEMBER {q(login)};")
    return "\n".join(linie)


def lit_sciezki(sciezka):
    """N'ścieżka' dla RESTORE/BACKUP (apostrof podwojony)."""
    return "N'" + str(sciezka).replace("'", "''") + "'"


def _sciezka(folder, plik):
    sep = "\\" if "\\" in folder and "/" not in folder else "/"
    return folder.rstrip("/\\") + sep + plik
