"""Hasła generowane przez instalator.

Loginy SQL: 24 znaki, wielkie i małe litery, cyfry i znaki specjalne (polityka haseł SQL Servera),
bez znaków kłopotliwych w .env, w łańcuchu ODBC i w T-SQL: ' " ` \\ $ ; { } spacja.
Konta aplikacji: 14 liter i cyfr bez mylących (0/O, 1/l/I) — do wpisania na telefonie.
"""
import secrets
import string

SPECJALNE = "-_.!@#%*+="
_SQL = string.ascii_letters + string.digits + SPECJALNE
_KONTO = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def haslo_sql(dlugosc=24):
    while True:
        h = "".join(secrets.choice(_SQL) for _ in range(dlugosc))
        if (any(c.islower() for c in h) and any(c.isupper() for c in h) and any(c.isdigit() for c in h)
                and any(c in SPECJALNE for c in h) and h[0] not in SPECJALNE):
            return h


def haslo_konta(dlugosc=14):
    while True:
        h = "".join(secrets.choice(_KONTO) for _ in range(dlugosc))
        if any(c.islower() for c in h) and any(c.isupper() for c in h) and any(c.isdigit() for c in h):
            return h
