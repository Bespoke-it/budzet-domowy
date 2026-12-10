"""Szybki test połączenia z bazą budżetu:  python manage.py sprawdz_baze"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from budzet import db


class Command(BaseCommand):
    help = "Sprawdza połączenie z SQL Serverem i dostęp do widoków rpt.*"

    def handle(self, *args, **opcje):
        c = settings.BUDZET_DB
        self.stdout.write(f"Łączę z {c['HOST']}:{c['PORT']}, baza {c['NAME']}, login {c['USER']}…")
        try:
            p = db.jeden("SELECT DB_NAME() AS baza, SUSER_SNAME() AS login_sql, app.fn_Dzis() AS dzis")
            n = db.jeden("SELECT (SELECT COUNT(*) FROM rpt.v_Zobowiazania) AS pozycje, "
                         "       (SELECT COUNT(*) FROM rpt.v_Harmonogram) AS terminy, "
                         "       (SELECT COUNT(*) FROM rpt.v_Osoby WHERE login IS NOT NULL) AS uzytkownicy")
        except db.BladBazy as e:
            raise CommandError(e.komunikat)
        self.stdout.write(self.style.SUCCESS(
            f"OK: baza {p['baza']}, login {p['login_sql']}, dziś {p['dzis']:%d.%m.%Y}"))
        self.stdout.write(f"Pozycje planu: {n['pozycje']}, terminy: {n['terminy']}, użytkownicy: {n['uzytkownicy']}")
