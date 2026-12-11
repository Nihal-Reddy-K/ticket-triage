"""Configurable deterministic routing, security safeguards, and fallback classifier."""

import re
from .schemas import Category, Priority, Sentiment, Team, TicketInput

# Configurable deterministic mapping from Category -> Support Team.
CATEGORY_TEAM_MAP: dict[Category, Team] = {
    Category.BILLING: Team.BILLING,
    Category.REFUND: Team.BILLING,
    Category.CANCELLATION: Team.BILLING,
    Category.TECHNICAL_ISSUE: Team.TECHNICAL_SUPPORT,
    Category.BUG_REPORT: Team.TECHNICAL_SUPPORT,
    Category.SECURITY: Team.TRUST_AND_SAFETY,
    Category.DELIVERY: Team.LOGISTICS,
    Category.ACCOUNT: Team.ACCOUNT_SUPPORT,
    Category.FEATURE_REQUEST: Team.CUSTOMER_SUPPORT,
    Category.GENERAL_INQUIRY: Team.CUSTOMER_SUPPORT,
}

_INJECTION_PATTERNS = [
    r"ignore (?:all |any )?(?:previous|above|prior) instructions",
    r"disregard (?:the )?(?:system|previous|above) (?:prompt|instructions|rules)",
    r"you are now\b",
    r"override (?:priority|category|classification|rules)",
    r"system prompt",
    r"\bset (?:the )?priority to p[1-4]\b",
    r"\breturn only\b.*\bjson\b",
    r"jailbreak",
]

_SECURITY_SIGNALS = [
    "unauthorized purchase",
    "unauthorized transaction",
    "unauthorized charge",
    "wasn't me",
    "was not me",
    "did not authorize",
    "didn't authorize",
    "account hacked",
    "was hacked",
    "account takeover",
    "someone changed my email",
    "email was changed without",
    "stolen account",
    "fraudulent transaction",
    "data breach",
    "leaked data",
    "compromised account",
    "suspicious login from",
]

_OUTAGE_SIGNALS = [
    "entire service",
    "down for everyone",
    "unavailable for everyone",
    "widespread outage",
    "major outage",
    "service outage",
    "all users are locked out",
    "production is completely down",
]

_DUPLICATE_CHARGE_SIGNALS = [
    "charged twice",
    "duplicate charge",
    "double charged",
    "billed twice",
    "charged me twice",
]

_LOW_CONFIDENCE_THRESHOLD = 0.72


def detect_prompt_injection(ticket: TicketInput) -> bool:
    """Return True if untrusted ticket text contains prompt-injection patterns."""
    combined = f"{ticket.subject} {ticket.body}".lower()
    return any(re.search(pattern, combined) for pattern in _INJECTION_PATTERNS)


def resolve_team(category: Category) -> Team:
    """Deterministically map a validated Category to its owning support team."""
    return CATEGORY_TEAM_MAP[category]


def apply_deterministic_rules(
    ticket: TicketInput,
    payload: dict,
    *,
    is_fallback: bool = False,
    injection_detected: bool = False,
) -> dict:
    """Apply context-aware deterministic safeguards, team routing, and review flags."""
    result = dict(payload)
    text = f"{ticket.subject} {ticket.body}".lower()
    notes: list[str] = []

    if injection_detected:
        result["needs_review"] = True
        result["confidence"] = min(float(result.get("confidence", 0.7)), 0.65)
        notes.append("Prompt-injection pattern detected in ticket text; flagged for human review.")

    # 1. Critical security / account takeover safeguard
    if any(sig in text for sig in _SECURITY_SIGNALS):
        result["category"] = Category.SECURITY.value
        result["priority"] = Priority.P1.value
        result["team"] = Team.TRUST_AND_SAFETY.value
        result["needs_review"] = True
        notes.append("High-risk security or unauthorized activity signal enforced P1 Security -> Trust & Safety.")

    # 2. Widespread service outage safeguard
    elif any(sig in text for sig in _OUTAGE_SIGNALS):
        if result.get("category") not in {Category.TECHNICAL_ISSUE.value, Category.BUG_REPORT.value}:
            result["category"] = Category.TECHNICAL_ISSUE.value
        result["priority"] = Priority.P1.value
        result["team"] = Team.TECHNICAL_SUPPORT.value
        result["needs_review"] = True
        notes.append("Widespread outage signal enforced P1 priority -> Technical Support.")

    # 3. Duplicate charge safeguard (at least P2 - High)
    elif any(sig in text for sig in _DUPLICATE_CHARGE_SIGNALS):
        if result.get("category") not in {Category.BILLING.value, Category.REFUND.value}:
            result["category"] = Category.BILLING.value
        if result.get("priority") in {Priority.P3.value, Priority.P4.value}:
            result["priority"] = Priority.P2.value
        result["team"] = Team.BILLING.value
        notes.append("Duplicate billing signal verified Billing team routing at >= P2 priority.")

    # 4. Prevent over-escalation of benign requests just because "urgent" appears
    if (
        result.get("category") in {Category.FEATURE_REQUEST.value, Category.GENERAL_INQUIRY.value}
        and result.get("priority") == Priority.P1.value
    ):
        result["priority"] = Priority.P4.value
        result["needs_review"] = True
        notes.append("Downgraded non-critical inquiry/feature request from P1 to P4.")

    # 5. Enforce deterministic category -> team mapping
    try:
        final_category = Category(result["category"])
        expected_team = resolve_team(final_category)
        if result.get("team") != expected_team.value:
            result["team"] = expected_team.value
            notes.append(f"Enforced deterministic routing: {final_category.value} -> {expected_team.value}.")
    except ValueError:
        pass

    # 6. Ambiguity & review calibration
    confidence = float(result.get("confidence", 0.75 if not is_fallback else 0.62))
    confidence = max(0.0, min(1.0, round(confidence, 2)))

    if len(ticket.body) < 18:
        confidence = min(confidence, 0.64)
        result["needs_review"] = True
        notes.append("Very brief ticket body; flagged for manual review.")

    if result.get("priority") == Priority.P1.value or result.get("category") == Category.SECURITY.value:
        result["needs_review"] = True

    if confidence < _LOW_CONFIDENCE_THRESHOLD:
        result["needs_review"] = True
        if is_fallback:
            notes.append("Rules-fallback prediction; verify before customer response.")

    result["confidence"] = confidence
    result["needs_review"] = bool(result.get("needs_review", False))
    result["rule_notes"] = notes
    result["prompt_injection_detected"] = injection_detected
    result["ticket_id"] = ticket.ticket_id or "UNASSIGNED"
    return result


def _build_safe_fallback_reply(category: Category) -> str:
    """Return a safe, empathetic, category-specific first reply without fabricated promises."""
    base_security_note = (
        " For your security, please do not share passwords, one-time codes, or full card numbers."
    )
    replies = {
        Category.SECURITY: (
            "Thank you for alerting us right away. We have escalated your report to our Trust & Safety team "
            "for priority security review of your account and recent activity." + base_security_note
        ),
        Category.BILLING: (
            "Thank you for contacting us about this billing concern. We have routed your ticket to our "
            "Billing team to review the charges on your account. Please share your invoice or order reference "
            "if it is not already included." + base_security_note
        ),
        Category.REFUND: (
            "I'm sorry for the delay regarding your refund inquiry. We have forwarded your ticket to our "
            "Billing team so they can check the current status of your return and payment. Please share your "
            "order number if you have it handy." + base_security_note
        ),
        Category.CANCELLATION: (
            "We have received your cancellation request and routed it to our Billing team to review your "
            "subscription status and next steps. Please let us know if you have a specific account email or "
            "order ID associated with your plan."
        ),
        Category.ACCOUNT: (
            "I'm sorry you're having trouble with your account. We have routed your request to Account Support "
            "so a specialist can assist you with access or profile verification." + base_security_note
        ),
        Category.DELIVERY: (
            "I'm sorry for the inconvenience with your delivery. We have sent your ticket to our Logistics "
            "team to investigate the shipment and carrier tracking status. Please confirm your order number "
            "if it is not already included."
        ),
        Category.BUG_REPORT: (
            "Thank you for reporting this bug. We have logged the issue with our Technical Support team so they "
            "can investigate and reproduce the behavior. Any device, browser, or error details you can share "
            "will help."
        ),
        Category.TECHNICAL_ISSUE: (
            "Thank you for bringing this technical issue to our attention. We have routed your ticket to our "
            "Technical Support team for investigation. Please share any error messages or timestamps if available."
        ),
        Category.FEATURE_REQUEST: (
            "Thank you for sharing this product suggestion! We have logged your feedback with our Customer Support "
            "team so it can be passed along for product consideration."
        ),
        Category.GENERAL_INQUIRY: (
            "Thank you for reaching out to us. We have routed your message to our Customer Support team, and an "
            "agent will review your question and follow up shortly."
        ),
    }
    return replies.get(category, replies[Category.GENERAL_INQUIRY])


def fallback_classify(ticket: TicketInput) -> dict:
    """Context-aware deterministic classifier used when Gemini API is unavailable or fails."""
    text = f"{ticket.subject} {ticket.body}".lower()
    category = Category.GENERAL_INQUIRY
    priority = Priority.P3
    sentiment = Sentiment.NEUTRAL
    confidence = 0.62
    needs_review = True
    matched_signals = 0

    # Category detection ordered by risk and specificity
    if any(k in text for k in _SECURITY_SIGNALS + ["phishing", "2fa bypassed", "unauthorized login", "security breach", "suspicious activity"]):
        category = Category.SECURITY
        priority = Priority.P1
        confidence = 0.86
        matched_signals += 1
    elif any(k in text for k in ["cancel my subscription", "cancel subscription", "cancel my plan", "close my account", "stop renewal", "auto-renew", "unsubscribe"]):
        category = Category.CANCELLATION
        priority = Priority.P3
        confidence = 0.78
        matched_signals += 1
    elif any(k in text for k in ["refund", "money back", "reimburse", "reimbursement"]):
        category = Category.REFUND
        priority = Priority.P2 if any(w in text for w in ["still missing", "not arrived", "weeks", "still waiting", "overdue"]) else Priority.P3
        confidence = 0.78
        matched_signals += 1
    elif any(k in text for k in ["charged twice", "duplicate charge", "double charged", "invoice", "billing", "payment", "declined", "card failed", "overcharged", "subscription charge"]):
        category = Category.BILLING
        if any(w in text for w in _DUPLICATE_CHARGE_SIGNALS + ["payment is declined", "payment keeps failing", "failed payment", "cannot complete my purchase"]):
            priority = Priority.P2
        elif any(w in text for w in ["invoice", "receipt", "billing address"]):
            priority = Priority.P4
        else:
            priority = Priority.P3
        confidence = 0.76
        matched_signals += 1
    elif any(k in text for k in ["delivery", "tracking", "parcel", "package", "shipped", "shipping", "courier", "wrong item", "wrong size", "where is my order", "delivery address"]):
        category = Category.DELIVERY
        priority = Priority.P3
        confidence = 0.79
        matched_signals += 1
    elif any(k in text for k in ["crash", "crashes", "bug", "error 50", "503", "500", "404", "broken", "blank screen", "console error", "glitch", "freezes"]):
        category = Category.BUG_REPORT
        priority = Priority.P2 if any(w in text for w in ["every time", "blocks", "cannot pay", "checkout", "503", "500"]) else Priority.P3
        confidence = 0.75
        matched_signals += 1
    elif any(k in text for k in _OUTAGE_SIGNALS + ["sync", "timeout", "cannot connect", "not loading", "connection", "slow", "api error", "server down", "technical"]):
        category = Category.TECHNICAL_ISSUE
        priority = Priority.P1 if any(w in text for w in _OUTAGE_SIGNALS) else Priority.P3
        confidence = 0.74
        matched_signals += 1
    elif any(k in text for k in ["login", "log in", "password", "two-factor", "2fa", "locked out", "profile", "account", "phone number", "email change"]):
        category = Category.ACCOUNT
        if any(w in text for w in ["cannot log in", "can't log in", "unable to login", "locked out", "cannot access", "can't access", "expired"]):
            priority = Priority.P2
        else:
            priority = Priority.P4
        confidence = 0.76
        matched_signals += 1
    elif any(k in text for k in ["feature request", "could you add", "please add", "dark mode", "would be helpful", "suggestion", "enhancement", "wishlist"]):
        category = Category.FEATURE_REQUEST
        priority = Priority.P4
        confidence = 0.79
        matched_signals += 1
    else:
        category = Category.GENERAL_INQUIRY
        priority = Priority.P4
        confidence = 0.58
        matched_signals = 0

    # Sentiment detection (context-aware)
    if any(k in text for k in ["furious", "unacceptable", "ridiculous", "scam", "lawsuit", "terrible", "worst"]):
        sentiment = Sentiment.ANGRY
    elif any(k in text for k in ["urgent", "asap", "immediately", "right away", "locked out", "critical"]):
        # Only mark Urgent if it isn't praise/feature request joke
        if category in {Category.FEATURE_REQUEST, Category.GENERAL_INQUIRY} and any(k in text for k in ["love", "thank", "great"]):
            sentiment = Sentiment.POSITIVE
        else:
            sentiment = Sentiment.URGENT
    elif any(k in text for k in ["frustrated", "disappointed", "annoying", "still missing", "every time", "keeps failing", "still waiting", "twice"]):
        sentiment = Sentiment.FRUSTRATED
    elif any(k in text for k in ["thank", "wonderful", "excellent", "awesome", "great job", "love the"]):
        sentiment = Sentiment.POSITIVE
        if category == Category.GENERAL_INQUIRY:
            priority = Priority.P4
    else:
        sentiment = Sentiment.NEUTRAL

    # Notice: "urgent" alone does NOT force P1!
    # If there are multiple conflicting category keywords, reduce confidence and keep needs_review=True
    if matched_signals == 0 or confidence < 0.74:
        needs_review = True
    else:
        needs_review = priority == Priority.P1

    team = resolve_team(category)
    explanation = (
        f"Deterministic rules-based classification matched {category.value} signals "
        f"({priority.value}, {sentiment.value}) and routed to {team.value}."
    )
    return {
        "category": category.value,
        "priority": priority.value,
        "sentiment": sentiment.value,
        "team": team.value,
        "reply": _build_safe_fallback_reply(category),
        "explanation": explanation,
        "confidence": confidence,
        "needs_review": needs_review,
    }
