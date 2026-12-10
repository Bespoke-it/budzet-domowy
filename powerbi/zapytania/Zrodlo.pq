// Połączenie z bazą — wspólne dla wszystkich zapytań (składanie zapytań do SQL działa dalej).
// W Power BI: prawy klik → wyłącz „Włącz ładowanie”. Logowanie: Baza danych, login rpt_reader.
let
    Polaczenie = Sql.Database(Serwer, Baza, [CreateNavigationProperties = false])
in
    Polaczenie
