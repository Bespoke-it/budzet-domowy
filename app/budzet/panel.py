"""Panel od dołu (#panel w base.html) — wspólne dla Stałych, Rat, Przeglądu i Oszczędności.

- formularz w panelu: odpowiedź GET trafia do #panel (hx-target="#panel"),
- zapis udany: odpowiedź podmienia #zawartosc i zamyka panel (zamknij()),
- błąd zapisu z panelu: formularz wraca do panelu z komunikatem (do_panelu()).
"""
# innerHTML: element #panel zostaje (skrypt w base.html trzyma do niego odwołanie), znika tylko treść
ZAMKNIJ = b'<div id="panel" hx-swap-oob="innerHTML"></div>'


def zamknij(odpowiedz):
    """Dokleja do odpowiedzi HTMX pusty #panel (swap out-of-band), czyli zamyka panel."""
    odpowiedz.content = odpowiedz.content + ZAMKNIJ
    return odpowiedz


def do_panelu(odpowiedz):
    """Odpowiedź (formularz z błędem) trafia do #panel zamiast do celu przycisku."""
    odpowiedz["HX-Retarget"] = "#panel"
    odpowiedz["HX-Reswap"] = "innerHTML"
    return odpowiedz


def z_panelu(request):
    return request.POST.get("z_panelu") == "1"
