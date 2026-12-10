"""Ekran Kategorie (tylko rola ADMIN): drzewo kategorii wydatków i przychodów.

- lista z rpt.v_KategorieEdycja: kategorie główne z podkategoriami, liczba operacji, pozycje planu,
- panel od dołu: nowa kategoria główna, nowa podkategoria, zmiana (nazwa, kategoria główna,
  włączona / wyłączona) → app.usp_ZapiszKategorie,
- strzałki: kolejność (także w Dodaj) → app.usp_PrzesunKategorie,
- podkategorie wydatków: rola w zakładce Pojazdy (paliwo, serwis, przegląd, pomiń)
  → app.usp_UstawRoleKategoriiPojazdu (20_pojazdy.sql; bez wersji 20 pola nie ma).
Kategorii się nie usuwa: wyłączona znika z Dodaj, operacje i historia zostają (12_kategorie.sql).
"""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from . import db
from .context_processors import zalogowany
from .dodaj import _int
from .panel import do_panelu, zamknij, z_panelu
from .views import _pokaz

RODZAJE = {"WYDATEK": "Wydatki", "PRZYCHOD": "Przychody"}
KOLUMNY = ("kategoria_id, nazwa, rodzaj, rodzic_id, kategoria_glowna, kolejnosc_glownej, kolejnosc, czy_podkategoria, "
           "aktywna, glowna_aktywna, operacji, ostatnio, pozycji_planu, pozycje_planu")
ROLE_POJAZDU = (   # (wartość, etykieta, co robi)
    ("", "Zwykła", "Liczy się do kosztów pojazdu, gdy w wydatku wybrano pojazd."),
    ("PALIWO", "Paliwo", "Tankowania i ładowanie: kafelek „Paliwo od stycznia” i przycisk „+ Tankowanie” na karcie pojazdu."),
    ("SERWIS", "Serwis", "Domyślna kategoria kosztu wpisu w kartotece. Tylko jedna — przejmie tę rolę od obecnej."),
    ("PRZEGLAD", "Przegląd", "Kategoria kosztu badania technicznego w kartotece. Tylko jedna — przejmie tę rolę od obecnej."),
    ("POMIN", "Pomiń", "Nie liczy się do kosztów pojazdu, np. leasing (raty widać w Stałych)."),
)
NAZWY_ROL = {w: n.lower() for w, n, _ in ROLE_POJAZDU if w}


def tylko_admin(widok):
    @wraps(widok)
    def sprawdz(request, *args, **kwargs):
        if (zalogowany(request) or {}).get("rola") != "ADMIN":
            raise PermissionDenied("Kategorie zmienia tylko administrator.")
        return widok(request, *args, **kwargs)
    return login_required(sprawdz)


def _rodzaj(tekst):
    return tekst if tekst in RODZAJE else "WYDATEK"


def _kategoria(kategoria_id):
    k = db.jeden(f"SELECT {KOLUMNY} FROM rpt.v_KategorieEdycja WHERE kategoria_id = ?", kategoria_id)
    if not k:
        raise Http404("Nie ma takiej kategorii.")
    return k


def role_pojazdow():
    """{kategoria_id: rola} z rpt.v_PojazdyKategorie; None, gdy baza nie ma jeszcze wersji 20."""
    try:
        return {w["kategoria_id"]: w["rola"] for w in db.zapytanie(
            "SELECT kategoria_id, rola FROM rpt.v_PojazdyKategorie WHERE rola IS NOT NULL")}
    except db.BrakPolaczenia:
        raise
    except db.BladBazy:
        return None


def _drzewo(rodzaj):
    """Kategorie główne w kolejności, każda z listą podkategorii; znaczniki pierwsza/ostatnia dla strzałek."""
    wiersze = db.zapytanie(
        f"SELECT {KOLUMNY} FROM rpt.v_KategorieEdycja WHERE rodzaj = ? "
        "ORDER BY kolejnosc_glownej, kategoria_glowna, czy_podkategoria, kolejnosc, nazwa", rodzaj)
    role = (role_pojazdow() or {}) if rodzaj == "WYDATEK" else {}
    glowne = [dict(w, pod=[]) for w in wiersze if not w["czy_podkategoria"]]
    po_id = {g["kategoria_id"]: g for g in glowne}
    for w in wiersze:
        if w["czy_podkategoria"] and w["rodzic_id"] in po_id:
            po_id[w["rodzic_id"]]["pod"].append(dict(w, rola_pojazdu=NAZWY_ROL.get(role.get(w["kategoria_id"]))))
    for lista in [glowne] + [g["pod"] for g in glowne]:
        for i, w in enumerate(lista):
            w["pierwsza"], w["ostatnia"] = i == 0, i == len(lista) - 1
    return glowne


def kontekst(rodzaj, komunikat=None, blad=None, wyroznij=None):
    glowne = _drzewo(rodzaj)
    podkategorie = [p for g in glowne for p in g["pod"]]
    return {
        "aktywna": None, "rodzaj": rodzaj, "rodzaje": list(RODZAJE.items()), "glowne": glowne,
        "podkategorii": len(podkategorie),
        "wylaczonych": sum(1 for p in podkategorie if not p["aktywna"]) + sum(1 for g in glowne if not g["aktywna"]),
        "komunikat": komunikat, "blad": blad, "wyroznij": wyroznij,
    }


def _lista(request, rodzaj, **kw):
    return render(request, "budzet/_kategorie.html", kontekst(rodzaj, **kw))


@tylko_admin
@require_GET
def strona(request):
    return _pokaz(request, "budzet/kategorie.html", kontekst(_rodzaj(request.GET.get("rodzaj"))), "budzet/_kategorie.html")


# --- panel: nowa / zmiana ----------------------------------------------------------

def _panel(request, *, kategoria=None, rodzaj="WYDATEK", rodzic_id=None, blad=None):
    """Panel od dołu. Po błędzie wraca z tym, co wpisano (request.POST z z_panelu=1)."""
    wpisane = request.POST if z_panelu(request) else {}
    if kategoria:
        rodzaj, czy_pod = kategoria["rodzaj"], bool(kategoria["czy_podkategoria"])
    else:
        czy_pod = rodzic_id is not None or wpisane.get("tryb") == "pod"
    glowne = db.zapytanie(
        "SELECT kategoria_id, nazwa, aktywna FROM rpt.v_KategorieEdycja "
        "WHERE rodzaj = ? AND czy_podkategoria = 0 ORDER BY kolejnosc, nazwa", rodzaj) if czy_pod else []
    wybrana = _int(wpisane.get("rodzic_id")) or rodzic_id or (kategoria["rodzic_id"] if kategoria else None)
    role = role_pojazdow() if czy_pod and rodzaj == "WYDATEK" else None
    if role is not None:
        rola = wpisane.get("rola_pojazdu") if wpisane else role.get(kategoria["kategoria_id"]) if kategoria else ""
        rola = rola if rola in NAZWY_ROL else ""
    odpowiedz = render(request, "budzet/_panel_kategoria.html", {
        "k": kategoria, "rodzaj": rodzaj, "rodzaj_nazwa": RODZAJE[rodzaj], "czy_pod": czy_pod,
        "glowne": glowne, "rodzic_id": wybrana, "blad": blad,
        "role_pojazdu": ROLE_POJAZDU if role is not None else (), "rola_pojazdu": rola if role is not None else "",
        "nazwa": wpisane.get("nazwa", kategoria["nazwa"] if kategoria else ""),
        "aktywna": (wpisane.get("aktywna") == "1") if wpisane else (kategoria["aktywna"] if kategoria else True),
    })
    return do_panelu(odpowiedz) if blad else odpowiedz


@tylko_admin
@require_GET
def nowa(request):
    """?rodzaj=… — nowa kategoria główna; ?rodzic=… — nowa podkategoria w tej głównej."""
    rodzic_id = _int(request.GET.get("rodzic"))
    if rodzic_id:
        g = _kategoria(rodzic_id)
        if g["czy_podkategoria"]:
            raise Http404("Podkategorię dodaje się do kategorii głównej.")
        return _panel(request, rodzaj=g["rodzaj"], rodzic_id=rodzic_id)
    return _panel(request, rodzaj=_rodzaj(request.GET.get("rodzaj")))


@tylko_admin
@require_GET
def edycja(request, kategoria_id):
    return _panel(request, kategoria=_kategoria(kategoria_id))


def _opis_zmiany(stara, w):
    """Komunikat po zapisie, np. „Kategoria „prąd”: przeniesiona do „Dom”, wyłączona.”"""
    if not stara:
        if w.get("rodzic_id"):
            return f"Dodano podkategorię „{w['nazwa']}” w „{w['kategoria_glowna']}”."
        return f"Dodano kategorię główną „{w['nazwa']}” — dodaj do niej podkategorie."
    zmiany = []
    if w["nazwa"] != stara["nazwa"]:
        zmiany.append(f"nowa nazwa (było „{stara['nazwa']}”)")
    if stara["czy_podkategoria"] and w.get("rodzic_id") != stara["rodzic_id"]:
        zmiany.append(f"przeniesiona do „{w['kategoria_glowna']}”")
    if bool(w["aktywna"]) != bool(stara["aktywna"]):
        if w["aktywna"]:
            zmiany.append("włączona" + (" razem z kategorią główną" if stara["czy_podkategoria"] and stara["glowna_aktywna"] is False else ""))
        else:
            zmiany.append("wyłączona" + ("" if stara["czy_podkategoria"] else " razem z podkategoriami"))
    if not zmiany:
        return "Bez zmian."
    return f"„{w['nazwa']}”: " + ", ".join(zmiany) + "."


@tylko_admin
@require_POST
def zapisz(request):
    p = request.POST
    kategoria_id = _int(p.get("kategoria_id"))
    stara = _kategoria(kategoria_id) if kategoria_id else None
    rodzaj = stara["rodzaj"] if stara else _rodzaj(p.get("rodzaj"))
    rodzic_id = _int(p.get("rodzic_id"))
    nazwa = " ".join((p.get("nazwa") or "").split())

    def blad(tekst):
        return _panel(request, kategoria=stara, rodzaj=rodzaj, rodzic_id=rodzic_id if p.get("tryb") == "pod" else None,
                      blad=tekst)

    if not nazwa:
        return blad("Podaj nazwę kategorii.")
    if len(nazwa) > 100:
        return blad("Nazwa może mieć najwyżej 100 znaków.")
    rola = p.get("rola_pojazdu")      # jest tylko przy podkategoriach wydatków (baza z wersją 20)
    if rola not in (None, "", *NAZWY_ROL):
        return blad("Nieznana rola w zakładce Pojazdy.")
    parametry = {"nazwa": nazwa}
    if stara:
        parametry["kategoria_id"] = kategoria_id
        parametry["aktywna"] = 1 if p.get("aktywna") == "1" else 0
        if stara["czy_podkategoria"] and rodzic_id:
            parametry["rodzic_id"] = rodzic_id
    elif p.get("tryb") == "pod":
        if not rodzic_id:
            return blad("Wybierz kategorię główną.")
        parametry["rodzic_id"] = rodzic_id
    else:
        parametry["rodzaj"] = rodzaj

    try:
        wynik = db.procedura("app.usp_ZapiszKategorie", login=request.user.username, **parametry)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        return blad(e.komunikat)
    w = wynik[0] if wynik else {"kategoria_id": kategoria_id, "nazwa": nazwa, "rodzic_id": rodzic_id, "aktywna": 1,
                                 "kategoria_glowna": None}
    komunikat, blad_roli = _opis_zmiany(stara, w), None
    if rola is not None and rodzaj == "WYDATEK" and w.get("kategoria_id"):
        try:
            komunikat = _zmien_role(request, w, rola, komunikat)
        except db.BrakPolaczenia:
            raise
        except db.BladBazy as e:
            blad_roli = f"Kategoria zapisana, ale rola w zakładce Pojazdy nie: {e.komunikat}"
    return zamknij(_lista(request, rodzaj, komunikat=komunikat, blad=blad_roli, wyroznij=w.get("kategoria_id")))


def _zmien_role(request, w, rola, komunikat):
    """Rola w zakładce Pojazdy po zapisie kategorii — tylko gdy się zmieniła. Zwraca komunikat z dopiskiem."""
    obecna = (role_pojazdow() or {}).get(w["kategoria_id"]) or ""
    if rola == obecna:
        return komunikat
    wynik = db.procedura("app.usp_UstawRoleKategoriiPojazdu", login=request.user.username,
                         kategoria_id=w["kategoria_id"], rola=rola or None)
    poprzednia = (wynik[0] if wynik else {}).get("poprzednia")
    opis = (f"w zakładce Pojazdy — {NAZWY_ROL[rola]}" if rola else "w zakładce Pojazdy — zwykła (bez roli)")
    if poprzednia:
        opis += f" (przejęła od „{poprzednia}”)"
    if komunikat == "Bez zmian.":
        return f"„{w['nazwa']}”: {opis}."
    return f"{komunikat[:-1]}; {opis}."


@tylko_admin
@require_POST
def przesun(request, kategoria_id):
    k = _kategoria(kategoria_id)
    kierunek = -1 if request.POST.get("kierunek") == "-1" else 1
    try:
        db.procedura("app.usp_PrzesunKategorie", login=request.user.username, kategoria_id=kategoria_id, kierunek=kierunek)
    except db.BrakPolaczenia:
        raise
    except db.BladBazy as e:
        return _lista(request, k["rodzaj"], blad=e.komunikat)
    return _lista(request, k["rodzaj"], wyroznij=kategoria_id)
