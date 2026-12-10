// Kontrahenci ← rpt.v_Kontrahenci
// Wymiar: kontrahenci.
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_Kontrahenci"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "kontrahent_id", "nazwa", "aktywny"
    }),
    Nazwy = Table.RenameColumns(Kolumny, {
        {"nazwa", "Kontrahent"}, {"aktywny", "Kontrahent aktywny"}
    })
in
    Nazwy
