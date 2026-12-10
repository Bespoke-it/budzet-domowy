// Konta ← rpt.v_Konta
// Wymiar: rachunki, gotówka, konta oszczędnościowe.
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_Konta"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "konto_id", "nazwa", "typ", "bank", "wlasciciel", "firma", "aktywne"
    }),
    Nazwy = Table.RenameColumns(Kolumny, {
        {"nazwa", "Konto"}, {"typ", "Typ konta"}, {"bank", "Bank"}, {"wlasciciel", "Właściciel konta"},
        {"firma", "Firma konta"}, {"aktywne", "Konto aktywne"}
    })
in
    Nazwy
