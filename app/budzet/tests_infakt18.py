"""Testy zmian inFakt z wersji 18 (bez sieci i bez bazy): pojazd i odliczenie VAT, JPK, zlecenia
„Pobierz teraz”, diagnostyka pól, koszty do PIT z inFakt, ekrany Zgodność / Pojazdy w kosztach.

    python manage.py test budzet.tests_infakt18
"""
import io
import json
import urllib.error
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone as dt_timezone
from decimal import Decimal as D
from types import SimpleNamespace
from unittest import mock

from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase
from django.utils import timezone

from . import db, infakt, infakt_ekran, podatki, zadania
from .tests_infakt import U1, U2, Serwer, klient, pozycja, szczegol

JA = {"osoba_id": 1, "imie": "Adam", "rola": "ADMIN", "zakres": "WSZYSTKIE"}


# --- pojazd i odliczenie VAT ------------------------------------------------------------------

class PojazdIOdliczenie(SimpleTestCase):
    def test_pojazd_jako_obiekt_z_numerem(self):
        p, o = infakt.pojazd_i_odliczenie({"car": {"id": 5, "name": "Fiat Doblo Cargo", "registration_number": "XYZ1234A"}})
        self.assertEqual(p, "Fiat Doblo Cargo XYZ1234A")
        self.assertIsNone(o)

    def test_pojazd_tekstem_i_opis_odliczenia(self):
        p, o = infakt.pojazd_i_odliczenie({"vehicle": "Fiat Doblo Cargo: XYZ1234A", "vat_deduction": "mixed"}, D("61.70"))
        self.assertEqual((p, o), ("Fiat Doblo Cargo: XYZ1234A", 50))

    def test_kwota_vat_do_odliczenia_w_pozycjach(self):
        p, o = infakt.pojazd_i_odliczenie({"items": [{"car_name": "Fiat: XYZ1234A", "deductible_tax_price": 3085}]}, D("61.70"))
        self.assertEqual((p, o), ("Fiat: XYZ1234A", 50))
        _, pelne = infakt.pojazd_i_odliczenie({"vat_deduction_price": "61.70 PLN"}, D("61.70"))
        self.assertEqual(pelne, 100)

    def test_procent_i_ulamek(self):
        self.assertEqual(infakt.pojazd_i_odliczenie({"deduction": 50})[1], 50)
        self.assertEqual(infakt.pojazd_i_odliczenie({"deduction": 0.5})[1], 50)
        self.assertEqual(infakt.pojazd_i_odliczenie({"deduction": "100%"})[1], 100)

    def test_niejednoznaczne_i_logiczne_pomijane(self):
        self.assertEqual(infakt.pojazd_i_odliczenie({"tax_deductible": True}), (None, None))
        self.assertEqual(infakt.pojazd_i_odliczenie({"items": [{"car": "A"}, {"car": "B"}]}), (None, None))
        self.assertEqual(infakt.pojazd_i_odliczenie({"items": [{"deduction": 50}, {"deduction": 100}]})[1], None)
        self.assertEqual(infakt.pojazd_i_odliczenie({"deduction": 0.3})[1], None)

    def test_mapowanie_kosztu_niesie_pojazd(self):
        r, _ = infakt.mapuj_koszt(pozycja(U1), dict(szczegol(U1, "268.27 PLN", "61.70 PLN", "329.97 PLN"),
                                                    car={"registration_number": "XYZ1234A"}))
        self.assertEqual(r["pojazd"], "XYZ1234A")
        self.assertIsNone(r["odliczenie"])
        r2, _ = infakt.mapuj_koszt(pozycja(U2), szczegol(U2))
        self.assertIsNone(r2["pojazd"])

    def test_szczegoly_zawsze_dla_nowych(self):
        odp = {"/costs/" + U1: szczegol(U1),
               "/costs.json": {"entities": [dict(pozycja(U1), net_price="100.00 PLN", tax_price="23.00 PLN")]}}
        k, s = klient(odp)
        wysylane, _, _, _ = infakt.pobierz_koszty(k, date(2027, 1, 1))
        self.assertEqual(len(wysylane), 1)
        self.assertTrue(any("/costs/" + U1 in z.full_url for z in s.zadania))


# --- JPK i diagnostyka ----------------------------------------------------------------------

class JpkIPola(SimpleTestCase):
    def test_mapowanie_jpk(self):
        r = infakt.mapuj_jpk({"id": 6101327, "period": "2026-09-01", "symbol": "JPK-V7K", "status": "paid",
                              "tax_to_pay_price": "4724 PLN", "payment_date": "2026-10-26"},
                             {"automatically_paid": False, "automatically_paid_on": None, "real_pay": 472400})
        self.assertEqual(r["okres"], "2026-09-01")
        self.assertEqual(r["do_zaplaty"], 4724.0)
        self.assertEqual(r["status"], "paid")
        self.assertIs(r["automatycznie"], False)
        self.assertIsNone(infakt.mapuj_jpk({"status": "draft"}))

    def test_jpk_kwota_pusta_w_srodku_kwartalu(self):
        r = infakt.mapuj_jpk({"id": 1, "period": "2026-11-01", "tax_to_pay_price": None, "status": "draft"})
        self.assertIsNone(r["do_zaplaty"])

    def test_struktura_bez_wartosci_poza_pojazdem(self):
        linie = infakt.struktura({"uuid": "133eda9d", "seller_name": "Tajny Sklep", "gross_price": "58.73 PLN",
                                  "car": {"name": "Fiat", "registration_number": "XYZ1234A"},
                                  "items": [{"tax_symbol": "23", "net_price": 4775}]})
        tekst = "\n".join(linie)
        self.assertNotIn("Tajny Sklep", tekst)
        self.assertNotIn("133eda9d", tekst)
        self.assertIn("seller_name: tekst", tekst)
        self.assertIn("registration_number: tekst = 'XYZ1234A'", tekst)
        self.assertIn("tax_symbol: tekst = '23'", tekst)
        self.assertIn("items: lista[1]", tekst)

    def test_polecenie_infakt_pola(self):
        odp = {"/costs/" + U1: dict(szczegol(U1), car={"registration_number": "XYZ1234A"}, seller_name="Sklep X"),
               "/costs.json": {"entities": [pozycja(U1)]},
               "/books/7": {"id": 7, "lines": [{"ordinal": 1, "description": "Paliwo", "expense_price": 22434}]},
               "/books.json": {"entities": [{"id": 7, "period": "2026-09-01"}]},
               "/saf_v7_files.json": {"entities": [{"id": 3, "status": "paid"}]},
               "/saf_v7_files/3": {"id": 3, "status": "paid", "real_pay": 472400},
               "/income_taxes.json": {"entities": []},
               "/insurance_fees.json": {"entities": []}}
        serwer = Serwer(odp)
        prawdziwy = infakt.Klient

        def fabryka(klucz, url=None):
            return prawdziwy(klucz, "https://api.test/api/v3", pauza=0, otworz=serwer, spij=lambda _: None)

        wyjscie = io.StringIO()
        with mock.patch.dict("os.environ", {"INFAKT_KLUCZ_1": "TAJNY"}, clear=False), \
                mock.patch("budzet.infakt.Klient", side_effect=fabryka):
            call_command("infakt_pola", "--firma", "1", stdout=wyjscie)
        tekst = wyjscie.getvalue()
        self.assertIn("registration_number: tekst = 'XYZ1234A'", tekst)
        self.assertIn("import rozpozna: pojazd = 'XYZ1234A'", tekst)
        self.assertIn("lines: lista[1]", tekst)
        self.assertIn("description: tekst", tekst)
        self.assertNotIn("Paliwo", tekst)
        self.assertNotIn("Sklep X", tekst)
        self.assertNotIn("TAJNY", tekst)
        self.assertTrue(all(z.get_method() == "GET" for z in serwer.zadania))


# --- zadanie: JPK, wynik, zlecenia ------------------------------------------------------------

class FakeCn:
    pass


def baza(konta, wykonania, zapytania=None):
    @contextmanager
    def polaczenie():
        yield FakeCn()

    def zapytaj(cn, sql, *p):
        if zapytania is not None:
            zapytania.append((sql, p))
        return konta(sql, p) if callable(konta) else konta

    def wykonaj(cn, nazwa, **p):
        wykonania.append((nazwa, p))
        if nazwa == "stg.usp_ImportujKosztyInfakt":
            return [{"wynik": "NOWY", "ile": 2}, {"wynik": "POLACZONY", "ile": 1}]
        if nazwa == "stg.usp_ZapiszJpkInfakt":
            return [{"zaplacone_okresy": 1}]
        return []

    return mock.patch.multiple(zadania, _zapytaj=zapytaj, _wykonaj=wykonaj), mock.patch.object(db, "polaczenie", polaczenie)


class ZadanieWersja18(SimpleTestCase):
    TERAZ = datetime(2027, 1, 10, 3, 30, tzinfo=dt_timezone.utc)
    ZLECONO = datetime(2027, 1, 10, 3, 29, 0)
    KONTO = {"firma_id": 1, "firma": "Firma M", "od_daty": date(2027, 1, 1), "zlecono": ZLECONO}

    def fabryka(self, jpk=None):
        odp = {"/costs/" + U1: dict(szczegol(U1), car={"registration_number": "XYZ1234A"}),
               "/costs.json": {"entities": [pozycja(U1, "2027-01-05")]},
               "/insurance_fees.json": {"entities": []}, "/income_taxes.json": {"entities": []},
               "/saf_v7_files.json": jpk if jpk is not None else {"entities": [
                   {"id": 9, "period": "2027-01-01", "status": "paid", "tax_to_pay_price": "100 PLN"}]},
               "/saf_v7_files/9": {"id": 9, "automatically_paid": False}}
        self.serwer = Serwer(odp)
        return lambda klucz: infakt.Klient(klucz, "https://api.test/api/v3", pauza=0, otworz=self.serwer, spij=lambda _: None)

    def uruchom(self, konta=None, jpk=None, **kw):
        wykonania, zapytania = [], []
        p1, p2 = baza([self.KONTO] if konta is None else konta, wykonania, zapytania)
        with p1, p2, mock.patch.dict("os.environ", {"INFAKT_KLUCZ_1": "K"}):
            wynik, linie = zadania.importuj_infakt({}, self.TERAZ, fabryka_klienta=self.fabryka(jpk), **kw)
        return wynik, linie, wykonania, zapytania

    def test_jpk_i_pojazd_trafiaja_do_bazy_a_wynik_do_konta(self):
        wynik, linie, w, _ = self.uruchom()
        nazwy = [n for n, _ in w]
        self.assertEqual(nazwy, ["stg.usp_ImportujKosztyInfakt", "stg.usp_ZapiszJpkInfakt", "stg.usp_ZapiszWynikInfakt"])
        koszt = json.loads(w[0][1]["json"])[0]
        self.assertEqual(koszt["pojazd"], "XYZ1234A")
        jpk = json.loads(w[1][1]["json"])
        self.assertEqual(jpk[0]["okres"], "2027-01-01")
        zapis = w[2][1]
        self.assertEqual(zapis["zlecenie"], self.ZLECONO)
        self.assertEqual(zapis["wynik"], "nowe 2 · połączone 1 · VAT zapłacony: 1 okr.")
        self.assertIsNone(zapis["blad"])
        self.assertTrue(any("JPK 1" in l for l in linie))

    def test_blad_jpk_to_ostrzezenie_nie_blad_firmy(self):
        wynik, _, w, _ = self.uruchom(jpk=urllib.error.HTTPError("https://api.test/saf_v7_files.json", 404, "nie ma", {},
                                                                 io.BytesIO(b"")))
        self.assertEqual(wynik["wynik"], "OK")
        self.assertNotIn("stg.usp_ZapiszJpkInfakt", [n for n, _ in w])
        self.assertIn("JPK:", w[-1][1]["wynik"])

    def test_brak_uprawnien_do_kosztow_nie_zatrzymuje_pit_skladek_i_jpk(self):
        stary = self.fabryka

        def fabryka(jpk=None):
            f = stary(jpk)
            self.serwer.odpowiedzi = dict(self.serwer.odpowiedzi, **{
                "/costs.json": urllib.error.HTTPError("https://api.test/costs.json", 403, "zakaz", {}, io.BytesIO(b""))})
            return f
        with mock.patch.object(self, "fabryka", fabryka):
            wynik, linie, w, _ = self.uruchom()
        self.assertEqual(wynik["wynik"], "OK")
        nazwy = [n for n, _ in w]
        self.assertNotIn("stg.usp_ImportujKosztyInfakt", nazwy)
        self.assertIn("stg.usp_ZapiszJpkInfakt", nazwy)
        zapis = w[-1][1]
        self.assertIsNone(zapis["blad"])
        self.assertNotIn("bez nowych kosztów", zapis["wynik"])
        self.assertIn("Koszty: inFakt: brak uprawnień do costs (HTTP 403)", zapis["wynik"])

    def test_zly_klucz_to_blad_firmy(self):
        stary = self.fabryka

        def fabryka(jpk=None):
            f = stary(jpk)
            self.serwer.odpowiedzi = {"/": urllib.error.HTTPError("https://api.test/x", 401, "zly", {}, io.BytesIO(b""))}
            return f
        with mock.patch.object(self, "fabryka", fabryka):
            wynik, _, w, _ = self.uruchom()
        self.assertEqual(wynik["wynik"], "BLAD")
        self.assertIn("HTTP 401", w[-1][1]["blad"])

    def test_zlecenia_tylko_wskazane_firmy(self):
        _, _, _, zapytania = self.uruchom(firmy=[1])
        sql, parametry = zapytania[0]
        self.assertIn("aktywne = 1", sql)
        self.assertIn("firma_id IN (?)", sql)
        self.assertEqual(parametry, (1,))

    def test_sucho_dla_firmy_bez_ustawien(self):
        wynik, linie, w, zapytania = self.uruchom(konta=[], sucho=True, firmy=[1])
        self.assertNotIn("aktywne = 1", zapytania[0][0])
        self.assertEqual(w, [])
        self.assertEqual(wynik["firmy"]["1"]["koszty_do_wyslania"], 1)
        self.assertTrue(any("pojazd: XYZ1234A" in l for l in linie))

    def test_przebieg_zlecen_bez_generatora(self):
        with mock.patch.object(zadania, "importuj_infakt", return_value=({"wynik": "OK"}, ["inFakt Firma M: ok"])) as imp, \
                mock.patch.object(zadania, "generuj_harmonogram") as gen:
            stan, linia = zadania.przebieg_zlecen({"wynik": "OK"}, self.TERAZ, [1])
        gen.assert_not_called()
        self.assertEqual(imp.call_args.kwargs["firmy"], [1])
        self.assertEqual(stan["infakt"], {"wynik": "OK"})
        self.assertIn("na żądanie", linia)

    def test_zlecenia_z_bazy_i_cicha_porazka(self):
        p1, p2 = baza([{"firma_id": 2}], [])
        with p1, p2:
            self.assertEqual(zadania.zlecenia(), [2])

        @contextmanager
        def zepsute():
            raise db.BrakPolaczenia("brak")
            yield
        with mock.patch.object(db, "polaczenie", zepsute):
            self.assertEqual(zadania.zlecenia(), [])

    def test_wynik_slownie(self):
        self.assertEqual(zadania.wynik_slownie({"wyniki": {}}), "bez nowych kosztów")
        self.assertEqual(zadania.wynik_slownie({"wyniki": {"ZAKTUALIZOWANY": 3, "BLAD": 1}, "ostrzezenia": ["JPK: x"]}),
                         "zaktualizowane 3 · błędy 1 · JPK: x")


# --- koszty do PIT z inFakt -------------------------------------------------------------------

class KosztyZInfakt(SimpleTestCase):
    def wiersz(self, **kw):
        w = {"rok": 2027, "osoba_id": 1, "osoba": "Adam"}
        for k in ("przychod_jdg_wykonane", "przychod_jdg_plan", "koszty_wykonane", "koszty_plan", "zus_spoleczne_wykonane",
                  "zus_spoleczne_plan", "zasilek_brutto_wykonane", "zasilek_brutto_plan", "zaliczka_zasilek_wykonane",
                  "zaliczka_zasilek_plan", "zdrowotna_zaplacona", "zdrowotna_plan", "pit_zaliczki_wykonane",
                  "pit_zaliczki_plan", "wykup_wykonane", "wykup_plan"):
            w[k] = kw.get(k, D("0"))
        return w

    def test_koszty_do_miesiaca_z_infakt_reszta_z_aplikacji(self):
        w = self.wiersz(przychod_jdg_wykonane=D("120000"), koszty_wykonane=D("30000"), koszty_plan=D("6000"))
        ki = {1: {"osoba_id": 1, "okres_infakt": date(2027, 9, 1), "koszty_infakt": D("27500"),
                  "koszty_aplikacja": D("28000")}}
        o = podatki.osoby_z_wierszy([w], ki)[0]
        self.assertEqual(o["koszty_w"], D("29500"))                   # 30 000 − 28 000 + 27 500
        self.assertEqual(o["koszty_rok"], D("35500"))
        self.assertEqual(o["dochod_jdg_w"], D("90500"))
        self.assertEqual(o["koszty_roznica"], D("-500.00"))
        self.assertEqual(o["koszty_infakt_do"], date(2027, 9, 1))

    def test_bez_infakt_bez_zmian(self):
        o = podatki.osoby_z_wierszy([self.wiersz(koszty_wykonane=D("100"))])[0]
        self.assertEqual(o["koszty_w"], D("100"))
        self.assertIsNone(o["koszty_infakt_do"])

    def test_czas_z_bazy_na_polski(self):
        t = podatki.lokalnie(datetime(2027, 1, 10, 2, 30))
        self.assertEqual((t.hour, t.utcoffset()), (3, timedelta(hours=1)))
        self.assertEqual(podatki.lokalnie(None), None)


# --- ekrany ---------------------------------------------------------------------------------

def odpowiedzi(*pary):
    def zapytanie(sql, *parametry):
        for fragment, wiersze in pary:
            if fragment in sql:
                return wiersze
        return []
    return zapytanie


KONTO = {"firma_id": 1, "firma": "Firma M", "aktywne": 1, "od_daty": date(2027, 1, 1), "ostatni_import": None,
         "ostatni_blad": None, "ostatni_wynik": "nowe 2", "zlecono": None, "zlecil": None, "czy_zlecone": 0}


class EkranyWersja18(SimpleTestCase):
    def zadanie(self, metoda="post", dane=None, sciezka="/x/"):
        f = RequestFactory()
        r = f.post(sciezka, dane or {}) if metoda == "post" else f.get(sciezka, dane or {})
        r.user = SimpleNamespace(is_authenticated=True, username="adam")
        r.session = {}
        return r

    @contextmanager
    def srodowisko(self, ja=JA, konto=KONTO, procedura=None, pary=()):
        with mock.patch("budzet.podatki.inFakt_konta", return_value=[dict(konto)] if konto else []), \
                mock.patch("budzet.db.zapytanie", odpowiedzi(*pary)), \
                mock.patch("budzet.db.jeden", return_value=None), \
                mock.patch("budzet.db.procedura", procedura or mock.Mock(return_value=[])) as proc, \
                mock.patch("budzet.infakt_ekran.zalogowany", return_value=ja):
            yield proc

    def test_wiersz_z_przyciskiem_pobierz(self):
        with self.srodowisko():
            html = infakt_ekran.wiersz(self.zadanie("get"), 1).content.decode()
        self.assertIn("Pobierz teraz", html)
        self.assertIn("nowe 2", html)
        self.assertNotIn("every 4s", html)

    def test_zlecenie_odpytuje_az_do_konca(self):
        zlecone = dict(KONTO, czy_zlecone=1, zlecono=timezone.now())
        with self.srodowisko(konto=zlecone) as proc:
            html = infakt_ekran.zlec(self.zadanie(), 1).content.decode()
        self.assertEqual(proc.call_args.args[0], "app.usp_ZlecImportInfakt")
        self.assertEqual(proc.call_args.kwargs, {"login": "adam", "firma_id": 1})
        self.assertIn("every 4s", html)
        self.assertIn("Pobieram z inFakt", html)
        self.assertNotIn("Pobierz teraz", html)
        with self.srodowisko(konto=dict(KONTO, ostatni_wynik="nowe 3 · połączone 1")):
            html = infakt_ekran.wiersz(self.zadanie("get", {"po": "1"}), 1).content.decode()
        self.assertIn("Pobrano: nowe 3 · połączone 1", html)
        self.assertNotIn("every 4s", html)

    def test_zadanie_nie_odpowiada(self):
        stare = dict(KONTO, czy_zlecone=1, zlecono=timezone.now() - timedelta(minutes=12))
        with self.srodowisko(konto=stare):
            html = infakt_ekran.wiersz(self.zadanie("get"), 1).content.decode()
        self.assertIn("nie odpowiada", html)
        self.assertNotIn("every 4s", html)

    def test_blad_zlecenia_w_wierszu(self):
        blad = mock.Mock(side_effect=db.BladBazy("Import z inFakt nie jest włączony dla tej firmy.", 50130))
        with self.srodowisko(procedura=blad):
            html = infakt_ekran.zlec(self.zadanie(), 1).content.decode()
        self.assertIn("nie jest włączony", html)

    def test_zlecenie_wymaga_edycji(self):
        with self.srodowisko(ja=dict(JA, rola="ODCZYT")), self.assertRaises(PermissionDenied):
            infakt_ekran.zlec(self.zadanie(), 1)

    def test_lista_kosztow_i_zmiana_pojazdu(self):
        koszt = {"operacja_id": 55, "firma": "Firma M", "data": date(2027, 1, 16), "nr_dokumentu": "F 1/27", "opis": "PETRO-WIM",
                 "netto": D("268.27"), "vat": D("61.70"), "brutto": D("329.97"), "stawka_vat": 23, "vat_odliczenie_proc": 100,
                 "vat_odliczony": D("61.70"), "obiekt_id": None, "obiekt": None, "pojazd_infakt": "Fiat: XYZ1234A",
                 "pojazd_nieznany": 1, "kwota_budzetowa": D("268.27"), "osoba_id": 1, "firma_id": 1}
        pojazdy = [{"obiekt_id": 5, "nazwa": "Fiat", "vat_odliczenie_proc": 50}]
        with self.srodowisko(pary=(("v_KosztyImportu", [koszt]), ("v_Obiekty", pojazdy))):
            html = infakt_ekran.koszty(self.zadanie("get")).content.decode()
        self.assertIn("PETRO-WIM", html)
        self.assertIn("nieznany numer", html)
        self.assertIn("Fiat (50%)", html)
        with self.srodowisko(pary=(("v_Obiekty", pojazdy),)) as proc, \
                mock.patch("budzet.infakt_ekran._koszt", return_value=dict(koszt, obiekt_id=5, vat_odliczenie_proc=50,
                                                                         vat_odliczony=D("30.85"), pojazd_nieznany=0)):
            html = infakt_ekran.pojazd(self.zadanie(dane={"obiekt_id": "5"}), 55).content.decode()
        self.assertEqual(proc.call_args.kwargs, {"login": "adam", "operacja_id": 55, "obiekt_id": 5})
        self.assertIn("Zapisano", html)
        self.assertIn("30,85", html)

    def test_panel_z_pojazdami_i_zapis_rejestracji(self):
        firma = {"firma_id": 1, "nazwa": "Firma A", "wlasciciel_osoba_id": 1}
        kategorie = [{"kategoria_id": 12, "nazwa": "Biuro", "kategoria_glowna": "Firma (JDG)"},
                     {"kategoria_id": 13, "nazwa": "Firma A", "kategoria_glowna": "Firma (JDG)"}]
        pojazdy = [{"obiekt_id": 5, "nazwa": "Fiat", "vat_odliczenie_proc": 50, "nr_rejestracyjny": "XYZ1234A"},
                   {"obiekt_id": 6, "nazwa": "Bus", "vat_odliczenie_proc": 50, "nr_rejestracyjny": None}]
        pary = (("v_Kategorie", kategorie), ("v_ZrodlaPlatnosci", []), ("v_Obiekty", pojazdy))
        with self.srodowisko(pary=pary), mock.patch("budzet.infakt_ekran._firma", return_value=firma), \
                mock.patch("budzet.infakt_ekran._konto", return_value=None):
            odp = infakt_ekran.panel(self.zadanie("get"), 1)
        html = odp.content.decode()
        self.assertIn('value="XYZ1234A"', html)
        self.assertIn('<option value="13" selected', html)            # podkategoria firmy podpowiedziana
        dane = {"od_daty": "2027-01-01", "rej_5": "XYZ 1234A", "rej_6": "wx-1234a"}
        with self.srodowisko(pary=pary) as proc, mock.patch("budzet.infakt_ekran._firma", return_value=firma):
            odp = infakt_ekran.zapisz(self.zadanie(dane=dane), 1)
        self.assertEqual(odp.status_code, 204)
        wywolania = [(c.args[0], c.kwargs.get("obiekt_id"), c.kwargs.get("nr_rejestracyjny")) for c in proc.call_args_list]
        self.assertEqual(wywolania, [("app.usp_ZapiszInfaktKonto", None, None),
                                     ("app.usp_ZapiszRejestracje", 6, "wx-1234a")])   # Fiat bez zmian

    def test_kontrola_vat_na_stronie_podatkow(self):
        from . import podatki_ekran
        kontrola = [{"firma_id": 1, "firma": "Firma A", "okres": date(2026, 10, 1), "okres_vat": "KWARTALNY",
                     "termin": date(2027, 1, 25), "vat_aplikacja": D("4724"), "vat_jpk": D("4724"), "roznica": D("0"),
                     "czy_zgodne": 1, "jpk_zaplacone": 1, "status_aplikacji": "ZAPLACONE"},
                    {"firma_id": 2, "firma": "Firma B", "okres": date(2026, 11, 1), "okres_vat": "MIESIECZNY",
                     "termin": date(2026, 12, 29), "vat_aplikacja": D("1000"), "vat_jpk": D("1030.85"),
                     "roznica": D("30.85"), "czy_zgodne": 0, "jpk_zaplacone": 0, "status_aplikacji": "OTWARTE"}]
        with mock.patch("budzet.db.zapytanie", odpowiedzi(("v_InfaktVatKontrola", kontrola))), \
                mock.patch("budzet.db.jeden", return_value=None), \
                mock.patch("budzet.podatki.inFakt_konta", return_value=[dict(KONTO)]):
            k = podatki_ekran.kontekst_podatki(JA, 2026, True)
        html = render_to_string("budzet/_podatki.html", k)
        for tekst in ("IV kw. 2026", "zgodne", "różnica 30,85", "11.2026", "Pojazdy w kosztach", "Pobierz teraz"):
            self.assertIn(tekst, html)
