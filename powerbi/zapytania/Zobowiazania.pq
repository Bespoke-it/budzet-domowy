// Zobowiazania ← rpt.v_Zobowiazania
// Stan umów ratalnych, leasingu i kredytów: ile rat zostało i kwota do spłaty (stan na dziś, bez relacji z datą).
let
    Widok = Zrodlo{[Schema = "rpt", Item = "v_Zobowiazania"]}[Data],
    Kolumny = Table.SelectColumns(Widok, {
        "zobowiazanie_id", "kategoria_id", "osoba_id", "obiekt_id", "firma_id", "nazwa", "typ", "czy_firmowe",
        "rata_brutto", "liczba_rat", "zaplacono_rat", "pozostalo_rat", "do_splaty", "wykup_brutto",
        "nastepny_termin", "ostatni_termin", "splacona_przed_terminem", "aktywne"
    }),
    Wiersze = Table.SelectRows(Kolumny, each List.Contains({"RATY", "LEASING", "KREDYT"}, [typ])),
    Nazwy = Table.RenameColumns(Wiersze, {
        {"nazwa", "Umowa"}, {"typ", "Typ umowy"}, {"czy_firmowe", "Firmowa"}, {"liczba_rat", "Liczba rat"},
        {"zaplacono_rat", "Zapłacono rat"}, {"pozostalo_rat", "Pozostało rat"},
        {"nastepny_termin", "Następny termin"}, {"ostatni_termin", "Ostatni termin"},
        {"splacona_przed_terminem", "Spłacona przed terminem"}
    }),
    Typy = Table.TransformColumnTypes(Nazwy, {
        {"rata_brutto", Currency.Type}, {"do_splaty", Currency.Type}, {"wykup_brutto", Currency.Type},
        {"Następny termin", type date}, {"Ostatni termin", type date}
    })
in
    Typy
