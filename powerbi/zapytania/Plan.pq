// Plan ← rpt.v_Harmonogram
// Fakt: terminy stałych opłat, wpływów, rat, leasingu i kredytów (bez terminów zastąpionych po nadpłacie).
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_Harmonogram"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "harmonogram_id", "zobowiazanie_id", "termin", "rodzaj", "status", "kategoria_id", "osoba_id",
        "obiekt_id", "firma_id", "nazwa", "typ", "czy_firmowe", "czy_szacunkowa", "nr_raty", "liczba_rat",
        "czy_wykup", "po_terminie", "kwota_brutto", "kwota_netto", "kwota_budzetowa"
    }),
    Wiersze = Table.SelectRows(Kolumny, each [status] <> "ZASTAPIONA"),
    Dodana = Table.AddColumn(Wiersze, "Status terminu", each if [status] = "DO_ZAPLATY" then "Do zapłaty" else if [status] = "ZAPLACONA" then "Zapłacony" else "Pominięty", type text),
    Nazwy = Table.RenameColumns(Dodana, {
        {"nazwa", "Pozycja planu"}, {"typ", "Typ pozycji"}, {"czy_firmowe", "Firmowa"},
        {"czy_szacunkowa", "Szacunkowa"}, {"nr_raty", "Nr raty"}, {"liczba_rat", "Liczba rat"},
        {"czy_wykup", "Wykup"}
    }),
    Typy = Table.TransformColumnTypes(Nazwy, {
        {"termin", type date}, {"kwota_brutto", Currency.Type}, {"kwota_netto", Currency.Type},
        {"kwota_budzetowa", Currency.Type}
    })
in
    Typy
