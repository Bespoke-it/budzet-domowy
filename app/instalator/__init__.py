"""Instalator bazy budżetu: plik danych (dane_startowe.xlsx) + instalacja.env → gotowa baza na dowolnym SQL Serverze.

    python -m instalator sprawdz      tylko sprawdzenie pliku danych (bez połączenia z serwerem)
    python -m instalator instaluj     nowa baza: struktura, dane, loginy, pliki .env, konta aplikacji
    python -m instalator sql          pliki .sql do uruchomienia w SSMS (bez połączenia z serwerem)
    python -m instalator aktualizuj   na istniejącej bazie: tylko nowe wersje skryptów
    python -m instalator konta        konta logowania do aplikacji z arkusza Osoby
    python -m instalator polacz       test połączenia i hasła sa
    python -m instalator przywroc     baza z kopii .bak (--kopia, --baza, --nadpisz, --przelacz)

Na NAS-ie wszystko to uruchamia menu: sudo sh budzet.sh (INSTRUKCJA.md). Bezpośrednio w Dockerze:
sudo sh instaluj.sh [polecenie] [opcje].
"""
