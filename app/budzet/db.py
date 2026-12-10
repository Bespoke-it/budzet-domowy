"""Dostęp do bazy budżetu (SQL Server).

Zasada projektu (D32): aplikacja tylko czyta widoki rpt.* i zapisuje tylko
procedurami app.*. Login app_frontend nie ma innych uprawnień.

    wiersze = db.zapytanie("SELECT ... FROM rpt.v_Harmonogram WHERE miesiac = ?", miesiac)
    wynik   = db.procedura("app.usp_DodajOperacje", login=..., klucz_zadania=..., ...)

Błędy z procedur (THROW 50xxx) przychodzą jako BladBazy z polskim komunikatem.
"""
import logging
import re
import uuid
from contextlib import contextmanager

from django.conf import settings

log = logging.getLogger("budzet")

_pyodbc = None
_NAZWA_PROCEDURY = re.compile(r"^app\.usp_[A-Za-z]+$")
_NAZWA_PARAMETRU = re.compile(r"^[a-z_]+$")


class BladBazy(Exception):
    """Błąd zgłoszony przez bazę. `numer` 50000–50999 = komunikat dla użytkownika."""

    def __init__(self, komunikat, numer=None):
        super().__init__(komunikat)
        self.komunikat = komunikat
        self.numer = numer

    @property
    def dla_uzytkownika(self):
        return self.numer is not None and 50000 <= self.numer < 51000


class BrakPolaczenia(BladBazy):
    """Nie da się połączyć z SQL Serverem (NAS wyłączony, złe hasło, sieć)."""


def _odbc():
    """pyodbc ładowany przy pierwszym użyciu; pula połączeń ODBC włączona."""
    global _pyodbc
    if _pyodbc is None:
        import pyodbc

        pyodbc.pooling = True
        _pyodbc = pyodbc
    return _pyodbc


def _parametry_polaczenia():
    c = settings.BUDZET_DB
    czesci = [
        f"DRIVER={{{c['DRIVER']}}}",
        f"SERVER={c['HOST']}" + (f",{c['PORT']}" if str(c['PORT']).strip() else ""),   # nazwana instancja: bez portu
        f"DATABASE={c['NAME']}",
        f"UID={c['USER']}",
        f"PWD={{{c['PASSWORD'].replace('}', '}}')}}}",
        "Encrypt=yes",
        "TrustServerCertificate=" + ("yes" if c["TRUST_CERT"] else "no"),
        f"APP={c.get('APP', 'budzet-web')}",
    ]
    return ";".join(czesci)


_KOMUNIKAT_SQL = re.compile(r"\[SQL Server\](?P<tekst>.*?)\s*(?:\((?P<numer>\d+)\))?\s*(?:\(SQL\w+\))?\s*$", re.S)


def _przetlumacz(blad):
    """pyodbc.Error → BladBazy z czystym komunikatem i numerem błędu SQL.

    Przy kilku komunikatach wygrywa ten z numerem 50xxx (z procedury)."""
    tekst = blad.args[1] if len(blad.args) > 1 else str(blad)
    if "[SQL Server]" not in tekst:
        return BladBazy(tekst.strip())
    znalezione = []
    for fragment in tekst.split("[SQL Server]")[1:]:
        m = _KOMUNIKAT_SQL.search("[SQL Server]" + fragment.split("[Microsoft]")[0])
        if m:
            numer = int(m.group("numer")) if m.group("numer") else None
            znalezione.append(BladBazy(m.group("tekst").strip(), numer))
    for b in znalezione:
        if b.dla_uzytkownika:
            return b
    return znalezione[0] if znalezione else BladBazy(tekst.strip())


@contextmanager
def polaczenie():
    pyodbc = _odbc()
    try:
        # autocommit: transakcjami zarządzają procedury (D5)
        cn = pyodbc.connect(_parametry_polaczenia(), autocommit=True, timeout=5)
    except pyodbc.Error as e:
        log.warning("Brak połączenia z bazą: %s", e)
        raise BrakPolaczenia(
            "Brak połączenia z bazą budżetu. Sprawdź, czy NAS i kontener mssql_server działają "
            "oraz czy hasło w budzet.env jest poprawne."
        ) from e
    try:
        yield cn
    finally:
        cn.close()


def _wiersze(kursor):
    if kursor.description is None:
        return []
    kolumny = [k[0] for k in kursor.description]
    return [dict(zip(kolumny, w)) for w in kursor.fetchall()]


def zapytanie(sql, *parametry):
    """SELECT z widoków rpt.* → lista słowników."""
    pyodbc = _odbc()
    with polaczenie() as cn:
        try:
            kursor = cn.cursor()
            kursor.execute(sql, *parametry)
            return _wiersze(kursor)
        except pyodbc.Error as e:
            raise _przetlumacz(e) from e


def jeden(sql, *parametry):
    wiersze = zapytanie(sql, *parametry)
    return wiersze[0] if wiersze else None


def wartosc(sql, *parametry):
    w = jeden(sql, *parametry)
    return next(iter(w.values())) if w else None


def procedura(nazwa, /, **parametry):
    """EXEC app.usp_* z parametrami nazwanymi → wiersze pierwszego wyniku.

    `nazwa` tylko pozycyjnie — procedura może mieć własny parametr @nazwa (app.usp_ZapiszKategorie).

    procedura("app.usp_PominPozycje", login="adam", harmonogram_id=12, pomin=1)
    """
    if not _NAZWA_PROCEDURY.match(nazwa):
        raise ValueError(f"Niedozwolona procedura: {nazwa}")
    for p in parametry:
        if not _NAZWA_PARAMETRU.match(p):
            raise ValueError(f"Niedozwolony parametr: {p}")

    przypisania = ", ".join(f"@{p} = ?" for p in parametry)
    sql = f"SET NOCOUNT ON; EXEC {nazwa} {przypisania};"
    wartosci = [str(v) if isinstance(v, uuid.UUID) else v for v in parametry.values()]

    pyodbc = _odbc()
    with polaczenie() as cn:
        try:
            kursor = cn.cursor()
            kursor.execute(sql, *wartosci)
            # pierwszy zestaw wyników, który ma kolumny
            while kursor.description is None and kursor.nextset():
                pass
            return _wiersze(kursor)
        except pyodbc.Error as e:
            blad = _przetlumacz(e)
            if not blad.dla_uzytkownika:
                log.error("Błąd procedury %s: %s", nazwa, blad.komunikat)
            raise blad from e
