// Naleznosci ← rpt.v_Naleznosci
// Stan na dziś: wydatki, które ktoś odda, i ile jeszcze zostało do odzyskania.
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_Naleznosci"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "operacja_id", "osoba_id", "dluznik", "data_operacji", "kategoria", "kwota_brutto", "kwota_do_zwrotu",
        "oddano", "pozostalo", "status", "dni_od_zakupu"
    }),
    Nazwy = Table.RenameColumns(Kolumny, {
        {"dluznik", "Kto oddaje"}, {"data_operacji", "Data zakupu"}, {"kategoria", "Kategoria wydatku"},
        {"status", "Status należności"}, {"dni_od_zakupu", "Dni od zakupu"}
    }),
    Typy = Table.TransformColumnTypes(Nazwy, {
        {"Data zakupu", type date}, {"kwota_brutto", Currency.Type}, {"kwota_do_zwrotu", Currency.Type},
        {"oddano", Currency.Type}, {"pozostalo", Currency.Type}
    })
in
    Typy
