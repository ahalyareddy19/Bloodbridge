"""Multilingual chatbot service (Rule-based default + Amazon Bedrock adapter seam).

Strict safety rule: Gives NO medical advice and always refers clinical questions
to qualified blood bank staff.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod

from app.routes.inventory import build_inventory_summary
from app.utils.compatibility import compatible_donor_groups
from app.utils.validation import BLOOD_GROUPS, validate_language

_MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "welcome": "Hello! I am BloodBridge Assistant. I can help you register, request blood, check stock, or track status. I do not give medical advice — please speak with blood bank staff for medical questions.",
        "medical_refusal": "I cannot give medical advice, diagnose symptoms, or confirm transfusion safety. Please contact our qualified blood bank staff immediately at {phone} or press Call Blood Bank.",
        "register_help": "To register: go to the Home screen and choose Donor (crimson), Recipient (teal), or Hospital (blue). Each screen asks one simple question at a time. Admin accounts cannot be created publicly.",
        "request_help": "To request blood: sign in as Recipient or Hospital, or open Emergency SOS to verify your mobile with OTP as a guest. Pick your blood group button and hospital name. Final cross-match is always confirmed by staff.",
        "stock_reply": "Live stock summary: {total} available units ({low}). {compat_note} Availability is informational; staff confirm every unit.",
        "status_none": "No active request found for your session. Sign in or enter your Request ID (e.g., REQ-DEMO-101).",
        "status_reply": "Request {req_id} ({group}) is currently at step: {status}. {staff_note}",
        "fallback": "I can help with: (1) Registering, (2) Requesting blood / SOS, (3) Checking live stock, or (4) Checking request status. For medical help, call {phone}.",
    },
    "te": {
        "welcome": "నమస్కారం! నేను బ్లడ్‌బ్రిడ్జ్ సహాయకుడిని. నమోదు, రక్త అభ్యర్థన, నిల్వ మరియు స్థితి తెలుసుకోవడానికి సహాయం చేస్తాను. నేను వైద్య సలహా ఇవ్వను.",
        "medical_refusal": "నేను వైద్య సలహా ఇవ్వలేను. దయచేసి వెంటనే బ్లడ్ బ్యాంక్ సిబ్బందికి {phone} లో కాల్ చేయండి.",
        "register_help": "నమోదు చేసుకోవడానికి హోమ్ పేజీలో దాత (ఎరుపు), గ్రహీత (టీల్) లేదా ఆసుపత్రి (నీలం) ఎంచుకోండి.",
        "request_help": "రక్తం కోసం అభ్యర్థించడానికి లాగిన్ అవ్వండి లేదా SOS బటన్ నొక్కి OTP తో ధృవీకరించండి.",
        "stock_reply": "ప్రస్తుత నిల్వ: {total} యూనిట్లు అందుబాటులో ఉన్నాయి ({low}). {compat_note} తుది నిర్ధారణ సిబ్బంది చేస్తారు.",
        "status_none": "మీ అభ్యర్థన కనబడలేదు. దయచేసి లాగిన్ అవ్వండి లేదా Request ID ఇవ్వండి.",
        "status_reply": "అభ్యర్థన {req_id} ({group}) ప్రస్తుత స్థితి: {status}. {staff_note}",
        "fallback": "నమోదు, రక్త అభ్యర్థన, నిల్వ లేదా స్థితి గురించి అడగండి. వైద్య సహాయం కోసం {phone} కు కాల్ చేయండి.",
    },
    "hi": {
        "welcome": "नमस्ते! मैं ब्लडब्रिज सहायक हूँ। मैं पंजीकरण, रक्त अनुरोध, स्टॉक और स्थिति जाँचने में मदद करता हूँ। मैं चिकित्सा सलाह नहीं देता।",
        "medical_refusal": "मैं चिकित्सा सलाह नहीं दे सकता। कृपया तुरंत ब्लड बैंक स्टाफ से {phone} पर संपर्क करें।",
        "register_help": "पंजीकरण के लिए होम स्क्रीन से दाता (लाल), प्राप्तकर्ता (टीयल), या अस्पताल (नीला) चुनें।",
        "request_help": "रक्त अनुरोध के लिए साइन इन करें या SOS बटन दबाकर OTP से मोबाइल सत्यापित करें।",
        "stock_reply": "लाइव स्टॉक: {total} यूनिट उपलब्ध ({low})। {compat_note} अंतिम मिलान ब्लड बैंक स्टाफ करेगा।",
        "status_none": "कोई सक्रिय अनुरोध नहीं मिला। कृपया साइन इन करें या Request ID लिखें।",
        "status_reply": "अनुरोध {req_id} ({group}) की वर्तमान स्थिति: {status}। {staff_note}",
        "fallback": "मैं पंजीकरण, रक्त अनुरोध, स्टॉक और स्थिति में मदद कर सकता हूँ। चिकित्सा सलाह के लिए {phone} पर कॉल करें।",
    },
    "ta": {
        "welcome": "வணக்கம்! நான் பிளட்பிரிட்ஜ் உதவியாளர். பதிவு, இரத்த கோரிக்கை, இருப்பு மற்றும் நிலை அறிய உதவுவேன். நான் மருத்துவ ஆலோசனை வழங்க மாட்டேன்.",
        "medical_refusal": "நான் மருத்துவ ஆலோசனை வழங்க முடியாது. தயவுசெய்து உடனே இரத்த வங்கி ஊழியர்களை {phone} இல் அழைக்கவும்.",
        "register_help": "பதிவு செய்ய முகப்புப் பக்கத்தில் நன்கொடையாளர் (சிவப்பு), பெறுநர் (டீல்), அல்லது மருத்துவமனை (நீலம்) தேர்வு செய்யவும்.",
        "request_help": "இரத்தம் கோர உள்நுழையவும் அல்லது SOS பொத்தானை அழுத்தி OTP மூலம் சரிபார்க்கவும்.",
        "stock_reply": "தற்போதைய இருப்பு: {total} அலகுகள் ({low}). {compat_note} இறுதி உறுதிப்படுத்தலை ஊழியர்கள் செய்வார்கள்.",
        "status_none": "செயல்பாட்டில் உள்ள கோரிக்கை இல்லை. உள்நுழையவும் அல்லது Request ID வழங்கவும்.",
        "status_reply": "கோரிக்கை {req_id} ({group}) நிலை: {status}. {staff_note}",
        "fallback": "பதிவு, இரத்த கோரிக்கை, இருப்பு அல்லது நிலை குறித்து கேளுங்கள். மருத்துவ உதவிக்கு {phone} அழைக்கவும்.",
    },
    "kn": {
        "welcome": "ನಮಸ್ಕಾರ! ನಾನು ಬ್ಲಡ್‌ಬ್ರಿಡ್ಜ್ ಸಹಾಯಕ. ನೋಂದಣಿ, ರಕ್ತ ವಿನಂತಿ, ದಾಸ್ತಾನು ಮತ್ತು ಸ್ಥಿತಿ ತಿಳಿಯಲು ಸಹಾಯ ಮಾಡುತ್ತೇನೆ. ನಾನು ವೈದ್ಯಕೀಯ ಸಲಹೆ ನೀಡುವುದಿಲ್ಲ.",
        "medical_refusal": "ನಾನು ವೈದ್ಯಕೀಯ ಸಲಹೆ ನೀಡಲು ಸಾಧ್ಯವಿಲ್ಲ. ದಯವಿಟ್ಟು ತಕ್ಷಣ ಬ್ಲಡ್ ಬ್ಯಾಂಕ್ ಸಿಬ್ಬಂದಿಯನ್ನು {phone} ನಲ್ಲಿ ಸಂಪರ್ಕಿಸಿ.",
        "register_help": "ನೋಂದಣಿಗಾಗಿ ಮುಖಪುಟದಲ್ಲಿ ದಾನಿ (ಕೆಂಪು), ಸ್ವೀಕರಿಸುವವರು (ಟೀಲ್), ಅಥವಾ ಆಸ್ಪತ್ರೆ (ನೀಲಿ) ಆಯ್ಕೆಮಾಡಿ.",
        "request_help": "ರಕ್ತ ವಿನಂತಿಸಲು ಸೈನ್ ಇನ್ ಮಾಡಿ ಅಥವಾ SOS ಒತ್ತಿ OTP ಮೂಲಕ ದೃಢೀಕರಿಸಿ.",
        "stock_reply": "ಲೈವ್ ದಾಸ್ತಾನು: {total} ಯೂನಿಟ್ ಲಭ್ಯವಿದೆ ({low}). {compat_note} ಅಂತಿಮ ದೃಢೀಕರಣವನ್ನು ಸಿಬ್ಬಂದಿ ಮಾಡುತ್ತಾರೆ.",
        "status_none": "ಯಾವುದೇ ಸಕ್ರಿಯ ವಿನಂತಿ ಕಂಡುಬಂದಿಲ್ಲ. ಸೈನ್ ಇನ್ ಮಾಡಿ ಅಥವಾ Request ID ನೀಡಿ.",
        "status_reply": "ವಿನಂತಿ {req_id} ({group}) ಸ್ಥಿತಿ: {status}. {staff_note}",
        "fallback": "ನೋಂದಣಿ, ರಕ್ತ ವಿನಂತಿ, ದಾಸ್ತಾನು ಅಥವಾ ಸ್ಥಿತಿ ಬಗ್ಗೆ ಕೇಳಿ. ವೈದ್ಯಕೀಯ ಸಹಾಯಕ್ಕೆ {phone} ಕರೆ ಮಾಡಿ.",
    },
}

_MEDICAL_KEYWORDS = (
    "dose", "dosage", "medicine", "tablet", "symptom", "diagnos", "disease",
    "hiv", "hepatitis", "malaria", "pregnant", "pregnancy", "fever", "infection",
    "anemia", "hemoglobin", "bp ", "blood pressure", "diabetes", "surgery risk",
    "transfusion reaction", "is it safe for me", "can i take", "pain", "bleeding",
    "మందు", "వైద్య", "జ్వరం", "लक्षण", "दवा", "बीमारी", "बुखार", "மருந்து", "காய்ச்சல்", "ಔಷಧ", "ಜ್ವರ",
)

_REGISTER_KEYWORDS = ("register", "sign up", "signup", "create account", "join", "నమోదు", "पंजीकरण", "பதிவு", "ನೋಂದಣಿ")
_REQUEST_KEYWORDS = ("request", "need blood", "sos", "emergency", "urgent", "రక్తం కావాలి", "అభ్యర్థన", "अनुरोध", "जरूरत", "கோரிக்கை", "ವಿನಂತಿ")
_STOCK_KEYWORDS = ("stock", "available", "availability", "units", "inventory", "how many", "నిల్వ", "अवेलेबल", "स्टॉक", "இருப்பு", "ದಾಸ್ತಾನು")
_STATUS_KEYWORDS = ("status", "track", "where", "req-", "bridge", "accepted", "స్థితి", "स्थिति", "நிலை", "ಸ್ಥಿತಿ")


def _extract_blood_group(text: str) -> str | None:
    upper = text.upper()
    for g in ("AB+", "AB-", "A+", "A-", "B+", "B-", "O+", "O-"):
        if g in upper:
            return g
    return None


def _extract_req_id(text: str) -> str | None:
    m = re.search(r"(REQ-[A-Z0-9\-]{4,16})", text.upper())
    return m.group(1) if m else None


class ChatbotProvider(ABC):
    @abstractmethod
    def reply(self, message: str, language: str, context: dict) -> dict:
        raise NotImplementedError


class RuleBasedChatbotProvider(ChatbotProvider):
    """Fast, predictable, zero-cost multilingual assistant with strict medical guardrails."""

    def reply(self, message: str, language: str, context: dict) -> dict:
        lang = validate_language(language)
        pack = _MESSAGES.get(lang, _MESSAGES["en"])
        text = (message or "").strip()
        lower = text.lower()
        phone = context.get("blood_bank_phone", "+914012345678")
        repo = context["repo"]

        # 1. Medical advice refusal ALWAYS runs first
        if any(kw in lower for kw in _MEDICAL_KEYWORDS):
            return {
                "reply": pack["medical_refusal"].format(phone=phone),
                "intent": "medical_referral",
                "medical_disclaimer": True,
                "provider": "rule",
                "suggested_actions": [{"label": "Call Blood Bank", "type": "call", "href": f"tel:{phone}"}],
            }

        if not text or lower in {"hi", "hello", "hey", "namaste", "help", "start"}:
            return {
                "reply": pack["welcome"],
                "intent": "greeting",
                "medical_disclaimer": False,
                "provider": "rule",
                "suggested_actions": [
                    {"label": "Check Stock", "prompt": "blood stock"},
                    {"label": "Request Blood / SOS", "type": "navigate", "href": "/pages/guest-search.html"},
                    {"label": "Register", "type": "navigate", "href": "/index.html#roles"},
                ],
            }

        # 2. Check status intent (or explicit REQ-xxx ID)
        req_id = _extract_req_id(text)
        if req_id or any(kw in lower for kw in _STATUS_KEYWORDS):
            uid = context.get("user_id")
            role = context.get("role")
            guest_phone = context.get("guest_phone")
            target = repo.get_item("requests", req_id) if req_id else None
            if target:
                is_allowed = (
                    role == "admin"
                    or (uid and target.get("requester_id") == uid)
                    or (guest_phone and target.get("guest_phone") == guest_phone)
                )
                if not is_allowed:
                    target = None
            if not target and (uid or guest_phone):
                all_reqs = repo.list_items("requests")
                mine = [
                    r for r in all_reqs
                    if (uid and r.get("requester_id") == uid)
                    or (guest_phone and r.get("guest_phone") == guest_phone)
                ]
                mine.sort(key=lambda x: x.get("created_at", ""), reverse=True)
                target = mine[0] if mine else None

            if not target:
                return {
                    "reply": pack["status_none"],
                    "intent": "status_not_found",
                    "medical_disclaimer": False,
                    "provider": "rule",
                    "suggested_actions": [{"label": "Sign In", "type": "navigate", "href": "/pages/sign-in.html"}],
                }
            staff_note = "Staff confirmed." if target.get("staff_confirmed") else "Pending final staff confirmation."
            return {
                "reply": pack["status_reply"].format(
                    req_id=target["request_id"],
                    group=target.get("blood_group", ""),
                    status=target.get("status", "requested").replace("_", " ").title(),
                    staff_note=staff_note,
                ),
                "intent": "status",
                "medical_disclaimer": False,
                "provider": "rule",
                "request_id": target["request_id"],
                "suggested_actions": [],
            }

        # 3. Stock / blood availability intent
        grp = _extract_blood_group(text)
        if grp or any(kw in lower for kw in _STOCK_KEYWORDS):
            summary = build_inventory_summary(repo)
            low = ", ".join(summary["totals"]["low_stock_groups"]) or "none low"
            compat_note = ""
            if grp:
                compat = compatible_donor_groups(grp, "whole_blood")
                row = next((x for x in summary["blood_groups"] if x["blood_group"] == grp), None)
                cnt = row["available_units"] if row else 0
                compat_note = f"{grp}: {cnt} direct units (compatible groups: {', '.join(compat)})."
            return {
                "reply": pack["stock_reply"].format(
                    total=summary["totals"]["available_units"],
                    low=f"Low stock: {low}",
                    compat_note=compat_note,
                ),
                "intent": "stock",
                "medical_disclaimer": True,
                "provider": "rule",
                "suggested_actions": [
                    {"label": "View Blood Bags", "type": "navigate", "href": "/pages/guest-search.html"}
                ],
            }

        # 4. Register intent
        if any(kw in lower for kw in _REGISTER_KEYWORDS):
            return {
                "reply": pack["register_help"],
                "intent": "register",
                "medical_disclaimer": False,
                "provider": "rule",
                "suggested_actions": [
                    {"label": "Donor Sign-Up", "type": "navigate", "href": "/pages/sign-up-donor.html"},
                    {"label": "Recipient Sign-Up", "type": "navigate", "href": "/pages/sign-up-recipient.html"},
                    {"label": "Hospital Sign-Up", "type": "navigate", "href": "/pages/sign-up-hospital.html"},
                ],
            }

        # 5. Request blood / SOS intent
        if any(kw in lower for kw in _REQUEST_KEYWORDS):
            return {
                "reply": pack["request_help"],
                "intent": "request_blood",
                "medical_disclaimer": True,
                "provider": "rule",
                "suggested_actions": [
                    {"label": "SOS Blood", "type": "navigate", "href": "/pages/guest-search.html#sos"},
                    {"label": "Call Blood Bank", "type": "call", "href": f"tel:{phone}"},
                ],
            }

        return {
            "reply": pack["fallback"].format(phone=phone),
            "intent": "fallback",
            "medical_disclaimer": False,
            "provider": "rule",
            "suggested_actions": [
                {"label": "Check Stock", "prompt": "blood stock"},
                {"label": "Call Blood Bank", "type": "call", "href": f"tel:{phone}"},
            ],
        }


class BedrockChatbotProvider(ChatbotProvider):
    """Future Amazon Bedrock adapter seam (invokes Claude/Titan via EC2 IAM role).

    Falls back gracefully to RuleBasedChatbotProvider when Bedrock is disabled or unreachable.
    """

    def __init__(self, region: str, model_id: str, fallback: RuleBasedChatbotProvider):
        self.region = region
        self.model_id = model_id
        self.fallback = fallback

    def reply(self, message: str, language: str, context: dict) -> dict:
        # Always enforce deterministic medical refusal before calling any LLM
        lower = (message or "").lower()
        if any(kw in lower for kw in _MEDICAL_KEYWORDS):
            return self.fallback.reply(message, language, context)
        try:
            import json
            import boto3

            client = boto3.client("bedrock-runtime", region_name=self.region)
            system_prompt = (
                "You are BloodBridge Assistant. Help only with registration, requesting blood, "
                "stock lookup, and request status. NEVER give medical advice. Respond in language code: "
                f"{language}."
            )
            body = json.dumps(
                {
                    "anthropic_version": "bedrock-2023-05-31",
                    "max_tokens": 220,
                    "system": system_prompt,
                    "messages": [{"role": "user", "content": message}],
                }
            )
            resp = client.invoke_model(modelId=self.model_id, body=body)
            parsed = json.loads(resp["body"].read().decode("utf-8"))
            text = parsed["content"][0]["text"]
            return {
                "reply": text,
                "intent": "bedrock",
                "medical_disclaimer": True,
                "provider": "bedrock",
                "suggested_actions": [],
            }
        except Exception:
            return self.fallback.reply(message, language, context)


def build_chatbot_provider(provider_name: str, region: str = "ap-south-1", model_id: str = "") -> ChatbotProvider:
    rule = RuleBasedChatbotProvider()
    if (provider_name or "rule").lower() == "bedrock":
        return BedrockChatbotProvider(region=region, model_id=model_id, fallback=rule)
    return rule
