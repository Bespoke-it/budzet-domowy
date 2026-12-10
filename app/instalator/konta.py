"""Konta logowania do aplikacji (Django, plik SQLite w folderze dane) z arkusza Osoby.

Hasło z arkusza → konto dostaje to hasło. Puste hasło: nowe konto dostaje hasło wygenerowane
(pokazane raz), istniejące konto zostaje z dotychczasowym. Osoba nieaktywna → konto wyłączone.
"""
import os
import sys
from pathlib import Path

from .hasla import haslo_konta


class BladKont(Exception):
    pass


def _django():
    app = Path(__file__).resolve().parent.parent           # folder app (manage.py)
    if str(app) not in sys.path:
        sys.path.insert(0, str(app))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    try:
        import django
        django.setup()
        from django.core.management import call_command
        call_command("migrate", interactive=False, verbosity=0)
    except ImportError as e:
        raise BladKont("Brak Django — konta aplikacji zakłada instalator w Dockerze (sudo sh instaluj.sh konta) "
                       "albo po: pip install -r requirements.txt.") from e


def zaloz(osoby):
    """[(login, imię, nowe hasło albo None, co się stało)] — hasło tylko wtedy, gdy instalator je nadał."""
    _django()
    from django.conf import settings
    from django.contrib.auth import get_user_model
    from django.contrib.auth.password_validation import validate_password
    from django.core.exceptions import ValidationError

    U = get_user_model()
    plan, bledy = [], []
    for o in osoby:                      # najpierw sprawdzenie wszystkich haseł, potem zapis
        if not o.login:
            continue
        konto = U.objects.filter(username=o.login).first()
        nowe = konto is None
        konto = konto or U(username=o.login, first_name=o.imie)
        haslo, nadane = o.haslo, None
        if haslo is None and nowe:
            haslo = nadane = haslo_konta()
        if haslo is not None:
            try:
                validate_password(haslo, konto)
            except ValidationError as e:
                bledy.append(f"Osoby ({o.imie}): hasło do aplikacji odrzucone — {' '.join(e.messages)}")
        plan.append((o, konto, nowe, haslo, nadane))
    if bledy:
        raise BladKont("\n".join(bledy) + "\nPopraw hasła w arkuszu Osoby (albo zostaw puste) i uruchom: instaluj.sh konta")
    wynik = []
    for o, konto, nowe, haslo, nadane in plan:
        if haslo is not None:
            konto.set_password(haslo)
        konto.first_name = o.imie
        konto.is_active = o.aktywna
        konto.save()
        co = "nowe konto" if nowe else ("nowe hasło" if haslo is not None else "bez zmian hasła")
        if not o.aktywna:
            co += ", wyłączone (osoba nieaktywna)"
        wynik.append((o.login, o.imie, nadane, co))
    return wynik, Path(settings.DATABASES["default"]["NAME"])
