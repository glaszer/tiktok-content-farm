CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS niches (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    slug TEXT UNIQUE NOT NULL CHECK (slug IN ('girls', 'animals')),
    name TEXT NOT NULL,
    editorial_rules JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO niches (slug, name, editorial_rules)
VALUES
    ('girls', 'Girls (Fictional Adult)', '{"require_adult_fictional": true, "allow_real_face_clones": false}'::jsonb),
    ('animals', 'Animals', '{"allow_animal_harm": false, "allow_fake_rescue": false}'::jsonb)
ON CONFLICT (slug) DO NOTHING;

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS task_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    task_type TEXT NOT NULL,
    parent_task_id UUID REFERENCES task_runs(id),
    idempotency_key TEXT UNIQUE NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('queued', 'leased', 'running', 'succeeded', 'failed', 'cancelled')),
    priority INT NOT NULL DEFAULT 100,
    input_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    output_ref JSONB,
    retry_count INT NOT NULL DEFAULT 0,
    max_retries INT NOT NULL DEFAULT 3,
    next_run_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    lease_expires_at TIMESTAMPTZ,
    leased_by TEXT,
    cost_estimate_usd NUMERIC(10, 4) NOT NULL DEFAULT 0,
    actual_cost_usd NUMERIC(10, 4),
    error_details TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS task_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    task_id UUID NOT NULL REFERENCES task_runs(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS budget_transactions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    reservation_id UUID NOT NULL,
    scope TEXT NOT NULL CHECK (scope IN ('global', 'girls', 'animals')),
    task_id UUID REFERENCES task_runs(id),
    tx_type TEXT NOT NULL CHECK (tx_type IN ('reserve', 'commit', 'release')),
    amount_usd NUMERIC(10, 4) NOT NULL CHECK (amount_usd >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (reservation_id, tx_type)
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id UUID,
    diff JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_task_runs_claim
    ON task_runs (status, priority, next_run_at, created_at)
    WHERE status IN ('queued', 'leased', 'running');

CREATE INDEX IF NOT EXISTS idx_budget_scope_time
    ON budget_transactions (scope, created_at);