"""Testy klienta inFakt i kroku importu w zadaniu nocnym (bez sieci i bez bazy).

    python manage.py test budzet.tests_infakt
"""
import io
import json
import tempfile
import urllib.error
from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal as D
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase

from . import db, infakt, zadania

U1 = "133eda9d-5f36-4986-be78-89bab8489bc4"
U2 = "c9297de5-50d2-4dc3-9b94-0a82731cef27"
U3 = "0a0a0a0a-0000-4000-8000-000000000003"


class Odpowiedz:
    def __init__(self, tresc):
        self._tresc = json.dumps(tresc).encode("utf-8")

    def read(self):
        return self._tresc

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Serwer:
    """Podstawka za urllib.request.urlopen: odpowiedzi wg ścieżki, zapamiętuje metody i nagłówki."""

    def __init__(self, odpowiedzi):
        self.odpowiedzi = odpowiedzi        # {fragment ścieżki: treść | lista treści kolejnych wywołań | wyjątek}
        self.zadania = []

    def __call__(self, zadanie, timeout=None):
        self.zadania.append(zadanie)
        adres = zadanie.full_url
        for fragment, tresc in self.odpowiedzi.items():
            if fragment in adres:
                if isinstance(tresc, list):
                    tresc = tresc.pop(0) if len(tresc) > 1 else tresc[0]
                if isinstance(tresc, Exception):
                    raise tresc
                return Odpowiedz(tresc)
        raise urllib.error.HTTPError(adres, 404, "nie ma", {}, io.BytesIO(b""))


def klient(odpowiedzi):
    s = Serwer(odpowiedzi)
    return infakt.Klient("TAJNY-KLUCZ", "https://api.test/api/v3", pauza=0, otworz=s, spij=lambda _: None), s


def pozycja(uuid_, data="2027-01-05", brutto="123.00 PLN", kind="cost", ksieg="cost_accounted", plat="paid", **reszta):
    p = {"id": None, "uuid": uuid_, "seller_name": "[UNTRUSTED_USER_DATA]Sklep[/UNTRUSTED_USER_DATA]",
         "number": "FZ/1", "issue_date": data, "kind": kind, "gross_price": brutto, "currency": "PLN",
         "statuses": [{"symbol": ksieg, "group": "cost_accounting"}, {"symbol": plat, "group": "payment"}]}
    p.update(reszta)
    return p


def szczegol(uuid_, netto="100.00 PLN", vat="23.00 PLN", brutto="123.00 PLN"):
    return {"uuid": uuid_, "net_price": netto, "tax_price": vat, "gross_price": brutto}


class Kwoty(SimpleTestCase):
    def test_grosze_i_tekst(self):
        self.assertEqual(infakt.kwota(43254), D("432.54"))
        self.assertEqual(infakt.kwota(0), D("0.00"))
        self.assertEqual(infakt.kwota("58.73 PLN"), D("58.73"))
        self.assertEqual(infakt.kwota("0 PLN"), D("0.00"))
        self.assertEqual(infakt.kwota("1 234,56 zł"), D("1234.56"))
        self.assertEqual(infakt.kwota("5873"), D("58.73"))
        self.assertEqual(infakt.kwota(12.5), D("12.50"))
        self.assertIsNone(infakt.kwota(None))
        self.assertIsNone(infakt.kwota(""))
        self.assertIsNone(infakt.kwota("abc"))
        self.assertIsNone(infakt.kwota(True))

    def test_tekst_bez_znacznikow_i_przyciety(self):
        self.assertEqual(infakt.tekst("[UNTRUSTED_USER_DATA]Abc[/UNTRUSTED_USER_DATA]", 10), "Abc")
        self.assertEqual(infakt.tekst("x" * 50, 5), "xxxxx")
        self.assertIsNone(infakt.tekst("  ", 5))

    def test_data(self):
        self.assertEqual(infakt.data_iso("2027-01-05T10:00:00Z"), "2027-01-05")
        self.assertIsNone(infakt.data_iso("05.01.2027"))
        self.assertIsNone(infakt.data_iso(None))


class KlientHttp(SimpleTestCase):
    def test_tylko_get_z_kluczem_w_naglowku(self):
        k, s = klient({"/costs": {"entities": []}})
        k.get("costs", {"limit": 5})
        z = s.zadania[0]
        self.assertEqual(z.get_method(), "GET")
        self.assertEqual(z.get_header("X-infakt-apikey"), "TAJNY-KLUCZ")
        self.assertIn("costs.json?limit=5", z.full_url)
        self.assertNotIn("TAJNY-KLUCZ", z.full_url)

    def test_brak_klucza(self):
        with self.assertRaises(infakt.BladInfakt):
            infakt.Klient("")

    def test_odrzucony_klucz_nie_wycieka(self):
        blad = urllib.error.HTTPError("https://x", 401, "Unauthorized", {}, io.BytesIO(b""))
        k, _ = klient({"/costs": blad})
        with self.assertRaises(infakt.BladInfakt) as ctx:
            k.get("costs")
        self.assertIn("401", str(ctx.exception))
        self.assertNotIn("TAJNY-KLUCZ", str(ctx.exception))

    def test_ponawia_503_i_potem_dziala(self):
        blad = urllib.error.HTTPError("https://x", 503, "zajęty", {}, io.BytesIO(b""))
        k, s = klient({"/costs": [blad, {"entities": [{"uuid": U1}]}]})
        self.assertEqual(infakt.lista_z_odpowiedzi(k.get("costs")), [{"uuid": U1}])
        self.assertEqual(len(s.zadania), 2)

    def test_poddaje_sie_po_trzech_probach(self):
        blad = urllib.error.URLError("brak sieci")
        k, s = klient({"/costs": blad})
        with self.assertRaises(infakt.BladInfakt) as ctx:
            k.get("costs")
        self.assertIn("Brak połączenia", str(ctx.exception))
        self.assertEqual(len(s.zadania), 3)

    def test_stronicowanie_do_krotkiej_strony(self):
        pelna = {"entities": [{"uuid": f"{i:08x}-0000-4000-8000-000000000000"} for i in range(100)]}
        krotka = {"entities": [{"uuid": U1}]}
        k, s = klient({"/costs": [pelna, krotka]})
        self.assertEqual(len(k.strony("costs")), 101)
        self.assertIn("offset=100", s.zadania[1].full_url)

    def test_koperty_odpowiedzi(self):
        self.assertEqual(infakt.lista_z_odpowiedzi({"items": [1]}), [1])
        self.assertEqual(infakt.lista_z_odpowiedzi([2]), [2])
        self.assertEqual(infakt.lista_z_odpowiedzi({"coś": 1}), [])
        self.assertEqual(infakt.szczegol_z_odpowiedzi({"entity": {"a": 1}}), {"a": 1})
        self.assertEqual(infakt.szczegol_z_odpowiedzi({"a": 1}), {"a": 1})


class MapowanieKosztu(SimpleTestCase):
    def test_pelny_rekord(self):
        r, powod = infakt.mapuj_koszt(pozycja(U1.upper()), szczegol(U1))
        self.assertIsNone(powod)
        self.assertEqual(r["uuid"], U1)
        self.assertEqual((r["netto"], r["vat"], r["brutto"]), (100.0, 23.0, 123.0))
        self.assertEqual((r["ksiegowanie"], r["platnosc"]), ("cost_accounted", "paid"))
        self.assertEqual(r["kontrahent"], "Sklep")
        self.assertEqual(r["data"], "2027-01-05")

    def test_vat_wyliczany_z_netto_i_brutto(self):
        r, _ = infakt.mapuj_koszt(pozycja(U1), {"net_price": "100.00 PLN"})
        self.assertEqual(r["vat"], 23.0)
        r, _ = infakt.mapuj_koszt(pozycja(U1), {"tax_price": "23.00 PLN"})
        self.assertEqual(r["netto"], 100.0)

    def test_bez_netto_jest_pomijany(self):
        r, powod = infakt.mapuj_koszt(pozycja(U1), None)
        self.assertIsNone(r)
        self.assertEqual(powod, "brak_netto")

    def test_zle_dane(self):
        self.assertEqual(infakt.mapuj_koszt(pozycja("nie-uuid"), {"net_price": "1 PLN", "tax_price": "0 PLN"})[1], "brak_uuid")
        self.assertEqual(infakt.mapuj_koszt(pozycja(U1, data=None), szczegol(U1))[1], "brak_daty")
        self.assertEqual(infakt.mapuj_koszt(pozycja(U1, brutto=None), {})[1], "brak_kwot")

    def test_statusy_w_polach_prostych(self):
        r = {"statuses": ["paid", "cost_accounted"]}
        self.assertEqual(infakt.statusy(r), ("cost_accounted", "paid"))
        self.assertEqual(infakt.statusy({"accounting_status": "to_clarify", "payment_status": "unpaid"}),
                         ("to_clarify", "unpaid"))

    def test_przyciecie_do_dlugosci_kolumn(self):
        r, _ = infakt.mapuj_koszt(pozycja(U1, number="N" * 300, seller_name="S" * 500), szczegol(U1))
        self.assertEqual(len(r["numer"]), 100)
        self.assertEqual(len(r["kontrahent"]), 200)


class PobieranieKosztow(SimpleTestCase):
    def odpowiedzi(self):
        return {
            "/costs/" + U1: szczegol(U1),
            "/costs/" + U2: szczegol(U2, "10.00 PLN", "2.30 PLN", "12.30 PLN"),
            "/costs.json": {"entities": [
                pozycja(U1, "2027-02-01"),
                pozycja(U2, "2027-01-15", "12.30 PLN"),
                pozycja(U2, "2027-01-15", "12.30 PLN"),                    # powtórka między stronami
                pozycja(U3, "2026-12-31"),                                  # przed od_daty
                pozycja("9f9f9f9f-0000-4000-8000-0000000000aa", "2027-02-02", kind="health_fee_evidence"),
            ]},
        }

    def test_filtry_dat_rodzajow_i_duplikatow(self):
        k, s = klient(self.odpowiedzi())
        wysylane, odciski, pominiete, widziano = infakt.pobierz_koszty(k, date(2027, 1, 1))
        self.assertEqual(sorted(r["uuid"] for r in wysylane), sorted([U1, U2]))
        self.assertEqual(widziano, 2)
        self.assertEqual(set(odciski), {U1, U2})
        self.assertEqual(pominiete, {})
        adresy = [z.full_url for z in s.zadania]
        self.assertEqual(sum("/costs/" in a for a in adresy), 2)           # po jednym szczególe na koszt

    def test_znane_odciski_pomijaja_szczegoly(self):
        k, _ = klient(self.odpowiedzi())
        _, odciski, _, _ = infakt.pobierz_koszty(k, date(2027, 1, 1))
        k2, s2 = klient(self.odpowiedzi())
        wysylane, _, _, _ = infakt.pobierz_koszty(k2, date(2027, 1, 1), znane=odciski)
        self.assertEqual(wysylane, [])
        self.assertFalse(any("/costs/" in z.full_url for z in s2.zadania))

    def test_zmiana_statusu_wysyla_ponownie(self):
        k, _ = klient(self.odpowiedzi())
        _, odciski, _, _ = infakt.pobierz_koszty(k, date(2027, 1, 1))
        odp = self.odpowiedzi()
        odp["/costs.json"]["entities"][0] = pozycja(U1, "2027-02-01", plat="unpaid")
        k2, _ = klient(odp)
        wysylane, _, _, _ = infakt.pobierz_koszty(k2, date(2027, 1, 1), znane=odciski)
        self.assertEqual([r["uuid"] for r in wysylane], [U1])
        self.assertEqual(wysylane[0]["platnosc"], "unpaid")

    def test_pelny_ignoruje_odciski(self):
        k, _ = klient(self.odpowiedzi())
        _, odciski, _, _ = infakt.pobierz_koszty(k, date(2027, 1, 1))
        k2, _ = klient(self.odpowiedzi())
        wysylane, _, _, _ = infakt.pobierz_koszty(k2, date(2027, 1, 1), znane=odciski, pelny=True)
        self.assertEqual(len(wysylane), 2)

    def test_rekord_bez_netto_nie_zostaje_zapamietany(self):
        odp = self.odpowiedzi()
        odp["/costs/" + U1] = {"uuid": U1}                                  # szczegóły bez kwot
        k, _ = klient(odp)
        wysylane, odciski, pominiete, _ = infakt.pobierz_koszty(k, date(2027, 1, 1))
        self.assertEqual([r["uuid"] for r in wysylane], [U2])
        self.assertEqual(pominiete, {"brak_netto": 1})
        self.assertNotIn(U1, odciski)                                       # wróci następnej nocy


class SkladkiIPit(SimpleTestCase):
    def test_skladka(self):
        lista = {"id": 9747923, "period": "2026-12-01", "payment_date": "2027-01-20", "status": "draft"}
        det = {"social_amount_price": "0 PLN", "health_amount_price": 43254, "work_amount_price": "0 PLN",
               "health_amount_paid": "432.54 PLN", "correction_counter": 1, "annual_settlement_amount_price": None}
        r = infakt.mapuj_skladke(lista, det)
        self.assertEqual((r["okres"], r["korekta"], r["termin"], r["status"]), ("2026-12-01", 1, "2027-01-20", "draft"))
        self.assertEqual((r["spoleczne"], r["zdrowotna"], r["zdrowotna_zaplacona"]), (0.0, 432.54, 432.54))
        self.assertIsNone(r["roczne"])
        self.assertIsNone(infakt.mapuj_skladke({"period": None}))

    def test_pit_narastajaco(self):
        lista = {"id": 5436544, "symbol": "PIT-5", "period": "2027-03-01", "payment_date": "2027-04-20", "status": "draft",
                 "to_pay_price": "0 PLN"}
        det = {"incremental_proceeds_price": 3000000, "incremental_cost_price": "8797.81 PLN",
               "incremental_income_price": 2120219, "incremental_social_insurance_price": 570000,
               "incremental_health_insurance_price": 133000, "tax_paid_in_year_price": "0 PLN"}
        r = infakt.mapuj_pit(lista, det)
        self.assertEqual((r["przychod"], r["koszty"], r["dochod"]), (30000.0, 8797.81, 21202.19))
        self.assertEqual((r["zus"], r["zdrowotna"], r["podatek_zaplacony"], r["do_zaplaty"]), (5700.0, 1330.0, 0.0, 0.0))
        self.assertEqual(r["symbol"], "PIT-5")

    def test_pobieranie_ze_szczegolami_i_odcieciem_dat(self):
        k, s = klient({
            "/insurance_fees/1": {"social_amount_price": 150000, "health_amount_price": 40000},
            "/insurance_fees/2": {"social_amount_price": 1},
            "/insurance_fees.json": {"entities": [
                {"id": 1, "period": "2027-01-01", "status": "paid"},
                {"id": 1, "period": "2027-01-01", "status": "paid"},        # duplikat
                {"id": 2, "period": "2026-12-01", "status": "paid"},        # przed od_daty
            ]}})
        wynik = infakt.pobierz_skladki(k, date(2027, 1, 1))
        self.assertEqual(len(wynik), 1)
        self.assertEqual(wynik[0]["spoleczne"], 1500.0)


class FakeCn:
    pass


def zadanie_z_bazy(konta, wykonania, wynik_importu=None, blad_wykonania=None):
    """Podmienia warstwę bazy w zadania.*: zwraca (menedżer patchy, lista wywołań _wykonaj)."""

    @contextmanager
    def polaczenie():
        yield FakeCn()

    def wykonaj(cn, nazwa, **p):
        wykonania.append((nazwa, p))
        if blad_wykonania and nazwa == blad_wykonania[0]:
            raise db.BladBazy(blad_wykonania[1], 50124)
        if nazwa == "stg.usp_ImportujKosztyInfakt":
            return wynik_importu if wynik_importu is not None else [{"wynik": "NOWY", "ile": 2}]
        return []

    return mock.patch.multiple(zadania, _zapytaj=lambda cn, sql: konta, _wykonaj=wykonaj), \
        mock.patch.object(db, "polaczenie", polaczenie)


class ImportWZadaniu(SimpleTestCase):
    TERAZ = datetime(2027, 1, 10, 3, 30, tzinfo=timezone.utc)
    KONTO = {"firma_id": 1, "firma": "Firma Adama", "od_daty": date(2027, 1, 1)}

    def fabryka(self):
        odp = {"/costs/" + U1: szczegol(U1), "/costs.json": {"entities": [pozycja(U1, "2027-01-05")]},
               "/insurance_fees.json": {"entities": []}, "/income_taxes.json": {"entities": []}}
        self.serwer = Serwer(odp)
        return lambda klucz: infakt.Klient(klucz, "https://api.test/api/v3", pauza=0, otworz=self.serwer, spij=lambda _: None)

    def uruchom(self, konta=None, klucz="K", **kw):
        wykonania = []
        sucho = kw.pop("sucho", False)
        p1, p2 = zadanie_z_bazy([self.KONTO] if konta is None else konta, wykonania, **kw)
        with p1, p2, mock.patch.dict("os.environ", {"INFAKT_KLUCZ_1": klucz or ""}):
            wynik, linie = zadania.importuj_infakt({}, self.TERAZ, sucho=sucho, fabryka_klienta=self.fabryka())
        return wynik, linie, wykonania

    def test_udany_import(self):
        wynik, linie, w = self.uruchom()
        self.assertEqual(wynik["wynik"], "OK")
        nazwy = [n for n, _ in w]
        self.assertEqual(nazwy, ["stg.usp_ImportujKosztyInfakt", "stg.usp_ZapiszWynikInfakt"])
        json_kosztow = json.loads(w[0][1]["json"])
        self.assertEqual(json_kosztow[0]["uuid"], U1)
        self.assertEqual(w[0][1]["firma_id"], 1)
        self.assertIsNone(w[1][1]["blad"])
        self.assertIn(U1, wynik["odciski"]["1"])
        self.assertEqual(wynik["firmy"]["1"]["wyniki"], {"NOWY": 2})

    def test_blad_wiersza_nie_zapamietuje_odciskow(self):
        wynik, _, _ = self.uruchom(wynik_importu=[{"wynik": "NOWY", "ile": 1}, {"wynik": "BLAD", "ile": 1}])
        self.assertEqual(wynik["odciski"]["1"], {})

    def test_brak_klucza_to_blad_firmy_i_zapis_statusu(self):
        wynik, linie, w = self.uruchom(klucz=None)
        self.assertEqual(wynik["wynik"], "BLAD")
        self.assertIn("INFAKT_KLUCZ_1", wynik["komunikat"])
        self.assertEqual([n for n, _ in w], ["stg.usp_ZapiszWynikInfakt"])
        self.assertIn("INFAKT_KLUCZ_1", w[0][1]["blad"])

    def test_brak_aktywnych_firm(self):
        wynik, linie, w = self.uruchom(konta=[])
        self.assertEqual(wynik["wynik"], "BRAK_KONT")
        self.assertEqual(w, [])

    def test_sucho_niczego_nie_zapisuje(self):
        wynik, linie, w = self.uruchom(sucho=True)
        self.assertEqual(w, [])
        self.assertEqual(wynik["wynik"], "OK")
        self.assertEqual(wynik["firmy"]["1"]["koszty_do_wyslania"], 1)
        self.assertEqual(wynik["firmy"]["1"]["netto_do_wyslania"], 100.0)
        self.assertTrue(any("na sucho" in l for l in linie))
        self.assertEqual(wynik["odciski"], {})                              # cache nietknięty
        self.assertTrue(all(z.get_method() == "GET" for z in self.serwer.zadania))

    def test_blad_bazy_przy_imporcie(self):
        wynik, linie, w = self.uruchom(blad_wykonania=("stg.usp_ImportujKosztyInfakt", "Dane z inFakt nie są poprawnym JSON-em."))
        self.assertEqual(wynik["wynik"], "BLAD")
        self.assertIn("JSON", wynik["komunikat"])
        self.assertEqual(w[-1][0], "stg.usp_ZapiszWynikInfakt")

    def test_ponawianie(self):
        self.assertFalse(zadania.czy_ponowic({"wynik": "OK"}))
        self.assertFalse(zadania.czy_ponowic({"wynik": "OK", "infakt": {"wynik": "BRAK_KONT"}}))
        self.assertTrue(zadania.czy_ponowic({"wynik": "OK", "infakt": {"wynik": "BLAD"}}))
        self.assertTrue(zadania.czy_ponowic({"wynik": "BLAD"}))


class StanZadania(SimpleTestCase):
    def test_zapis_i_odczyt_z_zagniezdzona_data(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(zadania, "_plik", lambda: Path(d) / "zadania.json"):
            teraz = datetime(2027, 1, 10, 3, 30, tzinfo=timezone.utc)
            zadania.zapisz_stan({"wynik": "OK", "ostatnie": teraz,
                                 "infakt": {"wynik": "OK", "ostatnie": teraz, "odciski": {"1": {U1: "abc"}},
                                            "firmy": {"1": {"od": date(2027, 1, 1)}}}})
            stan = zadania.wczytaj_stan()
        self.assertEqual(stan["ostatnie"], teraz)
        self.assertEqual(stan["infakt"]["ostatnie"], teraz)
        self.assertEqual(stan["infakt"]["odciski"]["1"][U1], "abc")
        self.assertEqual(stan["infakt"]["firmy"]["1"]["od"], "2027-01-01")

    def test_przebieg_z_generatorem_i_importem(self):
        teraz = datetime(2027, 1, 10, 3, 30, tzinfo=timezone.utc)
        with mock.patch.object(zadania, "generuj_harmonogram", return_value=(3, "Budzet", "budzet_zadania")), \
                mock.patch.object(zadania, "importuj_infakt", return_value=({"wynik": "OK"}, ["inFakt X: ok"])):
            stan, linia = zadania.przebieg({}, teraz, 13)
        self.assertEqual(stan["wynik"], "OK")
        self.assertEqual(stan["infakt"], {"wynik": "OK"})
        self.assertIn("inFakt X: ok", linia)

    def test_blad_generatora_pomija_import(self):
        teraz = datetime(2027, 1, 10, 3, 30, tzinfo=timezone.utc)
        with mock.patch.object(zadania, "generuj_harmonogram", side_effect=db.BladBazy("zepsute", 50001)), \
                mock.patch.object(zadania, "importuj_infakt") as imp:
            stan, _ = zadania.przebieg({}, teraz, 13)
        self.assertEqual(stan["wynik"], "BLAD")
        imp.assert_not_called()
