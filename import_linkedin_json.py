# WarmReach - LinkedIn JSON to Supabase importer
# Supports: single object {}, array [...], or newline-delimited JSON (one object per line)
#
# Usage:
#   pip install supabase python-dotenv
#   python import_linkedin_json.py --file data.json
#   python import_linkedin_json.py --file data.json --limit 500
#
# .env file in same folder:
#   SUPABASE_URL=https://xxxx.supabase.co
#   SUPABASE_SERVICE_KEY=your-service-role-key

import os
import re
import json
import argparse
from dotenv import load_dotenv
from supabase import create_client, Client

load_dotenv()

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_SERVICE_KEY"]

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

# -- field name map --------------------------------------------
# Maps common JSON key variants to our standard names.
# Add more variants here if your JSON uses different keys.
FIELD_MAP = {
    # identity
    "full_name":            ["full_name", "fullName", "name", "Full name", "Full Name"],
    "first_name":           ["first_name", "firstName", "First Name", "First name"],
    "middle_initial":       ["middle_initial", "middleInitial", "Middle Initial"],
    "middle_name":          ["middle_name", "middleName", "Middle Name"],
    "last_name":            ["last_name", "lastName", "Last Name", "Last name"],
    "gender":               ["gender", "Gender"],
    "birth_year":           ["birth_year", "birthYear", "Birth Year"],
    "birth_date":           ["birth_date", "birthDate", "Birth Date"],
    # linkedin
    "linkedin_url":         ["linkedin_url", "linkedinUrl", "LinkedIn Url", "LinkedIn URL", "profileUrl"],
    "linkedin_username":    ["linkedin_username", "linkedinUsername", "LinkedIn Username"],
    "linkedin_connections": ["linkedin_connections", "linkedinConnections", "Linkedin Connections"],
    # socials
    "facebook_url":         ["facebook_url", "facebookUrl", "Facebook Url"],
    "facebook_username":    ["facebook_username", "facebookUsername", "Facebook Username"],
    "twitter_url":          ["twitter_url", "twitterUrl", "Twitter Url"],
    "twitter_username":     ["twitter_username", "twitterUsername", "Twitter Username"],
    "github_url":           ["github_url", "githubUrl", "Github Url"],
    "github_username":      ["github_username", "githubUsername", "Github Username"],
    # contact
    "email":                ["email", "Emails", "emails", "Email", "work_email", "workEmail"],
    "mobile":               ["mobile", "Mobile", "mobilePhone", "mobile_phone"],
    "phone":                ["phone", "Phone numbers", "phone_numbers", "phoneNumber"],
    # professional
    "industry":             ["industry", "Industry"],
    "industry_2":           ["industry_2", "industry2", "Industry 2"],
    "job_title":            ["job_title", "jobTitle", "Job title", "Job Title", "title"],
    "sub_role":             ["sub_role", "subRole", "Sub Role"],
    "functional_role":      ["functional_role", "functionalRole"],
    "job_summary":          ["job_summary", "jobSummary", "Job Summary"],
    "start_date":           ["start_date", "startDate", "Start Date"],
    "years_experience":     ["years_experience", "yearsExperience", "Years Experience"],
    "inferred_salary":      ["inferred_salary", "inferredSalary", "Inferred Salary"],
    "summary":              ["summary", "Summary", "about", "bio"],
    "skills":               ["skills", "Skills"],
    "interests":            ["interests", "Interests"],
    "countries":            ["countries", "Countries"],
    # location
    "location_full":        ["location_full", "location", "Location"],
    "location_city":        ["location_city", "locationCity", "Locality", "city"],
    "location_metro":       ["location_metro", "locationMetro", "Metro"],
    "location_region":      ["location_region", "locationRegion", "Region", "state"],
    "location_country":     ["location_country", "locationCountry", "Location Country", "country"],
    "location_continent":   ["location_continent", "locationContinent", "Location Continent"],
    "location_geo":         ["location_geo", "locationGeo", "Location Geo"],
    "street_address":       ["street_address", "streetAddress", "Street Address"],
    "address_line_2":       ["address_line_2", "addressLine2", "Address Line 2"],
    "postal_code":          ["postal_code", "postalCode", "Postal Code"],
    "li_last_updated":      ["li_last_updated", "lastUpdated", "Last Updated"],
    # company fields
    "company_name":         ["company_name", "companyName", "Company Name", "company"],
    "company_industry":     ["company_industry", "companyIndustry", "Company Industry"],
    "company_website":      ["company_website", "companyWebsite", "Company Website", "website"],
    "company_size":         ["company_size", "companySize", "Company Size"],
    "company_linkedin_url": ["company_linkedin_url", "companyLinkedinUrl", "Company Linkedin Url"],
    "company_facebook_url": ["company_facebook_url", "companyFacebookUrl", "Company Facebook Url"],
    "company_twitter_url":  ["company_twitter_url", "companyTwitterUrl", "Company Twitter Url"],
    "company_loc_name":     ["company_location_name", "companyLocationName", "Company Location Name"],
    "company_loc_city":     ["company_location_city", "companyLocationCity", "Company Location Locality"],
    "company_loc_region":   ["company_location_region", "companyLocationRegion", "Company Location Region"],
    "company_loc_country":  ["company_location_country", "companyLocationCountry", "Company Location Country"],
    "company_loc_continent":["company_location_continent", "companyLocationContinent", "Company Location Continent"],
    "company_loc_geo":      ["company_location_geo", "companyLocationGeo", "Company Location Geo"],
}

# -- helpers ---------------------------------------------------

def get(record, field):
    """Get value from record trying all known key variants."""
    for key in FIELD_MAP.get(field, [field]):
        if key in record:
            v = record[key]
            if v is None or v == "" or v == []:
                continue
            return v
    return None

def clean_str(val):
    if val is None:
        return None
    s = str(val).strip()
    return s if s else None

def to_list(val):
    """Normalise to a Python list regardless of input type."""
    if val is None:
        return []
    if isinstance(val, list):
        return [str(v).strip() for v in val if str(v).strip()]
    # comma-separated string
    return [s.strip() for s in str(val).split(",") if s.strip()]

def to_int(val):
    if val is None:
        return None
    try:
        return int(float(str(val)))
    except (ValueError, TypeError):
        return None

def parse_geo(val):
    if not val:
        return None, None
    if isinstance(val, dict):
        lat = val.get("lat") or val.get("latitude")
        lng = val.get("lng") or val.get("lon") or val.get("longitude")
        if lat and lng:
            return float(lat), float(lng)
    m = re.match(r"(-?\d+\.?\d*),\s*(-?\d+\.?\d*)", str(val).strip())
    if m:
        return float(m.group(1)), float(m.group(2))
    return None, None

def score_completeness(record):
    score = 0
    if get(record, "email"):           score += 20
    if get(record, "job_title"):       score += 15
    if get(record, "company_name"):    score += 15
    if get(record, "industry"):        score += 10
    if get(record, "linkedin_url"):    score += 10
    if get(record, "summary"):         score += 10
    if get(record, "location_country"):score += 10
    if get(record, "mobile"):          score += 5
    if to_list(get(record, "skills")): score += 5
    return score

# -- load JSON file --------------------------------------------

def load_json_file(filepath):
    """
    Supports three formats:
    1. JSON array:              [ {...}, {...} ]
    2. Single JSON object:      { "contacts": [ {...} ] }
    3. Newline-delimited JSON:  {...}\n{...}\n{...}
    """
    with open(filepath, "r", encoding="utf-8-sig") as f:
        content = f.read().strip()

    # Try standard JSON first
    try:
        data = json.loads(content)
        if isinstance(data, list):
            return data
        # might be { "contacts": [...] } or { "data": [...] }
        if isinstance(data, dict):
            for key in ["contacts", "data", "records", "people", "leads", "results"]:
                if key in data and isinstance(data[key], list):
                    return data[key]
            # single object
            return [data]
    except json.JSONDecodeError:
        pass

    # Try newline-delimited JSON (NDJSON)
    records = []
    for line in content.splitlines():
        line = line.strip().rstrip(",")
        if line.startswith("{"):
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    if records:
        return records

    raise ValueError("Could not parse JSON file. Supported formats: array, object with list, or newline-delimited.")

# -- upsert company --------------------------------------------

def upsert_company(record):
    name = clean_str(get(record, "company_name"))
    if not name:
        return None

    lat, lng = parse_geo(get(record, "company_loc_geo"))

    data = {
        "name":               name,
        "industry":           clean_str(get(record, "company_industry")),
        "website":            clean_str(get(record, "company_website")),
        "size_range":         clean_str(get(record, "company_size")),
        "linkedin_url":       clean_str(get(record, "company_linkedin_url")),
        "facebook_url":       clean_str(get(record, "company_facebook_url")),
        "twitter_url":        clean_str(get(record, "company_twitter_url")),
        "location_name":      clean_str(get(record, "company_loc_name")),
        "location_city":      clean_str(get(record, "company_loc_city")),
        "location_region":    clean_str(get(record, "company_loc_region")),
        "location_country":   clean_str(get(record, "company_loc_country")),
        "location_continent": clean_str(get(record, "company_loc_continent")),
        "location_geo":       clean_str(get(record, "company_loc_geo")),
        "location_lat":       lat,
        "location_lng":       lng,
    }
    data = {k: v for k, v in data.items() if v is not None}

    res = (
        supabase.table("companies")
        .upsert(data, on_conflict="name,website", returning="representation")
        .execute()
    )
    return res.data[0]["id"] if res.data else None

# -- upsert contact --------------------------------------------

def upsert_contact(record, company_id):
    lat, lng = parse_geo(get(record, "location_geo"))

    countries_raw = get(record, "countries")
    if isinstance(countries_raw, list):
        countries = [str(c).strip() for c in countries_raw if str(c).strip()]
    elif countries_raw:
        countries = [c.strip() for c in str(countries_raw).replace(";", ",").split(",") if c.strip()]
    else:
        countries = []

    data = {
        "full_name":            clean_str(get(record, "full_name")),
        "first_name":           clean_str(get(record, "first_name")),
        "middle_initial":       clean_str(get(record, "middle_initial")),
        "middle_name":          clean_str(get(record, "middle_name")),
        "last_name":            clean_str(get(record, "last_name")),
        "gender":               clean_str(get(record, "gender")),
        "birth_year":           to_int(get(record, "birth_year")),
        "birth_date":           clean_str(get(record, "birth_date")),
        "linkedin_url":         clean_str(get(record, "linkedin_url")),
        "linkedin_username":    clean_str(get(record, "linkedin_username")),
        "linkedin_connections": to_int(get(record, "linkedin_connections")),
        "facebook_url":         clean_str(get(record, "facebook_url")),
        "facebook_username":    clean_str(get(record, "facebook_username")),
        "twitter_url":          clean_str(get(record, "twitter_url")),
        "twitter_username":     clean_str(get(record, "twitter_username")),
        "github_url":           clean_str(get(record, "github_url")),
        "github_username":      clean_str(get(record, "github_username")),
        "email":                clean_str(get(record, "email")),
        "mobile":               clean_str(get(record, "mobile")),
        "phone":                clean_str(get(record, "phone")),
        "industry":             clean_str(get(record, "industry")),
        "industry_2":           clean_str(get(record, "industry_2")),
        "job_title":            clean_str(get(record, "job_title")),
        "sub_role":             clean_str(get(record, "sub_role")),
        "functional_role":      clean_str(get(record, "functional_role")),
        "job_summary":          clean_str(get(record, "job_summary")),
        "start_date":           clean_str(get(record, "start_date")),
        "years_experience":     to_int(get(record, "years_experience")),
        "inferred_salary":      clean_str(get(record, "inferred_salary")),
        "summary":              clean_str(get(record, "summary")),
        "skills":               to_list(get(record, "skills")),
        "interests":            to_list(get(record, "interests")),
        "countries":            countries,
        "location_full":        clean_str(get(record, "location_full")),
        "location_city":        clean_str(get(record, "location_city")),
        "location_metro":       clean_str(get(record, "location_metro")),
        "location_region":      clean_str(get(record, "location_region")),
        "location_country":     clean_str(get(record, "location_country")),
        "location_continent":   clean_str(get(record, "location_continent")),
        "location_geo":         clean_str(get(record, "location_geo")),
        "location_lat":         lat,
        "location_lng":         lng,
        "postal_code":          clean_str(get(record, "postal_code")),
        "street_address":       clean_str(get(record, "street_address")),
        "address_line_2":       clean_str(get(record, "address_line_2")),
        "company_id":           company_id,
        "profile_completeness": score_completeness(record),
        "li_last_updated":      clean_str(get(record, "li_last_updated")),
    }

    data = {k: v for k, v in data.items() if v is not None and v != []}

    supabase.table("contacts").upsert(
        data, on_conflict="linkedin_url", returning="minimal"
    ).execute()

# -- main ------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Import LinkedIn JSON into WarmReach Supabase")
    parser.add_argument("--file",  required=True,        help="Path to JSON file")
    parser.add_argument("--batch", type=int, default=100, help="Progress print interval (default 100)")
    parser.add_argument("--limit", type=int, default=None,help="Max records to import (for testing)")
    args = parser.parse_args()

    print("Loading " + args.file + "...")
    records = load_json_file(args.file)
    print("JSON format detected. Found " + str(len(records)) + " records.")

    if args.limit:
        records = records[:args.limit]
        print("Limiting to first " + str(len(records)) + " records.")

    # deduplicate by linkedin_url
    seen = set()
    unique = []
    for r in records:
        url = clean_str(get(r, "linkedin_url"))
        if url:
            if url in seen:
                continue
            seen.add(url)
        unique.append(r)

    dupes = len(records) - len(unique)
    if dupes:
        print("Removed " + str(dupes) + " duplicate linkedin_url entries.")

    total = len(unique)
    print("Processing " + str(total) + " contacts...\n")

    imported = 0
    skipped = 0
    errors = []

    for i, record in enumerate(unique):
        try:
            name = clean_str(get(record, "full_name"))
            url  = clean_str(get(record, "linkedin_url"))
            if not name and not url:
                skipped += 1
                continue

            company_id = upsert_company(record)
            upsert_contact(record, company_id)
            imported += 1

            if (i + 1) % args.batch == 0:
                pct = round(100 * (i + 1) / total)
                print(str(i+1) + "/" + str(total) + " (" + str(pct) + "%) -- imported: " + str(imported) + ", skipped: " + str(skipped))

        except Exception as e:
            msg = "Row " + str(i) + " (" + str(get(record,"full_name") or "?") + "): " + str(e)
            errors.append(msg)
            skipped += 1
            if len(errors) <= 5:
                print("  ERROR: " + msg)

    print("\n--- Done ---")
    print("Imported : " + str(imported))
    print("Skipped  : " + str(skipped))
    if errors:
        print("Errors   : " + str(len(errors)) + " (first 5 shown above)")

if __name__ == "__main__":
    main()
