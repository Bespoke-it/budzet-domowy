// PojazdyPrzebiegi ← rpt.v_PojazdyPrzebiegMiesiac
// Fakt: kilometry (albo motogodziny) w miesiącu z różnicy stanów licznika.
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_PojazdyPrzebiegMiesiac"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "obiekt_id", "miesiac", "stan_koniec", "przejechane", "ma_odczyt"
    }),
    Nazwy = Table.RenameColumns(Kolumny, {
        {"stan_koniec", "Stan licznika"}, {"ma_odczyt", "Odczyt w miesiącu"}
    }),
    Typy = Table.TransformColumnTypes(Nazwy, {
        {"miesiac", type date}
    })
in
    Typy
