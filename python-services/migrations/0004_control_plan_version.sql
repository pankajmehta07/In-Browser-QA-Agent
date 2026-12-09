-- Add a new action contract without reinterpreting version-one saved plans.
ALTER TABLE tests DROP CONSTRAINT tests_plan_check;
ALTER TABLE tests ADD CONSTRAINT tests_plan_check CHECK (
    plan IS NULL OR (
        jsonb_typeof(plan) = 'object'
        AND plan->'schema_version' IN ('1'::jsonb, '2'::jsonb)
        AND jsonb_typeof(plan->'steps') = 'array'
        AND plan->'steps' <> '[]'::jsonb
    ) IS TRUE
);
