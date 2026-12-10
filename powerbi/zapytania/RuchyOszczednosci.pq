// RuchyOszczednosci ← rpt.v_RuchyOszczednosci
// Fakt: wpłaty, wypłaty, odsetki i korekty na kontach oszczędnościowych.
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_RuchyOszczednosci"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "ruch_id", "konto_id", "data", "typ", "kwota", "kwota_ze_znakiem", "opis"
    }),
    Nazwy = Table.RenameColumns(Kolumny, {
        {"opis", "Opis ruchu"}
    }),
    Typy = Table.TransformColumnTypes(Nazwy, {
        {"data", type date}, {"kwota", Currency.Type}, {"kwota_ze_znakiem", Currency.Type}
    })
in
    Typy
