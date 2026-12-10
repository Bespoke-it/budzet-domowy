// NieruchomosciWyceny ← rpt.v_NieruchomosciWyceny
// Historia wycen nieruchomości.
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_NieruchomosciWyceny"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "wycena_id", "nieruchomosc_id", "data", "kwota", "zmiana", "zrodlo"
    }),
    Nazwy = Table.RenameColumns(Kolumny, {
        {"data", "Data wyceny"}, {"zrodlo", "Źródło wyceny"}
    }),
    Typy = Table.TransformColumnTypes(Nazwy, {
        {"Data wyceny", type date}, {"kwota", Currency.Type}, {"zmiana", Currency.Type}
    })
in
    Typy
