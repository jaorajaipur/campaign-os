-- ============================================================
-- Jain Community Contacts - Supabase Schema
-- 164,873 contacts from 4 source files
-- Run in: Supabase Dashboard > SQL Editor
-- ============================================================

create extension if not exists "uuid-ossp";
create extension if not exists "pg_trgm";

-- ============================================================
-- CONTACTS TABLE
-- ============================================================
create table if not exists jain_contacts (
  id               uuid primary key default uuid_generate_v4(),

  -- Identity
  name             text not null,
  mobile           text,
  email            text,

  -- Location
  address          text,
  city             text,
  pincode          text,
  state            text,

  -- Professional
  company          text,
  salary           text,
  work_experience  text,
  level            text,

  -- Source tracking
  source_file      text,
  source_sheet     text,
  dedupe_key       text unique,

  -- Computed quality score (0-100)
  completeness     smallint generated always as (
    (case when mobile  is not null and mobile  <> '' then 20 else 0 end) +
    (case when email   is not null and email   <> '' then 25 else 0 end) +
    (case when city    is not null and city    <> '' then 15 else 0 end) +
    (case when state   is not null and state   <> '' then 10 else 0 end) +
    (case when company is not null and company <> '' then 15 else 0 end) +
    (case when address is not null and address <> '' then 10 else 0 end) +
    (case when work_experience is not null and work_experience <> '' then 5 else 0 end)
  ) stored,

  -- Flags
  has_mobile       boolean generated always as (mobile is not null and mobile <> '') stored,
  has_email        boolean generated always as (email  is not null and email  <> '') stored,
  has_company      boolean generated always as (company is not null and company <> '') stored,

  created_at       timestamptz default now(),
  updated_at       timestamptz default now()
);

-- Indexes for fast search
create index if not exists idx_jc_name_trgm    on jain_contacts using gin (name gin_trgm_ops);
create index if not exists idx_jc_email        on jain_contacts (email);
create index if not exists idx_jc_mobile       on jain_contacts (mobile);
create index if not exists idx_jc_city         on jain_contacts (city);
create index if not exists idx_jc_state        on jain_contacts (state);
create index if not exists idx_jc_company_trgm on jain_contacts using gin (company gin_trgm_ops);
create index if not exists idx_jc_has_email    on jain_contacts (has_email);
create index if not exists idx_jc_has_mobile   on jain_contacts (has_mobile);
create index if not exists idx_jc_completeness on jain_contacts (completeness desc);
create index if not exists idx_jc_source       on jain_contacts (source_file);

-- ============================================================
-- CAMPAIGNS (reuse WarmReach campaign tables if needed)
-- ============================================================
create table if not exists jain_campaigns (
  id            uuid primary key default uuid_generate_v4(),
  name          text not null,
  description   text,
  status        text default 'draft'
                  check (status in ('draft','active','paused','completed','archived')),
  channel       text check (channel in ('email','whatsapp','sms','multi')),
  ai_prompt     text,
  daily_limit   integer default 50,
  created_at    timestamptz default now(),
  updated_at    timestamptz default now()
);

-- Outreach messages
create table if not exists jain_messages (
  id            uuid primary key default uuid_generate_v4(),
  campaign_id   uuid references jain_campaigns(id) on delete cascade,
  contact_id    uuid references jain_contacts(id) on delete cascade,
  channel       text not null,
  subject       text,
  body          text,
  status        text default 'pending'
                  check (status in ('pending','sent','delivered','replied','bounced','failed')),
  ai_model      text,
  sent_at       timestamptz,
  replied_at    timestamptz,
  reply_body    text,
  created_at    timestamptz default now(),
  unique (campaign_id, contact_id, channel)
);

create index if not exists idx_jm_campaign on jain_messages (campaign_id);
create index if not exists idx_jm_status   on jain_messages (status);

-- ============================================================
-- USEFUL VIEWS
-- ============================================================

-- High quality contacts (email + mobile + city)
create or replace view vw_jain_best as
select * from jain_contacts
where has_email = true and has_mobile = true and city is not null
order by completeness desc;

-- Email ready
create or replace view vw_jain_email_ready as
select id, name, email, mobile, city, state, company, completeness
from jain_contacts
where has_email = true
order by completeness desc;

-- WhatsApp ready (has mobile)
create or replace view vw_jain_whatsapp_ready as
select id, name, mobile, email, city, state, company, completeness
from jain_contacts
where has_mobile = true
order by completeness desc;

-- Professionals (have company data)
create or replace view vw_jain_professionals as
select id, name, email, mobile, company, salary, work_experience, level,
       city, state, completeness
from jain_contacts
where has_company = true
order by completeness desc;

-- Data quality summary
create or replace view vw_jain_stats as
select
  count(*)                                    as total,
  count(*) filter (where has_email)           as with_email,
  count(*) filter (where has_mobile)          as with_mobile,
  count(*) filter (where has_email and has_mobile) as both,
  count(*) filter (where has_company)         as professionals,
  count(*) filter (where city is not null)    as with_city,
  round(avg(completeness), 1)                 as avg_completeness,
  count(distinct city)                        as unique_cities,
  count(distinct state)                       as unique_states
from jain_contacts;

-- City breakdown
create or replace view vw_jain_by_city as
select
  coalesce(lower(trim(city)), 'unknown') as city_norm,
  max(city) as city,
  max(state) as state,
  count(*) as total,
  count(*) filter (where has_email)  as with_email,
  count(*) filter (where has_mobile) as with_mobile
from jain_contacts
where city is not null and city <> ''
group by lower(trim(city))
order by total desc;

-- ============================================================
-- ROW LEVEL SECURITY
-- ============================================================
alter table jain_contacts  enable row level security;
alter table jain_campaigns enable row level security;
alter table jain_messages  enable row level security;

drop policy if exists "service_role_all" on jain_contacts;
drop policy if exists "service_role_all" on jain_campaigns;
drop policy if exists "service_role_all" on jain_messages;

create policy "service_role_all" on jain_contacts  for all using (true);
create policy "service_role_all" on jain_campaigns for all using (true);
create policy "service_role_all" on jain_messages  for all using (true);

-- ============================================================
-- done
-- ============================================================
