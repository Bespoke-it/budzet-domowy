"""Skrypty struktury bazy (folder instalator/sql) i dzielenie na partie (GO).

Kolejność = kolejność wersji. Dane startowe (dawne 06 i 10) wgrywa instalator z pliku Excel
i rejestruje jako wersje 6 i 10, więc skrypty z nich nie korzystają.
"""
import re

from .konfiguracja import SKRYPTY

STRUKTURA = [          # (wersja, plik, co zawiera)
    (1, "01_baza.sql", "schematy i rejestr wersji"),
    (2, "02_slowniki.sql", "słowniki (cfg)"),
    (3, "03_finanse.sql", "konta i operacje (fin)"),
    (4, "04_plan.sql", "plan, harmonogram, limity (planowanie)"),
    (5, "05_audit.sql", "log błędów i kontrola schematu"),
    (7, "07_procedury.sql", "funkcje i procedury aplikacji"),
    (8, "08_widoki.sql", "widoki rpt.*, role"),
    (12, "12_kategorie.sql", "procedury ekranu Kategorie"),
    (14, "14_ustawienia.sql", "ustawienia budżetu w bazie"),
    (15, "15_splata_przed_terminem.sql", "spłata przed terminem, wykup leasingu, kwota do spłaty"),
    (16, "16_narastajaco_wydarzenia.sql", "przegląd narastająco, wydarzenia, widoki wykresów"),
    (17, "17_podatki_infakt.sql", "podatki, import z inFakt"),
    (18, "18_infakt_reczny.sql", "inFakt: pobieranie na żądanie, pojazdy, JPK, koszty do PIT"),
    (19, "19_kopie.sql", "kopie zapasowe: prawo BACKUP DATABASE dla zadania nocnego"),
    (20, "20_pojazdy.sql", "pojazdy: przebiegi, terminy (OC, badanie, olej), kartoteka, koszty i paliwo per pojazd"),
]

_GO = re.compile(r"^\s*GO\s*(?:--.*)?$", re.IGNORECASE)


def partie(tekst):
    """Tekst skryptu → lista partii (jak SSMS/sqlcmd: linia z samym GO kończy partię)."""
    wynik, biezaca = [], []
    for linia in tekst.splitlines():
        if _GO.match(linia):
            p = "\n".join(biezaca).strip()
            if p:
                wynik.append(p)
            biezaca = []
        else:
            biezaca.append(linia)
    p = "\n".join(biezaca).strip()
    if p:
        wynik.append(p)
    return wynik


def tekst(plik):
    sciezka = SKRYPTY / plik
    if not sciezka.is_file():
        raise FileNotFoundError(f"Brak skryptu {sciezka} — paczka niekompletna.")
    return sciezka.read_text(encoding="utf-8-sig")


def do_zastosowania(wersje_w_bazie):
    """Skrypty struktury, których wersji nie ma jeszcze w bazie (w kolejności)."""
    return [(w, p, o) for w, p, o in STRUKTURA if w not in wersje_w_bazie]
