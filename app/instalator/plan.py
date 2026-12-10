"""Dopasowanie planu z pliku do startu bazy.

Daty w arkuszu Plan są wpisane od dnia startu budżetu (np. czynsz 15.01.2027). Baza może jednak
zaczynać się wcześniej (baza testowa, „Start bazy”) albo plik może mieć pozycje sprzed startu.

1. Pierwsza płatność przed startem bazy → przesunięcie o pełne cykle na pierwszy termin od startu
   (raty: numer pierwszej raty odpowiednio większy). Spłacone albo zakończone przed startem — pomijane.
2. Start bazy wcześniej niż start budżetu → pozycje trwające w dniu startu budżetu (bez daty końca,
   pierwsza płatność w pierwszym cyklu od startu budżetu) cofane o pełne cykle do startu bazy
   (raty: numer odpowiednio mniejszy, nie mniej niż 1). Tak powstał Budzet_Test od 01.11.2026
   (dawne skrypty 11 i 13): czynsz 15.01.2027 → 15.11.2026, gaz co 2 mies. 15.02.2027 → 15.12.2026,
   rata nr 21 → nr 19; pozycje od czerwca, roczne i z datą końca bez zmian.
Dzień płatności zostaje z pliku (31. w lutym = ostatni dzień lutego, jak w bazie).
"""
import calendar
import datetime as dt


def _miesiac(d):
    return d.year * 12 + d.month - 1


def _data(miesiac, dzien):
    rok, m = divmod(miesiac, 12)
    return dt.date(rok, m + 1, min(dzien, calendar.monthrange(rok, m + 1)[1]))


def przesuniecie(p, start_budzetu, start_bazy):
    """Ile cykli przesunąć pozycję (ujemne = wcześniej); 0 = bez zmian."""
    m0, mb, ms = _miesiac(p.pierwsza), _miesiac(start_bazy), _miesiac(start_budzetu)
    if m0 < mb:
        return -(-(mb - m0) // p.co_ile)          # w górę: pierwszy termin >= start bazy
    if mb < ms and p.koniec is None and m0 < ms + p.co_ile:
        k = (m0 - mb) // p.co_ile
        if p.liczba_rat is not None:
            k = min(k, p.nr_pierwszej - 1)
        return -k
    return 0


def dopasuj_do_startu(dane):
    """Zmienia pozycje w dane.plan; wypełnia dane.przesuniete i dane.pominiete."""
    u = dane.ustawienia
    zostaja = []
    for p in dane.plan:
        if p.pierwsza is None:
            zostaja.append(p)
            continue
        k = przesuniecie(p, u.data_startu, u.start)
        if k == 0:
            zostaja.append(p)
            continue
        nowa = _data(_miesiac(p.pierwsza) + k * p.co_ile, p.dzien or p.pierwsza.day)
        nr = p.nr_pierwszej + k if p.liczba_rat is not None else p.nr_pierwszej
        if p.liczba_rat is not None and nr > p.liczba_rat:
            dane.pominiete.append((p, f"wszystkie raty przypadają przed startem bazy {u.start:%d.%m.%Y}"))
            continue
        if p.koniec is not None and nowa > p.koniec:
            dane.pominiete.append((p, f"kończy się przed startem bazy {u.start:%d.%m.%Y}"))
            continue
        opis = f"{p.pierwsza:%d.%m.%Y} → {nowa:%d.%m.%Y}"
        if p.liczba_rat is not None and nr != p.nr_pierwszej:
            opis += f", pierwsza rata nr {p.nr_pierwszej} → {nr}"
        p.pierwsza, p.nr_pierwszej = nowa, nr
        dane.przesuniete.append((p, opis))
        zostaja.append(p)
    dane.plan = zostaja
    return dane
