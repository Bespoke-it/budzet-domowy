"""Testy ekranów Wykresy, Wydarzenia i Podatki bez bazy: zapytania podmienione danymi, sprawdzamy dane i render szablonów.

    python manage.py test budzet.tests_ekrany
"""
from datetime import date
from decimal import Decimal as D
from unittest import mock

from django.template.loader import render_to_string
from django.test import SimpleTestCase

from . import podatki, podatki_ekran, wydarzenia, wykresy

JA = {"osoba_id": 1, "imie": "Adam", "rola": "ADMIN", "zakres": "WSZYSTKO"}


def odpowiedzi(*pary):
    """Atrapa db.zapytanie: pierwszy fragment SQL, który pasuje, daje wiersze (lub wywołanie z parametrami)."""
    def zapytanie(sql, *parametry):
        for fragment, wiersze in pary:
            if fragment in sql:
                return wiersze(*parametry) if callable(wiersze) else wiersze
        return []
    return zapytanie


def trend_wiersze(rok):
    return [{"miesiac": date(rok, 1, 1), "przychody": D("20000"), "wydatki": D("12000"), "wydarzenia": D("2000"),
             "plan_przychody": D("0"), "plan_wydatki": D("0")},
            {"miesiac": date(rok, 2, 1), "przychody": D("21000"), "wydatki": D("13000"), "wydarzenia": D("0"),
             "plan_przychody": D("500"), "plan_wydatki": D("900")}]


class DaneWykresow(SimpleTestCase):
    def setUp(self):
        self.f = wykresy.filtry({"rok": "2028", "mc": "2"}, JA, [2027, 2028])

    def test_filtry_domyslne_i_bledne(self):
        f = wykresy.filtry({"rok": "1999", "mc": "99", "zakres": "X", "poziom": "Y"}, JA, [2027, 2028])
        self.assertIn(f["rok"], (2027, 2028))
        self.assertIn(f["mc"], range(1, 13))
        self.assertEqual((f["zakres"], f["poziom"]), ("WSZYSTKO", "YTD"))

    def test_zakres_wlasne_wymusza_osobe(self):
        ja = dict(JA, zakres="WLASNE", osoba_id=7)
        f = wykresy.filtry({"osoba": "2"}, ja, [2028])
        self.assertEqual(f["osoba_id"], 7)
        self.assertTrue(f["wlasne"])

    def test_trend_dwunastu_miesiecy_ze_skladnikami(self):
        with mock.patch("budzet.db.zapytanie", odpowiedzi(("v_TrendMiesieczny", trend_wiersze(2028)))):
            t = wykresy.dane_trend(self.f)
        self.assertEqual(len(t["etykiety"]), 12)
        self.assertEqual(t["wydatki"][0], 10000.0)         # 12 000 − wydarzenia 2 000
        self.assertEqual(t["wydarzenia"][0], 2000.0)
        self.assertEqual(t["wynik"][0], 8000.0)
        self.assertEqual(t["wydatki_plan"][1], 900.0)
        self.assertEqual(t["wynik"][5], 0.0)               # miesiąc bez danych
        self.assertTrue(t["ma_dane"])

    def test_struktura_top_i_pozostale(self):
        wiersze = [{"kategoria_glowna": f"K{i}", "kwota": D(1000 - i * 10), "wydarzenia": D("0")} for i in range(12)]
        with mock.patch("budzet.db.zapytanie", odpowiedzi(("v_FaktyMiesieczne", wiersze))):
            s = wykresy.dane_struktura(self.f)
        self.assertEqual(len(s["etykiety"]), wykresy.TOP_KATEGORII + 1)
        self.assertEqual(s["etykiety"][-1], "Pozostałe")
        self.assertAlmostEqual(sum(s["wartosci"]), s["razem"], places=1)

    def test_struktura_bez_wydarzen(self):
        wiersze = [{"kategoria_glowna": "Podróże", "kwota": D("5000"), "wydarzenia": D("4800")},
                   {"kategoria_glowna": "Dom", "kwota": D("1000"), "wydarzenia": D("0")}]
        f = dict(self.f, bez_wydarzen=True)
        with mock.patch("budzet.db.zapytanie", odpowiedzi(("v_FaktyMiesieczne", wiersze))):
            s = wykresy.dane_struktura(f)
        self.assertEqual(dict(zip(s["etykiety"], s["wartosci"])), {"Dom": 1000.0, "Podróże": 200.0})

    def _porownanie(self, ma_rok, ma_pop=1):
        rok = D("9000") if ma_rok else None
        return [{"rodzaj": "PRZYCHOD", "kategoria_glowna": "Praca", "kolejnosc": 1, "kwota": D("41000"), "wydarzenia": D("0"),
                 "rok_wczesniej": D("38000") if ma_rok else None, "wydarzenia_rok": D("0") if ma_rok else None,
                 "poprzedni": D("20000") if ma_pop else None, "ma_rok": int(ma_rok), "ma_poprzedni": ma_pop, "zakonczony": 0},
                {"rodzaj": "WYDATEK", "kategoria_glowna": "Dom", "kolejnosc": 2, "kwota": D("25000"), "wydarzenia": D("2000"),
                 "rok_wczesniej": rok, "wydarzenia_rok": D("0") if ma_rok else None,
                 "poprzedni": D("12000") if ma_pop else None, "ma_rok": int(ma_rok), "ma_poprzedni": ma_pop, "zakonczony": 0}]

    def test_porownanie_bez_historii_to_brak_danych_nie_zero(self):
        with mock.patch("budzet.db.zapytanie", odpowiedzi(("v_PorownanieOkresow", self._porownanie(False, 0)))):
            p = wykresy.dane_porownanie(self.f)
        self.assertTrue(p["ma_dane"])
        self.assertFalse(p["ma_rok"])
        self.assertIsNone(p["rok"])
        self.assertIsNone(p["poprzedni"])
        self.assertEqual(p["biezacy"], [41000.0, 25000.0, 16000.0])
        self.assertTrue(all(x["rok"] is None and x["zmiana"] is None for x in p["podsumowanie"]))

    def test_porownanie_z_rokiem_wczesniej_liczy_zmiane(self):
        with mock.patch("budzet.db.zapytanie", odpowiedzi(("v_PorownanieOkresow", self._porownanie(True)))):
            p = wykresy.dane_porownanie(self.f)
        self.assertTrue(p["ma_rok"])
        self.assertEqual(p["rok"], [38000.0, 9000.0, 29000.0])
        przychody = p["podsumowanie"][0]
        self.assertEqual(przychody["zmiana"], 3000.0)
        self.assertEqual(przychody["zmiana_proc"], 7.9)
        self.assertEqual(p["kategorie"][0]["zmiana"], 16000.0)

    def test_porownanie_bez_wydarzen_pomija_poprzedni_okres(self):
        f = dict(self.f, bez_wydarzen=True, poziom="MIESIAC")
        with mock.patch("budzet.db.zapytanie", odpowiedzi(("v_PorownanieOkresow", self._porownanie(True)))):
            p = wykresy.dane_porownanie(f)
        self.assertFalse(p["ma_poprzedni"])
        self.assertEqual(p["biezacy"][1], 23000.0)          # wydatki 25 000 − wydarzenia 2 000

    def test_nazwy_okresow(self):
        self.assertEqual(wykresy._nazwa_okresu("KWARTAL", date(2028, 4, 1)), "II kwartał 2028")
        self.assertEqual(wykresy._nazwa_okresu("YTD", date(2028, 3, 1)), "styczeń–marzec 2028")
        self.assertEqual(wykresy._nazwa_okresu("YTD", date(2028, 1, 1)), "styczeń 2028")
        self.assertEqual(wykresy._nazwa_okresu("MIESIAC", date(2028, 3, 1)), "marzec 2028")

    def test_salda_luki_przed_otwarciem_konta(self):
        wiersze = [{"konto_id": 1, "konto": "Lokata", "miesiac": date(2028, 3, 1), "saldo": D("1000")},
                   {"konto_id": 1, "konto": "Lokata", "miesiac": date(2028, 4, 1), "saldo": D("1100")}]
        with mock.patch("budzet.db.zapytanie", odpowiedzi(("v_SaldaOszczednosciMiesiac", wiersze))):
            s = wykresy.dane_salda(self.f)
        self.assertEqual(s["serie"][0]["wartosci"][:5], [None, None, 1000.0, 1100.0, None])


class RenderWykresow(SimpleTestCase):
    def kontekst(self, ma_rok):
        porownanie = DaneWykresow._porownanie(DaneWykresow, ma_rok, 1 if ma_rok else 0)
        pary = (("SELECT DISTINCT YEAR", [{"rok": 2027}, {"rok": 2028}]),
                ("SELECT DISTINCT osoba_id", [{"osoba_id": 1, "osoba": "Adam"}, {"osoba_id": 2, "osoba": "Ewa"}]),
                ("v_TrendMiesieczny", trend_wiersze(2028)),
                ("v_FaktyMiesieczne", [{"kategoria_glowna": "Dom", "kwota": D("5000"), "wydarzenia": D("0")}]),
                ("v_BudzetNarastajaco", [{"kategoria": "Dom", "wydane_ytd": D("5000"), "limit_ytd": D("4000"),
                                          "wydane_ytd_rok_wczesniej": D("3000") if ma_rok else None}]),
                ("v_PorownanieOkresow", porownanie),
                ("v_SaldaOszczednosciMiesiac", [{"konto_id": 1, "konto": "Lokata", "miesiac": date(2028, 1, 1), "saldo": D("900")}]),
                ("FROM rpt.v_Wydarzenia WHERE rok", [{"wydarzenie_id": 3, "nazwa": "Wakacje", "typ": "WAKACJE",
                                                      "data_od": date(2028, 7, 1), "data_do": date(2028, 7, 14), "dni": 14,
                                                      "aktywne": 1, "liczba_operacji": 5, "koszt_lacznie": D("8000")}]),
                ("v_WydarzeniaKategorie", [{"wydarzenie_id": 3, "kategoria_glowna": "Podróże", "kwota": D("8000")}]))
        with mock.patch("budzet.db.zapytanie", odpowiedzi(*pary)):
            return wykresy.kontekst_wykresy(JA, {"rok": "2028", "mc": "2"})

    def test_render_bez_historii_pokazuje_brak_danych(self):
        html = render_to_string("budzet/_wykresy.html", self.kontekst(False))
        for id_ in ("w-trend", "w-struktura", "w-budzet", "w-porownanie", "w-salda", "w-wydarzenia", "wykresy-dane"):
            self.assertIn(id_, html)
        self.assertIn("Brak danych za", html)
        self.assertIn("Ponad limitem: Dom", html)
        self.assertIn("Zarządzaj wydarzeniami", html)

    def test_render_z_rokiem_wczesniej_nie_ma_komunikatu_o_braku(self):
        html = render_to_string("budzet/_wykresy.html", self.kontekst(True))
        self.assertNotIn("Brak danych za", html)
        self.assertIn("Rok wcześniej: ", html)
        self.assertIn("+3", html)

    def test_dane_js_to_poprawny_json(self):
        import json
        import re
        html = render_to_string("budzet/_wykresy.html", self.kontekst(True))
        tekst = re.search(r'<script id="wykresy-dane" type="application/json">(.*?)</script>', html, re.S).group(1)
        dane = json.loads(tekst)
        self.assertEqual(len(dane["trend"]["etykiety"]), 12)
        self.assertEqual(dane["porownanie"]["rok"], [38000.0, 9000.0, 29000.0])
        self.assertNotIn("tabela", dane["trend"])

    def test_zakres_wlasne_nie_pokazuje_wyboru_osoby(self):
        ja = dict(JA, zakres="WLASNE", rola="PODGLAD")
        with mock.patch("budzet.db.zapytanie", odpowiedzi(("SELECT DISTINCT YEAR", [{"rok": 2028}]))):
            k = wykresy.kontekst_wykresy(ja, {"rok": "2028", "mc": "1"})
        html = render_to_string("budzet/_wykresy.html", k)
        self.assertNotIn('name="osoba"', html)
        self.assertNotIn("Zarządzaj wydarzeniami", html)


class RenderWydarzen(SimpleTestCase):
    def test_lista_i_panel(self):
        wiersze = [{"wydarzenie_id": 3, "nazwa": "Wakacje", "typ": "WAKACJE", "data_od": date(2028, 7, 1),
                    "data_do": date(2028, 7, 14), "rok": 2028, "dni": 14, "aktywne": 1, "liczba_operacji": 5,
                    "koszt_lacznie": D("8000")}]
        with mock.patch("budzet.db.zapytanie", odpowiedzi(("v_Wydarzenia", wiersze))):
            html = render_to_string("budzet/_wydarzenia.html", wydarzenia.kontekst())
        self.assertIn("Wakacje", html)
        self.assertIn("8 000 zł", html.replace(" ", " "))
        panel = render_to_string("budzet/_panel_wydarzenie.html", {
            "w": wiersze[0], "blad": None, "typy": list(wykresy.TYPY_WYDARZEN.items()), "nazwa": "Wakacje", "typ": "WAKACJE",
            "data_od": "2028-07-01", "data_do": "2028-07-14", "aktywne": True})
        self.assertIn('name="aktywne"', panel)
        self.assertIn('value="WAKACJE" checked', panel)


P2026 = dict(rok=2026, prog1=D("120000"), prog2=None, stawka1=D("12"), stawka2=D("32"), stawka3=None,
             kwota_zmniejszajaca=D("3600"), ulga_na_dzieci=D("1112.04"), zdrowotna_proc=D("9"), proc_kosztow_auta=D("75"),
             limit_auta_spalinowe=D("150000"), limit_auta_elektryczne=D("225000"), czy_potwierdzone=1, uwagi=None)


def wiersz_osoby(osoba_id, imie, **kw):
    podstawa = {"rok": 2026, "osoba_id": osoba_id, "osoba": imie}
    for k in ("przychod_jdg_wykonane", "przychod_jdg_plan", "koszty_wykonane", "koszty_plan", "zus_spoleczne_wykonane",
              "zus_spoleczne_plan", "zasilek_brutto_wykonane", "zasilek_brutto_plan", "zaliczka_zasilek_wykonane",
              "zaliczka_zasilek_plan", "zdrowotna_zaplacona", "zdrowotna_plan", "pit_zaliczki_wykonane",
              "pit_zaliczki_plan", "wykup_wykonane", "wykup_plan"):
        podstawa[k] = kw.get(k, 0)
    return podstawa


class RenderPodatkow(SimpleTestCase):
    def pary(self):
        return (("v_ParametryPodatkowe", [P2026]),
                ("v_PodatkiOsoba", [wiersz_osoby(1, "Adam", przychod_jdg_wykonane=D("150000"), koszty_wykonane=D("40000"),
                                                 zdrowotna_zaplacona=D("4000"), wykup_plan=D("20000")),
                                    wiersz_osoby(2, "Ewa", zasilek_brutto_wykonane=D("15460.5"), zaliczka_zasilek_wykonane=D("1855.26"))]),
                ("v_PodatkiPlatnosci", [{"rodzaj": "ZDROWOTNA", "firma": "Firma M", "osoba": "Adam", "okres": "09.2026",
                                         "termin": date(2026, 10, 20), "kwota": D("800"), "status": "DO_ZAPLATY"}]),
                ("v_KosztyDoUzgodnienia", [{"powod": "BEZ_PARY", "firma": "Firma M", "data": date(2026, 10, 2),
                                            "netto": D("100"), "brutto": D("123"), "opis": "Kabel", "zrodlo_wpisu": "APP"}]),
                ("v_InfaktKonta", [{"firma_id": 1, "firma": "Firma M", "aktywne": 1, "od_daty": date(2026, 1, 1),
                                    "ostatni_import": None, "ostatni_blad": None}]),
                ("v_InfaktPit", []))

    def test_strona_podatkow_renderuje_sie(self):
        with mock.patch("budzet.db.zapytanie", odpowiedzi(*self.pary())):
            k = podatki_ekran.kontekst_podatki(JA, 2026, True)
        html = render_to_string("budzet/_podatki.html", k)
        for tekst in ("Próg skali podatkowej", "PIT za 2026", "Składka zdrowotna", "Co jeśli", "Adam", "Ewa",
                      "Wykup leasingu", "Kabel", "brak w inFakt", "po terminie"):
            self.assertIn(tekst, html)
        self.assertNotIn("projekt przepisów", html)

    def test_projekt_przepisow_ostrzega(self):
        pary = list(self.pary())
        pary[0] = ("v_ParametryPodatkowe", [dict(P2026, czy_potwierdzone=0, uwagi="UD458.")])
        with mock.patch("budzet.db.zapytanie", odpowiedzi(*pary)):
            html = render_to_string("budzet/_podatki.html", podatki_ekran.kontekst_podatki(JA, 2026, True))
        self.assertIn("projekt przepisów", html)

    def test_symulacja_z_wynikiem_i_przyciskiem_planu(self):
        with mock.patch("budzet.db.zapytanie", odpowiedzi(*self.pary())):
            osoby = podatki.osoby_z_wierszy(podatki.wiersze_osob(2026))
            s = podatki_ekran._stan_symulacji({"kwota": "10000", "rodzaj": "JEDNORAZOWY", "nazwa": "Laptop"}, osoby, 2026)
            wynik = podatki.symuluj(podatki_ekran._wejscie(s), osoby, 2026, P2026, dict(P2026, rok=2027), True)
        html = render_to_string("budzet/_podatki_symulacja.html",
                                {"symulacja": s, "rok": 2026, "wspolnie": True, "moze_planowac": True, "wynik": wynik})
        self.assertIn("Realny koszt po podatkach", html)
        self.assertIn("Dodaj do planu", html)
        self.assertIn('name="rodzaj"', html)
        self.assertNotIn("make_list", html)


# --- spłata przed terminem ------------------------------------------------------------------

from types import SimpleNamespace  # noqa: E402

from django.http import HttpResponse  # noqa: E402
from django.test import RequestFactory  # noqa: E402
from django.utils import timezone  # noqa: E402

from . import db, splata  # noqa: E402

UMOWA = {"zobowiazanie_id": 5, "nazwa": "Leasing Motocykl", "typ": "LEASING", "osoba_id": 1, "osoba": "Adam", "firma": "Firma M",
         "czy_firmowe": 1, "stawka_vat": 23, "rata_brutto": D("2460.00"), "kwota_netto": D("2000.00"), "liczba_rat": 36,
         "pozostalo_rat": 20, "do_splaty": D("73000.00"), "wykup_netto": D("20000.00"), "wykup_data": date(2027, 8, 15),
         "wykup_brutto": D("24600.00"), "domyslne_zrodlo_id": 4, "aktywne": 1, "nastepny_termin": date(2026, 11, 15)}


class SplataPrzedTerminem(SimpleTestCase):
    def zadanie(self, dane):
        r = RequestFactory().post("/raty/5/splata/zapisz/", dane)
        r.user = SimpleNamespace(is_authenticated=True, username="adam")
        r.session = {}
        return r

    def uruchom(self, dane, procedura=None):
        zrodla = [{"zrodlo_id": 4, "nazwa": "Karta firmowa", "czy_domyslne": 1}]
        with mock.patch("budzet.splata._umowa", return_value=UMOWA), \
                mock.patch("budzet.db.zapytanie", odpowiedzi(("v_ZrodlaPlatnosci", zrodla))), \
                mock.patch("budzet.db.procedura", procedura or mock.Mock(return_value=[])) as proc, \
                mock.patch("budzet.splata._odpowiedz", return_value=HttpResponse("ZAPISANO")) as odp, \
                mock.patch("budzet.context_processors.ustawienia", return_value={"baza_testowa": False, "nazwa_budzetu": "T"}), \
                mock.patch("budzet.context_processors.zalogowany", return_value=JA):
            wynik = splata.zapisz.__wrapped__(self.zadanie(dane), 5) if hasattr(splata.zapisz, "__wrapped__") else splata.zapisz(self.zadanie(dane), 5)
        return wynik, proc, odp

    def test_podpowiedz_kwoty_netto_dla_umowy_firmowej(self):
        self.assertEqual(splata._propozycja(UMOWA), D("59349.59"))     # 73 000 / 1,23

    def test_spłata_calosci_przekazuje_parametry(self):
        wynik, proc, odp = self.uruchom({"calosc": "1", "kwota": "59 349,59", "data": timezone.localdate().isoformat(), "zrodlo_id": "4", "m": "2026-10"})
        self.assertEqual(wynik.content, b"ZAPISANO")
        parametry = proc.call_args.kwargs
        self.assertEqual((parametry["calosc"], parametry["kwota"], parametry["zobowiazanie_id"]), (1, D("59349.59"), 5))
        self.assertNotIn("pozostalo_rat", parametry)
        self.assertIn("Spłacono przed terminem", odp.call_args.kwargs["komunikat"])

    def test_nadplata_wymaga_liczby_rat(self):
        wynik, proc, _ = self.uruchom({"calosc": "0", "kwota": "10000", "m": "2026-10"})
        proc.assert_not_called()
        self.assertEqual(wynik["HX-Retarget"], "#panel")
        self.assertIn("ile rat zostaje", wynik.content.decode())

    def test_nadplata_z_nowa_rata(self):
        _, proc, odp = self.uruchom({"calosc": "0", "kwota": "10000", "pozostalo_rat": "12", "nowa_rata": "1 500,00", "m": "2026-10"})
        parametry = proc.call_args.kwargs
        self.assertEqual((parametry["calosc"], parametry["pozostalo_rat"], parametry["nowa_rata"]), (0, 12, D("1500.00")))
        self.assertIn("Zostaje 12 rat", odp.call_args.kwargs["komunikat"])

    def test_data_z_przyszlosci_odrzucona(self):
        wynik, proc, _ = self.uruchom({"calosc": "1", "kwota": "100", "data": "2999-01-01", "m": "2026-10"})
        proc.assert_not_called()
        self.assertIn("z przyszłości", wynik.content.decode())

    def test_blad_bazy_wraca_do_panelu(self):
        wynik, _, _ = self.uruchom({"calosc": "1", "kwota": "100", "m": "2026-10"},
                                   procedura=mock.Mock(side_effect=db.BladBazy("Ta umowa jest wyłączona w planie.", 50104)))
        self.assertIn("wyłączona w planie", wynik.content.decode())
        self.assertEqual(wynik["HX-Retarget"], "#panel")


# --- Przegląd narastająco i Raty -------------------------------------------------------------

from . import views  # noqa: E402


def _budzet(**kw):
    wiersz = {"kategoria": "Dom", "kwota_limitu": D("3000"), "wydane": D("1000"), "zaplanowane_do_zaplaty": D("0"),
              "pozostalo": D("2000"), "wykonanie_proc": D("33.3"), "czy_przekroczony": 0, "wydane_ytd": D("9500"),
              "limit_ytd": D("9000"), "pozostalo_ytd": D("-500"), "wykonanie_ytd_proc": D("105.6"), "czy_przekroczony_ytd": 1}
    wiersz.update(kw)
    return wiersz


class PrzegladNarastajaco(SimpleTestCase):
    def kontekst(self, tryb):
        pary = (("v_PrzegladMiesiaca", {"przychody": D("20000"), "wydatki": D("12000"), "wynik": D("8000"), "odlozone": D("1000"),
                                        "wydatki_karta_kredytowa": D("0"), "plan_przychody": D("0"), "plan_wydatki": D("500"),
                                        "wynik_prognozowany": D("7500")}),
                ("v_PrzegladNarastajaco", {"rok": 2027, "kwartal": 1, "przychody_kw": D("60000"), "wydatki_kw": D("36000"),
                                           "wynik_kw": D("24000"), "przychody_ytd": D("60000"), "wydatki_ytd": D("36000"),
                                           "wynik_ytd": D("24000"), "odlozone_ytd": D("3000")}),
                ("v_BudzetWykonanie", [_budzet()]))
        dane = dict(pary)

        def zapytanie(sql, *parametry):
            for fragment, wartosc in pary:
                if fragment in sql:
                    return wartosc if isinstance(wartosc, list) else [wartosc]
            return []

        with mock.patch("budzet.db.zapytanie", zapytanie):
            self.assertTrue(dane)
            return views.kontekst_przeglad(date(2027, 3, 1), tryb)

    def test_kafle_narastajaco(self):
        html = render_to_string("budzet/_przeglad.html", self.kontekst("miesiac"))
        for tekst in ("Narastająco", "I kwartał i rok 2027", "Wynik kwartału", "Wynik roku od stycznia", "Wydatki od stycznia"):
            self.assertIn(tekst, html)

    def test_budzet_miesiac_pokazuje_linie_od_stycznia(self):
        html = render_to_string("budzet/_przeglad.html", self.kontekst("miesiac"))
        self.assertIn("od stycznia 9", html)
        self.assertIn("ponad limitem", html)

    def test_budzet_ytd_liczy_od_stycznia(self):
        k = self.kontekst("ytd")
        self.assertEqual(k["budzet"][0]["pokaz_wydane"], D("9500"))
        self.assertTrue(k["budzet"][0]["pokaz_przekroczony"])
        self.assertEqual(k["budzet"][0]["szerokosc"], 100)
        html = render_to_string("budzet/_przeglad.html", k)
        self.assertNotIn("ponad limitem", html)

    def test_brak_wiersza_narastajaco_nie_psuje_ekranu(self):
        with mock.patch("budzet.db.zapytanie", odpowiedzi()):
            k = views.kontekst_przeglad(date(2040, 1, 1))
        html = render_to_string("budzet/_przeglad.html", k)
        self.assertNotIn("Wynik kwartału", html)


class RatyZWykupem(SimpleTestCase):
    def kontekst(self, zbiorcza):
        termin = {"harmonogram_id": 11, "zobowiazanie_id": 5, "nazwa": "Leasing Motocykl", "typ": "LEASING", "rodzaj": "WYDATEK",
                  "grupa": "Pojazdy", "grupa_kolejnosc": 1, "osoba": "Adam", "obiekt": None, "firma": "Firma M",
                  "czy_firmowe": 1, "czy_szacunkowa": 0, "co_ile_miesiecy": 1, "termin": date(2027, 8, 15), "nr_raty": 36,
                  "liczba_rat": 36, "kwota_brutto": D("24600.00"), "kwota_netto": D("20000.00"), "kwota_vat": D("4600.00"),
                  "stawka_vat": 23, "vat_odliczenie_proc": 100, "kwota_budzetowa": D("20000.00"),
                  "status": "ZAPLACONA" if zbiorcza else "DO_ZAPLATY", "po_terminie": 0, "dni_do_terminu": 100, "pozostalo_rat": 1,
                  "czy_wykup": 1, "splata_id": 2 if zbiorcza else None, "zbiorcza": 1 if zbiorcza else 0,
                  "data_zaplaty": date(2027, 2, 10) if zbiorcza else None, "operacja_id": 77 if zbiorcza else None}
        zobowiazanie = {"zobowiazanie_id": 5, "nazwa": "Leasing Motocykl", "typ": "LEASING", "osoba": "Adam", "obiekt": None,
                        "firma": "Firma M", "czy_firmowe": 1, "rata_brutto": D("2460.00"), "kwota_netto": D("2000.00"),
                        "stawka_vat": 23, "vat_odliczenie_proc": 100, "liczba_rat": 36, "zaplacono_rat": 10, "pozostalo_rat": 26,
                        "do_splaty": D("0") if zbiorcza else D("73000.00"), "nastepny_termin": date(2027, 8, 15),
                        "ostatni_termin": date(2027, 8, 15), "wykup_netto": D("20000.00"), "wykup_data": date(2027, 8, 15),
                        "wykup_brutto": D("24600.00"), "splacona_przed_terminem": int(zbiorcza), "splata_data": None}
        pary = (("FROM rpt.v_Harmonogram", [termin]), ("FROM rpt.v_Zobowiazania", [zobowiazanie]),
                ("FROM rpt.v_Operacje", [{"operacja_id": 77, "kwota_brutto": D("73000.00")}]))
        with mock.patch("budzet.db.zapytanie", odpowiedzi(*pary)):
            return views.kontekst_raty(date(2027, 8, 1))

    def test_wykup_jako_ostatnia_rata(self):
        html = render_to_string("budzet/_raty.html", self.kontekst(False))
        self.assertIn("wykup", html)
        self.assertIn("ostatnia rata 36 z 36", html)
        self.assertIn("Zostało do spłaty łącznie", html)

    def test_spłata_przed_terminem_pokazuje_jedna_kwote_i_cofniecie(self):
        k = self.kontekst(True)
        self.assertEqual(k["grupy"][0]["pozycje"][0]["t"]["kwota_splaty"], D("73000.00"))
        html = render_to_string("budzet/_raty.html", k)
        self.assertIn("jedną płatnością", html)
        self.assertIn("Cofnąć spłatę przed terminem", html)

    def test_zapytanie_terminow_pomija_ukryte(self):
        zapytania = []

        def zapytanie(sql, *parametry):
            zapytania.append(sql)
            return []

        with mock.patch("budzet.db.zapytanie", zapytanie):
            views.kontekst_raty(date(2027, 8, 1))
        self.assertTrue(any("FROM rpt.v_Harmonogram" in q and "ukryta = 0" in q for q in zapytania))


# --- Dodaj: wydarzenie ------------------------------------------------------------------------

from . import dodaj  # noqa: E402


class DodajZWydarzeniem(SimpleTestCase):
    def test_parametr_tylko_dla_wydatku(self):
        f = dodaj._stan({"rodzaj": "WYDATEK", "kwota": "100", "kategoria_id": "3", "wydarzenie_id": "7", "zrodlo_id": "1"}, JA)
        self.assertEqual(dodaj.parametry_procedury(f, "adam")["wydarzenie_id"], 7)
        przychod = dodaj._stan({"rodzaj": "PRZYCHOD", "kwota": "100", "kategoria_id": "3", "wydarzenie_id": "7", "konto_id": "1"}, JA)
        self.assertNotIn("wydarzenie_id", dodaj.parametry_procedury(przychod, "adam"))

    def test_nieznane_wydarzenie_jest_zerowane_a_pole_widoczne(self):
        f = dodaj._stan({"rodzaj": "WYDATEK", "wydarzenie_id": "99", "data": "2028-07-05"}, JA)
        pary = (("rpt.v_Osoby", [{"osoba_id": 1, "imie": "Adam"}]),
                ("v_Wydarzenia", [{"wydarzenie_id": 3, "nazwa": "Wakacje", "typ": "WAKACJE", "data_od": date(2028, 7, 1), "data_do": date(2028, 7, 14)}]),
                ("rpt.v_ZrodlaPlatnosci", [{"zrodlo_id": 1, "nazwa": "Gotówka", "typ": "GOTOWKA", "czy_domyslne": 1}]))
        with mock.patch("budzet.db.zapytanie", odpowiedzi(*pary)):
            kontekst = dodaj._uzupelnij(f, JA, None)
            kontekst.update({"ja": JA, "p": None, "termin_karty": None})
        self.assertIsNone(kontekst["f"]["wydarzenie_id"])
        html = render_to_string("budzet/_dodaj_pola.html", kontekst)
        self.assertIn('id="wydarzenie"', html)
        self.assertIn('data-od="2028-07-01"', html)


# --- Import z inFakt (ekran administratora) ---------------------------------------------------

from django.core.exceptions import PermissionDenied  # noqa: E402

from . import infakt_ekran  # noqa: E402

FIRMA = {"firma_id": 1, "nazwa": "Firma M", "wlasciciel_osoba_id": 1}


class EkranInfakt(SimpleTestCase):
    def zadanie(self, metoda="post", dane=None):
        fabryka = RequestFactory()
        r = fabryka.post("/x/", dane or {}) if metoda == "post" else fabryka.get("/x/")
        r.user = SimpleNamespace(is_authenticated=True, username="adam")
        r.session = {}
        return r

    def uruchom(self, widok, request, ja=JA, procedura=None, *args):
        kategorie = [{"kategoria_id": 12, "nazwa": "Biuro", "kategoria_glowna": "Firma"}]
        zrodla = [{"zrodlo_id": 4, "nazwa": "Karta firmowa"}]
        konto = {"firma_id": 1, "aktywne": 0, "od_daty": date(2027, 1, 1), "domyslna_kategoria_id": None,
                 "domyslne_zrodlo_id": None, "ostatni_import": None, "ostatni_blad": None}
        with mock.patch("budzet.infakt_ekran._firma", return_value=FIRMA), \
                mock.patch("budzet.infakt_ekran._konto", return_value=konto), \
                mock.patch("budzet.db.zapytanie", odpowiedzi(("v_Kategorie", kategorie), ("v_ZrodlaPlatnosci", zrodla))), \
                mock.patch("budzet.db.procedura", procedura or mock.Mock(return_value=[])) as proc, \
                mock.patch("budzet.infakt_ekran.zalogowany", return_value=ja), \
                mock.patch("budzet.context_processors.ustawienia", return_value={"baza_testowa": False, "nazwa_budzetu": "T"}), \
                mock.patch("budzet.context_processors.zalogowany", return_value=ja):
            return widok(request, 1, *args), proc

    def test_panel_pokazuje_firme_i_polecenie_na_klucz(self):
        odp, _ = self.uruchom(infakt_ekran.panel, self.zadanie("get"))
        html = odp.content.decode()
        self.assertIn("Firma M", html)
        self.assertIn("INFAKT_KLUCZ_1", html)
        self.assertIn('value="2027-01-01"', html)
        self.assertIn("Biuro", html)

    def test_wlaczenie_przekazuje_parametry_i_odswieza_podatki(self):
        odp, proc = self.uruchom(infakt_ekran.zapisz, self.zadanie(dane={
            "aktywne": "1", "kategoria_id": "12", "zrodlo_id": "4", "od_daty": "2027-01-01"}))
        self.assertEqual(odp.status_code, 204)
        self.assertEqual(odp["HX-Redirect"], "/przeglad/podatki/")
        k = proc.call_args.kwargs
        self.assertEqual((k["firma_id"], k["aktywne"], k["kategoria_id"], k["zrodlo_id"]), (1, 1, 12, 4))
        self.assertEqual(k["od_daty"], date(2027, 1, 1))
        self.assertEqual(k["login"], "adam")

    def test_wlaczenie_bez_kategorii_wraca_do_panelu(self):
        odp, proc = self.uruchom(infakt_ekran.zapisz, self.zadanie(dane={"aktywne": "1", "od_daty": "2027-01-01"}))
        proc.assert_not_called()
        self.assertEqual(odp["HX-Retarget"], "#panel")
        self.assertIn("domyślną kategorię i kartę", odp.content.decode())

    def test_wylaczenie_nie_wymaga_kategorii(self):
        odp, proc = self.uruchom(infakt_ekran.zapisz, self.zadanie(dane={"od_daty": "2027-01-01"}))
        self.assertEqual(odp.status_code, 204)
        self.assertEqual(proc.call_args.kwargs["aktywne"], 0)

    def test_zla_data(self):
        odp, proc = self.uruchom(infakt_ekran.zapisz, self.zadanie(dane={"od_daty": "wczoraj"}))
        proc.assert_not_called()
        self.assertIn("poprawną datę", odp.content.decode())

    def test_blad_bazy_wraca_do_panelu(self):
        odp, _ = self.uruchom(infakt_ekran.zapisz, self.zadanie(dane={"aktywne": "1", "kategoria_id": "12", "zrodlo_id": "4"}),
                              procedura=mock.Mock(side_effect=db.BladBazy("Domyślna karta musi być aktywnym źródłem płatności właściciela firmy.", 50123)))
        self.assertIn("aktywnym źródłem", odp.content.decode())
        self.assertEqual(odp["HX-Retarget"], "#panel")

    def test_tylko_administrator(self):
        with self.assertRaises(PermissionDenied):
            self.uruchom(infakt_ekran.zapisz, self.zadanie(dane={}), ja=dict(JA, rola="EDYCJA"))
