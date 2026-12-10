// Tabela dat: pełne lata od pierwszego do ostatniego miesiąca z rpt.v_Kalendarz
// (start bazy … horyzont planu). W modelu: Oznacz jako tabelę dat → kolumna Data.
let
    Miesiace = Zrodlo{[Schema = "rpt", Item = "v_Kalendarz"]}[Data],
    Od = Date.StartOfYear(List.Min(Miesiace[miesiac])),
    Do = Date.EndOfYear(List.Max(Miesiace[miesiac])),
    Dzis = Date.From(DateTime.LocalNow()),
    Daty = List.Dates(Od, Duration.Days(Do - Od) + 1, #duration(1, 0, 0, 0)),
    Tabela = Table.FromList(Daty, Splitter.SplitByNothing(), type table [Data = date]),
    Rok = Table.AddColumn(Tabela, "Rok", each Date.Year([Data]), Int64.Type),
    KwartalNr = Table.AddColumn(Rok, "Kwartał nr", each Date.QuarterOfYear([Data]), Int64.Type),
    Kwartal = Table.AddColumn(KwartalNr, "Kwartał", each "Q" & Text.From([Kwartał nr]), type text),
    RokKwartal = Table.AddColumn(Kwartal, "Rok-Kwartał", each Text.From([Rok]) & " Q" & Text.From([Kwartał nr]), type text),
    MiesiacNr = Table.AddColumn(RokKwartal, "Miesiąc nr", each Date.Month([Data]), Int64.Type),
    Miesiac = Table.AddColumn(MiesiacNr, "Miesiąc", each Text.Proper(Date.MonthName([Data], "pl-PL")), type text),
    MiesiacSkrot = Table.AddColumn(Miesiac, "Miesiąc skrót", each Text.Start([Miesiąc], 3), type text),
    RokMiesiac = Table.AddColumn(MiesiacSkrot, "Rok-Miesiąc", each Text.From([Rok]) & "-" & Text.PadStart(Text.From([Miesiąc nr]), 2, "0"), type text),
    MiesiacRok = Table.AddColumn(RokMiesiac, "Miesiąc i rok", each [Miesiąc skrót] & " " & Text.From([Rok]), type text),
    KluczMiesiaca = Table.AddColumn(MiesiacRok, "Klucz miesiąca", each [Rok] * 100 + [Miesiąc nr], Int64.Type),
    PoczatekMiesiaca = Table.AddColumn(KluczMiesiaca, "Początek miesiąca", each Date.StartOfMonth([Data]), type date),
    DzienTygodniaNr = Table.AddColumn(PoczatekMiesiaca, "Dzień tygodnia nr", each Date.DayOfWeek([Data], Day.Monday) + 1, Int64.Type),
    DzienTygodnia = Table.AddColumn(DzienTygodniaNr, "Dzień tygodnia", each Text.Proper(Date.DayOfWeekName([Data], "pl-PL")), type text),
    Weekend = Table.AddColumn(DzienTygodnia, "Weekend", each [Dzień tygodnia nr] >= 6, type logical),
    DoDzis = Table.AddColumn(Weekend, "Do dziś", each [Data] <= Dzis, type logical),
    MiesiaceOdDzis = Table.AddColumn(DoDzis, "Miesiące od dziś", each ([Rok] - Date.Year(Dzis)) * 12 + [Miesiąc nr] - Date.Month(Dzis), Int64.Type),
    LataOdDzis = Table.AddColumn(MiesiaceOdDzis, "Lata od dziś", each [Rok] - Date.Year(Dzis), Int64.Type)
in
    LataOdDzis
