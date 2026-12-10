// Podatki ← rpt.v_PodatkiOsobaMiesiac
// Fakt: przychód, koszty, ZUS, składka zdrowotna i zaliczki PIT per osoba i miesiąc — wykonane i z planu.
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_PodatkiOsobaMiesiac"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "rok", "miesiac", "osoba_id", "przychod_jdg_wykonane", "przychod_jdg_plan", "koszty_wykonane",
        "koszty_plan", "zus_spoleczne_wykonane", "zus_spoleczne_plan", "zasilek_brutto_wykonane",
        "zasilek_brutto_plan", "zdrowotna_zaplacona", "zdrowotna_plan", "pit_zaliczki_wykonane",
        "pit_zaliczki_plan", "wykup_wykonane", "wykup_plan"
    }),
    Nazwy = Table.RenameColumns(Kolumny, {
        {"rok", "Rok podatkowy"}
    }),
    Typy = Table.TransformColumnTypes(Nazwy, {
        {"miesiac", type date}, {"przychod_jdg_wykonane", Currency.Type}, {"przychod_jdg_plan", Currency.Type},
        {"koszty_wykonane", Currency.Type}, {"koszty_plan", Currency.Type},
        {"zus_spoleczne_wykonane", Currency.Type}, {"zus_spoleczne_plan", Currency.Type},
        {"zasilek_brutto_wykonane", Currency.Type}, {"zasilek_brutto_plan", Currency.Type},
        {"zdrowotna_zaplacona", Currency.Type}, {"zdrowotna_plan", Currency.Type},
        {"pit_zaliczki_wykonane", Currency.Type}, {"pit_zaliczki_plan", Currency.Type},
        {"wykup_wykonane", Currency.Type}, {"wykup_plan", Currency.Type}
    })
in
    Typy
