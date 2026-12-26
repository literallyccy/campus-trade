-- Run as the existing database administrator against the dedicated application database.
\getenv admin_password PGPASSWORD
\getenv migrate_password POSTGRES_MIGRATE_PASSWORD
\getenv app_password POSTGRES_APP_PASSWORD

SELECT current_user NOT IN ('campus_trade_migrate', 'campus_trade_app')
       AND :'admin_password' <> :'migrate_password'
       AND :'admin_password' <> :'app_password'
       AND :'migrate_password' <> :'app_password' AS roles_are_distinct \gset
\if :roles_are_distinct
\else
DO $$ BEGIN RAISE EXCEPTION 'Database administrator, migrator and application must use distinct credentials'; END $$;
\endif

BEGIN;

SELECT format('CREATE ROLE %I', name)
FROM (VALUES ('campus_trade_migrate'), ('campus_trade_app')) AS wanted(name)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = wanted.name)
\gexec

-- Fail closed if an existing login with a reserved name was granted another role.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_auth_members
        WHERE member IN ('campus_trade_app'::regrole, 'campus_trade_migrate'::regrole)
    ) OR EXISTS (
        SELECT 1 FROM pg_database
        WHERE datdba IN ('campus_trade_app'::regrole, 'campus_trade_migrate'::regrole)
    ) THEN
        RAISE EXCEPTION 'Existing deployment roles must not inherit another role or own a database';
    END IF;
END $$;

ALTER ROLE campus_trade_migrate LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :'migrate_password';
ALTER ROLE campus_trade_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :'app_password';

SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC, campus_trade_app', current_database()) \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO campus_trade_migrate, campus_trade_app', current_database()) \gexec

REVOKE ALL ON SCHEMA public FROM PUBLIC, campus_trade_app;
GRANT USAGE, CREATE ON SCHEMA public TO campus_trade_migrate;
GRANT USAGE ON SCHEMA public TO campus_trade_app;

-- The old Compose setup created Django tables and trigger functions as the
-- bootstrap user. Move only its application-schema objects in this database.
SELECT format('ALTER %s %I.%I OWNER TO campus_trade_migrate',
              CASE c.relkind WHEN 'S' THEN 'SEQUENCE' ELSE 'TABLE' END, n.nspname, c.relname)
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND pg_get_userbyid(c.relowner) = current_user
      AND c.relkind IN ('r', 'p', 'S')
      AND NOT EXISTS (
          SELECT 1 FROM pg_depend d
          WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid AND d.deptype = 'e'
      )
ORDER BY c.relkind = 'S'
\gexec

SELECT format('ALTER ROUTINE %I.%I(%s) OWNER TO campus_trade_migrate',
              n.nspname, p.proname, pg_get_function_identity_arguments(p.oid))
FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public' AND pg_get_userbyid(p.proowner) = current_user
      AND NOT EXISTS (
          SELECT 1 FROM pg_depend d
          WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid AND d.deptype = 'e'
      )
\gexec

COMMIT;
