// ZrodlaPlatnosci ← rpt.v_ZrodlaPlatnosci
// Wymiar: karty i gotówka — czym kto płacił.
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_ZrodlaPlatnosci"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "zrodlo_id", "nazwa", "typ", "osoba", "aktywne"
    }),
    Nazwy = Table.RenameColumns(Kolumny, {
        {"nazwa", "Źródło płatności"}, {"typ", "Typ płatności"}, {"osoba", "Posiadacz"},
        {"aktywne", "Źródło aktywne"}
    })
in
    Nazwy
