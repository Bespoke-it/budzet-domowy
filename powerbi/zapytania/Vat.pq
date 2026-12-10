// Vat ← rpt.v_VatFirmy
// Fakt: VAT per firma i okres rozliczeniowy (miesiąc albo kwartał); okres = pierwszy dzień okresu.
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_VatFirmy"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "firma_id", "okres", "okres_do", "termin", "vat_nalezny", "vat_odliczony", "nadwyzka_z_poprzedniego",
        "do_zaplaty", "status", "data_zaplaty", "zmiana_po_zamknieciu"
    }),
    Nazwy = Table.RenameColumns(Kolumny, {
        {"okres_do", "Okres do"}, {"termin", "Termin VAT"}, {"data_zaplaty", "Data zapłaty VAT"},
        {"zmiana_po_zamknieciu", "Zmiana po zamknięciu"}
    }),
    Typy = Table.TransformColumnTypes(Nazwy, {
        {"okres", type date}, {"Okres do", type date}, {"Termin VAT", type date},
        {"Data zapłaty VAT", type date}, {"vat_nalezny", Currency.Type}, {"vat_odliczony", Currency.Type},
        {"nadwyzka_z_poprzedniego", Currency.Type}, {"do_zaplaty", Currency.Type}
    })
in
    Typy
