// PojazdyKoszty ← rpt.v_PojazdyKoszty
// Fakt: koszty pojazdów i maszyn (paliwo, serwis, przeglądy, inne) — bez leasingu i rat.
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_PojazdyKoszty"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "operacja_id", "obiekt_id", "data_operacji", "kategoria_id", "osoba_id", "rola", "czy_firmowe",
        "z_infakt", "kwota_brutto", "vat_odliczony", "kwota_budzetowa"
    }),
    Dodana = Table.AddColumn(Kolumny, "Rodzaj kosztu", each if [rola] = "PALIWO" then "Paliwo" else if [rola] = "SERWIS" then "Serwis" else if [rola] = "PRZEGLAD" then "Przegląd" else "Inne", type text),
    Nazwy = Table.RenameColumns(Dodana, {
        {"czy_firmowe", "Firmowe"}, {"z_infakt", "Z inFakt"}
    }),
    Typy = Table.TransformColumnTypes(Nazwy, {
        {"data_operacji", type date}, {"kwota_brutto", Currency.Type}, {"vat_odliczony", Currency.Type},
        {"kwota_budzetowa", Currency.Type}
    })
in
    Typy
