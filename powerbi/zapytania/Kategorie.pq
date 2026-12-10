// Kategorie ← rpt.v_Kategorie
// Wymiar: kategorie główne i podkategorie. Kolumnę „Kategoria główna” sortuj według „Sortowanie głównej”.
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_Kategorie"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "kategoria_id", "nazwa", "rodzaj", "kategoria_glowna", "kolejnosc_glownej", "czy_podkategoria",
        "aktywna"
    }),
    Dodana1 = Table.AddColumn(Kolumny, "Rodzaj kategorii", each if [rodzaj] = "WYDATEK" then "Wydatek" else "Przychód", type text),
    Dodana2 = Table.AddColumn(Dodana1, "Sortowanie głównej", each (if [rodzaj] = "WYDATEK" then 0 else 1000) + [kolejnosc_glownej], Int64.Type),
    Usuniete = Table.RemoveColumns(Dodana2, {"rodzaj", "kolejnosc_glownej"}),
    Nazwy = Table.RenameColumns(Usuniete, {
        {"nazwa", "Kategoria"}, {"kategoria_glowna", "Kategoria główna"},
        {"czy_podkategoria", "Czy podkategoria"}, {"aktywna", "Kategoria aktywna"}
    })
in
    Nazwy
