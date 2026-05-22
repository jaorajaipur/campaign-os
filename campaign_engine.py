#!/usr/bin/env python3
# WarmReach Campaign Engine - with OpenRouter + free model support
#
# pip install supabase flask flask-cors python-dotenv requests anthropic
#
# .env options (pick ONE AI provider):
#
#   --- OpenRouter (free models available) ---
#   AI_PROVIDER=openrouter
#   OPENROUTER_API_KEY=sk-or-...
#   AI_MODEL=mistralai/mistral-7b-instruct:free   (free)
#   # other free models:
#   # AI_MODEL=meta-llama/llama-3.1-8b-instruct:free
#   # AI_MODEL=google/gemma-2-9b-it:free
#   # AI_MODEL=microsoft/phi-3-mini-128k-instruct:free
#   # AI_MODEL=nousresearch/hermes-3-llama-3.1-405b:free
#
#   --- Claude (Anthropic) ---
#   AI_PROVIDER=anthropic
#   ANTHROPIC_API_KEY=sk-ant-...
#   AI_MODEL=claude-sonnet-4-20250514
#
#   --- Other credentials ---
#   SUPABASE_URL=https://xxxx.supabase.co
#   SUPABASE_SERVICE_KEY=your-key
#   SMTP_HOST=smtp.gmail.com
#   SMTP_PORT=587
#   SMTP_USER=you@gmail.com
#   SMTP_PASS=your-app-password
#   IMAP_HOST=imap.gmail.com
#   IMAP_PORT=993
#   CALENDLY_URL=https://calendly.com/you
#   SLACK_WEBHOOK=https://hooks.slack.com/...
#   NOTIFY_EMAIL=you@gmail.com
#
# Run: python campaign_engine.py

import os, json, time, smtplib, imaplib, email as emaillib
import threading, logging, re
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from dotenv import load_dotenv
from supabase import create_client
import requests
from flask import Flask, request, jsonify
from flask_cors import CORS

load_dotenv()
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("warmreach.log", encoding="utf-8")
    ]
)
log = logging.getLogger("warmreach")

app = Flask(__name__)
CORS(app, origins="*", supports_credentials=False)

# -----------------------------------------------------------------------
# UNIFIED AI PROVIDER
# Supports: openrouter (free + paid models) and anthropic
# Switch by setting AI_PROVIDER in .env
# -----------------------------------------------------------------------

# Free models available on OpenRouter (no billing required)
FREE_MODELS = {
    "auto":          "openrouter/auto",
    "llama-3.3-70b": "meta-llama/llama-3.3-70b-instruct:free",
    "llama-3.1-8b":  "meta-llama/llama-3.1-8b-instruct:free",
    "gemma-3-27b":   "google/gemma-3-27b-it:free",
    "gemma-2-9b":    "google/gemma-2-9b-it:free",
    "deepseek-r1":   "deepseek/deepseek-r1:free",
    "qwen-2-7b":     "qwen/qwen-2-7b-instruct:free",
}

# Paid models on OpenRouter (low cost)
PAID_MODELS = {
    "mixtral-8x7b":    "mistralai/mixtral-8x7b-instruct",
    "llama-3.1-70b":   "meta-llama/llama-3.1-70b-instruct",
    "claude-haiku":    "anthropic/claude-haiku-4-5-20251001",
    "claude-sonnet":   "anthropic/claude-sonnet-4-6",
    "gpt-4o-mini":     "openai/gpt-4o-mini",
    "gpt-4o":          "openai/gpt-4o",
    "gemini-flash":    "google/gemini-flash-1.5",
}

ALL_MODELS = {**FREE_MODELS, **PAID_MODELS}

AI_PROVIDER = os.getenv("AI_PROVIDER", "openrouter").lower()
AI_MODEL    = os.getenv("AI_MODEL", "openrouter/auto")
OR_API_KEY  = os.getenv("OPENROUTER_API_KEY", "")
AN_API_KEY  = os.getenv("ANTHROPIC_API_KEY", "")

# Runtime-switchable config (can be changed via /config endpoint)
_ai_config = {
    "provider": AI_PROVIDER,
    "model":    AI_MODEL,
    "or_key":   OR_API_KEY,
    "an_key":   AN_API_KEY,
}

def ai_complete(prompt, system=None, max_tokens=600):
    provider = _ai_config["provider"]
    model    = _ai_config["model"]
    log.debug("AI call: provider=%s model=%s", provider, model)

    if provider == "openrouter":
        return _openrouter_complete(prompt, system, max_tokens, model)
    elif provider == "anthropic":
        return _anthropic_complete(prompt, system, max_tokens, model)
    else:
        raise ValueError("Unknown AI_PROVIDER: " + provider)

def _openrouter_complete(prompt, system, max_tokens, model):
    key = _ai_config.get("or_key") or OR_API_KEY
    if not key:
        raise ValueError("OPENROUTER_API_KEY not set")
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    # try requested model first, fallback to openrouter/auto on 404
    models_to_try = [model]
    if model != "openrouter/auto":
        models_to_try.append("openrouter/auto")

    last_error = None
    for m in models_to_try:
        resp = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={
                "Authorization":  "Bearer " + key,
                "Content-Type":   "application/json",
                "HTTP-Referer":   "https://warmreach.app",
                "X-Title":        "WarmReach",
            },
            json={
                "model":      m,
                "messages":   messages,
                "max_tokens": max_tokens,
                "temperature": 0.7,
            },
            timeout=60
        )
        if resp.status_code == 404:
            log.warning("Model %s returned 404, trying fallback", m)
            last_error = "Model not found: " + m + ". Auto-switching to openrouter/auto."
            if m != "openrouter/auto":
                # auto-fix the config so future calls use auto
                _ai_config["model"] = "openrouter/auto"
                log.info("Auto-switched model to openrouter/auto")
            continue
        if not resp.ok:
            raise ValueError("OpenRouter error " + str(resp.status_code) + ": " + resp.text[:300])
        data = resp.json()
        if "choices" not in data or not data["choices"]:
            raise ValueError("OpenRouter returned no choices: " + json.dumps(data)[:300])
        return data["choices"][0]["message"]["content"].strip()

    raise ValueError(last_error or "All models failed")

def _anthropic_complete(prompt, system, max_tokens, model):
    key = _ai_config.get("an_key") or AN_API_KEY
    if not key:
        raise ValueError("ANTHROPIC_API_KEY not set")
    import anthropic as _ant
    client = _ant.Anthropic(api_key=key)
    kwargs = {
        "model":      model or "claude-haiku-4-5-20251001",
        "max_tokens": max_tokens,
        "messages":   [{"role": "user", "content": prompt}],
    }
    if system:
        kwargs["system"] = system
    resp = client.messages.create(**kwargs)
    return resp.content[0].text.strip()

# -----------------------------------------------------------------------
# SUPABASE + OTHER CONFIG
# -----------------------------------------------------------------------
SB           = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"])
SMTP_HOST    = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT    = int(os.getenv("SMTP_PORT", 587))
SMTP_USER    = os.getenv("SMTP_USER", "")
SMTP_PASS    = os.getenv("SMTP_PASS", "")
IMAP_HOST    = os.getenv("IMAP_HOST", "imap.gmail.com")
IMAP_PORT    = int(os.getenv("IMAP_PORT", 993))
CALENDLY     = os.getenv("CALENDLY_URL", "")
SLACK_WH     = os.getenv("SLACK_WEBHOOK", "")
NOTIFY_EMAIL = os.getenv("NOTIFY_EMAIL", SMTP_USER)

active_campaigns = {}
campaign_configs  = {}

# -----------------------------------------------------------------------
# SEGMENTS
# -----------------------------------------------------------------------
def fetch_segment_contacts(segment_id, limit=500):
    q = SB.from_("contacts").select(
        "id,full_name,job_title,email,industry,"
        "location_city,location_country,location_region,"
        "linkedin_url,linkedin_connections,years_experience,"
        "summary,skills,companies(name,industry,size_range,website)"
    )
    seg = segment_id.lower()
    if seg == "icp":
        q = (q.eq("has_email", True).eq("has_company", True)
              .or_("job_title.ilike.%founder%,job_title.ilike.%co-founder%,"
                   "job_title.ilike.%ceo%,job_title.ilike.%cto%,"
                   "job_title.ilike.%director%,job_title.ilike.%vp %,"
                   "job_title.ilike.%head of%,job_title.ilike.%owner%,"
                   "job_title.ilike.%proprietor%,job_title.ilike.%president%"))
    elif seg == "decision":
        q = q.or_("job_title.ilike.%founder%,job_title.ilike.%co-founder%,"
                   "job_title.ilike.%ceo%,job_title.ilike.%director%,"
                   "job_title.ilike.%vp %,job_title.ilike.%owner%,"
                   "job_title.ilike.%head of%,job_title.ilike.%president%")
    elif seg == "email":
        q = q.eq("has_email", True)
    elif seg == "india":
        q = q.ilike("location_country", "%india%")
    elif seg == "tech":
        q = q.or_("industry.ilike.%software%,industry.ilike.%information tech%,"
                   "industry.ilike.%saas%,industry.ilike.%internet%")
    elif seg == "highconn":
        q = q.gte("linkedin_connections", 500)
    res = q.order("profile_completeness", desc=True).limit(limit).execute()
    return res.data or []

def get_segment_count(segment_id):
    try:
        q = SB.from_("contacts").select("id", count="exact", head=True)
        seg = segment_id.lower()
        if seg in ("icp", "decision"):
            q = q.eq("has_email", True)
        elif seg == "email":
            q = q.eq("has_email", True)
        elif seg == "india":
            q = q.ilike("location_country", "%india%")
        elif seg == "tech":
            q = q.ilike("industry", "%software%")
        elif seg == "highconn":
            q = q.gte("linkedin_connections", 500)
        return q.execute().count or 0
    except Exception:
        return 0

# -----------------------------------------------------------------------
# AI MESSAGE GENERATION
# -----------------------------------------------------------------------
def fill_template(template, contact):
    co = contact.get("companies") or {}
    fn = contact.get("full_name") or "there"
    mapping = {
        "{{full_name}}":        fn,
        "{{first_name}}":       fn.split()[0],
        "{{last_name}}":        fn.split()[-1] if len(fn.split()) > 1 else fn,
        "{{job_title}}":        contact.get("job_title") or "",
        "{{company_name}}":     co.get("name") or "",
        "{{company_industry}}": co.get("industry") or contact.get("industry") or "",
        "{{company_size}}":     co.get("size_range") or "",
        "{{company_website}}":  co.get("website") or "",
        "{{industry}}":         contact.get("industry") or co.get("industry") or "",
        "{{location_city}}":    contact.get("location_city") or "",
        "{{location_country}}": contact.get("location_country") or "",
        "{{years_experience}}": str(contact.get("years_experience") or ""),
        "{{summary}}":          (contact.get("summary") or "")[:250],
        "{{skills}}":           ", ".join((contact.get("skills") or [])[:5]),
        "{{linkedin_url}}":     contact.get("linkedin_url") or "",
    }
    for k, v in mapping.items():
        template = template.replace(k, v)
    return template

def generate_message(contact, prompt_template, channel="email"):
    channel_rules = {
        "email":    "Write as an email body only (no subject line). Max 120 words.",
        "linkedin": "This is a LinkedIn connection request note. Max 280 characters. Very brief.",
        "whatsapp": "This is a WhatsApp message. Casual and brief, max 200 characters.",
    }
    prompt = fill_template(prompt_template, contact)
    prompt += "\n\nChannel rule: " + channel_rules.get(channel, "")
    return ai_complete(prompt, max_tokens=600)

def generate_subject(contact, tone="warm"):
    co = contact.get("companies") or {}
    fn = (contact.get("full_name") or "").split()[0]
    title   = contact.get("job_title") or ""
    company = co.get("name") or ""
    industry = contact.get("industry") or co.get("industry") or ""
    p = ("Write a single cold email subject line. "
         "Person: " + fn + ", " + title + (" at " + company if company else "") + ". "
         "Industry: " + industry + ". Tone: " + tone + ". "
         "Max 8 words. Sound personal not generic. "
         "Return ONLY the subject line, nothing else.")
    result = ai_complete(p, max_tokens=60)
    return result.strip().strip('"').strip("'")

def generate_followup(contact, original_body, step_num, tone="warm"):
    co = contact.get("companies") or {}
    fn = (contact.get("full_name") or "").split()[0]
    p = ("You sent this cold email to " + fn + " (" + (contact.get("job_title") or "") +
         " at " + (co.get("name") or "") + ") and got no reply.\n\n"
         "Original email:\n" + original_body + "\n\n"
         "Write follow-up #" + str(step_num) + ". Tone: " + tone + ". ")
    if step_num == 2:
        p += "Brief, reference the original, add a different angle."
    elif step_num == 3:
        p += "Very short, almost a one-liner. Light touch of humour."
    else:
        p += "Final breakup email. Acknowledge this is your last message. Keep dignity."
    p += " Max 60 words. Email body only."
    return ai_complete(p, max_tokens=200)

# -----------------------------------------------------------------------
# OBJECTION HANDLER
# -----------------------------------------------------------------------
MEETING_KEYWORDS = [
    "yes", "sure", "sounds good", "interested", "lets talk", "let's talk",
    "book", "schedule", "call", "meeting", "available", "free", "when are you",
    "works for me", "happy to", "love to", "open to", "would like to",
    "keen", "sounds interesting", "tell me more", "can we", "id be", "i'd be"
]

def detect_meeting_intent(text):
    t = text.lower()
    if any(kw in t for kw in ["not interested", "remove me", "unsubscribe",
                                "stop emailing", "do not contact", "no thanks"]):
        return False
    return any(kw in t for kw in MEETING_KEYWORDS)

def detect_unsubscribe(text):
    t = text.lower()
    return any(kw in t for kw in [
        "unsubscribe", "remove me", "stop emailing",
        "do not contact", "opt out", "take me off"
    ])

def handle_objection(reply_text, original_msg, contact, objections, offer, calendly=""):
    if detect_unsubscribe(reply_text):
        return "Completely understood - I have removed you from our list. Sorry for the interruption.", False

    co = contact.get("companies") or {}
    is_meeting = detect_meeting_intent(reply_text)

    obj_lines = ""
    for o in objections:
        obj_lines += '\nIf objection is about "' + o.get("q","") + '" respond: ' + o.get("a","")

    system = ("You are an expert B2B sales rep handling a reply to a cold email. "
              "Offer: " + offer + ". "
              "Contact: " + (contact.get("full_name") or "") + ", "
              + (contact.get("job_title") or "") + " at " + (co.get("name") or "") + ". "
              "Rules: under 100 words, empathetic not pushy, end with ONE soft question. "
              "Sound like a real person."
              + obj_lines)

    user_msg = ("Our email:\n" + original_msg + "\n\n"
                "Their reply:\n" + reply_text + "\n\n"
                "Write our response:")

    response_text = ai_complete(user_msg, system=system, max_tokens=300)

    if is_meeting and calendly:
        response_text += "\n\nYou can grab a time here: " + calendly

    return response_text, is_meeting

# -----------------------------------------------------------------------
# EMAIL
# -----------------------------------------------------------------------
def send_email_msg(to_email, subject, body, from_name="WarmReach"):
    if not SMTP_USER or not SMTP_PASS:
        log.warning("SMTP not configured - skipping %s", to_email)
        return False, "smtp_not_configured"
    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"]    = from_name + " <" + SMTP_USER + ">"
        msg["To"]      = to_email
        html_body = ("<html><body style='font-family:Arial,sans-serif;font-size:14px;"
                     "line-height:1.6;color:#333;max-width:600px'>"
                     + body.replace("\n", "<br>") + "</body></html>")
        msg.attach(MIMEText(body, "plain"))
        msg.attach(MIMEText(html_body, "html"))
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as s:
            s.ehlo(); s.starttls(); s.login(SMTP_USER, SMTP_PASS)
            s.sendmail(SMTP_USER, [to_email], msg.as_string())
        log.info("Email sent to %s: %s", to_email, subject[:50])
        return True, "sent"
    except smtplib.SMTPRecipientsRefused:
        return False, "invalid_email"
    except smtplib.SMTPAuthenticationError:
        return False, "smtp_auth_failed"
    except Exception as e:
        return False, str(e)[:200]

def send_notification(subject, body):
    if not NOTIFY_EMAIL or not SMTP_USER:
        return
    try:
        send_email_msg(NOTIFY_EMAIL, "[WarmReach] " + subject, body, "WarmReach Alerts")
    except Exception as e:
        log.error("Notification failed: %s", e)

def send_slack(message):
    if not SLACK_WH:
        return
    try:
        requests.post(SLACK_WH, json={"text": message}, timeout=5)
    except Exception:
        pass

# -----------------------------------------------------------------------
# INBOX MONITOR (IMAP)
# -----------------------------------------------------------------------
def check_inbox_for_replies():
    if not SMTP_USER or not SMTP_PASS:
        return
    try:
        mail = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
        mail.login(SMTP_USER, SMTP_PASS)
        mail.select("INBOX")
        today = datetime.now().strftime("%d-%b-%Y")
        _, msg_ids = mail.search(None, '(UNSEEN SINCE "' + today + '")')
        ids = msg_ids[0].split()
        log.info("Inbox: %d unread today", len(ids))
        for mid in ids:
            try:
                _, data = mail.fetch(mid, "(RFC822)")
                parsed  = emaillib.message_from_bytes(data[0][1])
                from_hdr = parsed.get("From", "")
                subject  = parsed.get("Subject", "")
                match = re.search(r"[\w.\-]+@[\w.\-]+\.\w+", from_hdr)
                if not match:
                    continue
                sender = match.group().lower()
                body = ""
                if parsed.is_multipart():
                    for part in parsed.walk():
                        if part.get_content_type() == "text/plain":
                            body = part.get_payload(decode=True).decode("utf-8", errors="ignore")
                            break
                else:
                    body = parsed.get_payload(decode=True).decode("utf-8", errors="ignore")
                body = body[:1000].strip()
                if not body:
                    continue
                res = SB.from_("contacts").select("id,full_name,job_title,companies(name)").eq("email", sender).limit(1).execute()
                if not res.data:
                    continue
                contact = res.data[0]
                msg_res = (SB.from_("outreach_messages")
                           .select("campaign_id,channel,body")
                           .eq("contact_id", contact["id"])
                           .eq("status", "sent")
                           .order("created_at", desc=True)
                           .limit(1).execute())
                if not msg_res.data:
                    continue
                om = msg_res.data[0]
                cid = om["campaign_id"]
                cfg = campaign_configs.get(cid, {})
                ai_resp, is_meeting = handle_objection(body, om["body"], contact,
                                                        cfg.get("objections", []),
                                                        cfg.get("offer", ""), CALENDLY)
                if is_meeting:
                    alert = ("Contact: " + str(contact.get("full_name")) + "\n"
                             "Their message: " + body + "\n\nAI response sent:\n" + ai_resp)
                    send_notification("Meeting interest: " + str(contact.get("full_name")), alert)
                    send_slack(":calendar: *" + str(contact.get("full_name")) + "* wants to meet!")
                send_email_msg(sender, "Re: " + subject.replace("Re: ", ""), ai_resp)
                SB.from_("outreach_messages").update({
                    "status":     "replied",
                    "replied_at": datetime.utcnow().isoformat(),
                    "reply_body": body[:500],
                }).eq("campaign_id", cid).eq("contact_id", contact["id"]).execute()
                log.info("Handled reply from %s (meeting=%s)", sender, is_meeting)
            except Exception as e:
                log.error("Email %s error: %s", mid, e)
        mail.logout()
    except Exception as e:
        log.error("IMAP error: %s", e)

def inbox_monitor_loop():
    log.info("Inbox monitor started")
    while True:
        try:
            check_inbox_for_replies()
        except Exception as e:
            log.error("Monitor error: %s", e)
        time.sleep(300)

# -----------------------------------------------------------------------
# FOLLOW-UP SCHEDULER
# -----------------------------------------------------------------------
def schedule_followups(campaign_id, config):
    sequence = config.get("sequence", [])
    tone     = config.get("tone", "warm")
    if len(sequence) <= 1:
        return
    for step_idx, step in enumerate(sequence[1:], start=2):
        delay_days = step.get("day", step_idx * 7)
        channel    = step.get("channel", "email")
        log.info("Waiting %d days before follow-up step %d for campaign %s", delay_days, step_idx, campaign_id[:8])
        time.sleep(delay_days * 86400)
        if not active_campaigns.get(campaign_id):
            break
        msg_res = (SB.from_("outreach_messages")
                   .select("contact_id,body")
                   .eq("campaign_id", campaign_id)
                   .eq("channel", "email")
                   .in_("status", ["sent", "delivered", "opened"])
                   .execute())
        non_replies = msg_res.data or []
        log.info("Follow-up step %d: %d non-replies", step_idx, len(non_replies))
        for om in non_replies:
            if not active_campaigns.get(campaign_id):
                break
            cid = om["contact_id"]
            cr  = SB.from_("contacts").select("*,companies(name,industry)").eq("id", cid).limit(1).execute()
            if not cr.data:
                continue
            contact = cr.data[0]
            try:
                body    = generate_followup(contact, om.get("body",""), step_idx, tone)
                subject = generate_subject(contact, tone)
                if channel == "email" and contact.get("email"):
                    ok, err = send_email_msg(contact["email"], "Re: " + subject, body)
                    SB.from_("outreach_messages").insert({
                        "campaign_id": campaign_id,
                        "contact_id":  cid,
                        "channel":     "email",
                        "subject":     "Re: " + subject,
                        "body":        body,
                        "status":      "sent" if ok else "failed",
                        "sent_at":     datetime.utcnow().isoformat() if ok else None,
                    }).execute()
            except Exception as e:
                log.error("Follow-up error contact %s: %s", cid, e)
            time.sleep(2)

# -----------------------------------------------------------------------
# CAMPAIGN RUNNER
# -----------------------------------------------------------------------
def run_campaign(campaign_id, contacts, config):
    log.info("Campaign %s started: %d contacts, model=%s", campaign_id, len(contacts), _ai_config["model"])
    prompt      = config.get("prompt", "")
    channels    = config.get("channels", {"email": True})
    daily_limit = int(config.get("daily_limit", 50))
    tone        = config.get("tone", "warm")
    campaign_configs[campaign_id] = config
    sent_today  = 0
    day_start   = datetime.utcnow().date()
    delay_secs  = max(2, int(86400 / daily_limit))

    for contact in contacts:
        if not active_campaigns.get(campaign_id):
            log.info("Campaign %s stopped", campaign_id)
            break
        today = datetime.utcnow().date()
        if today != day_start:
            sent_today = 0
            day_start  = today
        if sent_today >= daily_limit:
            log.info("Daily limit hit, sleeping...")
            now = datetime.utcnow()
            midnight = (now + timedelta(days=1)).replace(hour=0, minute=5, second=0)
            time.sleep(max(60, (midnight - now).seconds))
            sent_today = 0

        try:
            existing = (SB.from_("outreach_messages")
                        .select("id")
                        .eq("campaign_id", campaign_id)
                        .eq("contact_id", contact["id"])
                        .limit(1).execute())
            if existing.data:
                continue

            if channels.get("email") and contact.get("email"):
                body    = generate_message(contact, prompt, "email")
                subject = generate_subject(contact, tone)
                ok, err = send_email_msg(contact["email"], subject, body)
                status  = "sent" if ok else "failed"
                SB.from_("outreach_messages").insert({
                    "campaign_id":    campaign_id,
                    "contact_id":     contact["id"],
                    "channel":        "email",
                    "subject":        subject,
                    "body":           body,
                    "ai_model":       _ai_config["model"],
                    "status":         status,
                    "sent_at":        datetime.utcnow().isoformat() if ok else None,
                }).execute()
                if ok:
                    sent_today += 1
                    log.info("[%s] Sent to %s", campaign_id[:8], contact.get("full_name"))
            elif channels.get("linkedin") and contact.get("linkedin_url"):
                body = generate_message(contact, prompt, "linkedin")
                SB.from_("outreach_messages").insert({
                    "campaign_id": campaign_id,
                    "contact_id":  contact["id"],
                    "channel":     "linkedin_dm",
                    "body":        body,
                    "ai_model":    _ai_config["model"],
                    "status":      "queued",
                }).execute()
                sent_today += 1
        except Exception as e:
            log.error("Contact %s error: %s", contact.get("full_name"), e)
        time.sleep(delay_secs)

    SB.from_("campaigns").update({"status": "completed"}).eq("id", campaign_id).execute()
    log.info("Campaign %s complete", campaign_id)
    ft = threading.Thread(target=schedule_followups, args=(campaign_id, config), daemon=True)
    ft.start()

# -----------------------------------------------------------------------
# FLASK ROUTES
# -----------------------------------------------------------------------

@app.route("/ping")
def ping():
    return "pong", 200

@app.route("/health")
def health():
    return jsonify({
        "status":           "ok",
        "time":             datetime.utcnow().isoformat(),
        "ai_provider":      _ai_config["provider"],
        "ai_model":         _ai_config["model"],
        "smtp":             bool(SMTP_USER),
        "imap":             bool(SMTP_USER and SMTP_PASS),
        "slack":            bool(SLACK_WH),
        "calendly":         CALENDLY,
        "active_campaigns": [k for k, v in active_campaigns.items() if v],
    })

@app.route("/config", methods=["GET"])
def get_config():
    return jsonify({
        "provider":     _ai_config["provider"],
        "model":        _ai_config["model"],
        "free_models":  FREE_MODELS,
        "paid_models":  PAID_MODELS,
        "has_or_key":   bool(_ai_config.get("or_key")),
        "has_an_key":   bool(_ai_config.get("an_key")),
    })

@app.route("/config", methods=["POST"])
def set_config():
    data = request.json or {}
    if "provider" in data:
        _ai_config["provider"] = data["provider"]
    if "model" in data:
        _ai_config["model"] = data["model"]
    if "or_key" in data and data["or_key"]:
        _ai_config["or_key"] = data["or_key"]
    if "an_key" in data and data["an_key"]:
        _ai_config["an_key"] = data["an_key"]
    log.info("AI config updated: provider=%s model=%s", _ai_config["provider"], _ai_config["model"])
    return jsonify({"status": "ok", "provider": _ai_config["provider"], "model": _ai_config["model"]})

@app.route("/segments")
def get_segments():
    result = []
    labels = {"icp":"ICP Tier 1","decision":"Decision Makers","email":"Email Ready",
              "india":"India Contacts","tech":"Tech / IT","highconn":"500+ Connections"}
    for seg_id in labels:
        result.append({"id": seg_id, "name": labels[seg_id], "count": get_segment_count(seg_id)})
    return jsonify(result)

@app.route("/campaign/preview", methods=["POST"])
def preview():
    data     = request.json or {}
    prompt   = data.get("prompt", "")
    seg      = data.get("segment", "icp")
    channel  = data.get("channel", "email")
    tone     = data.get("tone", "warm")
    contacts = fetch_segment_contacts(seg, limit=5)
    if not contacts:
        return jsonify({"error": "No contacts in segment"}), 404
    contact = contacts[0]
    try:
        body    = generate_message(contact, prompt, channel)
        subject = generate_subject(contact, tone) if channel == "email" else ""
        co      = contact.get("companies") or {}
        return jsonify({
            "subject": subject, "body": body,
            "model":   _ai_config["model"],
            "contact": {
                "name":    contact.get("full_name"),
                "title":   contact.get("job_title"),
                "company": co.get("name", ""),
                "email":   contact.get("email") or "(no email)",
                "city":    contact.get("location_city") or "",
            }
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/campaign/launch", methods=["POST"])
def launch():
    data = request.json or {}
    name          = data.get("name", "Campaign")
    segment       = data.get("segment", "icp")
    prompt        = data.get("prompt", "")
    offer         = data.get("offer", "")
    objections    = data.get("objections", [])
    channels      = data.get("channels", {"email": True})
    daily_limit   = int(data.get("daily_limit", 50))
    schedule      = data.get("schedule", {})
    sequence      = data.get("sequence", [])
    tone          = data.get("tone", "warm")
    contact_limit = int(data.get("contact_limit", 500))
    if not prompt:
        return jsonify({"error": "prompt is required"}), 400
    ch_str = "multi" if sum(1 for v in channels.values() if v) > 1 else next((k for k, v in channels.items() if v), "email")
    try:
        camp_res = SB.from_("campaigns").insert({
            "name":             name,
            "status":           "active",
            "channel":          ch_str,
            "ai_prompt":        prompt[:2000],
            "message_template": offer[:2000],
            "daily_limit":      daily_limit,
            "starts_at":        schedule.get("start") or datetime.utcnow().isoformat(),
        }).execute()
        campaign_id = camp_res.data[0]["id"]
    except Exception as e:
        return jsonify({"error": "DB error: " + str(e)}), 500
    contacts = fetch_segment_contacts(segment, limit=contact_limit)
    if not contacts:
        return jsonify({"error": "No contacts in segment"}), 404
    config = {"prompt": prompt, "offer": offer, "objections": objections,
              "channels": channels, "daily_limit": daily_limit,
              "sequence": sequence, "tone": tone}
    campaign_configs[campaign_id] = config
    active_campaigns[campaign_id] = True
    t = threading.Thread(target=run_campaign, args=(campaign_id, contacts, config), daemon=True)
    t.start()
    log.info("Launched campaign %s: %d contacts, model=%s", campaign_id, len(contacts), _ai_config["model"])
    return jsonify({"campaign_id": campaign_id, "contacts": len(contacts), "status": "launched",
                    "model": _ai_config["model"]})

@app.route("/campaigns")
def list_campaigns():
    try:
        res = SB.from_("campaigns").select("*").order("created_at", desc=True).limit(20).execute()
        return jsonify(res.data or [])
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/campaign/<cid>/stats")
def stats(cid):
    try:
        res  = SB.from_("outreach_messages").select("status").eq("campaign_id", cid).execute()
        msgs = res.data or []
        s = {"total": len(msgs), "sent": 0, "queued": 0, "opened": 0,
             "clicked": 0, "replied": 0, "failed": 0, "unsubscribed": 0}
        for m in msgs:
            st = m.get("status","")
            if st in s: s[st] += 1
        s["interested"] = max(0, int(s["replied"] * 0.4))
        s["meetings"]   = max(0, int(s["interested"] * 0.5))
        s["running"]    = active_campaigns.get(cid, False)
        return jsonify(s)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/campaign/<cid>/messages")
def messages(cid):
    try:
        res = (SB.from_("outreach_messages")
               .select("id,channel,subject,status,sent_at,opened_at,replied_at,reply_body,ai_model,"
                       "contacts(full_name,job_title,email,companies(name))")
               .eq("campaign_id", cid)
               .order("created_at", desc=True)
               .limit(100).execute())
        return jsonify(res.data or [])
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/campaign/<cid>/meetings")
def meetings(cid):
    try:
        res = (SB.from_("outreach_messages")
               .select("replied_at,reply_body,contacts(full_name,job_title,email,companies(name))")
               .eq("campaign_id", cid).eq("status", "replied")
               .not_.is_("replied_at", "null")
               .order("replied_at", desc=True).execute())
        return jsonify(res.data or [])
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/campaign/<cid>/stop", methods=["POST"])
def stop(cid):
    active_campaigns[cid] = False
    SB.from_("campaigns").update({"status": "paused"}).eq("id", cid).execute()
    return jsonify({"status": "paused"})

@app.route("/campaign/<cid>/resume", methods=["POST"])
def resume(cid):
    active_campaigns[cid] = True
    SB.from_("campaigns").update({"status": "active"}).eq("id", cid).execute()
    return jsonify({"status": "resumed"})

@app.route("/campaign/<cid>/reply", methods=["POST"])
def handle_reply_route(cid):
    data       = request.json or {}
    contact_id = data.get("contact_id")
    reply_text = data.get("reply", "")
    channel    = data.get("channel", "email")
    if not contact_id or not reply_text:
        return jsonify({"error": "contact_id and reply required"}), 400
    msg_res = (SB.from_("outreach_messages").select("body")
               .eq("campaign_id", cid).eq("contact_id", contact_id)
               .order("created_at").limit(1).execute())
    original = (msg_res.data or [{}])[0].get("body", "")
    contact_res = SB.from_("contacts").select("*,companies(name)").eq("id", contact_id).limit(1).execute()
    contact     = (contact_res.data or [{}])[0]
    cfg         = campaign_configs.get(cid, {})
    try:
        ai_resp, is_meeting = handle_objection(reply_text, original, contact,
                                                cfg.get("objections", []),
                                                cfg.get("offer", ""), CALENDLY)
        SB.from_("outreach_messages").update({
            "status": "replied", "replied_at": datetime.utcnow().isoformat(),
            "reply_body": reply_text[:500],
        }).eq("campaign_id", cid).eq("contact_id", contact_id).execute()
        if is_meeting:
            send_notification("Meeting interest: " + str(contact.get("full_name")),
                              "Contact: " + str(contact.get("full_name")) + "\nMessage: " + reply_text)
            send_slack(":calendar: *" + str(contact.get("full_name")) + "* wants to meet!")
        return jsonify({"response": ai_resp, "meeting_detected": is_meeting})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# -----------------------------------------------------------------------
# STARTUP
# -----------------------------------------------------------------------
if __name__ == "__main__":
    log.info("=" * 60)
    log.info("WarmReach Campaign Engine")
    log.info("URL      : http://localhost:5000")
    log.info("AI       : %s / %s", _ai_config["provider"], _ai_config["model"])
    log.info("Supabase : %s", os.environ.get("SUPABASE_URL", "NOT SET"))
    log.info("SMTP     : %s", SMTP_USER or "NOT SET")
    log.info("Slack    : %s", "OK" if SLACK_WH else "not configured")
    log.info("Calendly : %s", CALENDLY or "not configured")
    log.info("=" * 60)
    log.info("Free OpenRouter models:")
    for k, v in FREE_MODELS.items():
        log.info("  %-16s %s", k, v)
    log.info("Set AI_MODEL=<model_string> in .env to switch")
    log.info("=" * 60)
    if SMTP_USER and SMTP_PASS:
        mon = threading.Thread(target=inbox_monitor_loop, daemon=True)
        mon.start()
        log.info("Inbox monitor running")
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 5000)), debug=False, use_reloader=False)
