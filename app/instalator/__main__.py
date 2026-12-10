"""python -m instalator [sprawdz | instaluj | sql | aktualizuj | konta | polacz | przywroc] — opis w __init__.py.

Zwykle uruchamia go budzet.sh (menu na NAS-ie). Kody wyjścia: 0 = OK, 1 = błąd, 3 = SQL Server odrzucił
login lub hasło (budzet.sh pyta wtedy o hasło sa jeszcze raz).
"""
import argparse
import datetime as dt
import os
import sys
from pathlib import Path

from . import excel, konfiguracja, plan, skrypty, sqlgen
from .hasla import haslo_sql
from .konfiguracja import BladKonfiguracji, czytaj_env, zapisz_env
from .serwer import TECHNICZNE, BladLogowania, BladSerwera, Serwer, login_sql, q, uzytkownicy_sql


def wypisz(tekst=""):
    print(tekst, flush=True)


def naglowek(tekst):
    wypisz()
    wypisz(f"== {tekst}")


def ok(tekst):
    wypisz(f"  ✓ {tekst}")


def uwaga(tekst):
    wypisz(f"  ! {tekst}")


class Przerwij(Exception):
    pass


# --- plik danych -----------------------------------------------------------------

def wczytaj_dane(k):
    naglowek(f"Plik danych: {k.plik_danych}")
    try:
        dane, bledy = excel.wczytaj(k.plik_danych)
    except excel.BladPliku as e:
        raise Przerwij(str(e))
    if bledy:
        wypisz(f"  Plik ma {len(bledy)} {'błąd' if len(bledy) == 1 else 'błędów'} — popraw i uruchom ponownie "
               "(w Excelu podpowiada arkusz Sprawdzenie):")
        for b in bledy:
            wypisz(f"   ✗ {b}")
        raise Przerwij("Nic nie zostało zapisane.")
    plan.dopasuj_do_startu(dane)
    u = dane.ustawienia
    ok(dane.podsumowanie())
    ok(f"start budżetu {u.data_startu:%d.%m.%Y}"
       + (f", start bazy {u.start_bazy:%d.%m.%Y}" if u.start_bazy and u.start_bazy != u.data_startu else "")
       + (f", terminy co najmniej do {u.terminy_do:%d.%m.%Y}" if u.terminy_do else "")
       + f", {u.miesiecy} mies. do przodu" + (", BAZA TESTOWA" if u.testowa else ""))
    if dane.przesuniete:
        wypisz(f"  Plan dopasowany do startu bazy {u.start:%d.%m.%Y} ({len(dane.przesuniete)} poz.):")
        for p, opis in dane.przesuniete:
            wypisz(f"      {p.nazwa}: {opis}")
    for p, powod in dane.pominiete:
        uwaga(f"Plan, wiersz {p.wiersz} ({p.nazwa}) pominięty: {powod}.")
    return dane


# --- pliki .env aplikacji ----------------------------------------------------------

def _ma_haslo(sciezka, login):
    if not sciezka.is_file() or not sciezka.stat().st_size:
        return False
    e = czytaj_env(sciezka)
    return bool(e.get("DB_PASSWORD")) and e.get("DB_USER", login) == login and not e["DB_PASSWORD"].startswith("WPISZ")


def zapisz_env_aplikacji(k, hasla, dane, folder=None):
    """budzet.env (app_frontend) i zadania.env (budzet_zadania): serwer, baza, login, hasło (gdy nowe)."""
    folder = Path(folder or k.folder)
    host, port = k.serwer_aplikacji or k.serwer, k.port_aplikacji if k.port_aplikacji else k.port
    zapisane = []
    for login, plik, dodatki in (("app_frontend", "budzet.env", {}),
                                 ("budzet_zadania", "zadania.env",
                                  {"DB_APP": "budzet-zadania", "ZADANIA_MIESIECY": dane.ustawienia.miesiecy if dane else 13})):
        sciezka = folder / plik
        byl = sciezka.is_file() and sciezka.stat().st_size > 0
        haslo = hasla.get(login)
        zmiany = {"DB_USER": login, **dodatki}
        if not byl or k.przelacz_aplikacje or folder != k.folder:
            zmiany.update({"DB_HOST": host, "DB_PORT": port, "DB_NAME": k.baza})
            if not k.zaufaj_certyfikatowi:
                zmiany["DB_TRUST_CERT"] = "0"
        if haslo:
            zmiany["DB_PASSWORD"] = haslo
        zapisz_env(sciezka, zmiany, wzor=k.folder / f"{plik}.przyklad")
        zapisane.append((plik, "nowy" if not byl else ("nowe hasło" if haslo else "bez zmian hasła")))
    return zapisane


def usun_haslo_instalacji(k):
    if k.plik_env.is_file() and "DB_PASSWORD" in czytaj_env(k.plik_env):
        zapisz_env(k.plik_env, {}, usun=("DB_PASSWORD",))
        ok(f"Hasło {k.login} usunięte z {k.plik_env.name} (następnym razem: sudo sh haslo.sh instalacja.env).")


def wyczysc_hasla_w_pliku(k, dane):
    if not any(o.haslo for o in dane.osoby):
        return
    try:
        ile = excel.wyczysc_hasla(k.plik_danych)
        ok(f"Hasła do aplikacji usunięte z pliku {k.plik_danych.name} ({ile}).")
    except Exception as e:   # plik otwarty w Excelu (Windows), brak uprawnień
        uwaga(f"Nie mogę wyczyścić haseł w {k.plik_danych.name} ({e}) — usuń je ręcznie z kolumny „Hasło do aplikacji”.")


def pokaz_konta(wynik, plik_kont):
    ok(f"Konta aplikacji ({plik_kont}):")
    for login, imie, nadane, co in wynik:
        wypisz(f"      {login} ({imie}): {co}" + (f" — HASŁO: {nadane}" if nadane else ""))


# --- polecenia ---------------------------------------------------------------------

def sprawdz(a):
    k = konfiguracja.wczytaj(a.plik, a.env, wymagaj_serwera=False, baza=a.baza)
    dane = wczytaj_dane(k)
    naglowek("Plik gotowy do instalacji.")
    if k.plik_env.is_file():
        wypisz(f"  Baza docelowa: {k.baza} na {k.opis_serwera() or '(SERWER nie wpisany)'}")
    if dane.ustawienia.testowa:
        uwaga("W pliku „Baza testowa” = TAK — aplikacja pokaże pasek „baza testowa”. Do produkcji ustaw NIE.")
    return 0


def polacz(a):
    """Test połączenia instalatora (login z rolą sysadmin) — budzet.sh sprawdza tak hasło sa."""
    k = konfiguracja.wczytaj(a.plik, a.env, baza=a.baza)
    srv = Serwer(k, wypisz)
    cn = srv.polacz("master")
    try:
        info = srv.sprawdz_serwer(cn)
        ok(f"SQL Server {info['wersja']} ({info['edycja']}) na {k.opis_serwera()}, login {info['login']}")
        if srv.baza_istnieje(cn, k.baza):
            ok(f"Baza {k.baza} istnieje.")
        else:
            ok(f"Bazy {k.baza} jeszcze nie ma.")
    finally:
        cn.close()
    return 0


def instaluj(a):
    k = konfiguracja.wczytaj(a.plik, a.env, baza=a.baza)
    dane = wczytaj_dane(k)
    srv = Serwer(k, wypisz)
    naglowek(f"Serwer {k.opis_serwera()} — baza {k.baza}")
    cn = srv.polacz("master")
    info = srv.sprawdz_serwer(cn)
    ok(f"SQL Server {info['wersja']} ({info['edycja']}), login {info['login']}")
    istnieje = srv.baza_istnieje(cn, k.baza)
    if istnieje:
        tabel = srv.tabel_w_bazie(k.baza)
        if tabel:
            raise Przerwij(f"Baza {k.baza} już istnieje i ma {tabel} tabel. Instalator zakłada tylko nową bazę. "
                           f"Nowe wersje na istniejącej: budzet.sh → Aktualizacja. Od zera: usuń bazę w SSMS "
                           f"(prawy klik → Usuń, „Zamknij istniejące połączenia”) albo wpisz inną BAZA w instalacja.env.")
        ok(f"Baza {k.baza} istnieje i jest pusta — instaluję w niej.")
    utworzona, cb, hasla = False, None, {}
    try:
        if not istnieje:
            srv.utworz_baze(cn, k.baza)
            utworzona = True
            ok(f"Baza {k.baza} założona (Polish_100_CI_AS, model odzyskiwania SIMPLE).")
        cb = srv.polacz(k.baza)
        naglowek("Struktura bazy")
        for wersja, plik, opis in skrypty.STRUKTURA:
            srv.skrypt(cb, wersja, plik, opis)
            ok(f"{plik} — {opis}")
        naglowek("Dane startowe")
        _, komunikaty = srv.wykonaj(cb, sqlgen.dane_sql(dane, k.plik_danych.name), "Dane startowe")
        for m in komunikaty:
            ok(m)
        naglowek("Loginy techniczne")
        hasla = ustaw_loginy(srv, cn, cb, k, a.nowe_hasla)
    except (BladSerwera, Przerwij) as e:
        wypisz(f"  ✗ {e}")
        if utworzona:
            try:
                if cb is not None:
                    cb.close()
                srv.usun_baze(cn, k.baza)
                uwaga(f"Baza {k.baza} usunięta (powstała w tym przebiegu) — po poprawce uruchom instalację ponownie.")
            except BladSerwera as e2:
                uwaga(f"Nie udało się usunąć bazy {k.baza} ({e2}) — usuń ją w SSMS przed kolejną próbą.")
        raise Przerwij("Instalacja przerwana.")
    finally:
        if cb is not None:
            try:
                cb.close()
            except Exception:
                pass

    naglowek("Pliki .env aplikacji")
    for plik, co in zapisz_env_aplikacji(k, {l: h for l, (t, h) in hasla.items() if h}, dane):
        ok(f"{plik}: {co}, baza {k.baza} (uprawnienia 600)")
    if not k.przelacz_aplikacje:
        uwaga("PRZELACZ_APLIKACJE=NIE — budzet.env i zadania.env wskazują dotychczasową bazę.")

    naglowek("Konta aplikacji")
    konta_ok = False
    try:
        from . import konta
        wynik, plik_kont = konta.zaloz(dane.osoby)
        pokaz_konta(wynik, plik_kont)
        konta_ok = True
    except Exception as e:   # BladKont albo brak Django poza Dockerem
        uwaga(f"Kont aplikacji nie założyłem: {e}")
        uwaga("Baza jest gotowa — konta później: sudo sh instaluj.sh konta (hasła z arkusza Osoby).")
    if konta_ok:
        wyczysc_hasla_w_pliku(k, dane)
    usun_haslo_instalacji(k)
    podsumowanie_hasel(hasla)
    naglowek("Gotowe")
    wypisz(f"  Baza {k.baza}: struktura (wersja {skrypty.STRUKTURA[-1][0]}), dane z pliku, terminy planu.")
    wypisz("  Dalej: budzet.sh uruchomi aplikację (ręcznie: sudo docker compose up -d --build)")
    return 0


def ustaw_loginy(srv, cn, cb, k, nowe_hasla):
    """Loginy na serwerze + użytkownicy w bazie. {login: (tryb, nowe hasło albo None)}"""
    wynik = {}
    for login, (rola, plik_env, opis) in TECHNICZNE.items():
        istnieje = srv.wartosc(cn, f"SELECT SUSER_ID(N'{login}')") is not None
        if not istnieje:
            tryb = "nowy"
        elif nowe_hasla or (plik_env and not _ma_haslo(k.folder / plik_env, login)):
            tryb = "zmien"
        else:
            tryb = "zostaw"
        haslo = haslo_sql() if tryb != "zostaw" else None
        if haslo:
            srv.wykonaj(cn, login_sql(login, haslo, k.baza, tryb), f"Login {login}")
        wynik[login] = (tryb, haslo)
        co = {"nowy": "założony", "zmien": "nowe hasło", "zostaw": "już był — hasło bez zmian"}[tryb]
        ok(f"{login} ({opis}): {co}")
        if tryb == "zmien" and plik_env is None:
            uwaga(f"{login}: nowe hasło obowiązuje też w innych bazach na tym serwerze.")
    srv.wykonaj(cb, uzytkownicy_sql(TECHNICZNE), "Użytkownicy w bazie")
    ok(f"Użytkownicy w bazie {k.baza} i role: " + ", ".join(f"{l} → {r[0]}" for l, r in TECHNICZNE.items()))
    return wynik


def podsumowanie_hasel(hasla):
    do_zapisania = [(l, h) for l, (t, h) in hasla.items() if h and TECHNICZNE[l][1] is None]
    if do_zapisania:
        naglowek("Hasła do zapisania w menedżerze haseł (instalator nie pokaże ich ponownie)")
        for login, h in do_zapisania:
            wypisz(f"  {login:15} {h}    ← {TECHNICZNE[login][2]}")
        wypisz("  Hasła app_frontend i budzet_zadania są tylko w budzet.env i zadania.env — nie musisz ich znać.")


def sql(a):
    k = konfiguracja.wczytaj(a.plik, a.env, wymagaj_serwera=False)
    if a.baza:
        konfiguracja.sprawdz_nazwe_bazy(a.baza)
        k.baza = a.baza
    if not k.serwer:
        k.serwer = "WPISZ_SERWER"
    dane = wczytaj_dane(k)
    folder = Path(a.wynik) if a.wynik else k.folder / "wynik"
    folder.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(folder, 0o700)
    except OSError:
        pass
    hasla = {login: haslo_sql() for login in TECHNICZNE}
    teraz = dt.datetime.now().strftime("%d.%m.%Y %H:%M")

    czesci = [f"""/* =====================================================================
   instalacja_{k.baza}.sql — baza budżetu {k.baza} od zera (wygenerowane {teraz})
   Uruchom w SSMS połączony jako sa (albo inny login z rolą sysadmin): Otwórz → F5.
   Działa na SQL Serverze 2017+ (Docker, NAS, Windows). Hasła są w osobnym loginy_{k.baza}.sql.
   Gdy baza {k.baza} już ma dane — skrypty pominą gotowe wersje, a dane startowe zatrzymają się
   z komunikatem (nic nie nadpiszą).
   ===================================================================== */
USE master;
GO
IF DB_ID(N'{k.baza}') IS NULL
BEGIN
    CREATE DATABASE {q(k.baza)} COLLATE Polish_100_CI_AS;
    ALTER DATABASE {q(k.baza)} SET RECOVERY SIMPLE;
    PRINT N'Baza {k.baza} założona.';
END;
GO
USE {q(k.baza)};
GO
"""]
    for wersja, plik, opis in skrypty.STRUKTURA:
        czesci.append(f"\n/* ##################### {plik} — {opis} ##################### */\nSET NOEXEC OFF;\nGO\n")
        czesci.append(skrypty.tekst(plik).rstrip() + "\nGO\n")
    czesci.append("\nSET NOEXEC OFF;\nGO\n")
    czesci.append(sqlgen.dane_sql(dane, k.plik_danych.name) + "GO\n")
    czesci.append("\n/* --- Sprawdzenie --- */\nSELECT wersja, skrypt, opis FROM audit.wersja_schematu ORDER BY wersja;\n"
                  "SELECT * FROM rpt.v_Ustawienia;\nGO\n")
    instalacja = folder / f"instalacja_{k.baza}.sql"
    _zapisz_600(instalacja, "".join(czesci))

    loginy = [f"""/* =====================================================================
   loginy_{k.baza}.sql — loginy techniczne dla bazy {k.baza} (wygenerowane {teraz})
   Uruchom w SSMS jako sa PO instalacja_{k.baza}.sql. Po uruchomieniu USUŃ ten plik (są w nim hasła).
   app_frontend i budzet_zadania: hasło ustawiane zawsze (to samo jest w budzet.env i zadania.env).
   rpt_reader i budzet_admin: zakładane tylko, gdy ich nie ma — istniejące zostają z dotychczasowym hasłem.
   ===================================================================== */
USE master;
GO
"""]
    for login in TECHNICZNE:
        tryb = "nowy_lub_zmien" if TECHNICZNE[login][1] else "nowy_lub_zostaw"
        loginy.append(login_sql(login, hasla[login], k.baza, tryb) + "\nGO\n")
    loginy.append(f"USE {q(k.baza)};\nGO\n{uzytkownicy_sql(TECHNICZNE)}\nGO\n")
    loginy_plik = folder / f"loginy_{k.baza}.sql"
    _zapisz_600(loginy_plik, "".join(loginy))
    zapisz_env_aplikacji(k, {l: hasla[l] for l in ("app_frontend", "budzet_zadania")}, dane, folder=folder)

    naglowek(f"Pliki w {folder}")
    ok(f"{instalacja.name} — struktura i dane (bez haseł)")
    ok(f"{loginy_plik.name} — loginy z hasłami (usuń po uruchomieniu)")
    ok("budzet.env, zadania.env — dla aplikacji (uprawnienia 600)")
    naglowek("Hasła do zapisania w menedżerze haseł (gdy loginu jeszcze nie było na serwerze)")
    for login in ("budzet_admin", "rpt_reader"):
        wypisz(f"  {login:15} {hasla[login]}    ← {TECHNICZNE[login][2]}")
    naglowek("Dalej")
    wypisz(f"  1. SSMS, połączenie jako sa: otwórz {instalacja.name} → Wykonaj (F5). Na końcu: lista wersji do {skrypty.STRUKTURA[-1][0]}.")
    wypisz(f"  2. Tak samo {loginy_plik.name}, potem usuń ten plik.")
    wypisz("  3. budzet.env i zadania.env skopiuj do folderu budzet (obok docker-compose.yml)"
           + ("" if k.serwer != "WPISZ_SERWER" else " i wpisz DB_HOST"))
    wypisz("  4. Konta aplikacji: sudo sh instaluj.sh konta, potem sudo docker compose up -d --build")
    return 0


def _zapisz_600(sciezka, tekst):
    stara = os.umask(0o077)
    try:
        sciezka.write_text(tekst, encoding="utf-8")
        os.chmod(sciezka, 0o600)
    finally:
        os.umask(stara)


def aktualizuj(a):
    k = konfiguracja.wczytaj(a.plik, a.env, baza=a.baza)
    srv = Serwer(k, wypisz)
    naglowek(f"Aktualizacja bazy {k.baza} na {k.opis_serwera()}")
    cb = srv.polacz(k.baza)
    try:
        wersje = srv.wersje(cb)
        if 1 not in wersje:
            raise Przerwij(f"W bazie {k.baza} nie ma rejestru wersji — to nie jest baza budżetu.")
        ok(f"Wersje w bazie: {', '.join(map(str, sorted(wersje)))}")
        lista = skrypty.do_zastosowania(wersje)
        if not lista:
            ok("Baza jest aktualna — nic do zrobienia.")
        for wersja, plik, opis in lista:
            srv.skrypt(cb, wersja, plik, opis)
            ok(f"{plik} — {opis}")
    except BladSerwera as e:
        raise Przerwij(f"{e}\nAktualizacja przerwana — wcześniejsze wersje zostały, przerwana nie (każdy skrypt w transakcji).")
    finally:
        cb.close()
    usun_haslo_instalacji(k)
    return 0


def przywroc(a):
    """Baza z kopii (.bak widoczny dla SQL Servera) → nadpisanie istniejącej (--nadpisz) albo nowa baza.
    Potem: brakujące skrypty struktury, loginy techniczne i ich użytkownicy w bazie, pliki .env (--przelacz)."""
    if not a.kopia:
        raise Przerwij("Podaj plik kopii: --kopia /var/opt/mssql/kopie_budzet/<plik>.bak (ścieżka widziana przez SQL Server).")
    k = konfiguracja.wczytaj(a.plik, a.env, baza=a.baza)
    k.przelacz_aplikacje = bool(a.przelacz)
    srv = Serwer(k, wypisz)
    naglowek(f"Przywracanie bazy {k.baza} na {k.opis_serwera()}")
    cn = srv.polacz("master")
    info = srv.sprawdz_serwer(cn)
    ok(f"SQL Server {info['wersja']} ({info['edycja']}), login {info['login']}")
    opis, pliki = srv.naglowek_kopii(cn, a.kopia)
    kiedy = opis.get("BackupFinishDate")
    ok(f"Kopia bazy {opis.get('DatabaseName')} z {kiedy:%d.%m.%Y %H:%M}" if kiedy else f"Kopia bazy {opis.get('DatabaseName')}")
    istnieje = srv.baza_istnieje(cn, k.baza)
    if istnieje and not a.nadpisz:
        raise Przerwij(f"Baza {k.baza} już istnieje. Nadpisanie tylko z potwierdzeniem (budzet.sh pyta o nazwę bazy; "
                       "ręcznie: --nadpisz). Albo przywróć jako nową bazę pod inną nazwą (--baza).")
    srv.przywroc(cn, k.baza, a.kopia, pliki, bool(opis.get("HasBackupChecksums")))
    ok(f"Baza {k.baza} " + ("nadpisana kopią." if istnieje else "przywrócona jako nowa."))
    cb = srv.polacz(k.baza)
    hasla = {}
    try:
        wersje = srv.wersje(cb)
        if 1 not in wersje:
            raise Przerwij(f"W przywróconej bazie {k.baza} nie ma rejestru wersji — to nie jest baza budżetu.")
        naglowek("Struktura bazy")
        lista = skrypty.do_zastosowania(wersje)
        if not lista:
            ok(f"Wersja bazy {max(wersje)} — aktualna.")
        for wersja, plik, opis_s in lista:
            srv.skrypt(cb, wersja, plik, opis_s)
            ok(f"{plik} — {opis_s}")
        naglowek("Loginy techniczne")
        hasla = ustaw_loginy(srv, cn, cb, k, a.nowe_hasla)
    except BladSerwera as e:
        raise Przerwij(f"{e}\nBaza została przywrócona; dokończ: sudo sh budzet.sh aktualizuj.")
    finally:
        cb.close()
        cn.close()
    nowe = {l: h for l, (t, h) in hasla.items() if h}
    if nowe or k.przelacz_aplikacje:
        naglowek("Pliki .env aplikacji")
        for plik, co in zapisz_env_aplikacji(k, nowe, None):
            ok(f"{plik}: {co}" + (f", baza {k.baza}" if k.przelacz_aplikacje else ""))
    usun_haslo_instalacji(k)
    podsumowanie_hasel(hasla)
    naglowek("Gotowe")
    wypisz(f"  Baza {k.baza} przywrócona z {a.kopia}.")
    return 0


def konta_aplikacji(a):
    k = konfiguracja.wczytaj(a.plik, a.env, wymagaj_serwera=False)
    dane = wczytaj_dane(k)
    from . import konta
    naglowek("Konta aplikacji")
    try:
        wynik, plik_kont = konta.zaloz(dane.osoby)
    except konta.BladKont as e:
        raise Przerwij(str(e))
    pokaz_konta(wynik, plik_kont)
    wyczysc_hasla_w_pliku(k, dane)
    return 0


POLECENIA = {"sprawdz": sprawdz, "instaluj": instaluj, "sql": sql, "aktualizuj": aktualizuj, "konta": konta_aplikacji,
             "polacz": polacz, "przywroc": przywroc}


def main(argv=None):
    p = argparse.ArgumentParser(prog="instalator", description="Instalator bazy budżetu domowego.")
    p.add_argument("polecenie", nargs="?", default="instaluj", choices=list(POLECENIA),
                   help="sprawdz | instaluj (domyślnie) | sql | aktualizuj | konta | polacz | przywroc")
    p.add_argument("--plik", help="plik danych (domyślnie dane_startowe.xlsx w folderze budżetu)")
    p.add_argument("--env", help="plik połączenia (domyślnie instalacja.env w folderze budżetu)")
    p.add_argument("--baza", help="nazwa bazy zamiast BAZA z instalacja.env (sql, aktualizuj, przywroc, polacz)")
    p.add_argument("--kopia", help="przywroc: plik .bak, ścieżka widziana przez SQL Server")
    p.add_argument("--nadpisz", action="store_true", help="przywroc: nadpisz istniejącą bazę")
    p.add_argument("--przelacz", action="store_true", help="przywroc: budzet.env i zadania.env wskażą przywróconą bazę")
    p.add_argument("--wynik", help="tryb sql: folder na pliki (domyślnie wynik/ w folderze budżetu)")
    p.add_argument("--nowe-hasla", action="store_true",
                   help="instaluj: nowe hasła także dla loginów technicznych, które już są na serwerze")
    a = p.parse_args(argv)
    try:
        return POLECENIA[a.polecenie](a)
    except BladLogowania as e:
        wypisz()
        wypisz(f"✗ {e}")
        return 3
    except (Przerwij, BladKonfiguracji, BladSerwera, excel.BladPliku) as e:
        wypisz()
        wypisz(f"✗ {e}")
        return 1
    except KeyboardInterrupt:
        wypisz("\nPrzerwane.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
