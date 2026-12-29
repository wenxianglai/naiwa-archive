-- Run once as the owner of a NEW dedicated database, before Alembic.
-- Deliberately fail if either cluster role exists. Set passwords out of band.
BEGIN;
CREATE ROLE naiwa_migration LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE naiwa_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO naiwa_migration;
GRANT USAGE ON SCHEMA public TO naiwa_runtime;
COMMIT;
