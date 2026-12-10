// Limity ← rpt.v_BudzetWykonanie
// Fakt: miesięczne limity wydatków na kategorię główną (limity całego gospodarstwa).
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_BudzetWykonanie"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "miesiac", "kategoria_id", "kwota_limitu"
    }),
    Wiersze = Table.SelectRows(Kolumny, each [kwota_limitu] <> null),
    Typy = Table.TransformColumnTypes(Wiersze, {
        {"miesiac", type date}, {"kwota_limitu", Currency.Type}
    })
in
    Typy
