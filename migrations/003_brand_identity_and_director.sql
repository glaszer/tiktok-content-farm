CREATE TABLE IF NOT EXISTS brand_profiles (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    niche_id UUID NOT NULL REFERENCES niches(id),
    slug TEXT UNIQUE NOT NULL,
    channel_handle TEXT NOT NULL,
    display_name TEXT NOT NULL,
    palette JSONB NOT NULL,
    typography JSONB NOT NULL,
    signature_style TEXT NOT NULL,
    allowed_skills TEXT[] NOT NULL DEFAULT '{}',
    character_id UUID REFERENCES characters(id),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE video_projects ADD COLUMN IF NOT EXISTS brand_profile_id UUID REFERENCES brand_profiles(id);
ALTER TABLE video_projects ADD COLUMN IF NOT EXISTS director_plan JSONB NOT NULL DEFAULT '{}'::jsonb;

INSERT INTO brand_profiles (niche_id, slug, channel_handle, display_name, palette, typography, signature_style, allowed_skills, character_id)
SELECT
    n.id,
    'miso_afterdark',
    '@miso.afterdark',
    'Miso After Dark',
    '{"bg_hex":"#0B1020","primary_hex":"#FDE047","secondary_hex":"#38BDF8","text_hex":"#FFFFFF"}'::jsonb,
    '{"font":"Liberation Sans","hook_size":66,"caption_size":70}'::jsonb,
    'Cozy nocturnal low-poly & 2.5D cinematic lighting with warm amber highlights and midnight blue shadows',
    ARRAY['low-poly', 'kurzgesagt', 'breakdown'],
    (SELECT c.id FROM characters c WHERE c.slug = 'miso_tabby' LIMIT 1)
FROM niches n WHERE n.slug = 'animals'
ON CONFLICT (slug) DO NOTHING;

INSERT INTO brand_profiles (niche_id, slug, channel_handle, display_name, palette, typography, signature_style, allowed_skills, character_id)
SELECT
    n.id,
    'elena_velvet',
    '@elena.velvet',
    'Elena Velvet Stories',
    '{"bg_hex":"#160D1C","primary_hex":"#F472B6","secondary_hex":"#FDE68A","text_hex":"#FFFFFF"}'::jsonb,
    '{"font":"Liberation Sans","hook_size":64,"caption_size":68}'::jsonb,
    'Dreamy editorial city aesthetic with soft rose-gold rim lighting, smooth slow-push cameras, and clean modern typography',
    ARRAY['dan-koe', 'kurzgesagt', 'minimalistic-graphics'],
    (SELECT c.id FROM characters c WHERE c.slug = 'elena_voss' LIMIT 1)
FROM niches n WHERE n.slug = 'girls'
ON CONFLICT (slug) DO NOTHING;