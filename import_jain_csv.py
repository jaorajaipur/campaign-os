# Jain Contacts CSV -> Supabase Importer
# Usage:
#   pip install supabase python-dotenv
#   python import_jain_csv.py --file merged_deduped.csv
#   python import_jain_csv.py --file merged_deduped.csv --limit 1000  (test first)
#
# .env file:
#   SUPABASE_URL=https://xxxx.supabase.co
#   SUPABASE_SERVICE_KEY=your-service-role-key

import os
import csv
import argparse
from dotenv import load_dotenv
from supabase import create_client

load_dotenv()

SB = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"])

def clean(val):
    if val is None:
        return None
    s = str(val).strip()
    # remove BOM and junk
    s = s.lstrip('\ufeff').strip()
    return s if s and s.lower() not in ('nan', 'none', 'null', '-', 'n/a') else None

def normalize_mobile(val):
    if not val:
        return None
    # strip country code prefixes
    v = str(val).strip().replace(' ', '').replace('-', '').replace('+', '')
    if v.startswith('91') and len(v) == 12:
        v = v[2:]
    if v.startswith('0') and len(v) == 11:
        v = v[1:]
    return v if len(v) >= 8 else None

def normalize_state(val):
    if not val:
        return None
    v = val.strip().upper()
    # normalize common variants
    mapping = {
        'INDIA': None,  # not a state
        'UP': 'UTTAR PRADESH',
        'MP': 'MADHYA PRADESH',
        'MH': 'MAHARASHTRA',
    }
    return mapping.get(v, v) if v else None

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", required=True)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--batch", type=int, default=200)
    args = parser.parse_args()

    print("Reading " + args.file + "...")

    rows = []
    with open(args.file, 'r', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(row)

    if args.limit:
        rows = rows[:args.limit]

    total = len(rows)
    print("Processing " + str(total) + " rows...")

    imported = skipped = errors = 0
    batch = []

    for i, row in enumerate(rows):
        name = clean(row.get('name'))
        if not name:
            skipped += 1
            continue

        mobile = normalize_mobile(clean(row.get('mobile')))
        email  = clean(row.get('email'))
        dedupe = clean(row.get('dedupe_key'))

        # build dedupe key if missing
        if not dedupe:
            dedupe = (mobile or '') + '|' + (email or '')
        if dedupe == '|':
            skipped += 1
            continue

        record = {
            "name":            name,
            "mobile":          mobile,
            "email":           email,
            "address":         clean(row.get('address')),
            "city":            clean(row.get('city')),
            "pincode":         clean(row.get('pincode')),
            "state":           normalize_state(clean(row.get('state'))),
            "company":         clean(row.get('company')),
            "salary":          clean(row.get('salary')),
            "work_experience": clean(row.get('work_experience')),
            "level":           clean(row.get('level')),
            "source_file":     clean(row.get('source_file')),
            "source_sheet":    clean(row.get('source_sheet')),
            "dedupe_key":      dedupe,
        }
        # remove None values
        record = {k: v for k, v in record.items() if v is not None}
        batch.append(record)

        if len(batch) >= args.batch:
            try:
                SB.table("jain_contacts").upsert(
                    batch, on_conflict="dedupe_key"
                ).execute()
                imported += len(batch)
            except Exception as e:
                errors += len(batch)
                print("  BATCH ERROR at row " + str(i) + ": " + str(e)[:200])
            batch = []

            pct = round(100 * (i+1) / total)
            print(str(i+1) + "/" + str(total) + " (" + str(pct) + "%) imported=" + str(imported) + " skipped=" + str(skipped) + " errors=" + str(errors))

    # final batch
    if batch:
        try:
            SB.table("jain_contacts").upsert(
                batch, on_conflict="dedupe_key"
            ).execute()
            imported += len(batch)
        except Exception as e:
            errors += len(batch)
            print("Final batch error: " + str(e)[:200])

    print("\n--- Done ---")
    print("Imported : " + str(imported))
    print("Skipped  : " + str(skipped))
    print("Errors   : " + str(errors))

if __name__ == "__main__":
    main()
