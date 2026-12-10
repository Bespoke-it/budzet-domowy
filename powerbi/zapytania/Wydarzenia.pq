// Wydarzenia ← rpt.v_Wydarzenia
// Wymiar: wakacje, święta, remonty — operacja może mieć jedno wydarzenie.
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_Wydarzenia"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "wydarzenie_id", "nazwa", "typ", "data_od", "data_do", "rok", "aktywne"
    }),
    Nazwy = Table.RenameColumns(Kolumny, {
        {"nazwa", "Wydarzenie"}, {"typ", "Typ wydarzenia"}, {"data_od", "Wydarzenie od"},
        {"data_do", "Wydarzenie do"}, {"rok", "Rok wydarzenia"}, {"aktywne", "Wydarzenie aktywne"}
    })
in
    Nazwy
