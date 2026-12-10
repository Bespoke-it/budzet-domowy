/* =====================================================================
   01_baza.sql — baza danych i schematy
   Projekt: Budżet domowy (SQL Server 2017+)

   Uruchamiać jako login z prawem CREATE DATABASE (np. w SSMS albo sqlcmd).
   Skrypt jest idempotentny — ponowne uruchomienie niczego nie psuje.
   Nie zawiera żadnych danych.
   ===================================================================== */
SET NOCOUNT ON;
GO

/* --- Baza: polskie sortowanie, prosty model odzyskiwania --------------- */
IF DB_ID(N'budzet_dom') IS NULL
BEGIN
    CREATE DATABASE budzet_dom COLLATE Polish_100_CI_AS;
    ALTER DATABASE budzet_dom SET RECOVERY SIMPLE;
END;
GO

USE budzet_dom;
GO

/* --- Schematy ---------------------------------------------------------- */
IF SCHEMA_ID(N'cfg')          IS NULL EXEC(N'CREATE SCHEMA cfg          AUTHORIZATION dbo;');  -- słowniki i konfiguracja
IF SCHEMA_ID(N'fin')          IS NULL EXEC(N'CREATE SCHEMA fin          AUTHORIZATION dbo;');  -- konta, operacje, VAT
IF SCHEMA_ID(N'planowanie')   IS NULL EXEC(N'CREATE SCHEMA planowanie   AUTHORIZATION dbo;');  -- plan, harmonogram, limity
IF SCHEMA_ID(N'audit')        IS NULL EXEC(N'CREATE SCHEMA audit        AUTHORIZATION dbo;');  -- wersje schematu, błędy
IF SCHEMA_ID(N'stg')          IS NULL EXEC(N'CREATE SCHEMA stg          AUTHORIZATION dbo;');  -- import z zewnętrznych API
IF SCHEMA_ID(N'pojazd')       IS NULL EXEC(N'CREATE SCHEMA pojazd       AUTHORIZATION dbo;');  -- przebiegi, terminy, kartoteka
IF SCHEMA_ID(N'lego')         IS NULL EXEC(N'CREATE SCHEMA lego         AUTHORIZATION dbo;');  -- kolekcja i ceny rynkowe
IF SCHEMA_ID(N'nieruchomosc') IS NULL EXEC(N'CREATE SCHEMA nieruchomosc AUTHORIZATION dbo;');  -- nieruchomości i wyceny
IF SCHEMA_ID(N'naleznosc')    IS NULL EXEC(N'CREATE SCHEMA naleznosc    AUTHORIZATION dbo;');  -- wydatki do zwrotu
IF SCHEMA_ID(N'app')          IS NULL EXEC(N'CREATE SCHEMA app          AUTHORIZATION dbo;');  -- procedury dla aplikacji (API zapisu)
IF SCHEMA_ID(N'rpt')          IS NULL EXEC(N'CREATE SCHEMA rpt          AUTHORIZATION dbo;');  -- widoki dla aplikacji i Power BI
GO

/* --- Sprawdzenie ------------------------------------------------------- */
SELECT name AS schemat
FROM sys.schemas
WHERE name IN (N'cfg', N'fin', N'planowanie', N'audit', N'stg', N'pojazd', N'lego', N'nieruchomosc', N'naleznosc',
               N'app', N'rpt')
ORDER BY name;
GO
