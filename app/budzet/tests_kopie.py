"""Testy wydania 1.0.0: kopie zapasowe, polecenia dla budzet.sh (kopia, wersja_bazy, infakt_test),
ekran Status i zmiany instalatora (hasło z INSTALATOR_HASLO, przywracanie, użytkownicy po przywróceniu)."""
import io
import os
import tarfile
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase, override_settings
from django.utils import timezone

from . import db, infakt, kopie


def lokalnie(*a):
    return timezone.make_aware(datetime(*a))


class Foldery:
    """Tymczasowe DANE_DIR, kopie/ i folder kopii SQL Servera + ustawienia KOPIE."""

    def __init__(self, sql=True, dni=60):
        self.tmp = tempfile.TemporaryDirectory()
        baza = Path(self.tmp.name)
        self.dane, self.kopie, self.sql_dir = baza / "dane", baza / "kopie", baza / "kopie_sql"
        for f in (self.dane, self.kopie, self.sql_dir):
            f.mkdir()
        self.ustawienia = {"DIR": self.kopie, "SQL_DIR": self.sql_dir,
                           "SQL": "/var/opt/mssql/kopie_budzet" if sql else "", "DZIEN": 7, "DNI": dni, "MINIMUM": 3}

    def __enter__(self):
        self._o = override_settings(DANE_DIR=self.dane, KOPIE=self.ustawienia)
        self._o.enable()
        return self

    def __exit__(self, *a):
        self._o.disable()
        self.tmp.cleanup()


class PoraKopii(SimpleTestCase):
    def test_pierwsza_od_razu_i_wylaczone(self):
        with Foldery() as f:
            self.assertTrue(kopie.czy_pora({}, lokalnie(2026, 11, 3, 3, 31)))
            f.ustawienia["DZIEN"] = 0
            self.assertFalse(kopie.czy_pora({}, lokalnie(2026, 11, 3, 3, 31)))

    def test_niedziela_raz_i_zalegla(self):
        with Foldery():
            niedziela = lokalnie(2026, 11, 8, 3, 31)                 # 08.11.2026 = niedziela
            self.assertTrue(kopie.czy_pora({"ostatnia_udana": niedziela - timedelta(days=7)}, niedziela))
            self.assertFalse(kopie.czy_pora({"ostatnia_udana": niedziela - timedelta(hours=2)}, niedziela))
            poniedzialek = lokalnie(2026, 11, 9, 3, 31)
            self.assertFalse(kopie.czy_pora({"ostatnia_udana": niedziela}, poniedzialek))
            # NAS wyłączony w niedzielę: kopia w poniedziałek, 8 dni po poprzedniej
            self.assertTrue(kopie.czy_pora({"ostatnia_udana": niedziela - timedelta(days=7)}, poniedzialek))

    def test_opis(self):
        with Foldery():
            self.assertEqual(kopie.opis_harmonogramu(), "co tydzień (niedziela, po przebiegu nocnym), przechowywane 60 dni")


class Porzadki(SimpleTestCase):
    def _plik(self, folder, nazwa):
        (folder / nazwa).write_bytes(b"x" * 10)

    def test_usuwa_starsze_niz_60_dni_zostawia_trzy(self):
        with Foldery() as f:
            teraz = lokalnie(2026, 12, 27, 3, 40)
            daty = [datetime(2026, 12, 27) - timedelta(weeks=n) for n in range(12)]   # 12 niedziel
            for d in daty:
                self._plik(f.kopie, f"budzet_dom_{d:%Y-%m-%d}_0331.bak")
                self._plik(f.kopie, f"aplikacja_{d:%Y-%m-%d}_0331.tar.gz")
            self._plik(f.kopie, "Budzet_Proba_2026-09-01_1200_przed-aktualizacja.bak")   # inna baza: 3 najnowsze
            self._plik(f.kopie, "notatka.txt")
            usuniete = kopie.porzadki(teraz)
            zostaly = sorted(p.name for p in f.kopie.iterdir())
            # 60 dni wstecz od 27.12 = 28.10 → zostają kopie od 01.11 (9 niedziel)
            self.assertEqual(len([n for n in zostaly if n.startswith("budzet_dom_")]), 9)
            self.assertEqual(len([n for n in zostaly if n.startswith("aplikacja_")]), 9)
            self.assertIn("Budzet_Proba_2026-09-01_1200_przed-aktualizacja.bak", zostaly)
            self.assertIn("notatka.txt", zostaly)
            self.assertEqual(len(usuniete), 6)

    def test_gdy_kopie_ustaly_stare_zostaja(self):
        with Foldery() as f:
            for d in ("2026-01-04", "2026-01-11", "2026-01-18", "2026-01-25"):
                self._plik(f.kopie, f"budzet_dom_{d}_0331.bak")
            kopie.porzadki(lokalnie(2026, 12, 27, 3, 40))
            self.assertEqual(sorted(p.name for p in f.kopie.iterdir()),
                             ["budzet_dom_2026-01-11_0331.bak", "budzet_dom_2026-01-18_0331.bak",
                              "budzet_dom_2026-01-25_0331.bak"])

    def test_lista_od_najnowszej(self):
        with Foldery() as f:
            self._plik(f.kopie, "budzet_dom_2026-11-01_0331.bak")
            self._plik(f.kopie, "budzet_dom_2026-11-08_0331.bak")
            self._plik(f.kopie, "budzet_dom_2026-11-08_1015_przed-aktualizacja.bak")
            l = kopie.lista()
            self.assertEqual([k["plik"] for k in l], ["budzet_dom_2026-11-08_1015_przed-aktualizacja.bak",
                                                     "budzet_dom_2026-11-08_0331.bak", "budzet_dom_2026-11-01_0331.bak"])
            self.assertEqual(l[0]["powod"], "przed-aktualizacja")
            self.assertEqual(l[0]["baza"], "budzet_dom")


class FakeKursor:
    def __init__(self, log):
        self.log, self.zestawy = log, 3

    def execute(self, sql, *p):
        self.log.append(sql)

    def fetchone(self):
        return (3,)                              # Developer / Enterprise

    def nextset(self):
        self.zestawy -= 1
        self.log.append("nextset")
        return self.zestawy > 0


class Wykonanie(SimpleTestCase):
    def _backup_tworzy(self, f):
        def backup(baza, sciezka, opis):
            self.assertTrue(sciezka.startswith("/var/opt/mssql/kopie_budzet/budzet_dom_"))
            (f.sql_dir / sciezka.rsplit("/", 1)[1]).write_bytes(b"BAK" * 1000)
        return backup

    def test_kopia_do_folderu_kopie(self):
        with Foldery() as f:
            (f.dane / "secret_key").write_text("tajne")
            (f.dane / "zadania.json").write_text("{}")
            import sqlite3
            cn = sqlite3.connect(f.dane / "aplikacja.sqlite3")
            cn.execute("CREATE TABLE t (x)")
            cn.commit()
            cn.close()
            teraz = lokalnie(2026, 11, 8, 3, 31)
            with mock.patch.object(kopie, "_informacje_serwera", return_value=("budzet_dom", "/var/opt/mssql/data/")), \
                    mock.patch.object(kopie, "_backup", side_effect=self._backup_tworzy(f)):
                w = kopie.wykonaj(teraz)
            self.assertEqual(w["wynik"], "OK", w.get("komunikat"))
            self.assertEqual(w["plik"], "budzet_dom_2026-11-08_0331.bak")
            cel = f.kopie / w["plik"]
            self.assertTrue(cel.is_file())
            self.assertEqual(oct(cel.stat().st_mode & 0o777), "0o600")
            self.assertEqual(list(f.sql_dir.iterdir()), [])            # przeniesiona, nie skopiowana
            with tarfile.open(f.kopie / "aplikacja_2026-11-08_0331.tar.gz") as tar:
                self.assertEqual(sorted(tar.getnames()), ["aplikacja.sqlite3", "secret_key", "zadania.json"])
            stan = kopie.wczytaj_stan()
            self.assertEqual(stan["ostatnia_udana"], teraz)
            self.assertEqual(stan["kopii"], 1)
            self.assertIn("Kopia zapasowa: budzet_dom_2026-11-08_0331.bak", kopie.opis_wyniku(w))

    def test_bez_wspolnego_folderu_rotacja_w_sql(self):
        with Foldery(sql=False) as f:
            sciezki = []
            with mock.patch.object(kopie, "_informacje_serwera", return_value=("budzet_dom", "/var/opt/mssql/data/")), \
                    mock.patch.object(kopie, "_backup", side_effect=lambda b, s, o: sciezki.append(s)):
                w = kopie.wykonaj(lokalnie(2026, 11, 8, 3, 31))
            self.assertEqual(w["wynik"], "OK")
            self.assertEqual(w["gdzie"], "sql")
            self.assertRegex(sciezki[0], r"^/var/opt/mssql/data/budzet_dom_kopia_[0-8]\.bak$")
            self.assertIn("nie trafiła do folderu kopie", w["komunikat"])
            self.assertTrue(any(p.name.startswith("aplikacja_") for p in f.kopie.iterdir()))

    def test_folder_niepodlaczony_to_blad(self):
        with Foldery() as f:
            with mock.patch.object(kopie, "_informacje_serwera", return_value=("budzet_dom", "/x/")), \
                    mock.patch.object(kopie, "_backup"):
                w = kopie.wykonaj(lokalnie(2026, 11, 8, 3, 31), powod="reczna")
            self.assertEqual(w["wynik"], "BLAD")
            self.assertIn("nie widzi jej", w["komunikat"])
            self.assertIsNone(kopie.wczytaj_stan()["ostatnia_udana"])

    def test_zly_powod_i_brak_bazy(self):
        with Foldery():
            self.assertEqual(kopie.wykonaj(powod="Zły powód")["wynik"], "BLAD")
            with mock.patch.object(kopie, "_informacje_serwera", side_effect=db.BrakPolaczenia("brak")):
                w = kopie.wykonaj()
            self.assertEqual(w["wynik"], "BLAD")
            self.assertIn("Brak połączenia", w["komunikat"])

    def test_sql_backupu(self):
        log = []

        class Cn:
            def cursor(self):
                return FakeKursor(log)

        @contextmanager
        def polaczenie():
            yield Cn()

        with mock.patch.object(db, "polaczenie", polaczenie), mock.patch.object(db, "_odbc"):
            kopie._backup("budzet_dom", "/var/opt/mssql/kopie_budzet/budzet_dom_2026-11-08_0331.bak", "budzet o'k")
        self.assertEqual(log[1], "BACKUP DATABASE [budzet_dom] TO DISK = N'/var/opt/mssql/kopie_budzet/budzet_dom_2026-11-08_0331.bak' "
                                 "WITH FORMAT, INIT, CHECKSUM, COMPRESSION, NAME = N'budzet o''k';")
        self.assertEqual(log[-1], "nextset")                       # komunikaty odebrane do końca
        self.assertEqual(log.count("nextset"), 3)


class Polecenia(SimpleTestCase):
    def test_kopia_lista(self):
        with Foldery() as f:
            (f.kopie / "budzet_dom_2026-11-08_0331.bak").write_bytes(b"x" * 2048)
            out = io.StringIO()
            call_command("kopia", "--lista", stdout=out)
            self.assertIn("budzet_dom_2026-11-08_0331.bak", out.getvalue())
            self.assertIn("co tydzień", out.getvalue())

    def test_wersja_bazy(self):
        out = io.StringIO()
        with mock.patch.object(db, "jeden", return_value={"wersja_bazy": 20, "baza_testowa": False}):
            call_command("wersja_bazy", stdout=out)
        self.assertIn("aktualna", out.getvalue())
        with mock.patch.object(db, "jeden", return_value={"wersja_bazy": 19, "baza_testowa": True}), \
                self.assertRaises(SystemExit) as e:
            call_command("wersja_bazy", stdout=io.StringIO())
        self.assertEqual(e.exception.code, 10)
        with mock.patch.object(db, "jeden", side_effect=db.BrakPolaczenia("brak")), self.assertRaises(SystemExit) as e:
            call_command("wersja_bazy", stdout=io.StringIO())
        self.assertEqual(e.exception.code, 2)

    def _klient(self, bledy):
        class K:
            zapytan = 0

            def __init__(self, klucz, url, timeout=30):
                self.klucz = klucz

            def get(self, sciezka, parametry=None):
                K.zapytan += 1
                if sciezka in bledy:
                    raise infakt.BladInfakt("błąd", bledy[sciezka])
                return {"entities": [{"id": 1}]}
        return K

    def test_infakt_test_kody(self):
        with mock.patch.dict(os.environ, {"INFAKT_TEST_KLUCZ": "k"}):
            out = io.StringIO()
            with mock.patch.object(infakt, "Klient", self._klient({"costs": 403})):
                call_command("infakt_test", "--firma", "1", stdout=out)
            self.assertIn("Koszty", out.getvalue())
            self.assertIn("403", out.getvalue())
            self.assertIn("Klucz działa (4 z 5", out.getvalue())
            with mock.patch.object(infakt, "Klient", self._klient({"books": 401})), self.assertRaises(SystemExit) as e:
                call_command("infakt_test", "--firma", "1", stdout=io.StringIO())
            self.assertEqual(e.exception.code, 2)
            with mock.patch.object(infakt, "Klient", self._klient({"books": None})), self.assertRaises(SystemExit) as e:
                call_command("infakt_test", "--firma", "1", stdout=io.StringIO())
            self.assertEqual(e.exception.code, 1)
        with mock.patch.dict(os.environ, {}, clear=False), self.assertRaises(SystemExit) as e:
            os.environ.pop("INFAKT_TEST_KLUCZ", None)
            os.environ.pop("INFAKT_KLUCZ_7", None)
            call_command("infakt_test", "--firma", "7", stdout=io.StringIO(), stderr=io.StringIO())
        self.assertEqual(e.exception.code, 1)

    def test_infakt_lista_firm(self):
        def zapytanie(sql, *p):
            if "v_Firmy" in sql:
                return [{"firma_id": 1, "nazwa": "Firma A"}, {"firma_id": 2, "nazwa": "Firma B"}]
            return [{"firma_id": 1, "aktywne": True, "od_daty": datetime(2026, 11, 1)}]
        out = io.StringIO()
        with mock.patch.object(db, "zapytanie", side_effect=zapytanie), \
                mock.patch.dict(os.environ, {"INFAKT_KLUCZ_1": "x"}):
            os.environ.pop("INFAKT_KLUCZ_2", None)
            call_command("infakt_test", "--lista", stdout=out)
        tekst = out.getvalue()
        self.assertRegex(tekst, r"1\s+Firma A\s+import od 01.11.2026\s+klucz jest")
        self.assertRegex(tekst, r"2\s+Firma B\s+import wyłączony\s+bez klucza")


class EkranStatus(SimpleTestCase):
    def _render(self, kopia, zalegla=False):
        req = RequestFactory().get("/status/")
        req.user = mock.Mock(is_authenticated=True, username="adam")
        req.session = {"osoba": {"osoba_id": 1, "imie": "Adam", "rola": "ADMIN", "zakres": "WSZYSTKIE"}}
        return render_to_string("budzet/status.html", {
            "p": {"baza": "budzet_dom", "login_sql": "app_frontend", "dzis": None, "wersja": "16.0"},
            "osoba": None, "liczby": {}, "u": {"baza_testowa": False}, "zadanie": {}, "zadanie_nieaktualne": False,
            "wersja_aplikacji": "1.0.0", "kopia": kopia, "kopie_harmonogram": "co tydzień (niedziela)",
            "kopia_zalegla": zalegla}, request=req)

    def test_kopia_ok(self):
        with mock.patch("budzet.context_processors.ustawienia", return_value={"baza_testowa": False, "nazwa_budzetu": "T"}):
            html = self._render({"wynik": "OK", "plik": "budzet_dom_2026-11-08_0331.bak", "rozmiar": 2_200_000,
                                 "ostatnia_udana": lokalnie(2026, 11, 8, 3, 31), "kopii": 9,
                                 "najstarsza": datetime(2026, 9, 13, 3, 31), "rozmiar_razem": 25_000_000})
        self.assertIn("Wersja aplikacji", html)
        self.assertIn("1.0.0", html)
        self.assertIn("budzet_dom_2026-11-08_0331.bak", html)
        self.assertIn("13.09.2026", html)
        self.assertIn("co tydzień (niedziela)", html)

    def test_brak_i_blad(self):
        with mock.patch("budzet.context_processors.ustawienia", return_value={"baza_testowa": False, "nazwa_budzetu": "T"}):
            self.assertIn("Jeszcze nie było kopii", self._render({}))
            html = self._render({"wynik": "BLAD", "komunikat": "Login zadania nie ma prawa BACKUP DATABASE"}, zalegla=True)
        self.assertIn("Ostatnia kopia nieudana", html)
        self.assertIn("ponad dwóch tygodni", html)


class Instalator(SimpleTestCase):
    def test_haslo_z_zmiennej_i_baza_z_budzet_env(self):
        from instalator import konfiguracja
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "budzet.env").write_text("DB_HOST=10.0.0.5\nDB_PORT=1433\nDB_NAME=budzet_dom\nDB_USER=app_frontend\n")
            with mock.patch.dict(os.environ, {"INSTALATOR_FOLDER": tmp, "INSTALATOR_HASLO": "Sa-haslo1"}):
                k = konfiguracja.wczytaj()
                self.assertEqual((k.serwer, k.port, k.baza, k.login, k.haslo), ("10.0.0.5", "1433", "budzet_dom", "sa", "Sa-haslo1"))
                self.assertFalse(k.przelacz_aplikacje)
                (Path(tmp) / "instalacja.env").write_text("SERWER=nas\nBAZA=Budzet_Proba\nDB_PASSWORD='z-pliku'\n")
                k = konfiguracja.wczytaj(baza="budzet_dom")
                self.assertEqual((k.serwer, k.baza, k.haslo), ("nas", "budzet_dom", "Sa-haslo1"))
            with mock.patch.dict(os.environ, {"INSTALATOR_FOLDER": tmp}):
                os.environ.pop("INSTALATOR_HASLO", None)
                self.assertEqual(konfiguracja.wczytaj().haslo, "z-pliku")

    def test_domyslna_baza_i_wersja_struktury(self):
        from instalator import konfiguracja, skrypty, sqlgen
        self.assertEqual(konfiguracja.DOMYSLNA_BAZA, "budzet_dom")
        self.assertEqual(skrypty.STRUKTURA[-1][:2], (20, "20_pojazdy.sql"))
        if konfiguracja.SKRYPTY.is_dir():   # pełne skrypty instalatora (z procedurami) nie są częścią repozytorium
            self.assertTrue((konfiguracja.SKRYPTY / "20_pojazdy.sql").is_file())
        self.assertEqual(sqlgen.WERSJA_STRUKTURY, 20)

    def test_uzytkownicy_po_przywroceniu(self):
        from instalator import serwer
        sql = serwer.uzytkownicy_sql(["budzet_zadania"])
        self.assertIn("ELSE ALTER USER [budzet_zadania] WITH LOGIN = [budzet_zadania];", sql)

    def test_przywracanie_pliki_istniejacej_bazy(self):
        from instalator import serwer
        polecenia = []

        class S(serwer.Serwer):
            def baza_istnieje(self, cn, baza):
                return True

            def pliki_bazy(self, cn, baza):
                return {"D": ["/var/opt/mssql/data/budzet_dom.mdf"], "L": ["/var/opt/mssql/data/budzet_dom_log.ldf"]}

            def domyslne_foldery(self, cn):
                return "/var/opt/mssql/data/", "/var/opt/mssql/data/"

            def wykonaj(self, cn, sql, opis=""):
                polecenia.append(sql)
                return None, []

        S(mock.Mock(), print).przywroc(None, "budzet_dom", "/var/opt/mssql/kopie_budzet/b.bak",
                                       [("Budzet", "D"), ("Budzet_log", "L")], True)
        self.assertIn("SET SINGLE_USER WITH ROLLBACK IMMEDIATE", polecenia[0])
        self.assertEqual(polecenia[1], "RESTORE DATABASE [budzet_dom] FROM DISK = N'/var/opt/mssql/kopie_budzet/b.bak' WITH "
                                       "REPLACE, RECOVERY, CHECKSUM, MOVE N'Budzet' TO N'/var/opt/mssql/data/budzet_dom.mdf', "
                                       "MOVE N'Budzet_log' TO N'/var/opt/mssql/data/budzet_dom_log.ldf';")
        self.assertIn("SET MULTI_USER", polecenia[2])
        self.assertIn("ALTER AUTHORIZATION ON DATABASE::[budzet_dom]", polecenia[3])

    def test_przywracanie_jako_nowa(self):
        from instalator import serwer
        polecenia = []

        class S(serwer.Serwer):
            def baza_istnieje(self, cn, baza):
                return False

            def domyslne_foldery(self, cn):
                return "/var/opt/mssql/data/", "/var/opt/mssql/log"

            def wykonaj(self, cn, sql, opis=""):
                polecenia.append(sql)
                return None, []

        S(mock.Mock(), print).przywroc(None, "budzet_dom_kopia", "/k/b.bak", [("budzet_dom", "D"), ("budzet_dom_log", "L")], False)
        self.assertTrue(polecenia[0].startswith("RESTORE DATABASE [budzet_dom_kopia]"))
        self.assertIn("MOVE N'budzet_dom' TO N'/var/opt/mssql/data/budzet_dom_kopia.mdf'", polecenia[0])
        self.assertIn("MOVE N'budzet_dom_log' TO N'/var/opt/mssql/log/budzet_dom_kopia_log.ldf'", polecenia[0])
        self.assertNotIn("CHECKSUM", polecenia[0])

    def test_kod_wyjscia_przy_zlym_hasle(self):
        from instalator import __main__ as m
        from instalator.serwer import BladLogowania
        with mock.patch.dict(m.POLECENIA, {"polacz": mock.Mock(side_effect=BladLogowania("zły login"))}), \
                mock.patch("builtins.print"):
            self.assertEqual(m.main(["polacz"]), 3)


class PrzywracanieInstalatorem(SimpleTestCase):
    """python -m instalator przywroc na atrapie serwera: kopia → baza → brakujące skrypty → loginy → .env."""

    def _uruchom(self, istnieje, argumenty, tmp):
        from instalator import __main__ as m
        from instalator import serwer
        zdarzenia = []

        class Cn:
            def close(self):
                pass

        class S(serwer.Serwer):
            def polacz(self, baza="master"):
                zdarzenia.append(("polacz", baza))
                return Cn()

            def sprawdz_serwer(self, cn):
                return {"wersja": "16.0.4095.4", "edycja": "Developer Edition", "login": "sa"}

            def naglowek_kopii(self, cn, sciezka):
                return ({"DatabaseName": "budzet_dom", "BackupFinishDate": datetime(2026, 11, 8, 3, 31),
                         "HasBackupChecksums": 1}, [("budzet_dom", "D"), ("budzet_dom_log", "L")])

            def baza_istnieje(self, cn, baza):
                return istnieje

            def przywroc(self, cn, baza, sciezka, pliki, suma):
                zdarzenia.append(("przywroc", baza, sciezka, suma))

            def wersje(self, cn):
                return set(range(1, 19))

            def skrypt(self, cn, wersja, plik, opis):
                zdarzenia.append(("skrypt", wersja))

        def loginy(srv, cn, cb, k, nowe):
            zdarzenia.append(("loginy", k.baza))
            return {"app_frontend": ("zostaw", None), "budzet_zadania": ("nowy", "Nowe-haslo-1"),
                    "rpt_reader": ("zostaw", None), "budzet_admin": ("zostaw", None)}

        out = io.StringIO()
        with mock.patch.object(m, "Serwer", S), mock.patch.object(m, "ustaw_loginy", loginy), \
                mock.patch("sys.stdout", out), \
                mock.patch.dict(os.environ, {"INSTALATOR_FOLDER": tmp, "INSTALATOR_HASLO": "Sa-1"}):
            kod = m.main(["przywroc"] + argumenty)
        return kod, zdarzenia, out.getvalue()

    def test_nowy_serwer_przelacza_aplikacje(self):
        with tempfile.TemporaryDirectory() as tmp:
            for p in ("budzet.env.przyklad", "zadania.env.przyklad"):
                (Path(tmp) / p).write_text("DB_HOST=10.0.0.5\nDB_NAME=budzet_dom\n")
            (Path(tmp) / "instalacja.env").write_text("SERWER=10.0.0.5\nPORT=1433\nBAZA=budzet_dom\n")
            kod, z, tekst = self._uruchom(False, ["--kopia", "/var/opt/mssql/kopie_budzet/przywracanie.bak",
                                                  "--baza", "budzet_dom", "--nadpisz", "--przelacz"], tmp)
            self.assertEqual(kod, 0, tekst)
            self.assertIn(("przywroc", "budzet_dom", "/var/opt/mssql/kopie_budzet/przywracanie.bak", True), z)
            self.assertIn(("skrypt", 19), z)
            self.assertIn(("skrypt", 20), z)
            self.assertIn(("loginy", "budzet_dom"), z)
            zadania_env = (Path(tmp) / "zadania.env").read_text()
            self.assertIn("DB_PASSWORD='Nowe-haslo-1'", zadania_env)
            self.assertIn("DB_NAME=budzet_dom", zadania_env)
            self.assertIn("08.11.2026 03:31", tekst)

    def test_istniejaca_bez_nadpisz_odmawia(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "instalacja.env").write_text("SERWER=nas\nBAZA=budzet_dom\n")
            kod, z, tekst = self._uruchom(True, ["--kopia", "/k/x.bak", "--baza", "budzet_dom"], tmp)
            self.assertEqual(kod, 1)
            self.assertIn("już istnieje", tekst)
            self.assertFalse([e for e in z if e[0] == "przywroc"])
