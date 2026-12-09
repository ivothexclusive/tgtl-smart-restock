-- Give the web app's system-assigned managed identity least-privilege access.
-- Run AFTER the web app exists, signed in as the Microsoft Entra admin of the SQL server.
-- Replace tgtl-restock-app with your web app name (the identity has the same name).

CREATE USER [tgtl-restock-app] FROM EXTERNAL PROVIDER;
ALTER ROLE db_datareader ADD MEMBER [tgtl-restock-app];
ALTER ROLE db_datawriter ADD MEMBER [tgtl-restock-app];
-- No db_owner and no DDL rights: the app can read and write rows, not change tables.
