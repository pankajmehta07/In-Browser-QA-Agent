-- Existing definitions acquire empty settings without changing past snapshots.
ALTER TABLE tests ADD COLUMN configuration JSONB NOT NULL DEFAULT '{}'::jsonb
    CHECK (jsonb_typeof(configuration) = 'object');

CREATE OR REPLACE FUNCTION prepare_test_revision() RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        NEW.revision := 1;
    ELSE
        IF NEW.instruction IS DISTINCT FROM OLD.instruction
           AND NEW.plan IS NOT DISTINCT FROM OLD.plan THEN
            NEW.plan := NULL;
        END IF;
        IF ROW(NEW.name, NEW.instruction, NEW.variant, NEW.reruns, NEW.plan, NEW.configuration)
           IS DISTINCT FROM ROW(OLD.name, OLD.instruction, OLD.variant, OLD.reruns, OLD.plan, OLD.configuration) THEN
            NEW.revision := OLD.revision + 1;
            NEW.updated_at := clock_timestamp();
        ELSE
            NEW.revision := OLD.revision;
            NEW.updated_at := OLD.updated_at;
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
