# ============================================================
# twilio_channels.py
# Standalone WhatsApp + SMS + Chatbot webhook server
# Plugs into your existing WarmReach / Jain engines
#
# pip install flask flask-cors twilio python-dotenv requests
#
# .env additions needed:
#   TWILIO_ACCOUNT_SID=ACxxxxxxxxxxxx
#   TWILIO_AUTH_TOKEN=your_token
#   TWILIO_PHONE_NUMBER=+1234567890       (for SMS)
#   TWILIO_WHATSAPP_FROM=whatsapp:+14155238886  (Twilio sandbox or approved number)
#
# Twilio setup:
#   1. Sign up at twilio.com (free trial gives $15 credit)
#   2. For WhatsApp sandbox: twilio.com/console/sms/whatsapp/sandbox
#      - Tell contacts to send "join <word>" to +14155238886
#   3. For production WhatsApp: apply for WhatsApp Business API
#   4. For SMS: buy a Twilio number (~$1/month)
#   5. Set webhooks in Twilio console to:
#      WhatsApp incoming: http://YOUR_IP:5002/webhook/whatsapp
#      SMS incoming:      http://YOUR_IP:5002/webhook/sms
#      (Use ngrok for local dev: ngrok http 5002)
#
# Run: python twilio_channels.py  (port 5002)
# ============================================================

import os, json, logging, requests
from datetime import datetime
from dotenv import load_dotenv
from flask import Flask, request, Response
from flask_cors import CORS
from twilio.rest import Client
from twilio.twiml.messaging_response import MessagingResponse

load_dotenv()
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.StreamHandler(), logging.FileHandler("twilio_channels.log", encoding="utf-8")]
)
log = logging.getLogger("twilio_ch")

app = Flask(__name__)
CORS(app)

# ---- CONFIG
TWILIO_SID     = os.environ.get("TWILIO_ACCOUNT_SID", "")
TWILIO_TOKEN   = os.environ.get("TWILIO_AUTH_TOKEN", "")
TWILIO_PHONE   = os.environ.get("TWILIO_PHONE_NUMBER", "")
TWILIO_WA_FROM = os.environ.get("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886")
JAIN_ENGINE    = os.environ.get("JAIN_ENGINE_URL", "http://localhost:5001")
WR_ENGINE      = os.environ.get("WARMREACH_ENGINE_URL", "http://localhost:5000")
SUPABASE_URL   = os.environ.get("SUPABASE_URL", "")
SUPABASE_KEY   = os.environ.get("SUPABASE_SERVICE_KEY", "")
OR_KEY         = os.environ.get("OPENROUTER_API_KEY", "")

twilio_client  = Client(TWILIO_SID, TWILIO_TOKEN) if TWILIO_SID and TWILIO_TOKEN else None

# In-memory session store for chatbot conversations
# key = phone number, value = list of {role, content}
sessions = {}

# ---- AI CHATBOT BRAIN -----------------------------------------
CHATBOT_SYSTEM = """You are a helpful assistant for the Jain Business Network.
You help Jain community members with:
- Information about our network and business summit
- Connecting them with other professionals
- Answering questions about membership and events
- Booking meetings with our team

Keep replies SHORT (under 100 words) - this is WhatsApp/SMS.
Be warm, respectful, and use community tone.
If someone wants to meet or connect, ask for their email and a convenient time.
End with a clear next step.
"""

def ai_reply(phone, user_message):
    # maintain conversation history
    if phone not in sessions:
        sessions[phone] = []
    sessions[phone].append({"role": "user", "content": user_message})
    # keep last 10 turns to avoid token overflow
    history = sessions[phone][-10:]

    if not OR_KEY:
        return "Thank you for your message. We will get back to you shortly."

    try:
        r = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={
                "Authorization": "Bearer " + OR_KEY,
                "Content-Type": "application/json",
                "HTTP-Referer": "https://jain.warmreach.app",
            },
            json={
                "model": "openrouter/auto",
                "messages": [{"role": "system", "content": CHATBOT_SYSTEM}] + history,
                "max_tokens": 200,
                "temperature": 0.7,
            },
            timeout=30
        )
        reply = r.json()["choices"][0]["message"]["content"].strip()
        sessions[phone].append({"role": "assistant", "content": reply})
        return reply
    except Exception as e:
        log.error("AI reply error: %s", e)
        return "Thank you for your message. Our team will respond soon."

# ---- CONTACT LOOKUP -------------------------------------------
def lookup_contact(phone):
    if not SUPABASE_URL or not SUPABASE_KEY:
        return None
    # normalise number
    num = phone.replace("whatsapp:","").replace("+","").replace(" ","")
    if num.startswith("91") and len(num) == 12:
        num = num[2:]
    try:
        r = requests.get(
            SUPABASE_URL + "/rest/v1/jain_contacts?mobile=eq." + num + "&select=name,city,email,company&limit=1",
            headers={"apikey": SUPABASE_KEY, "Authorization": "Bearer " + SUPABASE_KEY},
            timeout=8
        )
        d = r.json()
        return d[0] if d else None
    except Exception:
        return None

def log_inbound(phone, message, channel):
    log.info("[%s] Inbound from %s: %s", channel.upper(), phone, message[:100])
    # optionally store in Supabase - extend as needed

# ---- WHATSAPP WEBHOOK -----------------------------------------
@app.route("/webhook/whatsapp", methods=["POST"])
def whatsapp_webhook():
    from_number  = request.form.get("From", "")
    body         = request.form.get("Body", "").strip()
    profile_name = request.form.get("ProfileName", "")

    log.info("WhatsApp from %s (%s): %s", from_number, profile_name, body[:80])
    log_inbound(from_number, body, "whatsapp")

    # look up contact in database
    contact = lookup_contact(from_number)
    if contact:
        # personalise system prompt
        name = contact.get("name","")
        sessions.setdefault(from_number, [])
        if not sessions[from_number]:
            # inject context on first message
            sessions[from_number].append({
                "role": "system",
                "content": "The person messaging is " + name + " from " + (contact.get("city") or "India") +
                           (" at " + contact.get("company") if contact.get("company") else "") + "."
            })

    reply_text = ai_reply(from_number, body)

    # detect meeting intent and notify
    MEETING_KW = ["yes","sure","interested","meeting","call","available","when","book","schedule"]
    if any(kw in body.lower() for kw in MEETING_KW):
        log.info("MEETING INTENT from %s: %s", from_number, body)
        # push to Jain engine as a manual meeting
        try:
            requests.post(WR_ENGINE + "/notify",
                json={"channel":"whatsapp","from":from_number,"message":body},
                timeout=5)
        except Exception:
            pass

    resp = MessagingResponse()
    resp.message(reply_text)
    return Response(str(resp), mimetype="text/xml")

# ---- SMS WEBHOOK ----------------------------------------------
@app.route("/webhook/sms", methods=["POST"])
def sms_webhook():
    from_number = request.form.get("From", "")
    body        = request.form.get("Body", "").strip()

    log.info("SMS from %s: %s", from_number, body[:80])
    log_inbound(from_number, body, "sms")

    reply_text = ai_reply(from_number, body)

    resp = MessagingResponse()
    resp.message(reply_text)
    return Response(str(resp), mimetype="text/xml")

# ---- OUTBOUND SENDING API -------------------------------------
@app.route("/send/whatsapp", methods=["POST"])
def send_whatsapp():
    d = request.json or {}
    to      = d.get("to", "")
    message = d.get("message", "")
    if not to or not message:
        return {"error": "to and message required"}, 400
    if not twilio_client:
        return {"error": "Twilio not configured"}, 500
    # normalise to E.164
    num = to.strip().replace(" ","")
    if not num.startswith("+"):
        num = ("+91" + num.lstrip("0")) if len(num) == 10 else ("+91" + num[2:]) if num.startswith("91") else "+" + num
    try:
        msg = twilio_client.messages.create(
            from_=TWILIO_WA_FROM,
            to="whatsapp:" + num,
            body=message
        )
        log.info("WhatsApp sent to %s: %s", num, msg.sid)
        return {"status": "sent", "sid": msg.sid, "to": num}
    except Exception as e:
        return {"error": str(e)}, 500

@app.route("/send/sms", methods=["POST"])
def send_sms():
    d = request.json or {}
    to      = d.get("to", "")
    message = d.get("message", "")
    if not to or not message:
        return {"error": "to and message required"}, 400
    if not twilio_client:
        return {"error": "Twilio not configured"}, 500
    num = to.strip().replace(" ","")
    if not num.startswith("+"):
        num = ("+91" + num.lstrip("0")) if len(num) == 10 else ("+91" + num[2:]) if num.startswith("91") else "+" + num
    try:
        msg = twilio_client.messages.create(
            from_=TWILIO_PHONE,
            to=num,
            body=message[:160]
        )
        log.info("SMS sent to %s: %s", num, msg.sid)
        return {"status": "sent", "sid": msg.sid, "to": num}
    except Exception as e:
        return {"error": str(e)}, 500

# ---- BULK SEND (called by campaign engines) -------------------
@app.route("/send/bulk_whatsapp", methods=["POST"])
def bulk_whatsapp():
    d        = request.json or {}
    contacts = d.get("contacts", [])  # list of {mobile, message, name}
    results  = {"sent": 0, "failed": 0, "errors": []}
    if not twilio_client:
        return {"error": "Twilio not configured"}, 500
    for c in contacts:
        mobile  = c.get("mobile", "")
        message = c.get("message", "")
        if not mobile or not message:
            results["failed"] += 1
            continue
        num = mobile.strip().replace(" ","")
        if not num.startswith("+"):
            num = ("+91" + num.lstrip("0")) if len(num) == 10 else "+91" + num
        try:
            twilio_client.messages.create(
                from_=TWILIO_WA_FROM,
                to="whatsapp:" + num,
                body=message
            )
            results["sent"] += 1
        except Exception as e:
            results["failed"] += 1
            results["errors"].append({"mobile": mobile, "error": str(e)[:100]})
    log.info("Bulk WhatsApp: sent=%d failed=%d", results["sent"], results["failed"])
    return results

@app.route("/send/bulk_sms", methods=["POST"])
def bulk_sms():
    d        = request.json or {}
    contacts = d.get("contacts", [])
    results  = {"sent": 0, "failed": 0, "errors": []}
    if not twilio_client:
        return {"error": "Twilio not configured"}, 500
    for c in contacts:
        mobile  = c.get("mobile", "")
        message = (c.get("message", ""))[:160]
        if not mobile or not message:
            results["failed"] += 1
            continue
        num = mobile.strip().replace(" ","")
        if not num.startswith("+"):
            num = ("+91" + num.lstrip("0")) if len(num) == 10 else "+91" + num
        try:
            twilio_client.messages.create(
                from_=TWILIO_PHONE, to=num, body=message
            )
            results["sent"] += 1
        except Exception as e:
            results["failed"] += 1
            results["errors"].append({"mobile": mobile, "error": str(e)[:100]})
    log.info("Bulk SMS: sent=%d failed=%d", results["sent"], results["failed"])
    return results

# ---- CHATBOT RESET --------------------------------------------
@app.route("/chatbot/reset/<phone>", methods=["POST"])
def reset_session(phone):
    if phone in sessions:
        del sessions[phone]
    return {"status": "cleared", "phone": phone}

@app.route("/chatbot/sessions", methods=["GET"])
def list_sessions():
    return {
        "active_sessions": len(sessions),
        "phones": list(sessions.keys())
    }

@app.route("/health")
def health():
    return {
        "status":  "ok",
        "twilio":  bool(twilio_client),
        "wa_from": TWILIO_WA_FROM or "not set",
        "sms_from": TWILIO_PHONE or "not set",
        "ai":      bool(OR_KEY),
        "sessions": len(sessions),
        "time":    datetime.utcnow().isoformat(),
    }

if __name__ == "__main__":
    log.info("=" * 55)
    log.info("Twilio Channels Server")
    log.info("URL      : http://localhost:5002")
    log.info("Twilio   : %s", "OK" if twilio_client else "NOT CONFIGURED")
    log.info("WA from  : %s", TWILIO_WA_FROM or "NOT SET")
    log.info("SMS from : %s", TWILIO_PHONE or "NOT SET")
    log.info("AI       : %s", "OK" if OR_KEY else "NOT SET")
    log.info("Jain eng : %s", JAIN_ENGINE)
    log.info("WR eng   : %s", WR_ENGINE)
    log.info("=" * 55)
    log.info("WhatsApp webhook : POST http://localhost:5002/webhook/whatsapp")
    log.info("SMS webhook      : POST http://localhost:5002/webhook/sms")
    log.info("Send WhatsApp    : POST http://localhost:5002/send/whatsapp")
    log.info("Send SMS         : POST http://localhost:5002/send/sms")
    log.info("Bulk WhatsApp    : POST http://localhost:5002/send/bulk_whatsapp")
    log.info("=" * 55)
    app.run(host="0.0.0.0", port=5002, debug=False)
