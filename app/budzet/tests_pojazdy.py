"""Testy zakładki Pojazdy (Z9, skrypt 20) bez bazy: zapytania podmienione danymi, sprawdzamy wyliczenia,
render szablonów, walidację formularzy i parametry przekazywane do procedur.

    python manage.py test budzet.tests_pojazdy
"""
import json
from contextlib import ExitStack
from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace
from unittest import mock

from django.core.exceptions import PermissionDenied
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase
from django.urls import reverse

from . import db, pojazdy
from .tests_ekrany import odpowiedzi

DZIS = date(2027, 10, 27)
JA = {"osoba_id": 1, "imie": "Adam", "rola": "ADMIN", "zakres": "WSZYSTKIE"}
USTAWIENIA = {"baza_testowa": False, "nazwa_budzetu": "T", "start_bazy": date(2027, 1, 1), "data_startu_budzetu": date(2027, 1, 1)}


def poj(obiekt_id, nazwa, rodzaj="SAMOCHOD", licznik="KM", nr=None, firma_id=None, firma=None, vat=None, aktywny=1,
        stan=None, data=None, wpisany=0):
    return {"obiekt_id": obiekt_id, "nazwa": nazwa, "rodzaj_pojazdu": rodzaj, "licznik": licznik, "nr_rejestracyjny": nr,
            "firma_id": firma_id, "firma": firma, "vat_odliczenie_proc": vat, "aktywny": aktywny, "licznik_stan": stan,
            "licznik_data": data, "wpisany_w_miesiacu": wpisany, "terminy_po_terminie": 0, "terminy_blisko": 0}


def ter(termin_id, obiekt_id, pojazd, rodzaj, nazwa, status="OK", licznik="KM", co_miesiecy=None, co_licznik=None,
        nastepny_data=None, nastepny_licznik=None, licznik_stan=None, dni_do=None, licznik_do=None, zuzycie=None,
        wykonanie=None, rodzaj_pojazdu="SAMOCHOD"):
    return {"termin_id": termin_id, "obiekt_id": obiekt_id, "pojazd": pojazd, "rodzaj_pojazdu": rodzaj_pojazdu,
            "licznik": licznik, "rodzaj": rodzaj, "nazwa": nazwa, "co_miesiecy": co_miesiecy, "co_licznik": co_licznik,
            "nastepny_data": nastepny_data, "nastepny_licznik": nastepny_licznik, "ostatnio_data": None,
            "ostatnio_licznik": None, "licznik_stan": licznik_stan, "dni_do": dni_do, "licznik_do": licznik_do,
            "status": status, "zuzycie_proc": zuzycie, "ostatnie_wykonanie_id": wykonanie,
            "ostatnie_wykonanie_data": date(2027, 10, 1) if wykonanie else None}


FIAT = poj(3, "Fiat Doblo Cargo", nr="XYZ1234A", firma_id=1, firma="Firma A", vat=50, stan=84230,
           data=date(2027, 10, 25), wpisany=1)
BUS = poj(4, "Bus", firma_id=1, firma="Firma A", vat=50, stan=142880, data=date(2027, 9, 30))
KOMBI = poj(5, "KOMBI", stan=96410, data=date(2027, 10, 24), wpisany=1)
MOTOCYKL = poj(6, "Motocykl", rodzaj="MOTOCYKL", firma_id=1, firma="Firma A", vat=100, stan=21450,
             data=date(2027, 10, 26), wpisany=1)
ZAGESZCZARKA = poj(7, "Zagęszczarka", rodzaj="MASZYNA", licznik="MTH", stan=56, data=date(2027, 9, 30))
PODKASZARKA = poj(9, "Podkaszarka", rodzaj="MASZYNA", licznik="BRAK")
STARY = poj(10, "Stare auto", aktywny=0)
POJAZDY = [FIAT, BUS, KOMBI, MOTOCYKL, ZAGESZCZARKA, PODKASZARKA, STARY]

TERMINY = [
    ter(1, 3, "Fiat Doblo Cargo", "OC", "Ubezpieczenie OC/AC", "BLISKO", co_miesiecy=12,
        nastepny_data=date(2027, 11, 19), dni_do=23),
    ter(2, 3, "Fiat Doblo Cargo", "OLEJ", "Wymiana oleju i filtrów", co_miesiecy=12, co_licznik=15000,
        nastepny_licznik=92050, licznik_stan=84230, licznik_do=7820, zuzycie=D("47.9"), wykonanie=11),
    ter(3, 4, "Bus", "OC", "Ubezpieczenie OC", "BLISKO", co_miesiecy=12, nastepny_data=date(2027, 11, 5), dni_do=9),
    ter(4, 7, "Zagęszczarka", "OLEJ", "Wymiana oleju", "ZLE", licznik="MTH", co_licznik=50, nastepny_licznik=50,
        licznik_stan=56, licznik_do=-6, zuzycie=D("100"), rodzaj_pojazdu="MASZYNA"),
    ter(5, 9, "Podkaszarka", "INNE", "Głowica i żyłka", licznik="BRAK", co_miesiecy=12,
        nastepny_data=date(2028, 4, 1), dni_do=157, rodzaj_pojazdu="MASZYNA"),
]

KOSZTY_ROK = [
    {"obiekt_id": 3, "rola": "PALIWO", "budzet": D("5066.83"), "brutto": D("5640.00"), "ile": 24},
    {"obiekt_id": 3, "rola": "SERWIS", "budzet": D("1186.00"), "brutto": D("1300.00"), "ile": 2},
    {"obiekt_id": 5, "rola": "PALIWO", "budzet": D("4380.00"), "brutto": D("4380.00"), "ile": 17},
    {"obiekt_id": 7, "rola": "PALIWO", "budzet": D("96.00"), "brutto": D("96.00"), "ile": 4},
]
PRZEJECHANE = [{"obiekt_id": 3, "przejechane": 12600}, {"obiekt_id": 7, "przejechane": 38}]


def pary_listy():
    return (("FROM rpt.v_Pojazdy ORDER", POJAZDY),
            ("GROUP BY obiekt_id, rola", KOSZTY_ROK),
            ("SUM(przejechane)", PRZEJECHANE),
            ("FROM rpt.v_PojazdyTerminy", TERMINY),
            ("SELECT DISTINCT rok", [{"rok": 2027}]))


def pojazd_po_id(obiekt_id):
    return [dict(p) for p in POJAZDY if p["obiekt_id"] == obiekt_id]


def pary_karty(obiekt_id=3):
    koszty = [{"miesiac": date(2027, m, 1), "kategoria": "Paliwo", "rola": "PALIWO", "kwota_budzetowa": D("200"),
               "kwota_brutto": D("223.00"), "vat_odliczony": D("23.00")} for m in range(1, 11)]
    koszty.append({"miesiac": date(2027, 3, 1), "kategoria": "Części i serwis", "rola": "SERWIS",
                   "kwota_budzetowa": D("1186.00"), "kwota_brutto": D("1300.00"), "vat_odliczony": D("114.00")})
    km = [{"mc": m, "przejechane": 1000 + m * 10, "ma_odczyt": 1} for m in range(1, 11)]
    wpisy = [
        {"wpis_id": 21, "data": date(2027, 3, 14), "licznik": 77050, "tytul": "Wymiana oleju i filtrów", "opis": "olej 5W30",
         "wykonal": "Auto-Park", "operacja_id": 501, "koszt_brutto": D("1300.00"), "zrodlo_kosztu": "INFAKT",
         "wydatek_anulowany": 0, "wydatek_z_wpisu": 0, "rodzaje": "OLEJ,FILTRY", "wprowadzil": "Adam"},
        {"wpis_id": 22, "data": date(2027, 4, 2), "licznik": 79000, "tytul": "Opony letnie", "opis": None, "wykonal": None,
         "operacja_id": None, "koszt_brutto": None, "zrodlo_kosztu": None, "wydatek_anulowany": 0, "wydatek_z_wpisu": 0,
         "rodzaje": "OPONY", "wprowadzil": "Ewa"},
    ]
    odczyty = [{"przebieg_id": 7, "data": date(2027, 10, 25), "stan": 84230, "roznica": 1100, "wprowadzil": "Adam"},
               {"przebieg_id": 6, "data": date(2027, 9, 28), "stan": 83130, "roznica": None, "wprowadzil": "Adam"}]
    return (("FROM rpt.v_Pojazdy WHERE obiekt_id", lambda *a: pojazd_po_id(a[0])),
            ("FROM rpt.v_PojazdyTerminy WHERE obiekt_id", lambda *a: [t for t in TERMINY if t["obiekt_id"] == a[0]]),
            ("FROM rpt.v_PojazdyKoszty WHERE obiekt_id", koszty),
            ("FROM rpt.v_PojazdyPrzebiegMiesiac WHERE obiekt_id", km),
            ("FROM rpt.v_PojazdyPrzebiegi", odczyty),
            ("FROM rpt.v_PojazdyKartoteka", wpisy),
            ("WHERE rola = 'PALIWO'", [{"kategoria_id": 31}]),
            ("SELECT DISTINCT rok", [{"rok": 2027}]))


class Atrapa:
    """Wspólne podmiany: dziś = 27.10.2027, ustawienia, zalogowany, zapytania i procedury."""

    def __init__(self, *pary, procedura=None, ja=JA):
        self.pary, self.ja = pary, ja
        self.procedura = procedura or mock.Mock(return_value=[])

    def __enter__(self):
        self.stos = ExitStack()
        for cel, wartosc in (("django.utils.timezone.localdate", DZIS),
                             ("budzet.pojazdy.ustawienia.ustawienia", USTAWIENIA),
                             ("budzet.context_processors.ustawienia", USTAWIENIA),
                             ("budzet.context_processors.zalogowany", self.ja),
                             ("budzet.pojazdy.zalogowany", self.ja)):
            self.stos.enter_context(mock.patch(cel, return_value=wartosc))
        self.stos.enter_context(mock.patch("budzet.db.zapytanie", odpowiedzi(*self.pary)))
        self.stos.enter_context(mock.patch("budzet.db.procedura", self.procedura))
        return self

    def __exit__(self, *exc):
        return self.stos.__exit__(*exc)


def zw(tekst):
    """Twarde spacje (tysiące, „84 230 km”) → zwykłe, żeby porównywać czytelnie."""
    if isinstance(tekst, (list, tuple)):
        return type(tekst)(zw(t) for t in tekst)
    return tekst.replace("\u00a0", " ") if isinstance(tekst, str) else tekst


def zadanie(metoda, sciezka, dane=None, htmx=True):
    rf = RequestFactory()
    naglowki = {"HTTP_HX_REQUEST": "true"} if htmx else {}
    r = getattr(rf, metoda)(sciezka, dane or {}, **naglowki)
    r.user = SimpleNamespace(is_authenticated=True, username="adam")
    r.session = {}
    return r


# --- formatowanie i pomocnicze -----------------------------------------------------------------

class Teksty(SimpleTestCase):
    def test_tysiace_i_jednostki(self):
        self.assertEqual(zw(pojazdy.tys(84230)), "84 230")
        self.assertEqual(zw(pojazdy.ile(7820, "km")), "7 820 km")
        self.assertEqual(pojazdy.ile(56, ""), "56")
        self.assertEqual(pojazdy.tys(None), "—")

    def test_termin_licznikowy(self):
        o = {k: zw(v) for k, v in pojazdy.opis_terminu(TERMINY[1], DZIS).items()}
        self.assertEqual(o["kiedy"], "zostało 7 820 km")
        self.assertEqual(o["chip"], "Olej za 7 820 km")
        self.assertEqual(o["klasa"], "ok")

    def test_termin_przekroczony(self):
        o = {k: zw(v) for k, v in pojazdy.opis_terminu(TERMINY[3], DZIS).items()}
        self.assertEqual(o["kiedy"], "przekroczone o 6 mth")
        self.assertEqual(o["chip"], "Olej: przekroczone o 6 mth")
        self.assertEqual(o["klasa"], "zle")
        self.assertLess(o["pilnosc"], pojazdy.opis_terminu(TERMINY[0], DZIS)["pilnosc"])

    def test_termin_datowy(self):
        o = pojazdy.opis_terminu(TERMINY[0], DZIS)
        self.assertEqual((o["kiedy"], o["dodatek"], o["chip"]), ("do 19.11.2027", "za 23 dni", "OC 19.11"))
        o = pojazdy.opis_terminu(TERMINY[4], DZIS)
        self.assertEqual(o["chip"], "Głowica i żyłka 01.04.2028")

    def test_plus_miesiecy_jak_dateadd(self):
        self.assertEqual(pojazdy.plus_miesiecy(date(2027, 10, 27), 12), date(2028, 10, 27))
        self.assertEqual(pojazdy.plus_miesiecy(date(2028, 1, 31), 1), date(2028, 2, 29))
        self.assertEqual(pojazdy.plus_miesiecy(date(2027, 11, 30), 3), date(2028, 2, 29))

    def test_dni_slownie(self):
        self.assertEqual([pojazdy.dni_slownie(d) for d in (-5, -1, 0, 1, 9)],
                         ["5 dni po terminie", "wczoraj", "dziś", "jutro", "za 9 dni"])

    def test_cykl(self):
        self.assertEqual(pojazdy.cykl_terminu(TERMINY[0]), "zawsze rok od dnia wykonania")
        self.assertEqual(zw(pojazdy.cykl_terminu(TERMINY[1])), "co 15 000 km lub co 12 mies.")

    def test_tytul_z_rodzajow(self):
        self.assertEqual(pojazdy.tytul_z_rodzajow(["FILTRY", "OLEJ"]), "Wymiana oleju i filtrów")
        self.assertEqual(pojazdy.tytul_z_rodzajow(["OLEJ", "FILTRY", "PLYNY"]), "Wymiana oleju i filtrów, płyny")
        self.assertEqual(pojazdy.tytul_z_rodzajow(["OPONY", "HAMULCE"]), "Opony, hamulce")
        self.assertEqual(pojazdy.tytul_z_rodzajow([]), "")

    def test_stan_z_tekstu(self):
        self.assertEqual(pojazdy._stan_z_tekstu("84 230"), 84230)
        self.assertEqual(pojazdy._stan_z_tekstu("84 230"), 84230)
        self.assertIsNone(pojazdy._stan_z_tekstu("  "))
        self.assertIs(pojazdy._stan_z_tekstu("84,5"), False)
        self.assertIs(pojazdy._stan_z_tekstu("-5"), False)

    def test_filtr_wpisow(self):
        self.assertTrue(pojazdy.filtr_wpisu(["OLEJ"], "olej"))
        self.assertFalse(pojazdy.filtr_wpisu(["OPONY"], "olej"))
        self.assertTrue(pojazdy.filtr_wpisu(["NAPRAWA"], "inne"))
        self.assertFalse(pojazdy.filtr_wpisu(["HAMULCE"], "inne"))
        self.assertTrue(pojazdy.filtr_wpisu([], "wszystko"))

    def test_wszystkie_adresy(self):
        for nazwa, args in (("pojazdy", []), ("przebiegi_formularz", []), ("przebiegi_zapisz", []), ("przebieg_usun", [1]),
                            ("pojazd_nowy", []), ("pojazd_zapisz", []), ("pojazd", [3]), ("pojazd_edycja", [3]),
                            ("termin_pojazdu_nowy", [3]), ("termin_pojazdu_zapisz", []), ("termin_pojazdu_edycja", [1]),
                            ("termin_wykonaj", [1]), ("termin_wykonaj_zapisz", [1]), ("termin_wykonaj_cofnij", [1]),
                            ("wpis_pojazdu", [3]), ("wpis_pojazdu_zapisz", [3]), ("wpis_pojazdu_anuluj", [21])):
            self.assertTrue(reverse(nazwa, args=args).startswith("/pojazdy/"), nazwa)


# --- lista ------------------------------------------------------------------------------------

class Lista(SimpleTestCase):
    def kontekst(self, rok=2027):
        with Atrapa(*pary_listy()):
            return pojazdy.kontekst_listy(rok)

    def test_grupy_sumy_i_terminy(self):
        k = self.kontekst()
        self.assertEqual([g["nazwa"] for g in k["grupy"]], ["Samochody", "Motocykle", "Maszyny"])
        self.assertEqual([p["nazwa"] for p in k["nieaktywne"]], ["Stare auto"])
        self.assertEqual(k["paliwo"], D("5066.83") + D("4380.00") + D("96.00"))
        self.assertEqual(k["koszty"], k["paliwo"] + D("1186.00"))
        self.assertEqual((k["po_terminie"], k["blisko"]), (1, 2))
        self.assertEqual(k["najblizsze"][0]["pojazd"], "Zagęszczarka")
        self.assertEqual([t["termin_id"] for t in k["najblizsze"][:3]], [4, 3, 1])

    def test_kafel_pojazdu(self):
        k = self.kontekst()
        auta = {p["obiekt_id"]: p for p in k["grupy"][0]["pojazdy"]}
        fiat = auta[3]
        self.assertEqual(fiat["nazwa"], "Fiat Doblo Cargo")
        self.assertEqual(fiat["meta"], "XYZ1234A · Firma A · VAT 50%")
        self.assertEqual(zw(fiat["tank_tekst"]), "24 tankowania · brutto 5 640,00 zł")
        self.assertEqual(zw(fiat["przej_tekst"]), "12 600 km")
        self.assertEqual(zw(fiat["licznik_tekst"]), "licznik 84 230 km · wpisany 25.10")
        self.assertFalse(fiat["licznik_uwaga"])
        self.assertEqual([zw(c["chip"]) for c in fiat["chipy"]], ["OC 19.11", "Olej za 7 820 km"])
        bus = auta[4]
        self.assertTrue(bus["brak_rej"])
        self.assertTrue(bus["licznik_uwaga"])
        self.assertIn("brak za październik", bus["licznik_tekst"])
        podkaszarka = [p for p in k["grupy"][2]["pojazdy"] if p["obiekt_id"] == 9][0]
        self.assertEqual((podkaszarka["przej_etykieta"], podkaszarka["meta"]), ("Bez licznika", "prywatna"))
        self.assertEqual(podkaszarka["tank_tekst"], "bez tankowań w tym okresie")
        zag = [p for p in k["grupy"][2]["pojazdy"] if p["obiekt_id"] == 7][0]
        self.assertEqual(zag["przej_etykieta"], "Przepracowane od stycznia")

    def test_przebiegi_za_miesiac(self):
        k = self.kontekst()
        self.assertEqual((k["z_licznikiem"], k["wpisane"]), (5, 3))
        self.assertEqual(k["brak"], ["Bus", "Zagęszczarka"])
        self.assertEqual(k["miesiac_nazwa"], "październik")

    def test_render_listy(self):
        k = dict(self.kontekst(), admin=True, moze_dodawac=True, moze_zmieniac=True)
        html = zw(render_to_string("budzet/_pojazdy.html", k))
        for tekst in ("Najbliższe terminy", "Przebiegi za październik", "brakuje: Bus, Zagęszczarka", "uzupełnij nr rej.",
                      "Dodaj pojazd lub maszynę", "Olej: przekroczone o 6 mth", "Nieaktywne", "Paliwo od stycznia",
                      'class="chip chip-zle"', "/pojazdy/3/"):
            self.assertIn(tekst, html)
        k.update(admin=False, moze_dodawac=False)
        html = render_to_string("budzet/_pojazdy.html", k)
        self.assertNotIn("Dodaj pojazd lub maszynę", html)
        self.assertNotIn("Przebiegi za", html)

    def test_rok_wczesniejszy(self):
        with Atrapa(*pary_listy()):
            k = pojazdy.kontekst_listy(2026)
        self.assertFalse(k["biezacy_rok"])
        self.assertEqual(k["rok_nastepny"], 2027)
        self.assertIsNone(k["rok_poprzedni"])
        html = render_to_string("budzet/_pojazdy.html", dict(k, admin=False, moze_dodawac=True))
        self.assertIn("Paliwo w 2026", html)
        self.assertIn("koszty całego roku", html)

    def test_strona_htmx_i_pelna(self):
        with Atrapa(*pary_listy()):
            czesc = pojazdy.strona(zadanie("get", "/pojazdy/"))
            pelna = pojazdy.strona(zadanie("get", "/pojazdy/", htmx=False))
        self.assertNotIn(b"<html", czesc.content)
        self.assertIn('aria-current="page">'.encode(), pelna.content)
        self.assertIn("Odłożone".encode(), pelna.content)
        self.assertIn('href="/pojazdy/"'.encode(), pelna.content)

    def test_baza_bez_wersji_20(self):
        def brak(*a, **kw):
            raise db.BladBazy("Invalid object name 'rpt.v_Pojazdy'.", 208)
        with Atrapa():
            with mock.patch("budzet.db.zapytanie", brak):
                odp = pojazdy.strona(zadanie("get", "/pojazdy/", htmx=False))
        self.assertIn("wersji 20".encode(), odp.content)


# --- karta pojazdu ------------------------------------------------------------------------------

class Karta(SimpleTestCase):
    def kontekst(self, obiekt_id=3, filtr="wszystko"):
        with Atrapa(*pary_karty()):
            return pojazdy.kontekst_karty(obiekt_id, 2027, filtr)

    def test_koszty_paliwo_i_przebieg(self):
        k = self.kontekst()
        self.assertEqual(k["pal_budzet"], D("2000"))
        self.assertEqual(k["pal_brutto"], D("2230.00"))
        self.assertEqual(k["tankowan"], 10)
        self.assertEqual(k["razem"], D("3186.00"))
        self.assertEqual(k["vat_odliczony"], D("344.00"))
        self.assertEqual(k["lista_kosztow"][0]["nazwa"], "Paliwo")
        self.assertEqual(k["przejechane"], sum(1000 + m * 10 for m in range(1, 11)))
        self.assertEqual(k["pal_srednio"], D("200"))            # 10 miesięcy od startu bazy
        self.assertEqual(round(k["na_100"], 2), round(D("2000") * 100 / k["przejechane"], 2))
        self.assertTrue(k["pal_slupki"][9]["biezacy"])
        self.assertTrue(k["pal_slupki"][10]["pusty"])
        self.assertEqual(k["meta"], "XYZ1234A · Firma A · odliczasz 50% VAT")

    def test_terminy_pasek_i_kolejnosc(self):
        k = self.kontekst()
        self.assertEqual([t["termin_id"] for t in k["terminy"]], [1, 2])
        self.assertEqual(k["terminy"][1]["pasek"], 48)

    def test_filtr_kartoteki(self):
        self.assertEqual([w["wpis_id"] for w in self.kontekst(filtr="opony")["wpisy"]], [22])
        k = self.kontekst(filtr="bzdura")
        self.assertEqual(k["filtr"], "wszystko")
        self.assertEqual(k["wpisow"], 2)
        self.assertEqual(k["wpisy"][0]["tagi"], ["Olej", "Filtry"])

    def test_render_karty(self):
        k = dict(self.kontekst(), rola="ADMIN", admin=True, moze_zmieniac=True, moze_dodawac=True)
        html = zw(render_to_string("budzet/_pojazd.html", k))
        for tekst in ("Fiat Doblo Cargo", "84 230 km", "Zrobione", "cofnij „Zrobione” z 01.10", "Koszty w 2027",
                      "VAT odliczony 344,00 zł", "koszt z inFakt", "Wymiana oleju i filtrów", "Ostatnie odczyty (2)",
                      "+ Dodaj termin", "+ Dodaj wpis", 'aria-label="Zmień dane pojazdu"', "width: 48%",
                      "/dodaj/?obiekt_id=3&kategoria_id=31&zmiana=obiekt", "Kwoty w budżecie (z odliczonym VAT)"):
            self.assertIn(tekst, html)
        k.update(rola="PODGLAD", admin=False, moze_zmieniac=False, moze_dodawac=False)
        html = render_to_string("budzet/_pojazd.html", k)
        for tekst in ("+ Dodaj termin", "+ Dodaj wpis", "Wpisz stan", "Zmień dane pojazdu", ">usuń<", "+ Tankowanie"):
            self.assertNotIn(tekst, html)

    def test_maszyna_bez_licznika(self):
        with Atrapa(*pary_karty()):
            k = pojazdy.kontekst_karty(9, 2027)
        self.assertEqual(k["meta"], "Maszyna · prywatna")
        html = render_to_string("budzet/_pojazd.html", dict(k, rola="ADMIN", moze_zmieniac=True, moze_dodawac=True))
        self.assertNotIn("Wpisz stan", html)
        self.assertIn("Głowica i żyłka", html)

    def test_widok_karty_404(self):
        from django.http import Http404
        with Atrapa(("FROM rpt.v_Pojazdy WHERE obiekt_id", [])):
            with self.assertRaises(Http404):
                pojazdy.karta(zadanie("get", "/pojazdy/99/"), 99)


# --- przebiegi ------------------------------------------------------------------------------------

class Przebiegi(SimpleTestCase):
    def pary(self):
        return (("FROM rpt.v_Pojazdy WHERE aktywny = 1 AND licznik IN", [FIAT, BUS, ZAGESZCZARKA]),) + pary_karty() + pary_listy()

    def test_panel_wszystkich(self):
        with Atrapa(*self.pary()):
            odp = pojazdy.przebiegi_formularz(zadanie("get", "/pojazdy/przebiegi/"))
        html = zw(odp.content.decode())
        self.assertIn("Przebiegi za październik", html)
        self.assertIn('name="stan_4"', html)
        self.assertIn('data-poprzedni="142880"', html)
        self.assertIn("ostatnio 56 mth", html)

    def test_zapis_wysyla_json(self):
        proc = mock.Mock(return_value=[{"zapisane": 2}])
        with Atrapa(*self.pary(), procedura=proc):
            odp = pojazdy.przebiegi_zapisz(zadanie("post", "/pojazdy/przebiegi/zapisz/", {
                "z_panelu": "1", "wroc": "lista", "rok": "2027", "data": "2027-10-27",
                "stan_3": "84 990", "stan_4": "", "stan_7": "61"}))
        nazwa = proc.call_args.args[0]
        parametry = proc.call_args.kwargs
        self.assertEqual(nazwa, "app.usp_ZapiszPrzebiegi")
        self.assertEqual(json.loads(parametry["json"]), [{"obiekt_id": 3, "stan": 84990}, {"obiekt_id": 7, "stan": 61}])
        self.assertEqual(parametry["data"], date(2027, 10, 27))
        tresc = odp.content.decode()
        self.assertIn("Zapisano stany liczników: 2.", tresc)
        self.assertIn('id="panel" hx-swap-oob', tresc)

    def test_jeden_pojazd_wraca_na_karte(self):
        with Atrapa(*self.pary()):
            odp = pojazdy.przebiegi_zapisz(zadanie("post", "/pojazdy/przebiegi/zapisz/", {
                "z_panelu": "1", "wroc": "karta", "obiekt_id": "3", "rok": "2027", "data": "2027-10-27", "stan_3": "85000"}))
        self.assertIn("Zapisano stan licznika.", odp.content.decode())
        self.assertIn("Kartoteka", odp.content.decode())

    def test_bledy_wracaja_do_panelu(self):
        for dane, tekst in (({"stan_3": "84,5"}, "cyframi"), ({}, "co najmniej jednego"),
                            ({"stan_3": "1", "data": "2999-01-01"}, "z przyszłości")):
            proc = mock.Mock()
            with Atrapa(*self.pary(), procedura=proc):
                odp = pojazdy.przebiegi_zapisz(zadanie("post", "/pojazdy/przebiegi/zapisz/", dict(dane, z_panelu="1")))
            proc.assert_not_called()
            self.assertEqual(odp["HX-Retarget"], "#panel")
            self.assertIn(tekst, odp.content.decode())

    def test_blad_bazy_z_nazwa_pojazdu(self):
        proc = mock.Mock(side_effect=db.BladBazy("Bus: stan 100 km jest mniejszy niż poprzedni odczyt.", 50145))
        with Atrapa(*self.pary(), procedura=proc):
            odp = pojazdy.przebiegi_zapisz(zadanie("post", "/pojazdy/przebiegi/zapisz/", {"z_panelu": "1", "stan_4": "100"}))
        self.assertIn("mniejszy niż poprzedni", odp.content.decode())
        self.assertIn('value="100"', odp.content.decode())

    def test_podglad_nie_wpisuje(self):
        with Atrapa(*self.pary(), ja=dict(JA, rola="PODGLAD")):
            with self.assertRaises(PermissionDenied):
                pojazdy.przebiegi_formularz(zadanie("get", "/pojazdy/przebiegi/"))


# --- pojazd: dodanie i zmiana --------------------------------------------------------------------

class ZapisPojazdu(SimpleTestCase):
    FIRMY = [{"firma_id": 1, "nazwa": "Firma A"}]

    def pary(self):
        olej = ter(2, 3, "Fiat Doblo Cargo", "OLEJ", "Wymiana oleju i filtrów", co_miesiecy=12, co_licznik=15000)
        olej.update(ostatnio_licznik=77050, ostatnio_data=date(2027, 3, 14))
        return (("FROM rpt.v_Firmy", self.FIRMY),
                ("AND rodzaj IN ('OC', 'BADANIE', 'OLEJ')", [TERMINY[0], olej]),) + pary_karty() + pary_listy()

    def wyslij(self, dane, proc=None, ja=JA):
        proc = proc or mock.Mock(return_value=[{"obiekt_id": 12}])
        with Atrapa(*self.pary(), procedura=proc, ja=ja):
            odp = pojazdy.pojazd_zapisz(zadanie("post", "/pojazdy/zapisz/", dict({"z_panelu": "1", "rok": "2027"}, **dane)))
        return odp, proc

    def test_panel_nowego_i_edycji(self):
        with Atrapa(*self.pary()):
            nowy = pojazdy.pojazd_nowy(zadanie("get", "/pojazdy/nowy/")).content.decode()
            edycja = pojazdy.pojazd_edycja(zadanie("get", "/pojazdy/3/edycja/?wroc=karta"), 3).content.decode()
        self.assertIn("Nowy pojazd lub maszyna", nowy)
        self.assertIn('value="SAMOCHOD" checked', nowy)
        self.assertNotIn('name="aktywny"', nowy)
        self.assertIn('value="2027-11-19"', edycja)                  # OC ważne do
        self.assertIn('value="15 000"', zw(edycja))
        self.assertIn('value="XYZ1234A"', edycja)
        self.assertIn('name="wroc" value="karta"', edycja)

    def test_tylko_admin(self):
        with Atrapa(*self.pary(), ja=dict(JA, rola="EDYCJA")):
            with self.assertRaises(PermissionDenied):
                pojazdy.pojazd_nowy(zadanie("get", "/pojazdy/nowy/"))
        with self.assertRaises(PermissionDenied):
            self.wyslij({"nazwa": "X", "rodzaj_pojazdu": "SAMOCHOD"}, ja=dict(JA, rola="EDYCJA"))

    def test_nowa_maszyna(self):
        odp, proc = self.wyslij({"nazwa": " Agregat  ", "rodzaj_pojazdu": "MASZYNA", "licznik": "MTH", "firma_id": "",
                                 "nr_rejestracyjny": "XX123", "licznik_stan": "112", "olej_co_licznik": "50",
                                 "oc_do": "2028-01-01"})
        p = proc.call_args.kwargs
        self.assertEqual((p["nazwa"], p["licznik"], p["firma_id"], p["vat_odliczenie_proc"]), ("Agregat", "MTH", None, None))
        self.assertEqual((p["licznik_stan"], p["olej_co_licznik"], p["oc_do"], p["nr_rejestracyjny"]), (112, 50, None, None))
        self.assertEqual(p["aktywny"], 1)
        self.assertIn("Dodano „Agregat”.", odp.content.decode())

    def test_maszyna_bez_licznika_kasuje_liczby(self):
        _, proc = self.wyslij({"nazwa": "Piła łańcuchowa", "rodzaj_pojazdu": "MASZYNA", "licznik": "BRAK",
                               "licznik_stan": "5", "olej_co_licznik": "20", "olej_co_miesiecy": "12"})
        p = proc.call_args.kwargs
        self.assertEqual((p["licznik"], p["licznik_stan"], p["olej_co_licznik"], p["olej_co_miesiecy"]), ("BRAK", None, None, 12))

    def test_auto_firmowe_z_terminami(self):
        _, proc = self.wyslij({"nazwa": "Bus", "rodzaj_pojazdu": "SAMOCHOD", "licznik": "MTH", "firma_id": "1",
                               "vat_odliczenie_proc": "50", "nr_rejestracyjny": "wx 12345", "oc_do": "2027-11-05",
                               "badanie_do": "2028-06-22", "licznik_stan": "142 880"})
        p = proc.call_args.kwargs
        self.assertEqual((p["licznik"], p["firma_id"], p["vat_odliczenie_proc"], p["nr_rejestracyjny"]), ("KM", 1, 50, "wx 12345"))
        self.assertEqual((p["oc_do"], p["badanie_do"], p["licznik_stan"]), (date(2027, 11, 5), date(2028, 6, 22), 142880))

    def test_walidacja(self):
        for dane, tekst in (({"nazwa": "", "rodzaj_pojazdu": "SAMOCHOD"}, "Podaj nazwę"),
                            ({"nazwa": "X", "rodzaj_pojazdu": "ROWER"}, "samochód, motocykl albo maszyna"),
                            ({"nazwa": "X", "rodzaj_pojazdu": "SAMOCHOD", "firma_id": "1", "vat_odliczenie_proc": "30"}, "50% albo 100%"),
                            ({"nazwa": "X", "rodzaj_pojazdu": "SAMOCHOD", "olej_co_miesiecy": "200"}, "1–120"),
                            ({"nazwa": "X", "rodzaj_pojazdu": "SAMOCHOD", "licznik_stan": "12a"}, "cyframi"),
                            ({"nazwa": "X", "rodzaj_pojazdu": "SAMOCHOD", "olej_ostatnio_data": "2999-01-01"}, "w przyszłości")):
            odp, proc = self.wyslij(dane)
            proc.assert_not_called()
            self.assertEqual(odp["HX-Retarget"], "#panel")
            self.assertIn(tekst, odp.content.decode())

    def test_edycja_bez_zmiany_oleju_nie_przelicza_terminu(self):
        odp, proc = self.wyslij({"obiekt_id": "3", "wroc": "karta", "nazwa": "Fiat Doblo Cargo", "rodzaj_pojazdu": "SAMOCHOD",
                                 "firma_id": "1", "vat_odliczenie_proc": "50", "aktywny": "1",
                                 "olej_co_licznik": "15 000", "olej_co_miesiecy": "12", "olej_ostatnio_licznik": "77 050",
                                 "olej_ostatnio_data": "2027-03-14"}, proc=mock.Mock(return_value=[{"obiekt_id": 3}]))
        p = proc.call_args.kwargs
        self.assertEqual((p["olej_co_licznik"], p["olej_co_miesiecy"], p["olej_ostatnio_licznik"], p["olej_ostatnio_data"]),
                         (None, None, None, None))
        self.assertEqual((p["obiekt_id"], p["aktywny"]), (3, 1))
        self.assertIn("Zapisano „Fiat Doblo Cargo”.", odp.content.decode())
        self.assertIn("Kartoteka", odp.content.decode())            # wroc=karta

    def test_edycja_ze_zmiana_oleju(self):
        _, proc = self.wyslij({"obiekt_id": "3", "nazwa": "Fiat", "rodzaj_pojazdu": "SAMOCHOD", "aktywny": "1",
                               "olej_co_licznik": "20000", "olej_co_miesiecy": "12", "olej_ostatnio_licznik": "77050",
                               "olej_ostatnio_data": "2027-03-14"})
        self.assertEqual(proc.call_args.kwargs["olej_co_licznik"], 20000)

    def test_wylaczenie_pojazdu(self):
        _, proc = self.wyslij({"obiekt_id": "3", "nazwa": "Fiat", "rodzaj_pojazdu": "SAMOCHOD"})
        self.assertEqual(proc.call_args.kwargs["aktywny"], 0)

    def test_blad_bazy(self):
        proc = mock.Mock(side_effect=db.BladBazy("Ten numer rejestracyjny ma już inny pojazd.", 50143))
        odp, _ = self.wyslij({"nazwa": "X", "rodzaj_pojazdu": "SAMOCHOD", "nr_rejestracyjny": "XYZ1234A"}, proc=proc)
        self.assertIn("ma już inny pojazd", odp.content.decode())
        self.assertIn('value="XYZ1234A"', odp.content.decode())


# --- terminy: definicja, „Zrobione”, cofnięcie --------------------------------------------------

class Terminy(SimpleTestCase):
    def pary(self):
        return (("FROM rpt.v_PojazdyTerminy WHERE termin_id", lambda *a: [t for t in TERMINY if t["termin_id"] == a[0]]),) \
            + pary_karty()

    def test_panel_terminu_i_wykonania(self):
        with Atrapa(*self.pary()):
            nowy = pojazdy.termin_nowy(zadanie("get", "/pojazdy/3/terminy/nowy/"), 3).content.decode()
            wyk = pojazdy.wykonaj_formularz(zadanie("get", "/pojazdy/terminy/2/zrobione/"), 2).content.decode()
            oc = pojazdy.wykonaj_formularz(zadanie("get", "/pojazdy/terminy/1/zrobione/"), 1).content.decode()
        self.assertIn("Nowy termin", nowy)
        self.assertIn('name="co_licznik"', nowy)
        self.assertIn("Zrobione: Wymiana oleju i filtrów", wyk)
        self.assertIn('name="licznik"', wyk)
        self.assertIn('data-plus-miesiecy="12"', wyk)
        self.assertIn('<strong data-podglad-dla="wyk-data">27.10.2028</strong>', wyk)
        self.assertIn("Opis do kartoteki", wyk)
        self.assertNotIn('name="licznik"', oc)                     # OC: bez licznika i bez wpisu do kartoteki
        self.assertNotIn("Opis do kartoteki", oc)
        self.assertIn("zawsze rok od dnia wykonania", oc)

    def test_maszyna_bez_oc_i_badania(self):
        with Atrapa(*self.pary()):
            html = pojazdy.termin_nowy(zadanie("get", "/pojazdy/9/terminy/nowy/"), 9).content.decode()
        self.assertNotIn('value="OC"', html)
        self.assertNotIn('name="co_licznik"', html)

    def test_zapis_oc_wymusza_rok_i_date(self):
        proc = mock.Mock(return_value=[{"termin_id": 30}])
        with Atrapa(*self.pary(), procedura=proc):
            odp = pojazdy.termin_zapisz(zadanie("post", "/pojazdy/terminy/zapisz/", {
                "z_panelu": "1", "obiekt_id": "3", "rodzaj": "BADANIE", "co_miesiecy": "24", "co_licznik": "1000"}))
            proc.assert_not_called()
            self.assertIn("podaj datę ważności", odp.content.decode())
            pojazdy.termin_zapisz(zadanie("post", "/pojazdy/terminy/zapisz/", {
                "z_panelu": "1", "obiekt_id": "3", "rodzaj": "BADANIE", "co_miesiecy": "24", "co_licznik": "1000",
                "nastepny_data": "2028-03-11"}))
        p = proc.call_args.kwargs
        self.assertEqual((p["co_miesiecy"], p["co_licznik"], p["nazwa"], p["aktywny"]), (12, None, "Badanie techniczne", 1))

    def test_zapis_terminu_wymaga_edycji(self):
        with Atrapa(*self.pary(), ja=dict(JA, rola="DODAWANIE")):
            with self.assertRaises(PermissionDenied):
                pojazdy.termin_zapisz(zadanie("post", "/pojazdy/terminy/zapisz/", {"obiekt_id": "3", "rodzaj": "INNE"}))

    def test_zrobione(self):
        proc = mock.Mock(return_value=[{"termin_id": 2, "nastepny_data": date(2028, 10, 27), "nastepny_licznik": 99990}])
        with Atrapa(*self.pary(), procedura=proc):
            odp = pojazdy.wykonaj_zapisz(zadanie("post", "/pojazdy/terminy/2/zrobione/zapisz/", {
                "z_panelu": "1", "rok": "2027", "data": "2027-10-27", "licznik": "84 990", "opis": " olej 5W30 ",
                "klucz": "6f1c1b7e-8a51-4a59-9d4f-0a1d2c3b4e5f"}), 2)
        p = proc.call_args.kwargs
        self.assertEqual((p["termin_id"], p["licznik"], p["opis"], p["data"]), (2, 84990, "olej 5W30", date(2027, 10, 27)))
        tresc = zw(odp.content.decode())
        self.assertIn("Wymiana oleju i filtrów: zrobione 27.10.2027. Następny termin do 27.10.2028 albo przy 99 990 km.", tresc)

    def test_zrobione_z_przyszlosci(self):
        proc = mock.Mock()
        with Atrapa(*self.pary(), procedura=proc):
            odp = pojazdy.wykonaj_zapisz(zadanie("post", "/pojazdy/terminy/1/zrobione/zapisz/", {
                "z_panelu": "1", "data": "2027-12-01"}), 1)
        proc.assert_not_called()
        self.assertEqual(odp["HX-Retarget"], "#panel")

    def test_cofniecie(self):
        proc = mock.Mock(return_value=[])
        with Atrapa(*self.pary(), procedura=proc):
            odp = pojazdy.wykonaj_cofnij(zadanie("post", "/pojazdy/terminy/2/zrobione/cofnij/", {"rok": "2027"}), 2)
        self.assertEqual(proc.call_args.args[0], "app.usp_CofnijWykonanieTerminu")
        self.assertIn("cofnięto ostatnie", odp.content.decode())


# --- kartoteka ----------------------------------------------------------------------------------

class Kartoteka(SimpleTestCase):
    KATEGORIE = [{"kategoria_id": 40, "nazwa": "Części i serwis", "rola": "SERWIS"},
                 {"kategoria_id": 41, "nazwa": "Przegląd techniczny", "rola": "PRZEGLAD"}]
    ZRODLA = [{"zrodlo_id": 4, "osoba_id": 1, "osoba": "Adam", "nazwa": "Karta firmowa", "typ": "KARTA_DEBETOWA",
               "konto_id": 8, "czy_domyslne": 0, "kolejnosc": 2},
              {"zrodlo_id": 2, "osoba_id": 1, "osoba": "Adam", "nazwa": "Karta prywatna", "typ": "KARTA_DEBETOWA",
               "konto_id": 1, "czy_domyslne": 1, "kolejnosc": 1}]
    WYDATKI = [{"operacja_id": 501, "data_operacji": date(2027, 10, 20), "kategoria": "Części i serwis",
                "kwota_brutto": D("1300.00"), "opis": "FV serwis", "osoba": "Adam", "z_infakt": 1}]

    def pary(self):
        olej = dict(TERMINY[1])
        return (("FROM rpt.v_PojazdyKategorie", self.KATEGORIE),
                ("FROM rpt.v_ZrodlaPlatnosci", self.ZRODLA),
                ("FROM rpt.v_Konta WHERE firma_id", [{"konto_id": 8}]),
                ("FROM rpt.v_PojazdyWydatkiBezWpisu", self.WYDATKI),
                ("AND rodzaj = 'OLEJ'", [olej])) + pary_karty()

    def wyslij(self, dane, proc=None):
        proc = proc or mock.Mock(return_value=[{"wpis_id": 30, "operacja_id": 700}])
        with Atrapa(*self.pary(), procedura=proc):
            odp = pojazdy.wpis_zapisz(zadanie("post", "/pojazdy/3/wpis/zapisz/",
                                              dict({"z_panelu": "1", "rok": "2027", "data": "2027-10-27"}, **dane)), 3)
        return odp, proc

    def test_panel_wpisu(self):
        with Atrapa(*self.pary()):
            html = pojazdy.wpis_formularz(zadanie("get", "/pojazdy/3/wpis/"), 3).content.decode()
        self.assertIn('<option value="4" selected>Adam · Karta firmowa</option>', html)   # pojazd firmowy → karta firmowa
        self.assertIn('<option value="40" selected>Części i serwis</option>', html)
        self.assertIn('value="NOWY" checked', html)
        self.assertIn('name="termin_id" value="2" checked', html)
        self.assertIn("odliczenie VAT 50%", html)
        self.assertIn("FV serwis", html)

    def test_nowy_wydatek(self):
        odp, proc = self.wyslij({"rodzaje": ["OLEJ", "FILTRY"], "licznik": "84 990", "koszt_tryb": "NOWY",
                                 "kwota": "1 186,00", "zrodlo_id": "4", "kategoria_id": "40", "termin_id": "2",
                                 "klucz": "6f1c1b7e-8a51-4a59-9d4f-0a1d2c3b4e5f"})
        p = proc.call_args.kwargs
        self.assertEqual(proc.call_args.args[0], "app.usp_ZapiszWpisPojazdu")
        self.assertEqual((p["tytul"], p["rodzaje"], p["licznik"], p["kwota_brutto"], p["termin_id"]),
                         ("Wymiana oleju i filtrów", "OLEJ,FILTRY", 84990, D("1186.00"), 2))
        self.assertEqual((p["zrodlo_id"], p["kategoria_id"], p["koszt_tryb"]), (4, 40, "NOWY"))
        self.assertIn("Dodano do kartoteki: Wymiana oleju i filtrów · 1 186,00 zł.", zw(odp.content.decode()))

    def test_termin_oleju_tylko_przy_oleju(self):
        _, proc = self.wyslij({"rodzaje": ["OPONY"], "koszt_tryb": "BRAK", "termin_id": "2"})
        self.assertNotIn("termin_id", proc.call_args.kwargs)
        self.assertEqual(proc.call_args.kwargs["koszt"], None)

    def test_istniejacy_wydatek(self):
        _, proc = self.wyslij({"tytul": "Serwis", "koszt_tryb": "ISTN", "operacja_id": "501"})
        self.assertEqual((proc.call_args.kwargs["operacja_id"], proc.call_args.kwargs["rodzaje"]), (501, None))

    def test_walidacja(self):
        for dane, tekst in (({"koszt_tryb": "BRAK"}, "Zaznacz, co zostało zrobione"),
                            ({"rodzaje": ["OLEJ"], "koszt_tryb": "NOWY", "kwota": ""}, "Podaj kwotę"),
                            ({"rodzaje": ["OLEJ"], "koszt_tryb": "ISTN"}, "Wybierz wydatek"),
                            ({"rodzaje": ["OLEJ"], "koszt_tryb": "BRAK", "koszt": "-5"}, "ujemny"),
                            ({"rodzaje": ["OLEJ"], "data": "2999-01-01"}, "nie z przyszłości"),
                            ({"rodzaje": ["OLEJ"], "licznik": "abc"}, "cyframi")):
            odp, proc = self.wyslij(dane)
            proc.assert_not_called()
            self.assertEqual(odp["HX-Retarget"], "#panel")
            self.assertIn(tekst, odp.content.decode())
        odp, _ = self.wyslij({"rodzaje": ["OLEJ", "PLYNY"], "koszt_tryb": "NOWY", "kwota": "x"})
        self.assertIn('value="PLYNY" checked', odp.content.decode())

    def test_anulowanie(self):
        proc = mock.Mock(side_effect=db.BladBazy("Możesz anulować tylko własne wpisy.", 50052))
        with Atrapa(*self.pary(), procedura=proc):
            odp = pojazdy.wpis_anuluj(zadanie("post", "/pojazdy/wpisy/21/anuluj/", {"obiekt_id": "3", "rok": "2027"}), 21)
        self.assertIn("tylko własne wpisy", odp.content.decode())


# --- instalator: kolumny pojazdów w arkuszu Obiekty, dane startowe -------------------------------

def skoroszyt_obiektow(naglowki, wiersze):
    import openpyxl
    from openpyxl.worksheet.table import Table
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Obiekty"
    ws.append(naglowki)
    for w in wiersze:
        ws.append(w)
    from openpyxl.utils import get_column_letter
    ws.add_table(Table(displayName="tObiekty", ref=f"A1:{get_column_letter(len(naglowki))}{len(wiersze) + 1}"))
    return wb


class InstalatorPojazdy(SimpleTestCase):
    PODSTAWA = ["Nazwa*", "Typ*", "Firma", "Odliczenie VAT %"]

    def test_kolumny_opcjonalne_od_poczatku_listy(self):
        from instalator import excel
        stary = skoroszyt_obiektow(self.PODSTAWA, [["Dom", "DOM", None, None]])
        self.assertEqual(excel.wiersze_arkusza(stary, "Obiekty")[0][1], ["Dom", "DOM", None, None, None, None, None])
        v18 = skoroszyt_obiektow(self.PODSTAWA + ["Nr rejestracyjny"], [["Fiat", "POJAZD", "Firma", 50, "XYZ 1234A"]])
        self.assertEqual(excel.wiersze_arkusza(v18, "Obiekty")[0][1], ["Fiat", "POJAZD", "Firma", 50, "XYZ 1234A", None, None])
        v20 = skoroszyt_obiektow(self.PODSTAWA + ["Nr rejestracyjny", "Rodzaj pojazdu", "Licznik"],
                                 [["Agregat", "POJAZD", None, None, None, "Maszyna", "mth"]])
        self.assertEqual(excel.wiersze_arkusza(v20, "Obiekty")[0][1][5:], ["Maszyna", "mth"])
        zle = skoroszyt_obiektow(self.PODSTAWA + ["Rodzaj pojazdu"], [["Agregat", "POJAZD", None, None, "MASZYNA"]])
        self.assertEqual(excel.wiersze_arkusza(zle, "Obiekty")[0][1][4:], [None, None, None])   # bez „Nr rej.” — pomijane

    def test_rodzaj_z_nazwy_i_sql_danych(self):
        from instalator import excel, sqlgen
        self.assertEqual(excel.rodzaj_pojazdu_z_nazwy("Motocykl"), "MOTOCYKL")
        self.assertEqual(excel.rodzaj_pojazdu_z_nazwy("Fiat Doblo"), "SAMOCHOD")
        ob = [excel.Obiekt(2, "Motocykl", "POJAZD", "Firma", 100),
              excel.Obiekt(3, "Agregat", "POJAZD", None, None, None, "MASZYNA", None),
              excel.Obiekt(4, "Piła łańcuchowa", "POJAZD", None, None, None, "MASZYNA", "BRAK"),
              excel.Obiekt(5, "Dom", "DOM", None, None)]
        self.assertEqual([sqlgen._pojazd(o) for o in ob],
                         [("MOTOCYKL", "KM"), ("MASZYNA", "MTH"), ("MASZYNA", "BRAK"), (None, None)])
        dane = excel.Dane(excel.Ustawienia(date(2027, 1, 1)), obiekty=ob)
        sql = sqlgen.dane_sql(dane)
        self.assertIn("nr_rejestracyjny, rodzaj_pojazdu, licznik)", sql)
        self.assertIn("INSERT @role_pojazdow EXEC pojazd.usp_UstawRoleKategorii;", sql)
        self.assertIn("wersja = 20", sql)
        self.assertLess(sql.index("podkategorie"), sql.index("usp_UstawRoleKategorii"))


# --- Dodaj ↔ Pojazdy ------------------------------------------------------------------------------

class DodajPojazd(SimpleTestCase):
    OBIEKTY = [{"obiekt_id": 3, "nazwa": "Fiat Doblo Cargo", "typ": "POJAZD", "firma_id": 1, "vat_odliczenie_proc": 50},
               {"obiekt_id": 1, "nazwa": "Mieszkanie", "typ": "DOM", "firma_id": None, "vat_odliczenie_proc": None}]

    def pary(self, role=True):
        return (("rpt.v_Osoby", [{"osoba_id": 1, "imie": "Adam"}]),
                ("FROM rpt.v_Kategorie", [{"kategoria_id": 31, "nazwa": "paliwo", "kategoria_glowna": "Pojazdy"},
                                          {"kategoria_id": 5, "nazwa": "zakupy spożywcze", "kategoria_glowna": "Jedzenie"}]),
                ("rpt.v_Obiekty", self.OBIEKTY),
                ("rpt.v_Firmy", [{"firma_id": 1, "nazwa": "Firma A", "wlasciciel_osoba_id": 1}]),
                ("rpt.v_ZrodlaPlatnosci", [{"zrodlo_id": 1, "nazwa": "Bank", "typ": "DEBETOWA", "czy_domyslne": 1}]),
                ("rpt.v_PojazdyKategorie", [{"kategoria_id": 31}] if role else db.BladBazy("Invalid object name", 208)))

    def kontekst(self, dane, zmiana=None, role=True):
        pary = self.pary(role)

        def zapytanie(sql, *a):
            for fragment, wynik in pary:
                if fragment in sql:
                    if isinstance(wynik, Exception):
                        raise wynik
                    return wynik
            return []
        from . import dodaj
        with mock.patch("budzet.db.zapytanie", zapytanie):
            k = dodaj._uzupelnij(dodaj._stan(dane, JA), JA, zmiana)
        k.update({"ja": JA, "p": None, "termin_karty": None})
        return k

    def test_link_z_karty_ustawia_pojazd_firmowy(self):
        k = self.kontekst({"obiekt_id": "3", "kategoria_id": "31"}, zmiana="obiekt")
        self.assertEqual((k["f"]["obiekt_id"], k["f"]["kategoria_id"], k["f"]["firmowe"], k["f"]["odliczenie"]), (3, 31, True, 50))
        self.assertEqual([p["nazwa"] for p in k["pojazdy"]], ["Fiat Doblo Cargo"])

    def test_podpowiedz_pojazdu_w_formularzu(self):
        html = render_to_string("budzet/_dodaj_pola.html", self.kontekst({"kategoria_id": "31"}))
        self.assertIn('id="podpowiedz-pojazd" hidden', html)
        self.assertIn('data-obiekt="3"', html)
        self.assertIn('<option value="31" selected data-pojazd="1">paliwo</option>', html)
        self.assertIn('value="3"  data-pojazd="1">Fiat', html.replace("\n", ""))

    def test_baza_bez_wersji_20_bez_podpowiedzi(self):
        k = self.kontekst({"kategoria_id": "31"}, role=False)
        self.assertEqual(k["kategorie_pojazdu"], set())
        self.assertNotIn('id="podpowiedz-pojazd"', render_to_string("budzet/_dodaj_pola.html", k))

    def test_dodaj_get_z_parametrami(self):
        from . import dodaj
        with Atrapa(*self.pary()), mock.patch("budzet.dodaj.zalogowany", return_value=JA), \
                mock.patch("budzet.db.wartosc", return_value=None):
            odp = dodaj.dodaj(zadanie("get", "/dodaj/", {"obiekt_id": "3", "kategoria_id": "31", "zmiana": "obiekt"}, htmx=False))
        html = odp.content.decode()
        self.assertIn('name="firmowe" value="1" checked', html)
        self.assertIn('<option value="3" selected data-pojazd="1">', html)


# --- Kategorie: rola w zakładce Pojazdy ------------------------------------------------------------

def kat(kategoria_id, nazwa, rodzic_id=None, rodzaj="WYDATEK", glowna="Pojazdy"):
    return {"kategoria_id": kategoria_id, "nazwa": nazwa, "rodzaj": rodzaj, "rodzic_id": rodzic_id,
            "kategoria_glowna": glowna if rodzic_id else None, "kolejnosc_glownej": 1, "kolejnosc": kategoria_id,
            "czy_podkategoria": 1 if rodzic_id else 0, "aktywna": 1, "glowna_aktywna": 1, "operacji": 0,
            "ostatnio": None, "pozycji_planu": 0, "pozycje_planu": None}


class KategorieRole(SimpleTestCase):
    KATEGORIE = [kat(30, "Pojazdy"), kat(31, "paliwo", 30), kat(32, "części i serwis", 30), kat(33, "myjnia", 30)]
    ROLE = [{"kategoria_id": 31, "rola": "PALIWO"}, {"kategoria_id": 32, "rola": "SERWIS"}]

    def atrapa(self, kategorie=None, role=None, procedura=None):
        kategorie = kategorie or self.KATEGORIE
        role = self.ROLE if role is None else role

        def edycja(*param):
            if param and isinstance(param[0], int):
                return [k for k in kategorie if k["kategoria_id"] == param[0]]
            return [k for k in kategorie if not param or k["rodzaj"] == param[0]]
        stos = ExitStack()
        stos.enter_context(mock.patch("budzet.kategorie.zalogowany", return_value=JA))
        stos.enter_context(mock.patch("budzet.context_processors.zalogowany", return_value=JA))
        stos.enter_context(mock.patch("budzet.context_processors.ustawienia", return_value=USTAWIENIA))
        stos.enter_context(mock.patch("budzet.db.zapytanie", odpowiedzi(
            ("rpt.v_PojazdyKategorie", role if not isinstance(role, Exception) else mock.Mock(side_effect=role)),
            ("WHERE kategoria_id = ?", edycja), ("rpt.v_KategorieEdycja", edycja))))
        self.procedura = procedura or mock.Mock(return_value=[])
        stos.enter_context(mock.patch("budzet.db.procedura", self.procedura))
        return stos

    def test_lista_pokazuje_role(self):
        from . import kategorie
        with self.atrapa():
            html = render_to_string("budzet/_kategorie.html", kategorie.kontekst("WYDATEK"))
        self.assertIn('<span class="tag tag-pojazd">Pojazdy: paliwo</span>', html)
        self.assertIn("Pojazdy: serwis", html)
        self.assertEqual(html.count("tag-pojazd"), 2)

    def test_panel_podkategorii_z_rola(self):
        from . import kategorie
        with self.atrapa():
            html = kategorie.edycja(zadanie("get", "/kategorie/31/edycja/"), 31).content.decode()
        self.assertIn("W zakładce Pojazdy", html)
        self.assertIn('name="rola_pojazdu" value="PALIWO" checked', html)
        self.assertIn('name="rola_pojazdu" value="" >', html)
        self.assertIn('data-rola="BRAK"', html)

    def test_panel_bez_roli_dla_glownej_przychodu_i_bez_wersji_20(self):
        from . import kategorie
        przychody = [kat(40, "Praca", rodzaj="PRZYCHOD"), kat(41, "pensja", 40, "PRZYCHOD", "Praca")]
        for kategorie_, role, kid in ((self.KATEGORIE, None, 30), (przychody, None, 41),
                                      (self.KATEGORIE, db.BladBazy("Invalid object name", 208), 31)):
            with self.atrapa(kategorie_, role):
                html = kategorie.edycja(zadanie("get", f"/kategorie/{kid}/edycja/"), kid).content.decode()
            self.assertNotIn("rola_pojazdu", html, kid)

    def test_nowa_podkategoria_wydatku_ma_pole_roli(self):
        from . import kategorie
        with self.atrapa():
            html = kategorie.nowa(zadanie("get", "/kategorie/nowa/", {"rodzic": "30"})).content.decode()
        self.assertIn('name="rola_pojazdu" value="" checked', html)

    def zapisz(self, dane, wynik_roli=None):
        from . import kategorie
        wyniki = {"app.usp_ZapiszKategorie": [{"kategoria_id": 33, "nazwa": "myjnia", "rodzic_id": 30, "aktywna": 1,
                                               "kategoria_glowna": "Pojazdy"}],
                  "app.usp_UstawRoleKategoriiPojazdu": wynik_roli or [{"kategoria_id": 33, "poprzednia": None}]}
        proc = mock.Mock(side_effect=lambda proc, /, **p: wyniki[proc])
        with self.atrapa(procedura=proc):
            html = kategorie.zapisz(zadanie("post", "/kategorie/zapisz/", dict(
                {"z_panelu": "1", "rodzaj": "WYDATEK", "kategoria_id": "33", "nazwa": "myjnia", "aktywna": "1",
                 "rodzic_id": "30"}, **dane))).content.decode()
        return html, proc

    def test_zmiana_roli_wola_procedure(self):
        html, proc = self.zapisz({"rola_pojazdu": "SERWIS"}, [{"kategoria_id": 33, "poprzednia": "części i serwis"}])
        self.assertEqual([c.args[0] for c in proc.call_args_list],
                         ["app.usp_ZapiszKategorie", "app.usp_UstawRoleKategoriiPojazdu"])
        self.assertEqual(proc.call_args_list[1].kwargs, {"login": "adam", "kategoria_id": 33, "rola": "SERWIS"})
        self.assertIn("„myjnia”: w zakładce Pojazdy — serwis (przejęła od „części i serwis”).", html)

    def test_ta_sama_rola_bez_drugiej_procedury(self):
        html, proc = self.zapisz({"rola_pojazdu": ""})
        self.assertEqual(proc.call_count, 1)
        self.assertIn("Bez zmian.", html)

    def test_zdjecie_roli_przekazuje_null(self):
        from . import kategorie
        proc = mock.Mock(side_effect=lambda proc, /, **p: [{"kategoria_id": 31, "nazwa": "paliwo", "rodzic_id": 30,
                                                          "aktywna": 1, "kategoria_glowna": "Pojazdy"}])
        with self.atrapa(procedura=proc):
            html = kategorie.zapisz(zadanie("post", "/kategorie/zapisz/", {
                "z_panelu": "1", "rodzaj": "WYDATEK", "kategoria_id": "31", "nazwa": "paliwo", "aktywna": "1",
                "rodzic_id": "30", "rola_pojazdu": ""})).content.decode()
        self.assertEqual(proc.call_args_list[1].kwargs["rola"], None)
        self.assertIn("w zakładce Pojazdy — zwykła (bez roli)", html)

    def test_zla_rola_wraca_do_panelu(self):
        html, proc = self.zapisz({"rola_pojazdu": "LEASING"})
        proc.assert_not_called()
        self.assertIn("Nieznana rola w zakładce Pojazdy.", html)

    def test_blad_roli_po_zapisie_kategorii(self):
        from . import kategorie

        def proc(procedura, /, **p):
            if procedura == "app.usp_UstawRoleKategoriiPojazdu":
                raise db.BladBazy("Rolę w zakładce Pojazdy ma tylko podkategoria wydatków.", 50160)
            return [{"kategoria_id": 33, "nazwa": "myjnia", "rodzic_id": 30, "aktywna": 1, "kategoria_glowna": "Pojazdy"}]
        with self.atrapa(procedura=mock.Mock(side_effect=proc)):
            html = kategorie.zapisz(zadanie("post", "/kategorie/zapisz/", {
                "z_panelu": "1", "rodzaj": "WYDATEK", "kategoria_id": "33", "nazwa": "myjnia", "aktywna": "1",
                "rodzic_id": "30", "rola_pojazdu": "PALIWO"})).content.decode()
        self.assertIn("Kategoria zapisana, ale rola w zakładce Pojazdy nie:", html)


# --- Przegląd: baner terminów pojazdów i progi paska budżetu ---------------------------------------

class PrzegladPojazdy(SimpleTestCase):
    TERMINY = [
        {"obiekt_id": 3, "pojazd": "Fiat Doblo Cargo", "licznik": "KM", "rodzaj": "OC", "nazwa": "Ubezpieczenie OC/AC",
         "nastepny_data": date(2027, 11, 19), "nastepny_licznik": None, "dni_do": 23, "licznik_do": None, "status": "BLISKO"},
        {"obiekt_id": 5, "pojazd": "Yamaha", "licznik": "KM", "rodzaj": "BADANIE", "nazwa": "Badanie techniczne",
         "nastepny_data": date(2027, 10, 20), "nastepny_licznik": None, "dni_do": -7, "licznik_do": None, "status": "ZLE"},
    ]

    def kontekst(self, m=date(2027, 10, 1), terminy=None, budzet=None):
        from . import views
        terminy = self.TERMINY if terminy is None else terminy
        pary = (("rpt.v_PojazdyTerminy", terminy if not isinstance(terminy, Exception) else mock.Mock(side_effect=terminy)),
                ("v_BudzetWykonanie", budzet or []))
        with mock.patch("django.utils.timezone.localdate", return_value=DZIS), \
                mock.patch("budzet.db.zapytanie", odpowiedzi(*pary)):
            return views.kontekst_przeglad(m)

    def test_baner_w_biezacym_miesiacu(self):
        k = self.kontekst()
        pt = k["pojazdy_terminy"]
        self.assertEqual((pt["po_terminie"], pt["blisko"], pt["wiecej"]), (1, 1, 0))
        self.assertTrue(pt["pierwsze"][0].startswith("Yamaha: "))
        html = zw(render_to_string("budzet/_przeglad.html", dict(k, osoba=JA)))
        self.assertIn('<a class="baner baner-link" href="/pojazdy/">', html)
        self.assertIn('<span class="st-blad">1 po terminie</span> · <span class="st-uwaga">1 wkrótce</span>', html)
        self.assertIn("baner-ikona-blad", html)
        self.assertIn("Fiat Doblo Cargo: OC", html)

    def test_bez_banera_w_innym_miesiacu_bez_terminow_i_bez_wersji_20(self):
        for kw in ({"m": date(2027, 9, 1)}, {"terminy": []}, {"terminy": db.BladBazy("Invalid object name", 208)}):
            k = self.kontekst(**kw)
            self.assertIsNone(k["pojazdy_terminy"], kw)
            self.assertNotIn("baner-link", render_to_string("budzet/_przeglad.html", dict(k, osoba=JA)))

    def test_progi_paska_budzetu(self):
        from .tests_ekrany import _budzet
        budzet = [_budzet(kategoria="Dom", wydane=D("1000"), wykonanie_proc=D("33.3")),
                  _budzet(kategoria="Jedzenie", wydane=D("2700"), wykonanie_proc=D("90.0")),
                  _budzet(kategoria="Auto", wydane=D("3100"), wykonanie_proc=D("103.3"), czy_przekroczony=1),
                  _budzet(kategoria="Inne", kwota_limitu=None, wydane=D("50"), wykonanie_proc=None)]
        k = self.kontekst(terminy=[], budzet=budzet)
        self.assertEqual([(b["pokaz_blisko"], b["pokaz_przekroczony"]) for b in k["budzet"]],
                         [(False, False), (True, False), (False, True), (False, False)])
        html = render_to_string("budzet/_przeglad.html", dict(k, osoba=JA))
        self.assertEqual(html.count("pasek-budzet"), 3)
        self.assertIn('<div class="blisko" style="width: 90%">', html)
        self.assertIn('<div class="przekroczony" style="width: 100%">', html)
        self.assertIn('<div  style="width: 33%">', html)


# --- Dodaj: „+ nowe wydarzenie” (Z6) ---------------------------------------------------------------

class DodajNoweWydarzenie(SimpleTestCase):
    def pola(self, rola, wydarzenia=()):
        from . import dodaj
        ja = dict(JA, rola=rola)
        pary = (("rpt.v_Osoby", [{"osoba_id": 1, "imie": "Adam"}]),
                ("FROM rpt.v_Kategorie", [{"kategoria_id": 5, "nazwa": "zakupy", "kategoria_glowna": "Jedzenie"}]),
                ("rpt.v_Wydarzenia", list(wydarzenia)),
                ("rpt.v_ZrodlaPlatnosci", [{"zrodlo_id": 1, "nazwa": "Bank", "typ": "DEBETOWA", "czy_domyslne": 1}]))
        with mock.patch("budzet.db.zapytanie", odpowiedzi(*pary)):
            k = dodaj._uzupelnij(dodaj._stan({"data": "2027-08-03"}, ja), ja, None)
        k.update({"ja": ja, "p": None, "termin_karty": None})
        return render_to_string("budzet/_dodaj_pola.html", k)

    def test_link_dla_edycji_nawet_bez_wydarzen(self):
        html = self.pola("EDYCJA")
        self.assertIn('id="pole-wydarzenie"', html)
        self.assertIn('hx-get="/wydarzenia/nowe/?z=dodaj" hx-include="#data"', html)
        self.assertIn('hx-target="#panel" hx-swap="innerHTML">+ nowe wydarzenie</button>', html)
        self.assertIn('id="odswiez-pola" hidden hx-get="/dodaj/pola/"', html)

    def test_dodawanie_bez_linku(self):
        self.assertNotIn('id="pole-wydarzenie"', self.pola("DODAWANIE"))
        html = self.pola("DODAWANIE", [{"wydarzenie_id": 7, "nazwa": "Chorwacja", "typ": "WAKACJE",
                                        "data_od": date(2027, 8, 1), "data_do": date(2027, 8, 14)}])
        self.assertIn('id="pole-wydarzenie"', html)
        self.assertNotIn("+ nowe wydarzenie", html)

    def atrapa(self, procedura=None):
        stos = ExitStack()
        for cel in ("budzet.wydarzenia.zalogowany", "budzet.context_processors.zalogowany"):
            stos.enter_context(mock.patch(cel, return_value=JA))
        stos.enter_context(mock.patch("django.utils.timezone.localdate", return_value=DZIS))
        stos.enter_context(mock.patch("budzet.db.zapytanie", odpowiedzi()))
        self.procedura = procedura or mock.Mock(return_value=[{"wydarzenie_id": 12}])
        stos.enter_context(mock.patch("budzet.db.procedura", self.procedura))
        return stos

    def test_panel_z_dodaj_ma_date_operacji(self):
        from . import wydarzenia
        with self.atrapa():
            html = wydarzenia.nowe(zadanie("get", "/wydarzenia/nowe/", {"z": "dodaj", "data": "2027-08-03"})).content.decode()
        self.assertIn('hx-target="#panel"', html)
        self.assertIn('<input type="hidden" name="z" value="dodaj">', html)
        self.assertEqual(html.count('value="2027-08-03"'), 2)
        with self.atrapa():
            html = wydarzenia.nowe(zadanie("get", "/wydarzenia/nowe/", {"data": "2027-08-03"})).content.decode()
        self.assertIn('hx-target="#wydarzenia"', html)
        self.assertIn('value="2027-10-27"', html)

    def test_zapis_z_dodaj_zamyka_panel_i_wysyla_zdarzenie(self):
        from . import wydarzenia
        from .panel import ZAMKNIJ
        with self.atrapa():
            odp = wydarzenia.zapisz(zadanie("post", "/wydarzenia/zapisz/", {
                "z_panelu": "1", "z": "dodaj", "nazwa": "Chorwacja", "typ": "WAKACJE",
                "data_od": "2027-08-01", "data_do": "2027-08-14"}))
        self.assertEqual(odp.content, ZAMKNIJ)
        self.assertEqual(odp["HX-Reswap"], "none")
        self.assertEqual(json.loads(odp["HX-Trigger"]), {"wydarzenieDodane": {"wydarzenie_id": 12, "nazwa": "Chorwacja"}})
        self.assertEqual(self.procedura.call_args.kwargs["data_od"], date(2027, 8, 1))

    def test_blad_z_dodaj_wraca_do_panelu_z_trybem(self):
        from . import wydarzenia
        with self.atrapa():
            odp = wydarzenia.zapisz(zadanie("post", "/wydarzenia/zapisz/", {
                "z_panelu": "1", "z": "dodaj", "nazwa": "", "typ": "WAKACJE", "data_od": "2027-08-01"}))
        html = odp.content.decode()
        self.assertEqual(odp["HX-Retarget"], "#panel")
        self.assertIn("Podaj nazwę wydarzenia.", html)
        self.assertIn('<input type="hidden" name="z" value="dodaj">', html)
