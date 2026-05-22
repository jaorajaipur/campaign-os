# ============================================================
# hermes_warmreach_plugin.py
# Hermes Agent plugin for WarmReach + Jain Contacts
#
# DROP THIS FILE INTO: ~/.hermes/plugins/
# Hermes auto-loads all .py files from that folder.
#
# What this adds to Hermes:
#   /warmreach       - check WarmReach campaign stats
#   /jain            - check Jain campaign stats
#   /send_whatsapp   - send WhatsApp via Twilio to a contact
#   /send_sms        - send SMS via Twilio to a contact
#   /search_contact  - search contacts by name/city/email
#   /launch_campaign - launch a campaign from chat
#   /meetings        - list all meeting-intent replies
#
# Hermes will call these as tools when you chat with it.
# e.g. "Show me the Jain campaign stats"
#      "Send WhatsApp to Priya Jain in Mumbai"
#      "Search for contacts in Delhi with email"
# ============================================================

import os, json, requests

# Read from environment (set in ~/.hermes/config.yaml or .env)
WARMREACH_ENGINE = os.getenv("WARMREACH_ENGINE_URL", "http://localhost:5000")
JAIN_ENGINE      = os.getenv("JAIN_ENGINE_URL",      "http://localhost:5001")
TWILIO_SID       = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_TOKEN     = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_PHONE     = os.getenv("TWILIO_PHONE_NUMBER", "")  # +1234567890
TWILIO_WA_FROM   = os.getenv("TWILIO_WHATSAPP_FROM", "")  # whatsapp:+14155238886
SUPABASE_URL     = os.getenv("SUPABASE_URL", "")
SUPABASE_KEY     = os.getenv("SUPABASE_SERVICE_KEY", "")

# ---- REGISTRATION (Hermes plugin API) -------------------------
def register_commands(registry):
    registry.register("/warmreach",       cmd_warmreach,       "Show WarmReach LinkedIn campaign stats")
    registry.register("/jain",            cmd_jain,            "Show Jain contacts campaign stats")
    registry.register("/send_whatsapp",   cmd_send_whatsapp,   "Send WhatsApp message to a contact. Usage: /send_whatsapp <mobile> <message>")
    registry.register("/send_sms",        cmd_send_sms,        "Send SMS to a contact. Usage: /send_sms <mobile> <message>")
    registry.register("/search_contact",  cmd_search_contact,  "Search Jain contacts. Usage: /search_contact <name or city or email>")
    registry.register("/launch_campaign", cmd_launch_campaign, "Launch a Jain campaign. Usage: /launch_campaign <segment> <daily_limit>")
    registry.register("/meetings",        cmd_meetings,        "List all meeting-intent replies from Jain campaigns")

def register_tools(registry):
    # Also expose as LLM tools so Hermes can call them autonomously
    registry.tool(
        name="warmreach_stats",
        description="Get WarmReach LinkedIn outreach campaign statistics",
        parameters={},
        handler=tool_warmreach_stats
    )
    registry.tool(
        name="jain_stats",
        description="Get Jain contacts campaign statistics",
        parameters={},
        handler=tool_jain_stats
    )
    registry.tool(
        name="send_whatsapp",
        description="Send a WhatsApp message via Twilio to an Indian mobile number",
        parameters={
            "to_number": {"type": "string", "description": "Mobile number with country code e.g. +919876543210"},
            "message":   {"type": "string", "description": "Message text to send"},
        },
        handler=tool_send_whatsapp
    )
    registry.tool(
        name="send_sms",
        description="Send an SMS via Twilio to an Indian mobile number",
        parameters={
            "to_number": {"type": "string", "description": "Mobile number with country code e.g. +919876543210"},
            "message":   {"type": "string", "description": "SMS text to send (max 160 chars)"},
        },
        handler=tool_send_sms
    )
    registry.tool(
        name="search_jain_contacts",
        description="Search the Jain contacts Supabase database by name, city, state or email",
        parameters={
            "query":  {"type": "string", "description": "Search term - name, city, state or email fragment"},
            "filter": {"type": "string", "description": "Optional: email, mobile, both, professionals", "default": ""},
        },
        handler=tool_search_contacts
    )
    registry.tool(
        name="jain_meetings",
        description="List contacts from Jain campaigns who replied with meeting intent",
        parameters={},
        handler=tool_jain_meetings
    )

# ---- COMMAND HANDLERS -----------------------------------------
def cmd_warmreach(args, ctx):
    try:
        r = requests.get(WARMREACH_ENGINE + "/campaigns", timeout=10)
        camps = r.json()
        if not camps:
            return "No WarmReach campaigns found. Start one at campaign.html"
        lines = ["*WarmReach LinkedIn Campaigns*"]
        for c in camps[:5]:
            sr = requests.get(WARMREACH_ENGINE + "/campaign/" + c["id"] + "/stats", timeout=10)
            s = sr.json()
            lines.append(
                "\n*" + c["name"] + "* [" + c["status"] + "]\n"
                "Sent: " + str(s.get("sent",0)) + " | "
                "Replied: " + str(s.get("replied",0)) + " | "
                "Meetings: " + str(s.get("meetings",0))
            )
        return "\n".join(lines)
    except Exception as e:
        return "WarmReach engine not reachable: " + str(e) + ". Is campaign_engine.py running on port 5000?"

def cmd_jain(args, ctx):
    try:
        r = requests.get(JAIN_ENGINE + "/campaigns", timeout=10)
        camps = r.json()
        if not camps:
            return "No Jain campaigns found. Launch one at jain_campaign.html"
        lines = ["*Jain Contacts Campaigns*"]
        for c in camps[:5]:
            sr = requests.get(JAIN_ENGINE + "/campaign/" + c["id"] + "/stats", timeout=10)
            s = sr.json()
            lines.append(
                "\n*" + c["name"] + "* [" + c["status"] + "]\n"
                "Total: " + str(s.get("total",0)) + " | "
                "Sent: " + str(s.get("sent",0)) + " | "
                "Replied: " + str(s.get("replied",0)) + " | "
                "Meetings: " + str(s.get("meetings",0))
            )
        return "\n".join(lines)
    except Exception as e:
        return "Jain engine not reachable: " + str(e) + ". Is jain_engine.py running on port 5001?"

def cmd_send_whatsapp(args, ctx):
    parts = args.strip().split(" ", 1)
    if len(parts) < 2:
        return "Usage: /send_whatsapp +919876543210 Your message here"
    number, message = parts[0], parts[1]
    return _send_twilio_whatsapp(number, message)

def cmd_send_sms(args, ctx):
    parts = args.strip().split(" ", 1)
    if len(parts) < 2:
        return "Usage: /send_sms +919876543210 Your message here"
    number, message = parts[0], parts[1]
    return _send_twilio_sms(number, message)

def cmd_search_contact(args, ctx):
    return _search_supabase(args.strip(), "")

def cmd_launch_campaign(args, ctx):
    parts = args.strip().split()
    seg = parts[0] if parts else "email_ready"
    limit = int(parts[1]) if len(parts) > 1 else 50
    try:
        r = requests.post(JAIN_ENGINE + "/campaign/launch",
            json={"name": "Hermes launched - " + seg,
                  "segment": seg, "daily_limit": limit,
                  "prompt": "Write a warm personalised outreach email to {{name}} from {{city}} about our Jain business network.",
                  "offer": "Jain business network and annual summit.",
                  "channels": {"email": True}},
            timeout=15)
        d = r.json()
        if d.get("error"):
            return "Launch failed: " + d["error"]
        return ("Campaign launched! ID: " + d["campaign_id"][:8] + "...\n"
                "Contacts: " + str(d["contacts"]) + "\n"
                "Model: " + d.get("model","?"))
    except Exception as e:
        return "Launch failed: " + str(e)

def cmd_meetings(args, ctx):
    try:
        r = requests.get(JAIN_ENGINE + "/campaigns", timeout=10)
        camps = r.json()
        all_meetings = []
        for c in camps[:3]:
            mr = requests.get(JAIN_ENGINE + "/campaign/" + c["id"] + "/meetings", timeout=10)
            for m in (mr.json() or []):
                ct = m.get("jain_contacts") or {}
                all_meetings.append({
                    "name": ct.get("name","?"), "city": ct.get("city",""),
                    "email": ct.get("email",""), "mobile": ct.get("mobile",""),
                    "reply": (m.get("reply_body") or "")[:100],
                    "time": (m.get("replied_at") or "")[:16]
                })
        if not all_meetings:
            return "No meetings detected yet. AI agent is working..."
        lines = ["*Meeting-intent replies: " + str(len(all_meetings)) + "*"]
        for m in all_meetings[:10]:
            lines.append(
                "\n" + m["name"] + " (" + m["city"] + ")\n"
                + (m["email"] or m["mobile"] or "no contact") + "\n"
                "Said: " + m["reply"] + "\n"
                "At: " + m["time"]
            )
        return "\n".join(lines)
    except Exception as e:
        return "Error: " + str(e)

# ---- TOOL HANDLERS (for autonomous LLM use) -------------------
def tool_warmreach_stats(params):
    return cmd_warmreach("", None)

def tool_jain_stats(params):
    return cmd_jain("", None)

def tool_send_whatsapp(params):
    return _send_twilio_whatsapp(params["to_number"], params["message"])

def tool_send_sms(params):
    return _send_twilio_sms(params["to_number"], params["message"])

def tool_search_contacts(params):
    return _search_supabase(params.get("query",""), params.get("filter",""))

def tool_jain_meetings(params):
    return cmd_meetings("", None)

# ---- HELPERS --------------------------------------------------
def _send_twilio_whatsapp(to_number, message):
    if not TWILIO_SID or not TWILIO_TOKEN:
        return "Twilio not configured. Set TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN in .env"
    # normalise Indian mobile
    number = to_number.strip().replace(" ","")
    if not number.startswith("+"):
        if number.startswith("91") and len(number) == 12:
            number = "+" + number
        else:
            number = "+91" + number.lstrip("0")
    wa_to = "whatsapp:" + number
    wa_from = TWILIO_WA_FROM or ("whatsapp:" + TWILIO_PHONE)
    try:
        r = requests.post(
            "https://api.twilio.com/2010-04-01/Accounts/" + TWILIO_SID + "/Messages.json",
            auth=(TWILIO_SID, TWILIO_TOKEN),
            data={"From": wa_from, "To": wa_to, "Body": message},
            timeout=15
        )
        d = r.json()
        if r.ok:
            return "WhatsApp sent to " + number + " (SID: " + d.get("sid","")[:10] + "...)"
        return "Twilio error: " + d.get("message","unknown")
    except Exception as e:
        return "WhatsApp send failed: " + str(e)

def _send_twilio_sms(to_number, message):
    if not TWILIO_SID or not TWILIO_TOKEN:
        return "Twilio not configured. Set TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN in .env"
    number = to_number.strip().replace(" ","")
    if not number.startswith("+"):
        if number.startswith("91") and len(number) == 12:
            number = "+" + number
        else:
            number = "+91" + number.lstrip("0")
    try:
        r = requests.post(
            "https://api.twilio.com/2010-04-01/Accounts/" + TWILIO_SID + "/Messages.json",
            auth=(TWILIO_SID, TWILIO_TOKEN),
            data={"From": TWILIO_PHONE, "To": number, "Body": message[:160]},
            timeout=15
        )
        d = r.json()
        if r.ok:
            return "SMS sent to " + number + " (SID: " + d.get("sid","")[:10] + "...)"
        return "Twilio error: " + d.get("message","unknown")
    except Exception as e:
        return "SMS send failed: " + str(e)

def _search_supabase(query, filter_type):
    if not SUPABASE_URL or not SUPABASE_KEY:
        return "Supabase not configured. Set SUPABASE_URL and SUPABASE_SERVICE_KEY in .env"
    params = "select=name,email,mobile,city,state,company,completeness&limit=8&order=completeness.desc"
    if query:
        # try name first, then city
        params += "&or=(name.ilike.*" + query + "*,city.ilike.*" + query + "*,email.ilike.*" + query + "*)"
    if filter_type == "email":
        params += "&has_email=eq.true"
    elif filter_type == "mobile":
        params += "&has_mobile=eq.true"
    elif filter_type == "both":
        params += "&has_email=eq.true&has_mobile=eq.true"
    elif filter_type == "professionals":
        params += "&has_company=eq.true"
    try:
        r = requests.get(
            SUPABASE_URL + "/rest/v1/jain_contacts?" + params,
            headers={"apikey": SUPABASE_KEY, "Authorization": "Bearer " + SUPABASE_KEY},
            timeout=10
        )
        contacts = r.json()
        if not contacts:
            return "No contacts found for: " + query
        lines = ["Found " + str(len(contacts)) + " contacts:"]
        for c in contacts:
            loc = ", ".join(filter(None, [c.get("city"), c.get("state")]))
            lines.append(
                (c.get("name") or "-") + " | " + loc + "\n"
                "  " + (c.get("email") or "") + " | " + (c.get("mobile") or "") +
                (" | " + c.get("company") if c.get("company") else "")
            )
        return "\n".join(lines)
    except Exception as e:
        return "Search error: " + str(e)
