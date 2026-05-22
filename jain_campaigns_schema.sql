-- ============================================================
-- Jain Campaigns Schema - Add to Supabase SQL Editor
-- Run AFTER jain_schema.sql
-- ============================================================

-- Campaigns table
create table if not exists jain_campaigns (
  id            uuid primary key default uuid_generate_v4(),
  name          text not null,
  status        text default 'draft'
                  check (status in ('draft','active','paused','completed','archived')),
  channel       text check (channel in ('email','whatsapp','sms','multi')),
  ai_prompt     text,
  message_template text,
  daily_limit   integer default 50,
  starts_at     timestamptz,
  created_at    timestamptz default now(),
  updated_at    timestamptz default now()
);

-- Messages table
create table if not exists jain_messages (
  id            uuid primary key default uuid_generate_v4(),
  campaign_id   uuid references jain_campaigns(id) on delete cascade,
  contact_id    uuid references jain_contacts(id) on delete cascade,
  channel       text not null,
  subject       text,
  body          text,
  status        text default 'pending'
                  check (status in ('pending','queued','sent','delivered','opened',
                                    'replied','bounced','failed')),
  ai_model      text,
  sent_at       timestamptz,
  opened_at     timestamptz,
  replied_at    timestamptz,
  reply_body    text,
  created_at    timestamptz default now(),
  unique (campaign_id, contact_id, channel)
);

create index if not exists idx_jm_campaign on jain_messages (campaign_id);
create index if not exists idx_jm_contact  on jain_messages (contact_id);
create index if not exists idx_jm_status   on jain_messages (status);
create index if not exists idx_jm_sent     on jain_messages (sent_at);

-- Campaign stats view
create or replace view vw_jain_campaign_stats as
select
  c.id, c.name, c.channel, c.status, c.daily_limit,
  c.starts_at, c.created_at,
  count(m.id)                                         as total,
  count(*) filter (where m.status='sent')             as sent,
  count(*) filter (where m.status='queued')           as queued,
  count(*) filter (where m.status='opened')           as opened,
  count(*) filter (where m.status='replied')          as replied,
  count(*) filter (where m.status='bounced')          as bounced,
  count(*) filter (where m.status='failed')           as failed,
  round(100.0 * count(*) filter (where m.status='replied')
    / nullif(count(*) filter (where m.status='sent'),0), 1) as reply_rate_pct
from jain_campaigns c
left join jain_messages m on m.campaign_id = c.id
group by c.id, c.name, c.channel, c.status, c.daily_limit, c.starts_at, c.created_at;

-- RLS
alter table jain_campaigns enable row level security;
alter table jain_messages  enable row level security;

drop policy if exists "service_role_all" on jain_campaigns;
drop policy if exists "service_role_all" on jain_messages;

create policy "service_role_all" on jain_campaigns for all using (true);
create policy "service_role_all" on jain_messages  for all using (true);

-- done
