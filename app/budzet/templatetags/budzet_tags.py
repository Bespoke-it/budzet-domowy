"""Formatowanie po polsku: kwoty 1 234,56 zł, statusy terminów."""
from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()

NBSP = " "


@register.filter
def zl(wartosc, bez_waluty=False):
    """1234.5 → „1 234,50 zł”; brak → „—”."""
    if wartosc is None or wartosc == "":
        return "—"
    try:
        d = Decimal(str(wartosc)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return wartosc
    tekst = f"{abs(d):,.2f}".replace(",", NBSP).replace(".", ",")
    znak = "−" if d < 0 else ""
    return f"{znak}{tekst}" + ("" if bez_waluty else f"{NBSP}zł")


@register.filter
def zl0(wartosc, bez_waluty=False):
    """1234.5 → „1 235 zł” (bez groszy — do progów i dużych sum)."""
    if wartosc is None or wartosc == "":
        return "—"
    try:
        d = Decimal(str(wartosc)).quantize(Decimal("1"))
    except (InvalidOperation, ValueError):
        return wartosc
    tekst = f"{abs(d):,.0f}".replace(",", NBSP)
    znak = "−" if d < 0 else ""
    return f"{znak}{tekst}" + ("" if bez_waluty else f"{NBSP}zł")


@register.filter
def modul(wartosc):
    """Wartość bezwzględna (do „zwrot” / „nadpłata” pokazywanych bez minusa)."""
    try:
        return abs(Decimal(str(wartosc)))
    except (InvalidOperation, ValueError):
        return wartosc


@register.filter
def procent(wartosc):
    if wartosc is None:
        return "—"
    return f"{Decimal(str(wartosc)):.1f}".replace(".", ",") + NBSP + "%"


STATUSY = {
    "DO_ZAPLATY": ("do zapłaty", "status-otwarty"),
    "ZAPLACONA": ("zapłacone", "status-ok"),
    "POMINIETA": ("pominięte", "status-pominiety"),
}


@register.filter
def status_nazwa(termin):
    if termin.get("rodzaj") == "PRZYCHOD" and termin.get("status") == "ZAPLACONA":
        return "otrzymane"
    if termin.get("rodzaj") == "PRZYCHOD" and termin.get("status") == "DO_ZAPLATY":
        return "oczekiwane"
    return STATUSY.get(termin.get("status"), ("", ""))[0]


@register.filter
def status_klasa(termin):
    if termin.get("status") == "DO_ZAPLATY" and termin.get("po_terminie"):
        return "status-zalegly"
    return STATUSY.get(termin.get("status"), ("", ""))[1]


@register.filter
def dni_tekst(dni):
    if dni is None:
        return ""
    if dni < 0:
        return f"{-dni} dni po terminie" if dni < -1 else "wczoraj"
    if dni == 0:
        return "dziś"
    if dni == 1:
        return "jutro"
    return f"za {dni} dni"


@register.filter
def zostalo_rat(n):
    """26 → „zostało 26 rat”, 2 → „zostały 2 raty”, 1 → „została 1 rata”."""
    n = int(n or 0)
    if n == 1:
        return "została 1 rata"
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return f"zostały {n} raty"
    return f"zostało {n} rat"


@register.filter
def odmiana(n, formy):
    """5|odmiana:"operacja,operacje,operacji" → „5 operacji”; 1 → „1 operacja”, 22 → „22 operacje”."""
    n = int(n or 0)
    jedna, kilka, wiele = formy.split(",")
    if n == 1:
        return f"1 {jedna}"
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return f"{n} {kilka}"
    return f"{n} {wiele}"


RZYMSKIE = {1: "I", 2: "II", 3: "III", 4: "IV"}


@register.filter
def kwartal(data):
    """date(2027, 7, 1) → „III kw. 2027”."""
    if not data:
        return ""
    return f"{RZYMSKIE[(data.month - 1) // 3 + 1]} kw. {data.year}"


@register.filter
def tys(wartosc):
    """84230 → „84 230” (liczby całkowite: liczniki, km, motogodziny); brak → „—”."""
    if wartosc is None or wartosc == "":
        return "—"
    try:
        n = int(Decimal(str(wartosc)).quantize(Decimal("1")))
    except (InvalidOperation, ValueError):
        return wartosc
    return f"{n:,}".replace(",", NBSP)
