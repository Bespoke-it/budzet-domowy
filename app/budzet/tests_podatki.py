"""Testy rachunku podatkowego (bez bazy): skala 2026 i projekt 2027, rozliczenie wspólne, składka zdrowotna, symulacja.

    python manage.py test budzet.tests_podatki
"""
from datetime import date
from decimal import Decimal as D

from django.test import SimpleTestCase

from . import podatki

P2026 = dict(rok=2026, prog1=D("120000"), prog2=None, stawka1=D("12"), stawka2=D("32"), stawka3=None,
             kwota_zmniejszajaca=D("3600"), ulga_na_dzieci=D("1112.04"), zdrowotna_proc=D("9"), proc_kosztow_auta=D("75"),
             limit_auta_spalinowe=D("150000"), limit_auta_elektryczne=D("225000"))
P2027 = dict(P2026, rok=2027, prog1=D("130000"), prog2=D("150000"), stawka2=D("24"), stawka3=D("32"))


def osoba(osoba_id, imie, przychod=0, koszty=0, zasilek=0, zaliczki=0, plan_przychod=0, plan_koszty=0, zdrowotna=0):
    wiersz = {"osoba_id": osoba_id, "osoba": imie, "przychod_jdg_wykonane": przychod, "przychod_jdg_plan": plan_przychod,
              "koszty_wykonane": koszty, "koszty_plan": plan_koszty, "zasilek_brutto_wykonane": zasilek,
              "pit_zaliczki_wykonane": zaliczki, "zdrowotna_zaplacona": zdrowotna}
    return podatki.osoby_z_wierszy([wiersz])[0]


class PodatekSkali(SimpleTestCase):
    def test_strefa_wolna_od_podatku(self):
        self.assertEqual(podatki.podatek_skala(30000, P2026), D("0.00"))
        self.assertEqual(podatki.podatek_skala(0, P2026), D("0.00"))
        self.assertEqual(podatki.podatek_skala(-5000, P2026), D("0.00"))

    def test_pierwszy_prog_2026(self):
        # 12% × 100 000 − 3 600
        self.assertEqual(podatki.podatek_skala(100000, P2026), D("8400.00"))
        # dokładnie na progu: 12% × 120 000 − 3 600
        self.assertEqual(podatki.podatek_skala(120000, P2026), D("10800.00"))

    def test_drugi_prog_2026(self):
        # 10 800 + 32% × 30 000
        self.assertEqual(podatki.podatek_skala(150000, P2026), D("20400.00"))

    def test_trzy_stawki_2027(self):
        self.assertEqual(podatki.podatek_skala(130000, P2027), D("12000.00"))
        self.assertEqual(podatki.podatek_skala(150000, P2027), D("16800.00"))      # 12 000 + 24% × 20 000
        self.assertEqual(podatki.podatek_skala(200000, P2027), D("32800.00"))      # 16 800 + 32% × 50 000

    def test_rozliczenie_wspolne(self):
        # 2 × podatek od połowy: 2 × (12% × 100 000 − 3 600)
        self.assertEqual(podatki.podatek_wspolny(200000, P2026), D("16800.00"))
        # wspólnie korzystniej niż jedna osoba z całością
        self.assertLess(podatki.podatek_wspolny(200000, P2026), podatki.podatek_skala(200000, P2026))

    def test_gospodarstwo_osobno_a_wspolnie(self):
        self.assertEqual(podatki.podatek_gospodarstwa([200000, 0], P2026, True), D("16800.00"))
        self.assertEqual(podatki.podatek_gospodarstwa([200000, 0], P2026, False), podatki.podatek_skala(200000, P2026))

    def test_stawka_krancowa(self):
        self.assertEqual(podatki.stawka_krancowa(10000, P2026), D("0"))      # kwota zmniejszająca
        self.assertEqual(podatki.stawka_krancowa(80000, P2026), D("12"))
        self.assertEqual(podatki.stawka_krancowa(140000, P2026), D("32"))
        self.assertEqual(podatki.stawka_krancowa(140000, P2027), D("24"))


class DaneOsob(SimpleTestCase):
    def test_dochod_i_prognoza(self):
        o = osoba(1, "Adam", przychod=100000, koszty=20000, plan_przychod=50000, plan_koszty=10000)
        self.assertEqual(o["dochod_jdg_w"], D("80000"))
        self.assertEqual(o["dochod_jdg_rok"], D("120000"))
        self.assertTrue(o["ma_jdg"])

    def test_zasilek_na_skali(self):
        o = osoba(2, "Ewa", zasilek=15460.50, zaliczki=1855.26)
        self.assertEqual(o["dochod_w"], D("15460.5"))
        self.assertEqual(o["zaliczki_w"], D("1855.26"))
        self.assertFalse(o["ma_jdg"])

    def test_pit_roczny_wspolny_z_ulga(self):
        adam = osoba(1, "Adam", przychod=160000, koszty=40000, zaliczki=9000)
        ewa = osoba(2, "Ewa", zasilek=15460.50, zaliczki=1855.26)
        pit = podatki.pit_roczny([adam, ewa], P2026, True)
        # podstawa 135 460,50 → połowa 67 730,25 → 12% − 3 600 = 4 527,63 → ×2 = 9 055,26
        self.assertEqual(pit["podatek"], D("9055.26"))
        self.assertEqual(pit["ulga"], D("1112.04"))
        self.assertEqual(pit["doplata"], D("9055.26") - D("1112.04") - D("10855.26"))
        self.assertLess(pit["doplata"], 0)   # zwrot

    def test_brak_zaliczek_jdg_ostrzega(self):
        adam = osoba(1, "Adam", przychod=100000, koszty=20000)
        self.assertTrue(podatki.pit_roczny([adam], P2026, False)["brak_zaliczek_jdg"])

    def test_zdrowotna_roczna(self):
        adam = osoba(1, "Adam", przychod=100000, koszty=20000, plan_przychod=20000, zdrowotna=4455)
        z = podatki.zdrowotna_roczna(adam, P2026, 2027)
        self.assertEqual(z["nalezna"], D("9000.00"))            # 9% × 100 000
        self.assertEqual(z["roznica"], D("4545.00"))            # dopłata
        self.assertEqual(z["termin"], date(2028, 5, 20))


class PasekProgu(SimpleTestCase):
    def test_powyzej_progu_pokazuje_brakujace_koszty(self):
        adam = osoba(1, "Adam", przychod=300000, koszty=40000)
        ewa = osoba(2, "Ewa", zasilek=0)
        pasek = podatki.pasek_progu([adam, ewa], P2026, True)
        self.assertTrue(pasek["ponad_prog"])
        # połowa 130 000 jest o 10 000 nad progiem → 20 000 łącznego kosztu
        self.assertEqual(pasek["brakuje_kosztow"], D("20000.00"))

    def test_pod_progiem_pokazuje_zapas(self):
        adam = osoba(1, "Adam", przychod=150000, koszty=40000)       # dochód 110 000, próg 120 000
        pasek = podatki.pasek_progu([adam], P2026, False)
        self.assertFalse(pasek["ponad_prog"])
        self.assertEqual(pasek["zapas_dochodu"], D("10000.00"))


class Symulacja(SimpleTestCase):
    def setUp(self):
        self.adam = osoba(1, "Adam", przychod=300000, koszty=40000, zdrowotna=5000)
        self.ewa = osoba(2, "Ewa")
        self.osoby = [self.adam, self.ewa]

    def wejscie(self, **kw):
        w = {"osoba_id": 1, "rodzaj": "JEDNORAZOWY", "kwota": D("10000"), "stawka": 23, "odliczenie": 100,
             "data": date(2026, 11, 1), "liczba_rat": None, "oplata_wstepna": None, "wykup": None,
             "auto": False, "elektryczne": False, "wartosc_auta": None}
        w.update(kw)
        return w

    def test_zakup_jednorazowy_pelny_vat(self):
        w = podatki.symuluj(self.wejscie(), self.osoby, 2026, P2026, P2027, True)
        self.assertEqual(w["gotowka"], D("12300.00"))
        self.assertEqual(w["vat_odliczony"], D("2300.00"))
        self.assertEqual(w["lata"][0]["koszt"], D("10000.00"))
        self.assertEqual(w["lata"][1]["koszt"], D("0"))
        # dochód 260 000 → połowa 130 000: stawka 32% → oszczędność 3 200 + zdrowotna 900
        self.assertEqual(w["lata"][0]["pit"], D("3200.00"))
        self.assertEqual(w["lata"][0]["zdrowotna"], D("900.00"))
        self.assertEqual(w["realny_koszt"], D("12300.00") - D("2300.00") - D("4100.00"))

    def test_leasing_rozkłada_koszty_na_lata_i_pomija_wykup(self):
        w = podatki.symuluj(self.wejscie(rodzaj="LEASING", kwota=D("2000"), liczba_rat=24, wykup=D("20000"),
                                         data=date(2026, 12, 1)), self.osoby, 2026, P2026, P2027, True)
        self.assertEqual(w["lata"][0]["koszt"], D("2000.00"))            # grudzień 2026
        self.assertEqual(w["lata"][1]["koszt"], D("24000.00"))           # 12 rat w 2027
        self.assertTrue(w["uwaga_wykup"])
        self.assertEqual(w["gotowka"], D("2000") * 24 * D("1.23") + D("20000") * D("1.23"))

    def test_auto_osobowe_50_proc_vat_i_75_proc_kosztow(self):
        w = podatki.symuluj(self.wejscie(auto=True, kwota=D("10000"), wartosc_auta=D("100000")), self.osoby,
                            2026, P2026, P2027, True)
        # VAT 2 300, odliczone 50% = 1 150; koszt = (10 000 + 1 150) × 75% = 8 362,50
        self.assertEqual(w["vat_odliczony"], D("1150.00"))
        self.assertEqual(w["lata"][0]["koszt"], D("8362.50"))

    def test_limit_wartosci_auta(self):
        w = podatki.symuluj(self.wejscie(auto=True, kwota=D("10000"), wartosc_auta=D("300000")), self.osoby,
                            2026, P2026, P2027, True)
        # udział: 150 000 / 300 000 × 75% = 37,5%
        self.assertEqual(w["udzial_auta"], D("0.375"))

    def test_bledy_wejscia(self):
        self.assertIn("blad", podatki.symuluj(self.wejscie(kwota=D("0")), self.osoby, 2026, P2026, P2027, True))
        self.assertIn("blad", podatki.symuluj(self.wejscie(osoba_id=99), self.osoby, 2026, P2026, P2027, True))
        self.assertIn("blad", podatki.symuluj(self.wejscie(rodzaj="RATY", liczba_rat=None), self.osoby, 2026, P2026, P2027, True))

    def test_zmiana_progu(self):
        # dochód 130 000 → połowa 65 000... zrobimy bliżej progu: 241 000 → połowa 120 500
        m = osoba(1, "Adam", przychod=241000, koszty=0)
        w = podatki.symuluj(self.wejscie(kwota=D("2000")), [m, self.ewa], 2026, P2026, P2027, True)
        self.assertTrue(w["lata"][0]["zmienia_prog"])
