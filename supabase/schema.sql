CREATE TABLE public.garages (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    slug text NOT NULL UNIQUE,
    name text NOT NULL
);

INSERT INTO public.garages (slug, name)
VALUES ('garage-workshop', 'Garage Workshop')
ON CONFLICT (slug) DO NOTHING;

CREATE TABLE public.garage_members (
    garage_id uuid NOT NULL REFERENCES public.garages(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    role text NOT NULL DEFAULT 'member' CHECK (role IN ('owner', 'member')),
    PRIMARY KEY (garage_id, user_id)
);

CREATE TABLE public.vehicles (
    garage_id uuid NOT NULL REFERENCES public.garages(id) ON DELETE CASCADE,
    id text NOT NULL,
    model text NOT NULL,
    identifier text NOT NULL,
    vin text NOT NULL DEFAULT '',
    sort_order integer NOT NULL DEFAULT 0,
    PRIMARY KEY (garage_id, id),
    CHECK (btrim(model) <> ''),
    CHECK (btrim(identifier) <> '')
);

CREATE UNIQUE INDEX vehicles_identifier_unique
ON public.vehicles (
    garage_id,
    upper(regexp_replace(btrim(identifier), '[[:space:]-]+', '', 'g'))
);

CREATE TABLE public.cases (
    garage_id uuid NOT NULL REFERENCES public.garages(id) ON DELETE CASCADE,
    id text NOT NULL,
    number bigint NOT NULL,
    vehicle_id text NOT NULL,
    mileage numeric NOT NULL DEFAULT 0,
    entry_date text NOT NULL DEFAULT '',
    complaint text NOT NULL DEFAULT '',
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    delivery_date text NOT NULL DEFAULT '',
    notes text NOT NULL DEFAULT '',
    cause text NOT NULL DEFAULT '',
    solution text NOT NULL DEFAULT '',
    sort_order integer NOT NULL DEFAULT 0,
    PRIMARY KEY (garage_id, id),
    UNIQUE (garage_id, number),
    FOREIGN KEY (garage_id, vehicle_id)
        REFERENCES public.vehicles (garage_id, id) ON DELETE CASCADE
);

CREATE TABLE public.diagnosis_tasks (
    garage_id uuid NOT NULL,
    case_id text NOT NULL,
    id text NOT NULL,
    id_is_number boolean NOT NULL DEFAULT false,
    name text NOT NULL,
    result text NOT NULL DEFAULT '',
    done boolean NOT NULL DEFAULT false,
    completed_at text NOT NULL DEFAULT '',
    sort_order integer NOT NULL DEFAULT 0,
    PRIMARY KEY (garage_id, case_id, id),
    CHECK (btrim(name) <> ''),
    FOREIGN KEY (garage_id, case_id)
        REFERENCES public.cases (garage_id, id) ON DELETE CASCADE
);

CREATE TABLE public.fault_codes (
    garage_id uuid NOT NULL,
    case_id text NOT NULL,
    sort_order integer NOT NULL,
    code text NOT NULL,
    PRIMARY KEY (garage_id, case_id, sort_order),
    CHECK (btrim(code) <> ''),
    FOREIGN KEY (garage_id, case_id)
        REFERENCES public.cases (garage_id, id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX fault_codes_unique_per_case
ON public.fault_codes (garage_id, case_id, lower(code));

CREATE TABLE public.garage_sync_state (
    garage_id uuid PRIMARY KEY REFERENCES public.garages(id) ON DELETE CASCADE,
    revision bigint NOT NULL DEFAULT 0 CHECK (revision >= 0),
    updated_at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO public.garage_sync_state (garage_id)
SELECT id FROM public.garages WHERE slug = 'garage-workshop'
ON CONFLICT (garage_id) DO NOTHING;

CREATE OR REPLACE FUNCTION public.is_garage_member(p_garage_id uuid)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.garage_members AS member
        WHERE member.garage_id = p_garage_id
          AND member.user_id = auth.uid()
    );
$$;

CREATE OR REPLACE FUNCTION public.get_garage_snapshot(p_garage_id uuid)
RETURNS jsonb
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    current_revision bigint;
BEGIN
    IF NOT public.is_garage_member(p_garage_id) THEN
        RAISE EXCEPTION 'Not authorized for this garage.' USING ERRCODE = '42501';
    END IF;

    SELECT state.revision
    INTO current_revision
    FROM public.garage_sync_state AS state
    WHERE state.garage_id = p_garage_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Garage sync state is missing.';
    END IF;

    RETURN jsonb_build_object(
        'revision', current_revision,
        'data', jsonb_build_object(
            'vehicles', COALESCE((
                SELECT jsonb_agg(jsonb_build_object(
                    'id', vehicle.id,
                    'model', vehicle.model,
                    'identifier', vehicle.identifier,
                    'vin', vehicle.vin
                ) ORDER BY vehicle.sort_order)
                FROM public.vehicles AS vehicle
                WHERE vehicle.garage_id = p_garage_id
            ), '[]'::jsonb),
            'cases', COALESCE((
                SELECT jsonb_agg(jsonb_build_object(
                    'id', garage_case.id,
                    'number', garage_case.number,
                    'vehicleId', garage_case.vehicle_id,
                    'mileage', garage_case.mileage,
                    'entryDate', garage_case.entry_date,
                    'complaint', garage_case.complaint,
                    'status', garage_case.status,
                    'deliveryDate', garage_case.delivery_date,
                    'notes', garage_case.notes,
                    'cause', garage_case.cause,
                    'solution', garage_case.solution,
                    'faultCodes', COALESCE((
                        SELECT jsonb_agg(fault.code ORDER BY fault.sort_order)
                        FROM public.fault_codes AS fault
                        WHERE fault.garage_id = garage_case.garage_id
                          AND fault.case_id = garage_case.id
                    ), '[]'::jsonb),
                    'tasks', COALESCE((
                        SELECT jsonb_agg(jsonb_build_object(
                            'id', CASE
                                WHEN task.id_is_number THEN to_jsonb(task.id::numeric)
                                ELSE to_jsonb(task.id)
                            END,
                            'name', task.name,
                            'result', task.result,
                            'done', task.done,
                            'completedAt', task.completed_at
                        ) ORDER BY task.sort_order)
                        FROM public.diagnosis_tasks AS task
                        WHERE task.garage_id = garage_case.garage_id
                          AND task.case_id = garage_case.id
                    ), '[]'::jsonb)
                ) ORDER BY garage_case.sort_order)
                FROM public.cases AS garage_case
                WHERE garage_case.garage_id = p_garage_id
            ), '[]'::jsonb)
        )
    );
END;
$$;

CREATE OR REPLACE FUNCTION public.apply_garage_snapshot(
    p_garage_id uuid,
    p_snapshot jsonb,
    p_expected_revision bigint
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    current_revision bigint;
    next_revision bigint;
BEGIN
    IF NOT public.is_garage_member(p_garage_id) THEN
        RAISE EXCEPTION 'Not authorized for this garage.' USING ERRCODE = '42501';
    END IF;
    IF jsonb_typeof(p_snapshot) IS DISTINCT FROM 'object'
       OR jsonb_typeof(p_snapshot -> 'vehicles') IS DISTINCT FROM 'array'
       OR jsonb_typeof(p_snapshot -> 'cases') IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION 'Garage data must contain vehicle and case arrays.';
    END IF;

    SELECT state.revision
    INTO current_revision
    FROM public.garage_sync_state AS state
    WHERE state.garage_id = p_garage_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Garage sync state is missing.';
    END IF;
    IF current_revision <> p_expected_revision THEN
        RETURN jsonb_build_object('ok', false, 'revision', current_revision);
    END IF;

    IF EXISTS (
        SELECT 1
        FROM jsonb_array_elements(p_snapshot -> 'vehicles') AS item(value)
        WHERE jsonb_typeof(item.value) IS DISTINCT FROM 'object'
           OR NULLIF(btrim(item.value ->> 'id'), '') IS NULL
           OR NULLIF(btrim(item.value ->> 'model'), '') IS NULL
           OR NULLIF(btrim(item.value ->> 'identifier'), '') IS NULL
    ) OR EXISTS (
        SELECT 1
        FROM jsonb_array_elements(p_snapshot -> 'cases') AS item(value)
        WHERE jsonb_typeof(item.value) IS DISTINCT FROM 'object'
           OR NULLIF(btrim(item.value ->> 'id'), '') IS NULL
           OR NULLIF(item.value ->> 'number', '') IS NULL
           OR NULLIF(btrim(item.value ->> 'vehicleId'), '') IS NULL
           OR jsonb_typeof(COALESCE(item.value -> 'tasks', '[]'::jsonb)) IS DISTINCT FROM 'array'
           OR jsonb_typeof(COALESCE(item.value -> 'faultCodes', '[]'::jsonb)) IS DISTINCT FROM 'array'
    ) THEN
        RAISE EXCEPTION 'Garage data contains invalid vehicles or cases.';
    END IF;

    DELETE FROM public.cases WHERE garage_id = p_garage_id;
    DELETE FROM public.vehicles WHERE garage_id = p_garage_id;

    INSERT INTO public.vehicles (garage_id, id, model, identifier, vin, sort_order)
    SELECT
        p_garage_id,
        item.value ->> 'id',
        item.value ->> 'model',
        item.value ->> 'identifier',
        COALESCE(item.value ->> 'vin', ''),
        (item.ordinality - 1)::integer
    FROM jsonb_array_elements(p_snapshot -> 'vehicles')
        WITH ORDINALITY AS item(value, ordinality);

    INSERT INTO public.cases (
        garage_id, id, number, vehicle_id, mileage, entry_date, complaint, status,
        delivery_date, notes, cause, solution, sort_order
    )
    SELECT
        p_garage_id,
        item.value ->> 'id',
        (item.value ->> 'number')::bigint,
        item.value ->> 'vehicleId',
        COALESCE((item.value ->> 'mileage')::numeric, 0),
        COALESCE(item.value ->> 'entryDate', ''),
        COALESCE(item.value ->> 'complaint', ''),
        COALESCE(item.value ->> 'status', 'open'),
        COALESCE(item.value ->> 'deliveryDate', ''),
        COALESCE(item.value ->> 'notes', ''),
        COALESCE(item.value ->> 'cause', ''),
        COALESCE(item.value ->> 'solution', ''),
        (item.ordinality - 1)::integer
    FROM jsonb_array_elements(p_snapshot -> 'cases')
        WITH ORDINALITY AS item(value, ordinality);

    INSERT INTO public.fault_codes (garage_id, case_id, sort_order, code)
    SELECT
        p_garage_id,
        garage_case.value ->> 'id',
        (fault.ordinality - 1)::integer,
        btrim(fault.value)
    FROM jsonb_array_elements(p_snapshot -> 'cases') AS garage_case(value)
    CROSS JOIN LATERAL jsonb_array_elements_text(
        COALESCE(garage_case.value -> 'faultCodes', '[]'::jsonb)
    ) WITH ORDINALITY AS fault(value, ordinality);

    INSERT INTO public.diagnosis_tasks (
        garage_id, case_id, id, id_is_number, name, result, done, completed_at, sort_order
    )
    SELECT
        p_garage_id,
        garage_case.value ->> 'id',
        task.value ->> 'id',
        jsonb_typeof(task.value -> 'id') = 'number',
        task.value ->> 'name',
        COALESCE(task.value ->> 'result', ''),
        COALESCE((task.value ->> 'done')::boolean, false),
        COALESCE(task.value ->> 'completedAt', ''),
        (task.ordinality - 1)::integer
    FROM jsonb_array_elements(p_snapshot -> 'cases') AS garage_case(value)
    CROSS JOIN LATERAL jsonb_array_elements(
        COALESCE(garage_case.value -> 'tasks', '[]'::jsonb)
    ) WITH ORDINALITY AS task(value, ordinality);

    UPDATE public.garage_sync_state AS state
    SET revision = state.revision + 1,
        updated_at = now()
    WHERE state.garage_id = p_garage_id
    RETURNING state.revision INTO next_revision;

    RETURN jsonb_build_object('ok', true, 'revision', next_revision);
END;
$$;

ALTER TABLE public.garages ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.garage_members ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.vehicles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.cases ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.diagnosis_tasks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.fault_codes ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.garage_sync_state ENABLE ROW LEVEL SECURITY;

CREATE POLICY garage_members_read_garage
ON public.garages FOR SELECT TO authenticated
USING (public.is_garage_member(id));

CREATE POLICY garage_members_read_memberships
ON public.garage_members FOR SELECT TO authenticated
USING (user_id = (SELECT auth.uid()) OR public.is_garage_member(garage_id));

CREATE POLICY garage_members_read_vehicles
ON public.vehicles FOR SELECT TO authenticated
USING (public.is_garage_member(garage_id));

CREATE POLICY garage_members_read_cases
ON public.cases FOR SELECT TO authenticated
USING (public.is_garage_member(garage_id));

CREATE POLICY garage_members_read_tasks
ON public.diagnosis_tasks FOR SELECT TO authenticated
USING (public.is_garage_member(garage_id));

CREATE POLICY garage_members_read_fault_codes
ON public.fault_codes FOR SELECT TO authenticated
USING (public.is_garage_member(garage_id));

CREATE POLICY garage_members_read_sync_state
ON public.garage_sync_state FOR SELECT TO authenticated
USING (public.is_garage_member(garage_id));

REVOKE ALL ON public.garages, public.garage_members, public.vehicles,
    public.cases, public.diagnosis_tasks, public.fault_codes,
    public.garage_sync_state FROM anon, authenticated;
GRANT SELECT ON public.garages, public.garage_members, public.vehicles,
    public.cases, public.diagnosis_tasks, public.fault_codes,
    public.garage_sync_state TO authenticated;

REVOKE ALL ON FUNCTION public.is_garage_member(uuid) FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION public.get_garage_snapshot(uuid) FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION public.apply_garage_snapshot(uuid, jsonb, bigint) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.is_garage_member(uuid) TO authenticated;
GRANT EXECUTE ON FUNCTION public.get_garage_snapshot(uuid) TO authenticated;
GRANT EXECUTE ON FUNCTION public.apply_garage_snapshot(uuid, jsonb, bigint) TO authenticated;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_publication_tables
        WHERE pubname = 'supabase_realtime'
          AND schemaname = 'public'
          AND tablename = 'garage_sync_state'
    ) THEN
        EXECUTE 'ALTER PUBLICATION supabase_realtime ADD TABLE public.garage_sync_state';
    END IF;
END;
$$;
