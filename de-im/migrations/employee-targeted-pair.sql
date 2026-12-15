-- Install after the pinned Cumora schema, before opting in to the DE route.
BEGIN;
CREATE TABLE IF NOT EXISTS de_employee_targeted_pair (
    company_id text NOT NULL,
    employee_id text NOT NULL,
    request_id text NOT NULL,
    instance text NOT NULL,
    host text NOT NULL,
    owner_id text NOT NULL,
    actor_id text NOT NULL,
    computer_id text NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (company_id, employee_id),
    UNIQUE (company_id, request_id),
    UNIQUE (company_id, instance)
);
-- No cascading foreign keys: revocation, reassignment and lost HTTP receipts
-- must not release a consumed request, employee, or instance.
-- A NULL placement in a pre-install database cannot prove an employee was
-- never paired. Quarantine that cohort once; track subsequent changes below.
DO $$
BEGIN
    IF to_regclass('de_employee_prior_placement') IS NULL THEN
        CREATE TABLE de_employee_prior_placement (
            company_id text NOT NULL,
            employee_id text NOT NULL,
            PRIMARY KEY (company_id, employee_id)
        );
        -- Serialize the initial cohort capture with participant writes and
        -- installation of the history trigger in this same transaction.
        LOCK TABLE participants IN SHARE ROW EXCLUSIVE MODE;
        INSERT INTO de_employee_prior_placement
            SELECT company_id, id FROM participants WHERE kind = 'agent';
    END IF;
END;
$$;

CREATE OR REPLACE FUNCTION de_employee_record_prior_placement() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.kind = 'agent' AND OLD.computer_id IS NOT NULL THEN
        IF TG_OP = 'DELETE' THEN
            INSERT INTO de_employee_prior_placement VALUES (OLD.company_id, OLD.id)
                ON CONFLICT DO NOTHING;
        ELSIF (NEW.company_id, NEW.id, NEW.kind, NEW.computer_id)
                 IS DISTINCT FROM (OLD.company_id, OLD.id, OLD.kind, OLD.computer_id) THEN
            INSERT INTO de_employee_prior_placement VALUES (OLD.company_id, OLD.id)
                ON CONFLICT DO NOTHING;
        END IF;
    END IF;
    RETURN NULL;
END;
$$;
DROP TRIGGER IF EXISTS de_employee_record_prior_placement ON participants;
CREATE TRIGGER de_employee_record_prior_placement
    AFTER UPDATE OF company_id, id, kind, computer_id OR DELETE ON participants
    FOR EACH ROW EXECUTE FUNCTION de_employee_record_prior_placement();
COMMIT;
