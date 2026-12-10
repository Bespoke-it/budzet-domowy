// Pusta tabela na miary z pliku miary.dax. Po dodaniu miar ukryj kolumnę „Ukryj”.
let
    Miary = #table(type table [Ukryj = text], {})
in
    Miary
