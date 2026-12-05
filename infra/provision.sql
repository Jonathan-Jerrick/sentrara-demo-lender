-- The `lender` database and its two roles, run once by compose's provision
-- service as the Postgres superuser. Safe to repeat.
--   lender_owner  owns the tables; the migrations only
--   lender_app    the backend: reads and writes rows, nothing else
-- Neither is a superuser, creates roles or databases, or bypasses row security.

\getenv owner_pw LENDER_OWNER_DB_PASSWORD
\getenv app_pw LENDER_APP_DB_PASSWORD

SELECT format('CREATE ROLE %I', name)
FROM unnest(ARRAY['lender_owner', 'lender_app']) AS name
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = name) \gexec

ALTER ROLE lender_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :'owner_pw';
ALTER ROLE lender_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :'app_pw';

SELECT 'CREATE DATABASE lender OWNER lender_owner'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'lender') \gexec
REVOKE ALL ON DATABASE lender FROM PUBLIC;
GRANT CONNECT, CREATE, TEMPORARY ON DATABASE lender TO lender_owner;
GRANT CONNECT ON DATABASE lender TO lender_app;
\connect lender
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO lender_owner;
