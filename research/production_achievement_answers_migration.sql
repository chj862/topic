-- Business-only migration. Apply separately from the 13 research tables.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';

DO $preflight$
BEGIN
    IF current_database() <> 'neondb' OR to_regclass('public.achievements') IS NULL THEN
        RAISE EXCEPTION 'Unexpected target or missing achievements table';
    END IF;
    IF to_regclass('public.achievement_answers') IS NOT NULL THEN
        RAISE EXCEPTION 'achievement_answers already exists; inspect its schema before proceeding';
    END IF;
END
$preflight$;

CREATE TABLE public.achievement_answers (
    achievement_id BIGINT PRIMARY KEY REFERENCES public.achievements(id) ON DELETE CASCADE,
    rule_channels TEXT NOT NULL,
    growth_note TEXT NOT NULL CHECK (length(growth_note) <= 300)
);
REVOKE ALL ON public.achievement_answers FROM PUBLIC;
COMMIT;
