// Operacje ← rpt.v_Operacje
// Fakt: każdy wydatek i przychód (bez anulowanych). kwota_budzetowa = kwota liczona do budżetu.
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_Operacje"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "operacja_id", "rodzaj", "data_operacji", "kategoria_id", "osoba_id", "obiekt_id", "kontrahent_id",
        "wydarzenie_id", "firma_id", "zrodlo_id", "konto_id", "czy_firmowe", "zrodlo_wpisu", "z_infakt",
        "opis", "kwota_brutto", "kwota_netto", "kwota_vat", "vat_odliczony", "kwota_budzetowa",
        "kwota_do_zwrotu", "kwota_wynik"
    }),
    Nazwy = Table.RenameColumns(Kolumny, {
        {"czy_firmowe", "Firmowe"}, {"zrodlo_wpisu", "Źródło wpisu"}, {"z_infakt", "Z inFakt"},
        {"opis", "Opis"}
    }),
    Typy = Table.TransformColumnTypes(Nazwy, {
        {"data_operacji", type date}, {"kwota_brutto", Currency.Type}, {"kwota_netto", Currency.Type},
        {"kwota_vat", Currency.Type}, {"vat_odliczony", Currency.Type}, {"kwota_budzetowa", Currency.Type},
        {"kwota_do_zwrotu", Currency.Type}, {"kwota_wynik", Currency.Type}
    })
in
    Typy
