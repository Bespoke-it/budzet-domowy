// LegoCeny ← rpt.v_LegoCeny
// Historia cen rynkowych zestawów.
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_LegoCeny"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "cena_id", "zestaw_id", "data", "zrodlo", "cena"
    }),
    Nazwy = Table.RenameColumns(Kolumny, {
        {"data", "Data ceny"}, {"zrodlo", "Źródło ceny"}
    }),
    Typy = Table.TransformColumnTypes(Nazwy, {
        {"Data ceny", type date}, {"cena", Currency.Type}
    })
in
    Typy
