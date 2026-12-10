// KartyKredytowe ← rpt.v_KartyDoSplaty
// Fakt: zakupy kartą kredytową zgrupowane po terminie spłaty, spłaty i kwota do spłaty.
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_KartyDoSplaty"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "zrodlo_id", "termin", "zakupy", "liczba_zakupow", "splacono", "do_splaty", "status", "po_terminie",
        "data_splaty"
    }),
    Nazwy = Table.RenameColumns(Kolumny, {
        {"liczba_zakupow", "Liczba zakupów"}, {"data_splaty", "Data spłaty"}
    }),
    Typy = Table.TransformColumnTypes(Nazwy, {
        {"termin", type date}, {"Data spłaty", type date}, {"zakupy", Currency.Type},
        {"splacono", Currency.Type}, {"do_splaty", Currency.Type}
    })
in
    Typy
