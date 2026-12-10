// Oszczednosci ← rpt.v_SaldaOszczednosciMiesiac
// Fakt: saldo każdego konta oszczędnościowego na koniec miesiąca (wartość stanu — nie sumować po czasie).
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_SaldaOszczednosciMiesiac"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "konto_id", "miesiac", "stan_na_dzien", "saldo"
    }),
    Nazwy = Table.RenameColumns(Kolumny, {
        {"stan_na_dzien", "Stan na dzień"}
    }),
    Typy = Table.TransformColumnTypes(Nazwy, {
        {"miesiac", type date}, {"Stan na dzień", type date}, {"saldo", Currency.Type}
    })
in
    Typy
