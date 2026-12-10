// Osoby ← rpt.v_Osoby
// Wymiar: domownicy.
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_Osoby"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "osoba_id", "imie", "aktywna"
    }),
    Nazwy = Table.RenameColumns(Kolumny, {
        {"imie", "Osoba"}, {"aktywna", "Osoba aktywna"}
    })
in
    Nazwy
