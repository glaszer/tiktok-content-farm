CREATE TABLE IF NOT EXISTS characters (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    niche_id UUID NOT NULL REFERENCES niches(id),
    slug TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    age_category TEXT NOT NULL,
    visual_profile JSONB NOT NULL,
    character_prompt TEXT NOT NULL,
    voice_profile JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    deleted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS character_references (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    character_id UUID NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
    storage_key TEXT NOT NULL,
    angle_tag TEXT NOT NULL,
    seed BIGINT,
    is_primary BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ideas (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    niche_id UUID NOT NULL REFERENCES niches(id),
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    concept TEXT NOT NULL,
    dedup_hash TEXT UNIQUE NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('draft', 'rejected', 'experimental', 'priority', 'in_production', 'completed')),
    deleted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS idea_scores (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    idea_id UUID NOT NULL REFERENCES ideas(id) ON DELETE CASCADE,
    total_score NUMERIC(5,2) NOT NULL CHECK (total_score >= 0 AND total_score <= 100),
    breakdown JSONB NOT NULL,
    explanation TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS scripts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    idea_id UUID NOT NULL REFERENCES ideas(id),
    version INT NOT NULL DEFAULT 1,
    payload JSONB NOT NULL,
    alt_hooks JSONB NOT NULL DEFAULT '[]'::jsonb,
    ai_disclosure_required BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (idea_id, version)
);

CREATE TABLE IF NOT EXISTS video_projects (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    niche_id UUID NOT NULL REFERENCES niches(id),
    script_id UUID NOT NULL REFERENCES scripts(id),
    template_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('draft', 'generating', 'rendering', 'qa_pending', 'qa_failed', 'approval_pending', 'approved', 'rejected')),
    total_cost_usd NUMERIC(10,4) NOT NULL DEFAULT 0,
    output_mp4_path TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS media_assets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID REFERENCES video_projects(id) ON DELETE CASCADE,
    asset_type TEXT NOT NULL CHECK (asset_type IN ('image', 'video_clip', 'audio_tts', 'subtitle', 'final_mp4')),
    storage_key TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    size_bytes BIGINT NOT NULL,
    duration_ms INT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Стартовые вымышленные персонажи (1 Girls 24yo, 1 Animals)
INSERT INTO characters (niche_id, slug, name, age_category, visual_profile, character_prompt, voice_profile)
SELECT
    n.id,
    'elena_voss',
    'Elena Voss',
    'fictional_adult_24',
    '{"hair": "chestnut brown wavy past shoulders", "eyes": "hazel", "outfit": "oversized cream trench coat, gold hoop earrings", "features": "freckles across nose bridge"}'::jsonb,
    '24 year old fictional woman, chestnut wavy hair past shoulders, hazel eyes, subtle freckles across nose, wearing oversized cream trench coat and minimal gold hoop earrings, realistic natural lighting, 9:16 portrait',
    '{"kokoro_voice": "af_heart", "speed": 1.02}'::jsonb
FROM niches n WHERE n.slug = 'girls'
ON CONFLICT (slug) DO NOTHING;

INSERT INTO characters (niche_id, slug, name, age_category, visual_profile, character_prompt, voice_profile)
SELECT
    n.id,
    'miso_tabby',
    'Miso',
    'adult_cat',
    '{"species": "British Shorthair tabby cat", "fur": "plush silver-cream mackerel tabby", "eyes": "big copper-amber", "features": "tiny dark notch on left ear tip"}'::jsonb,
    'Chubby silver-cream British Shorthair tabby cat with huge copper-amber eyes and a tiny dark fur mark on left ear tip, expressive face, cozy cinematic lighting, 9:16 vertical',
    '{"kokoro_voice": "am_adam", "speed": 1.0}'::jsonb
FROM niches n WHERE n.slug = 'animals'
ON CONFLICT (slug) DO NOTHING;