// Nieruchomosci ← rpt.v_Nieruchomosci
// Stan na dziś: nieruchomości z ostatnią wyceną i kredytem do spłaty (bez relacji z datą).
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_Nieruchomosci"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "nieruchomosc_id", "rodzaj", "nazwa", "rodzic", "powierzchnia", "data_zakupu", "cena_zakupu",
        "wycena_kwota", "wycena_data", "wartosc", "zmiana_kwota", "zmiana_proc", "status_wyceny",
        "zobowiazanie_id", "kredyt_do_splaty", "aktywna"
    }),
    Nazwy = Table.RenameColumns(Kolumny, {
        {"rodzaj", "Rodzaj nieruchomości"}, {"nazwa", "Nieruchomość"}, {"rodzic", "Należy do"},
        {"powierzchnia", "Powierzchnia m²"}, {"data_zakupu", "Data zakupu"}, {"wycena_data", "Data wyceny"},
        {"zmiana_proc", "Zmiana wartości %"}, {"status_wyceny", "Status wyceny"}
    }),
    Typy = Table.TransformColumnTypes(Nazwy, {
        {"Data zakupu", type date}, {"Data wyceny", type date}, {"cena_zakupu", Currency.Type},
        {"wycena_kwota", Currency.Type}, {"wartosc", Currency.Type}, {"zmiana_kwota", Currency.Type},
        {"kredyt_do_splaty", Currency.Type}
    })
in
    Typy
