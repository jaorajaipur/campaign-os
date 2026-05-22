# WarmReach - LinkedIn CSV to Supabase importer
# Usage:
#   pip install supabase pandas python-dotenv
#   python import_linkedin_csv.py --file output.csv
#
# Create a .env file in the same folder with:
#   SUPABASE_URL=https://xxxx.supabase.co
#   SUPABASE_SERVICE_KEY=your-service-role-key

import os
import re
import argparse
import pandas as pd
from dotenv import load_dotenv
from supabase import create_client, Client

load_dotenv()

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_SERVICE_KEY"]

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

def clean(val):
    if pd.isna(val) or str(val).strip() == "":
        return None
    return str(val).strip()

def parse_list(val):
    if not clean(val):
        return []
    return [s.strip() for s in str(val).split(",") if s.strip()]

def parse_geo(val):
    if not clean(val):
        return None, None
    m = re.match(r"(-?\d+\.?\d*),\s*(-?\d+\.?\d*)", str(val).strip())
    if m:
        return float(m.group(1)), float(m.group(2))
    return None, None

def score_completeness(row):
    score = 0
    if clean(row.get("Emails")):           score += 20
    if clean(row.get("Job title")):        score += 15
    if clean(row.get("Company Name")):     score += 15
    if clean(row.get("Industry")):         score += 10
    if clean(row.get("LinkedIn Url")):     score += 10
    if clean(row.get("Summary")):          score += 10
    if clean(row.get("Location Country")): score += 10
    if clean(row.get("Mobile")):           score += 5
    if parse_list(row.get("Skills")):      score += 5
    return score

def upsert_company(row):
    name = clean(row.get("Company Name"))
    if not name:
        return None

    lat, lng = parse_geo(row.get("Company Location Geo"))

    data = {
        "name":               name,
        "industry":           clean(row.get("Company Industry")),
        "website":            clean(row.get("Company Website")),
        "size_range":         clean(row.get("Company Size")),
        "linkedin_url":       clean(row.get("Company Linkedin Url")),
        "facebook_url":       clean(row.get("Company Facebook Url")),
        "twitter_url":        clean(row.get("Company Twitter Url")),
        "location_name":      clean(row.get("Company Location Name")),
        "location_city":      clean(row.get("Company Location Locality")),
        "location_region":    clean(row.get("Company Location Region")),
        "location_country":   clean(row.get("Company Location Country")),
        "location_continent": clean(row.get("Company Location Continent")),
        "location_geo":       clean(row.get("Company Location Geo")),
        "location_lat":       lat,
        "location_lng":       lng,
    }

    res = (
        supabase.table("companies")
        .upsert(data, on_conflict="name,website", returning="representation")
        .execute()
    )
    if res.data:
        return res.data[0]["id"]
    return None

def upsert_contact(row, company_id):
    lat, lng = parse_geo(row.get("Location Geo"))

    years_exp = None
    try:
        ye = clean(row.get("Years Experience"))
        if ye:
            years_exp = int(float(ye))
    except (ValueError, TypeError):
        pass

    li_connections = None
    try:
        lc = clean(row.get("Linkedin Connections"))
        if lc:
            li_connections = int(float(lc))
    except (ValueError, TypeError):
        pass

    completeness = score_completeness(row)

    data = {
        "full_name":             clean(row.get("Full name")),
        "first_name":            clean(row.get("First Name")),
        "middle_initial":        clean(row.get("Middle Initial")),
        "middle_name":           clean(row.get("Middle Name")),
        "last_name":             clean(row.get("Last Name")),
        "gender":                clean(row.get("Gender")),
        "linkedin_url":          clean(row.get("LinkedIn Url")),
        "linkedin_username":     clean(row.get("LinkedIn Username")),
        "linkedin_connections":  li_connections,
        "facebook_url":          clean(row.get("Facebook Url")),
        "facebook_username":     clean(row.get("Facebook Username")),
        "twitter_url":           clean(row.get("Twitter Url")),
        "twitter_username":      clean(row.get("Twitter Username")),
        "github_url":            clean(row.get("Github Url")),
        "github_username":       clean(row.get("Github Username")),
        "email":                 clean(row.get("Emails")),
        "mobile":                clean(row.get("Mobile")),
        "phone":                 clean(row.get("Phone numbers")),
        "industry":              clean(row.get("Industry")),
        "industry_2":            clean(row.get("Industry 2")),
        "job_title":             clean(row.get("Job title")),
        "sub_role":              clean(row.get("Sub Role")),
        "job_summary":           clean(row.get("Job Summary")),
        "start_date":            clean(row.get("Start Date")),
        "years_experience":      years_exp,
        "inferred_salary":       clean(row.get("Inferred Salary")),
        "summary":               clean(row.get("Summary")),
        "skills":                parse_list(row.get("Skills")),
        "interests":             parse_list(row.get("Interests")),
        "countries":             [c.strip() for c in str(row.get("Countries", "")).split(";") if c.strip()],
        "location_full":         clean(row.get("Location")),
        "location_city":         clean(row.get("Locality")),
        "location_metro":        clean(row.get("Metro")),
        "location_region":       clean(row.get("Region")),
        "location_country":      clean(row.get("Location Country")),
        "location_continent":    clean(row.get("Location Continent")),
        "location_geo":          clean(row.get("Location Geo")),
        "location_lat":          lat,
        "location_lng":          lng,
        "postal_code":           clean(row.get("Postal Code")),
        "street_address":        clean(row.get("Street Address")),
        "address_line_2":        clean(row.get("Address Line 2")),
        "company_id":            company_id,
        "profile_completeness":  completeness,
        "li_last_updated":       clean(row.get("Last Updated")),
    }

    data = {k: v for k, v in data.items() if v is not None}

    supabase.table("contacts").upsert(
        data, on_conflict="linkedin_url", returning="minimal"
    ).execute()

def main():
    parser = argparse.ArgumentParser(description="Import LinkedIn CSV into WarmReach Supabase")
    parser.add_argument("--file", required=True, help="Path to CSV file")
    parser.add_argument("--batch", type=int, default=100, help="Rows per batch (default 100)")
    args = parser.parse_args()

    print("Reading " + args.file + "...")
    df = pd.read_csv(args.file, dtype=str, on_bad_lines="skip", encoding="utf-8-sig")
    df = df.dropna(how="all")
    df = df.drop_duplicates(subset=["LinkedIn Url"], keep="last")

    total = len(df)
    print("Processing " + str(total) + " contacts...")

    skipped = 0
    imported = 0

    for i, (_, row) in enumerate(df.iterrows()):
        try:
            if not clean(row.get("Full name")) and not clean(row.get("LinkedIn Url")):
                skipped += 1
                continue

            company_id = upsert_company(row)
            upsert_contact(row, company_id)
            imported += 1

            if (i + 1) % args.batch == 0:
                pct = round(100 * (i + 1) / total)
                print(str(i+1) + "/" + str(total) + " (" + str(pct) + "%) -- imported: " + str(imported) + ", skipped: " + str(skipped))

        except Exception as e:
            print("ERROR on row " + str(i) + ": " + str(e))
            skipped += 1

    print("\nDone. Imported: " + str(imported) + "  Skipped: " + str(skipped))

if __name__ == "__main__":
    main()
