"""Błąd bazy → czytelna strona (albo fragment dla HTMX) zamiast „Server Error”."""
import logging

from django.shortcuts import render

from .db import BladBazy, BrakPolaczenia

log = logging.getLogger("budzet")


class BladBazyMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        if not isinstance(exception, BladBazy):
            return None
        kontekst = {
            "komunikat": exception.komunikat,
            "numer": exception.numer,
            "brak_polaczenia": isinstance(exception, BrakPolaczenia),
        }
        if request.headers.get("HX-Request") == "true":
            # HTMX podmienia treść tylko przy kodzie 200
            return render(request, "budzet/_blad.html", kontekst)
        status = 503 if kontekst["brak_polaczenia"] else 500
        return render(request, "budzet/blad.html", kontekst, status=status)
