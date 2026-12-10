// Lego ← rpt.v_LegoZestawy
// Stan na dziś: kolekcja zestawów z ceną zakupu, katalogową i najnowszą ceną rynkową (wartości = cena × ilość).
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_LegoZestawy"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "zestaw_id", "numer", "nazwa", "seria", "rok_wydania", "ilosc", "czy_gratis", "cena_katalogowa",
        "cena_zakupu", "cena_rynkowa", "cena_data", "wartosc_katalogowa", "zaplacono_razem", "wartosc_rynkowa",
        "ile_zbudowanych", "ile_w_pudelku", "ile_firma"
    }),
    Nazwy = Table.RenameColumns(Kolumny, {
        {"numer", "Numer zestawu"}, {"nazwa", "Zestaw"}, {"seria", "Seria"}, {"rok_wydania", "Rok wydania"},
        {"ilosc", "Ilość"}, {"czy_gratis", "Gratis"}, {"cena_data", "Data ceny"},
        {"ile_zbudowanych", "Zbudowane"}, {"ile_w_pudelku", "W pudełku"}, {"ile_firma", "Na firmie"}
    }),
    Typy = Table.TransformColumnTypes(Nazwy, {
        {"Data ceny", type date}, {"cena_katalogowa", Currency.Type}, {"cena_zakupu", Currency.Type},
        {"cena_rynkowa", Currency.Type}, {"wartosc_katalogowa", Currency.Type},
        {"zaplacono_razem", Currency.Type}, {"wartosc_rynkowa", Currency.Type}
    })
in
    Typy
