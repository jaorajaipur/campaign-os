# WarmReach - Proxycurl enrichment (targeted contacts)
#
# Setup:
#   pip install supabase python-dotenv requests
#
# .env file:
#   SUPABASE_URL=https://xxxx.supabase.co
#   SUPABASE_SERVICE_KEY=your-service-role-key
#   PROXYCURL_API_KEY=your-proxycurl-key
#
# Usage examples:
#
#   Enrich by Supabase contact IDs (from search app):
#   python proxycurl_enrich.py --ids "uuid1,uuid2,uuid3"
#
#   Enrich by LinkedIn URLs directly:
#   python proxycurl_enrich.py --urls "linkedin.com/in/vasavi-mulay,linkedin.com/in/jaysonjariwala"
#
#   Enrich from a text file (one ID or URL per line):
#   python proxycurl_enrich.py --file selected_contacts.txt
#
#   Enrich a saved segment (bulk):
#   python proxycurl_enrich.py --segment icp --limit 100
#
#   Dry run any of the above (no API credits used):
#   python proxycurl_enrich.py --ids "uuid1,uuid2" --dry-run

import os
import time
import argparse
import requests
from dotenv import load_dotenv
from supabase import create_client, Client

load_dotenv()

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_SERVICE_KEY"]
PROXYCURL_KEY = os.environ.get("PROXYCURL_API_KEY", "")

sb: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
PROXYCURL_ENDPOINT = "https://nubela.co/proxycurl/api/v2/linkedin"

SEGMENT_TITLES = {
    "icp":      ["founder","co-founder","ceo","cto","coo","director","vp","head of","proprietor","owner","president","partner"],
    "decision": ["founder","co-founder","ceo","cto","coo","director","vp","head of","proprietor","owner","president","partner","md"],
    "highconn": [],
    "noemail":  []
}

# ---- fetch helpers -----------------------------------------------

def fetch_by_ids(id_list):
    res = sb.from_("contacts").select(
        "id, full_name, job_title, email, linkedin_url, "
        "location_city, location_country, profile_completeness, "
        "companies(name, industry, size_range)"
    ).in_("id", id_list).execute()
    return res.data or []

def fetch_by_urls(url_list):
    clean = []
    for u in url_list:
        u = u.strip().replace("https://","").replace("http://","")
        if u:
            clean.append(u)
    res = sb.from_("contacts").select(
        "id, full_name, job_title, email, linkedin_url, "
        "location_city, location_country, profile_completeness, "
        "companies(name, industry, size_range)"
    ).in_("linkedin_url", clean).execute()
    return res.data or []

def fetch_by_file(filepath):
    with open(filepath, "r", encoding="utf-8-sig") as f:
        lines = [l.strip() for l in f if l.strip()]
    if not lines:
        return []
    # Detect if lines are UUIDs or LinkedIn URLs
    if "-" in lines[0] and len(lines[0]) == 36:
        return fetch_by_ids(lines)
    else:
        return fetch_by_urls(lines)

def fetch_by_segment(segment_key, limit):
    titles = SEGMENT_TITLES.get(segment_key, [])
    q = sb.from_("contacts").select(
        "id, full_name, job_title, email, linkedin_url, "
        "location_city, location_country, profile_completeness, "
        "companies(name, industry, size_range)"
    ).not_.is_("linkedin_url", "null")

    if segment_key == "icp":
        q = q.eq("has_email", True).eq("has_company", True)
    elif segment_key == "noemail":
        q = q.eq("has_email", False).eq("has_company", True)
    elif segment_key == "highconn":
        q = q.gte("linkedin_connections", 500)

    if titles:
        or_str = ",".join("job_title.ilike.%" + k + "%" for k in titles)
        q = q.or_(or_str)

    res = q.order("profile_completeness", desc=True).limit(limit).execute()
    return res.data or []

# ---- Proxycurl ---------------------------------------------------

def enrich_profile(linkedin_url):
    full_url = linkedin_url if linkedin_url.startswith("http") else "https://" + linkedin_url
    try:
        resp = requests.get(
            PROXYCURL_ENDPOINT,
            params={"url": full_url, "use_cache": "if-present", "fallback_to_cache": "on-error"},
            headers={"Authorization": "Bearer " + PROXYCURL_KEY},
            timeout=30
        )
        if resp.status_code == 200:
            return resp.json(), None
        if resp.status_code == 404:
            return None, "profile_not_found"
        if resp.status_code == 429:
            return None, "rate_limited"
        return None, "http_" + str(resp.status_code)
    except Exception as e:
        return None, str(e)

def map_proxycurl(data):
    if not data:
        return {}, None

    email = None
    for src in (data.get("personal_emails") or []):
        if src:
            email = src
            break
    if not email:
        for src in (data.get("work_email",""), data.get("email","")):
            if src:
                email = src
                break

    phone = None
    for src in (data.get("personal_numbers") or []):
        if src:
            phone = src
            break

    skills = []
    for s in (data.get("skills") or []):
        if isinstance(s, str) and s.strip():
            skills.append(s.strip().lower())
        elif isinstance(s, dict) and s.get("name"):
            skills.append(s["name"].strip().lower())

    job_title = None
    company_name = None
    start_date = None
    for exp in (data.get("experiences") or []):
        if exp.get("ends_at") is None:
            job_title = exp.get("title")
            company_name = exp.get("company")
            sd = exp.get("starts_at") or {}
            if sd.get("year"):
                start_date = str(sd["year"]) + "-" + str(sd.get("month","01")).zfill(2)
            break

    updates = {}
    if email:                       updates["email"] = email
    if phone:                       updates["mobile"] = phone
    if job_title:                   updates["job_title"] = job_title
    if skills:                      updates["skills"] = skills
    if start_date:                  updates["start_date"] = start_date
    if data.get("summary"):         updates["summary"] = data["summary"]
    if data.get("connections"):     updates["linkedin_connections"] = data["connections"]
    if data.get("city"):            updates["location_city"] = data["city"]
    if data.get("country"):         updates["location_country"] = data["country"]

    score = 0
    if email:                               score += 20
    if job_title or updates.get("job_title"): score += 15
    if company_name:                        score += 15
    if data.get("industry"):               score += 10
    if data.get("profile_pic_url"):        score += 5
    if updates.get("summary"):             score += 10
    if updates.get("location_country"):    score += 10
    if phone:                              score += 5
    if skills:                             score += 5
    updates["profile_completeness"] = score

    return updates, company_name

def apply_updates(contact_id, updates):
    if not updates:
        return
    logs = []
    for field, new_val in updates.items():
        if field == "profile_completeness":
            continue
        logs.append({
            "contact_id":    contact_id,
            "provider":      "proxycurl",
            "field_updated": field,
            "new_value":     str(new_val)[:500] if new_val else None,
            "confidence":    0.90
        })
    sb.from_("contacts").update(updates).eq("id", contact_id).execute()
    if logs:
        sb.from_("enrichment_log").insert(logs).execute()

def upsert_company(contact_id, company_name):
    if not company_name:
        return
    res = sb.from_("companies").upsert(
        {"name": company_name},
        on_conflict="name,website",
        returning="representation"
    ).execute()
    if res.data:
        sb.from_("contacts").update(
            {"company_id": res.data[0]["id"]}
        ).eq("id", contact_id).execute()

# ---- print helpers -----------------------------------------------

def print_contact_row(i, total, c):
    co = c.get("companies") or {}
    print(
        "[" + str(i+1) + "/" + str(total) + "] " +
        (c.get("full_name") or "?")[:28].ljust(28) + " | " +
        (c.get("job_title") or "")[:28].ljust(28) + " | " +
        (co.get("name") or "")[:20].ljust(20) + " | " +
        ("email" if c.get("email") else "no-email") + " | " +
        "score=" + str(c.get("profile_completeness") or 0)
    )

# ---- main --------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="WarmReach - Enrich selected contacts via Proxycurl")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--ids",     help="Comma-separated Supabase contact UUIDs")
    group.add_argument("--urls",    help="Comma-separated LinkedIn URLs")
    group.add_argument("--file",    help="Text file with one UUID or LinkedIn URL per line")
    group.add_argument("--segment", help="Bulk segment: icp | decision | highconn | noemail")
    parser.add_argument("--limit",   type=int, default=100,  help="Max contacts (for --segment only)")
    parser.add_argument("--dry-run", action="store_true",    help="Preview only, no API calls")
    parser.add_argument("--delay",   type=float, default=1.0,help="Seconds between API calls")
    args = parser.parse_args()

    if not args.dry_run and not PROXYCURL_KEY:
        print("ERROR: PROXYCURL_API_KEY missing from .env")
        print("Get key at: https://nubela.co/proxycurl")
        return

    # Fetch contacts
    if args.ids:
        id_list = [x.strip() for x in args.ids.split(",") if x.strip()]
        print("Loading " + str(len(id_list)) + " contacts by ID...")
        contacts = fetch_by_ids(id_list)
    elif args.urls:
        url_list = [x.strip() for x in args.urls.split(",") if x.strip()]
        print("Loading " + str(len(url_list)) + " contacts by URL...")
        contacts = fetch_by_urls(url_list)
    elif args.file:
        print("Loading contacts from " + args.file + "...")
        contacts = fetch_by_file(args.file)
    else:
        print("Loading segment '" + args.segment + "' (limit=" + str(args.limit) + ")...")
        contacts = fetch_by_segment(args.segment, args.limit)

    if not contacts:
        print("No contacts found. Check your IDs/URLs or segment.")
        return

    total = len(contacts)
    print("Found " + str(total) + " contacts")
    if not args.dry_run:
        print("Est. cost: $" + str(round(total * 0.01, 2)))
    print("")

    if args.dry_run:
        print("DRY RUN - contacts that would be enriched:")
        print("-" * 80)
        for i, c in enumerate(contacts):
            print_contact_row(i, total, c)
        print("-" * 80)
        print("Run without --dry-run to enrich.")
        return

    enriched = 0
    failed = 0
    emails_added = 0

    for i, contact in enumerate(contacts):
        prefix = "[" + str(i+1) + "/" + str(total) + "] " + (contact.get("full_name") or "?")[:30].ljust(30)
        url = contact.get("linkedin_url") or ""

        if not url:
            print(prefix + " SKIP  no linkedin_url")
            failed += 1
            continue

        data, err = enrich_profile(url)

        if err == "rate_limited":
            print(prefix + " WAIT  rate limited, sleeping 10s...")
            time.sleep(10)
            data, err = enrich_profile(url)

        if err or not data:
            print(prefix + " FAIL  " + (err or "empty"))
            failed += 1
            time.sleep(args.delay)
            continue

        updates, company_name = map_proxycurl(data)
        had_email = bool(contact.get("email"))
        got_email = bool(updates.get("email"))
        if got_email and not had_email:
            emails_added += 1

        apply_updates(contact["id"], updates)
        upsert_company(contact["id"], company_name)
        enriched += 1

        note = " [+email]" if (got_email and not had_email) else ""
        print(prefix + " OK" + note)
        time.sleep(args.delay)

    print("")
    print("=" * 50)
    print("Enriched   : " + str(enriched))
    print("New emails : " + str(emails_added))
    print("Failed     : " + str(failed))
    print("Credits    : ~" + str(enriched))
    print("=" * 50)

if __name__ == "__main__":
    main()
