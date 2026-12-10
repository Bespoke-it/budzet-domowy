"""Konto logowania do aplikacji dla użytkownika z cfg.uzytkownik.

    python manage.py dodaj_uzytkownika adam
    python manage.py dodaj_uzytkownika ewa

Login musi istnieć w bazie budżetu (06_dane_startowe.sql) — to on trafia do
procedur jako pierwszy parametr. Ponowne wywołanie zmienia hasło.
"""
import getpass

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from budzet import db


class Command(BaseCommand):
    help = "Tworzy konto logowania (albo zmienia hasło) dla loginu z cfg.uzytkownik."

    def add_arguments(self, parser):
        parser.add_argument("login")

    def handle(self, *args, **opcje):
        login = opcje["login"].strip().lower()

        try:
            osoba = db.jeden("SELECT imie, rola, zakres, uzytkownik_aktywny FROM rpt.v_Osoby WHERE login = ?", login)
        except db.BladBazy as e:
            raise CommandError(f"Nie mogę sprawdzić loginu w bazie: {e.komunikat}")
        if not osoba:
            raise CommandError(f"W bazie budżetu nie ma użytkownika „{login}” (cfg.uzytkownik).")
        if not osoba["uzytkownik_aktywny"]:
            raise CommandError(f"Użytkownik „{login}” jest w bazie nieaktywny.")

        self.stdout.write(f"{osoba['imie']} — rola {osoba['rola']}, zakres {osoba['zakres']}")

        Uzytkownik = get_user_model()
        konto = Uzytkownik.objects.filter(username=login).first() or Uzytkownik(username=login)

        while True:
            haslo = getpass.getpass("Hasło: ")
            if haslo != getpass.getpass("Powtórz hasło: "):
                self.stderr.write("Hasła się różnią.")
                continue
            try:
                validate_password(haslo, konto)
            except ValidationError as e:
                self.stderr.write(" ".join(e.messages))
                continue
            break

        konto.first_name = osoba["imie"]
        konto.set_password(haslo)
        konto.save()
        self.stdout.write(self.style.SUCCESS(f"Konto „{login}” gotowe."))
