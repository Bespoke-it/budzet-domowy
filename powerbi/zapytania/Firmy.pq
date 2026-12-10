// Firmy ← rpt.v_Firmy
// Wymiar: firmy (JDG) domowników.
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_Firmy"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "firma_id", "nazwa", "wlasciciel", "czy_vat", "okres_vat", "aktywna"
    }),
    Nazwy = Table.RenameColumns(Kolumny, {
        {"nazwa", "Firma"}, {"wlasciciel", "Właściciel firmy"}, {"czy_vat", "Podatnik VAT"},
        {"okres_vat", "Okres VAT"}, {"aktywna", "Firma aktywna"}
    })
in
    Nazwy
