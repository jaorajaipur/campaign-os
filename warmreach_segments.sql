-- ============================================================
-- WarmReach — Segmentation Query Cookbook
-- Run these in Supabase SQL Editor or from your Next.js app
-- ============================================================


-- ── SEGMENT 1: ICP Tier 1 ────────────────────────────────────
-- Decision-makers with email, in tech, company data present
select
  c.full_name, c.job_title, c.email,
  co.name as company, co.industry, co.size_bucket,
  c.location_city, c.location_region, c.years_experience
from contacts c
join companies co on co.id = c.company_id
where c.has_email = true
  and co.size_bucket in ('small','mid','large','enterprise')
  and c.job_title ilike any(array[
    '%founder%','%co-founder%','%ceo%','%cto%','%coo%',
    '%director%','%vp %','%head of%','%proprietor%','%owner%'
  ])
order by c.years_experience desc nulls last;


-- ── SEGMENT 2: India tech professionals ─────────────────────
select
  c.full_name, c.job_title, c.email,
  co.name as company, co.industry,
  c.location_city, c.location_region,
  c.skills[1:5] as top_skills
from contacts c
left join companies co on co.id = c.company_id
where c.location_country ilike 'india'
  and (
    c.industry ilike any(array['%software%','%information tech%','%internet%','%saas%'])
    or co.industry ilike any(array['%software%','%information tech%','%internet%'])
  )
  and c.has_email = true;


-- ── SEGMENT 3: High-LinkedIn-connections prospects ───────────
-- 500+ connections = well-networked, likely active on LinkedIn
select
  c.full_name, c.job_title, c.linkedin_url,
  c.linkedin_connections, c.email,
  co.name as company
from contacts c
left join companies co on co.id = c.company_id
where c.linkedin_connections >= 500
order by c.linkedin_connections desc;


-- ── SEGMENT 4: Skill-based targeting (e.g. Python devs) ─────
select
  c.full_name, c.job_title, c.email,
  co.name as company, c.location_city,
  c.skills
from contacts c
left join companies co on co.id = c.company_id
where c.skills && array['python','machine learning','data science','ai']
  and c.has_email = true;


-- ── SEGMENT 5: Enrichment backlog ───────────────────────────
-- Contacts with company data but missing email (send to Clay)
select
  c.id, c.full_name, c.job_title, c.linkedin_url,
  co.name as company, co.website
from contacts c
join companies co on co.id = c.company_id
where c.has_email = false
  and co.website is not null
order by c.profile_completeness desc;


-- ── SEGMENT 6: Campaign reply tracking ──────────────────────
select
  ca.name as campaign,
  c.full_name, c.email, c.job_title,
  co.name as company,
  om.status, om.sent_at, om.replied_at, om.reply_body
from outreach_messages om
join contacts c  on c.id = om.contact_id
join campaigns ca on ca.id = om.campaign_id
left join companies co on co.id = c.company_id
where om.status = 'replied'
order by om.replied_at desc;


-- ── AGGREGATE: Data quality dashboard ───────────────────────
select
  count(*)                                    as total_contacts,
  count(*) filter (where has_email)           as with_email,
  count(*) filter (where has_phone)           as with_phone,
  count(*) filter (where has_company)         as with_company,
  round(avg(profile_completeness), 1)         as avg_completeness,
  count(*) filter (where location_country ilike 'india') as india_contacts,
  count(*) filter (where linkedin_connections >= 500)    as high_networked
from contacts;


-- ── AGGREGATE: Industry breakdown ───────────────────────────
select
  coalesce(c.industry, 'unknown') as industry,
  count(*) as contacts,
  count(*) filter (where c.has_email) as with_email,
  round(100.0 * count(*) filter (where c.has_email) / count(*), 1) as email_coverage_pct
from contacts c
group by industry
order by contacts desc
limit 20;


-- ── AGGREGATE: Company size breakdown ───────────────────────
select
  co.size_bucket,
  count(distinct co.id) as companies,
  count(c.id)           as contacts
from companies co
left join contacts c on c.company_id = co.id
group by co.size_bucket
order by companies desc;
