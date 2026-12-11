"""Pydantic schemas and strict enums for ticket input, LLM output validation, and triage results."""

from enum import Enum
import re
from pydantic import BaseModel, Field, field_validator


class Category(str, Enum):
    BILLING = "Billing"
    REFUND = "Refund"
    TECHNICAL_ISSUE = "Technical Issue"
    ACCOUNT = "Account"
    BUG_REPORT = "Bug Report"
    FEATURE_REQUEST = "Feature Request"
    DELIVERY = "Delivery"
    CANCELLATION = "Cancellation"
    SECURITY = "Security"
    GENERAL_INQUIRY = "General Inquiry"


class Priority(str, Enum):
    P1 = "P1 - Critical"
    P2 = "P2 - High"
    P3 = "P3 - Medium"
    P4 = "P4 - Low"


class Sentiment(str, Enum):
    POSITIVE = "Positive"
    NEUTRAL = "Neutral"
    FRUSTRATED = "Frustrated"
    ANGRY = "Angry"
    URGENT = "Urgent"


class Team(str, Enum):
    BILLING = "Billing team"
    TECHNICAL_SUPPORT = "Technical Support"
    TRUST_AND_SAFETY = "Trust & Safety"
    LOGISTICS = "Logistics"
    ACCOUNT_SUPPORT = "Account Support"
    CUSTOMER_SUPPORT = "Customer Support"


class ClassificationSource(str, Enum):
    LLM_RULES = "llm+rules"
    RULES_FALLBACK = "rules-fallback"
    RULES_FALLBACK_AFTER_ERROR = "rules-fallback-after-llm-error"


_UNSAFE_REPLY_PATTERNS = [
    r"\byour refund (?:has been|is) approved\b",
    r"\bwe (?:have |'ve )?(?:issued|processed|sent|credited) (?:your |the |a )?refund\b",
    r"\bwe (?:have |'ve )?(?:reversed|refunded) (?:the |your )?charge\b",
    r"\bplease (?:provide|share|send) (?:your )?(?:password|passcode|pin|cvv|full card number|otp|one-time code)\b",
]


def _clean_text(value: str) -> str:
    """Remove null/control characters (except newline/tab) and normalize outer whitespace."""
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", value)
    return cleaned.strip()


class TicketInput(BaseModel):
    """Validated incoming customer support ticket."""

    ticket_id: str = Field(default="", max_length=80)
    subject: str = Field(default="", max_length=300)
    body: str = Field(min_length=3, max_length=10000)

    @field_validator("ticket_id", "subject", mode="before")
    @classmethod
    def sanitize_optional_fields(cls, value: object) -> str:
        if value is None:
            return ""
        return _clean_text(str(value))

    @field_validator("body", mode="before")
    @classmethod
    def sanitize_and_check_body(cls, value: object) -> str:
        if value is None:
            raise ValueError("Ticket body cannot be blank")
        cleaned = _clean_text(str(value))
        if len(cleaned) < 3:
            raise ValueError("Ticket body must contain at least 3 non-whitespace characters")
        return cleaned


class LLMClassificationPayload(BaseModel):
    """Strict schema validated against raw LLM JSON before deterministic post-processing."""

    category: Category
    priority: Priority
    sentiment: Sentiment
    team: Team
    reply: str = Field(min_length=15, max_length=1500)
    explanation: str = Field(min_length=5, max_length=500)
    confidence: float = Field(default=0.82, ge=0.0, le=1.0)
    needs_review: bool = Field(default=False)

    @field_validator("reply", "explanation")
    @classmethod
    def non_blank_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Text field cannot be blank")
        return cleaned

    @field_validator("reply")
    @classmethod
    def enforce_safe_reply(cls, value: str) -> str:
        lowered = value.lower()
        for pattern in _UNSAFE_REPLY_PATTERNS:
            if re.search(pattern, lowered):
                raise ValueError(
                    "Reply must not invent completed refunds/approvals or request sensitive credentials"
                )
        return value


class TriageResult(BaseModel):
    """Final validated triage prediction returned by the API and stored in SQLite."""

    ticket_id: str
    category: Category
    priority: Priority
    sentiment: Sentiment
    team: Team
    reply: str = Field(min_length=15, max_length=1500)
    explanation: str = Field(min_length=5, max_length=500)
    confidence: float = Field(ge=0.0, le=1.0)
    needs_review: bool
    rule_notes: list[str] = Field(default_factory=list)
    prompt_injection_detected: bool = False
    source: ClassificationSource


class TriageResponse(BaseModel):
    """API response wrapper for single or batch ticket triage."""

    results: list[TriageResult]
    source: str
