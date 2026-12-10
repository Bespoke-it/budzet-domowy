// Obiekty ← rpt.v_Obiekty
// Wymiar: czego dotyczy wydatek — domy, działki, pojazdy i maszyny.
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_Obiekty"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "obiekt_id", "nazwa", "typ", "rodzaj_pojazdu", "licznik", "firma", "vat_odliczenie_proc", "aktywny"
    }),
    Nazwy = Table.RenameColumns(Kolumny, {
        {"nazwa", "Obiekt"}, {"typ", "Typ obiektu"}, {"rodzaj_pojazdu", "Rodzaj pojazdu"},
        {"licznik", "Licznik"}, {"firma", "Firma obiektu"}, {"vat_odliczenie_proc", "Odliczenie VAT %"},
        {"aktywny", "Obiekt aktywny"}
    })
in
    Nazwy
