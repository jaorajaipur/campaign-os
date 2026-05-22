-- ============================================================
-- WarmReach — Supabase Schema
-- LinkedIn contact data + outreach tracking
-- Run this in: Supabase Dashboard > SQL Editor
-- ============================================================

-- Enable useful extensions
create extension if not exists "uuid-ossp";
create extension if not exists "pg_trgm";   -- for fast text search on names/companies


-- ============================================================
-- 1. COMPANIES  (normalised from contact data)
-- ============================================================
create table if not exists companies (
  id                    uuid primary key default uuid_generate_v4(),
  name                  text not null,
  industry              text,
  website               text,
  size_range            text,                  -- "51-200", "5001-10000", "10001+"
  size_bucket           text generated always as (
    case size_range
      when '1-10'       then 'micro'
      when '11-50'      then 'small'
      when '51-200'     then 'small'
      when '201-500'    then 'mid'
      when '501-1000'   then 'mid'
      when '1001-5000'  then 'large'
      when '5001-10000' then 'large'
      when '10001+'     then 'enterprise'
      else 'unknown'
    end
  ) stored,
  founded_year          smallint,
  linkedin_url          text,
  facebook_url          text,
  twitter_url           text,
  -- Company HQ location
  location_name         text,
  location_city         text,
  location_region       text,
  location_country      text,
  location_continent    text,
  location_geo          text,                  -- "lat,lng" raw string
  location_lat          numeric(9,6),
  location_lng          numeric(9,6),
  created_at            timestamptz default now(),
  updated_at            timestamptz default now(),

  constraint companies_name_website_unique unique (name, website)
);

create index idx_companies_industry   on companies (industry);
create index idx_companies_country    on companies (location_country);
create index idx_companies_size_bucket on companies (size_bucket);
create index idx_companies_name_trgm  on companies using gin (name gin_trgm_ops);


-- ============================================================
-- 2. CONTACTS  (core table — one row per LinkedIn profile)
-- ============================================================
create table if not exists contacts (
  id                    uuid primary key default uuid_generate_v4(),

  -- Identity
  full_name             text,
  first_name            text,
  middle_initial        text,
  middle_name           text,
  last_name             text,
  gender                text,
  birth_year            smallint,
  birth_date            text,

  -- LinkedIn
  linkedin_url          text unique,
  linkedin_username     text,
  linkedin_connections  integer,

  -- Other socials
  facebook_url          text,
  facebook_username     text,
  twitter_url           text,
  twitter_username      text,
  github_url            text,
  github_username       text,

  -- Contact info
  email                 text,
  mobile                text,
  phone                 text,

  -- Professional
  industry              text,
  industry_2            text,
  job_title             text,
  sub_role              text,                  -- e.g. "software", "project_engineering"
  functional_role       text,                  -- e.g. "engineering", "operations"
  job_summary           text,
  start_date            text,
  years_experience      smallint,
  inferred_salary       text,                  -- kept as text: "<20,000", "20,000-35,000" etc.
  summary               text,
  skills                text[],               -- parsed from comma-separated string
  interests             text[],
  countries             text[],

  -- Personal location
  location_full         text,
  location_city         text,
  location_metro        text,
  location_region       text,
  location_country      text,
  location_continent    text,
  location_geo          text,
  location_lat          numeric(9,6),
  location_lng          numeric(9,6),
  street_address        text,
  address_line_2        text,
  postal_code           text,

  -- Company FK
  company_id            uuid references companies (id) on delete set null,

  -- Data quality flags
  has_email             boolean generated always as (email is not null and email <> '') stored,
  has_phone             boolean generated always as (mobile is not null or phone is not null) stored,
  has_company           boolean generated always as (company_id is not null) stored,
  profile_completeness  smallint,             -- 0-100, computed on import

  -- WarmReach segmentation tags (free-form, e.g. {"icp", "tier-1", "saas-buyer"})
  tags                  text[] default '{}',

  -- Record metadata
  li_last_updated       date,
  created_at            timestamptz default now(),
  updated_at            timestamptz default now()
);

-- Indexes for common WarmReach filter patterns
create index idx_contacts_company        on contacts (company_id);
create index idx_contacts_industry       on contacts (industry);
create index idx_contacts_country        on contacts (location_country);
create index idx_contacts_region         on contacts (location_region);
create index idx_contacts_has_email      on contacts (has_email);
create index idx_contacts_years_exp      on contacts (years_experience);
create index idx_contacts_job_title_trgm on contacts using gin (job_title gin_trgm_ops);
create index idx_contacts_full_name_trgm on contacts using gin (full_name gin_trgm_ops);
create index idx_contacts_skills_gin     on contacts using gin (skills);
create index idx_contacts_tags_gin       on contacts using gin (tags);
create index idx_contacts_location_geo   on contacts (location_lat, location_lng);


-- ============================================================
-- 3. SEGMENTS  (saved audience filters)
-- ============================================================
create table if not exists segments (
  id            uuid primary key default uuid_generate_v4(),
  name          text not null unique,
  description   text,
  filter_sql    text,           -- stored WHERE clause for dynamic segments
  contact_count integer,        -- cached count, refreshed by function
  is_dynamic    boolean default true,
  created_at    timestamptz default now(),
  updated_at    timestamptz default now()
);

-- Manual segment membership (for static lists)
create table if not exists segment_contacts (
  segment_id  uuid references segments (id) on delete cascade,
  contact_id  uuid references contacts (id) on delete cascade,
  added_at    timestamptz default now(),
  primary key (segment_id, contact_id)
);


-- ============================================================
-- 4. CAMPAIGNS  (outreach campaigns in WarmReach)
-- ============================================================
create table if not exists campaigns (
  id              uuid primary key default uuid_generate_v4(),
  name            text not null,
  description     text,
  status          text default 'draft'
                    check (status in ('draft','active','paused','completed','archived')),
  channel         text check (channel in ('email','linkedin_dm','whatsapp','multi')),
  segment_id      uuid references segments (id) on delete set null,
  -- AI message config
  ai_prompt       text,         -- system prompt used for Claude message generation
  message_template text,
  -- Schedule
  starts_at       timestamptz,
  ends_at         timestamptz,
  daily_limit     integer default 50,
  created_at      timestamptz default now(),
  updated_at      timestamptz default now()
);


-- ============================================================
-- 5. OUTREACH MESSAGES  (one row per contact × campaign touch)
-- ============================================================
create table if not exists outreach_messages (
  id              uuid primary key default uuid_generate_v4(),
  campaign_id     uuid not null references campaigns (id) on delete cascade,
  contact_id      uuid not null references contacts (id) on delete cascade,
  channel         text not null check (channel in ('email','linkedin_dm','whatsapp')),
  -- AI-generated content
  subject         text,
  body            text,
  ai_model        text,
  ai_prompt_used  text,
  -- Send status
  status          text default 'pending'
                    check (status in ('pending','queued','sent','delivered','opened',
                                      'clicked','replied','bounced','unsubscribed','failed')),
  sent_at         timestamptz,
  opened_at       timestamptz,
  clicked_at      timestamptz,
  replied_at      timestamptz,
  -- Threading
  thread_id       text,         -- external id from email/LinkedIn/WhatsApp provider
  reply_body      text,
  created_at      timestamptz default now(),
  updated_at      timestamptz default now(),

  unique (campaign_id, contact_id, channel)
);

create index idx_outreach_campaign   on outreach_messages (campaign_id);
create index idx_outreach_contact    on outreach_messages (contact_id);
create index idx_outreach_status     on outreach_messages (status);
create index idx_outreach_sent_at    on outreach_messages (sent_at);


-- ============================================================
-- 6. ENRICHMENT LOG  (track Clay / Hunter / PDL calls)
-- ============================================================
create table if not exists enrichment_log (
  id            uuid primary key default uuid_generate_v4(),
  contact_id    uuid not null references contacts (id) on delete cascade,
  provider      text not null,  -- "clay","hunter","pdl","manual"
  field_updated text not null,  -- "email","mobile","company_id" etc.
  old_value     text,
  new_value     text,
  confidence    numeric(4,2),   -- 0.00–1.00 where provider gives it
  created_at    timestamptz default now()
);


-- ============================================================
-- 7. HELPER FUNCTION — compute profile completeness score
-- ============================================================
create or replace function compute_completeness(c contacts)
returns smallint language sql immutable as $$
  select (
    (case when c.email        is not null then 20 else 0 end) +
    (case when c.job_title    is not null then 15 else 0 end) +
    (case when c.company_id   is not null then 15 else 0 end) +
    (case when c.industry     is not null then 10 else 0 end) +
    (case when c.linkedin_url is not null then 10 else 0 end) +
    (case when c.summary      is not null then 10 else 0 end) +
    (case when c.location_country is not null then 10 else 0 end) +
    (case when c.mobile       is not null then  5 else 0 end) +
    (case when array_length(c.skills, 1) > 0 then 5 else 0 end)
  )::smallint
$$;


-- ============================================================
-- 8. SEGMENTATION VIEWS  (ready-to-use in WarmReach UI)
-- ============================================================

-- Decision-makers (Founders, Directors, VPs, C-suite)
create or replace view vw_decision_makers as
select c.*, co.name as company_name, co.industry as company_industry, co.size_range
from contacts c
left join companies co on co.id = c.company_id
where c.job_title ilike any(array[
  '%founder%','%co-founder%','%ceo%','%cto%','%coo%','%cmo%','%cso%',
  '%director%','%vp %','%vice president%','%head of%','%proprietor%',
  '%president%','%managing director%','%md%','%partner%','%owner%'
]);

-- Contacts with email (ready for email outreach)
create or replace view vw_email_ready as
select c.*, co.name as company_name, co.website as company_website
from contacts c
left join companies co on co.id = c.company_id
where c.has_email = true;

-- India-based contacts
create or replace view vw_india_contacts as
select c.*, co.name as company_name, co.industry as company_industry
from contacts c
left join companies co on co.id = c.company_id
where c.location_country ilike 'india';

-- Tech / IT industry contacts
create or replace view vw_tech_contacts as
select c.*, co.name as company_name, co.size_range
from contacts c
left join companies co on co.id = c.company_id
where c.industry ilike any(array[
  '%computer software%','%information technology%','%internet%',
  '%saas%','%tech%','%software%'
]) or co.industry ilike any(array[
  '%computer software%','%information technology%','%internet%','%tech%'
]);

-- High-value (decision maker + has email + company data)
create or replace view vw_icp_tier1 as
select c.*, co.name as company_name, co.industry as company_industry,
       co.size_bucket, co.website
from contacts c
left join companies co on co.id = c.company_id
where c.has_email = true
  and c.has_company = true
  and c.job_title ilike any(array[
    '%founder%','%co-founder%','%ceo%','%director%','%head of%',
    '%vp %','%proprietor%','%owner%','%partner%','%president%'
  ]);

-- Campaign performance summary
create or replace view vw_campaign_stats as
select
  ca.id,
  ca.name,
  ca.channel,
  ca.status,
  count(om.id)                                          as total_contacts,
  count(*) filter (where om.status = 'sent')            as sent,
  count(*) filter (where om.status = 'opened')          as opened,
  count(*) filter (where om.status = 'clicked')         as clicked,
  count(*) filter (where om.status = 'replied')         as replied,
  count(*) filter (where om.status = 'bounced')         as bounced,
  round(100.0 * count(*) filter (where om.status in ('opened','clicked','replied'))
        / nullif(count(*) filter (where om.status = 'sent'), 0), 1) as open_rate_pct,
  round(100.0 * count(*) filter (where om.status = 'replied')
        / nullif(count(*) filter (where om.status = 'sent'), 0), 1) as reply_rate_pct
from campaigns ca
left join outreach_messages om on om.campaign_id = ca.id
group by ca.id, ca.name, ca.channel, ca.status;


-- ============================================================
-- 9. ROW LEVEL SECURITY (enable for multi-tenant WarmReach)
-- ============================================================
alter table contacts           enable row level security;
alter table companies          enable row level security;
alter table campaigns          enable row level security;
alter table outreach_messages  enable row level security;
alter table segments           enable row level security;
alter table segment_contacts   enable row level security;

-- Service-role bypass (your Next.js server uses this key)
create policy "service_role_all" on contacts           for all using (true);
create policy "service_role_all" on companies          for all using (true);
create policy "service_role_all" on campaigns          for all using (true);
create policy "service_role_all" on outreach_messages  for all using (true);
create policy "service_role_all" on segments           for all using (true);
create policy "service_role_all" on segment_contacts   for all using (true);

-- ============================================================
-- done.
-- ============================================================
