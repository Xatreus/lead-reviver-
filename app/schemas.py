from datetime import UTC
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.providers import ProviderId
from app.rules import parse_datetime

LeadStatus = Literal[
    "new",
    "contacted",
    "engaged",
    "proposal",
    "negotiation",
    "won",
    "lost",
    "unqualified",
    "do_not_contact",
]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)

    @field_validator("*")
    @classmethod
    def no_null_bytes(cls, value):
        if isinstance(value, str):
            if "\x00" in value:
                raise ValueError("Remove null characters.")
            value.encode("utf8")
        return value


class LeadUpdate(Input):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    email: EmailStr | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=40)
    company: str | None = Field(default=None, max_length=160)
    source: str | None = Field(default=None, max_length=120)
    status: LeadStatus | None = None
    deal_value: float | None = Field(default=None, ge=0, le=1_000_000_000)
    notes: str | None = Field(default=None, max_length=10000)
    last_contact_at: str | None = Field(default=None, max_length=64)
    next_follow_up_at: str | None = Field(default=None, max_length=64)
    opted_out: bool | None = None

    @field_validator("last_contact_at", "next_follow_up_at")
    @classmethod
    def dates(cls, value):
        if value is None:
            return None
        parsed = parse_datetime(value)
        if parsed is None:
            raise ValueError("Expected ISO date or timestamp.")
        try:
            return parsed.astimezone(UTC).isoformat()
        except OverflowError:
            raise ValueError("Date out of range.") from None

    @field_validator("name", "company")
    @classmethod
    def single_line(cls, value):
        if value and ("\n" in value or "\r" in value):
            raise ValueError("Expected a single line.")
        return value

    @model_validator(mode="after")
    def required_fields(self):
        for name in self.model_fields_set & {"name", "status", "notes", "opted_out", "deal_value"}:
            if getattr(self, name) is None:
                raise ValueError("Required field cannot be null.")
        return self


class LeadCreate(LeadUpdate):
    name: str = Field(min_length=1, max_length=160)
    status: LeadStatus = "new"
    deal_value: float = Field(default=0, ge=0, le=1_000_000_000)
    notes: str = Field(default="", max_length=10000)
    opted_out: bool = False


class DraftRequest(Input):
    channel: Literal["email", "sms", "linkedin"] = "email"
    goal: str = Field(default="Restart the conversation", min_length=1, max_length=500)
    tone: Literal["friendly", "professional", "concise"] = "friendly"
    extra_context: str = Field(default="", max_length=3000)
    provider: ProviderId | Literal["local"] = "local"
    allow_fallback: bool = False
    use_draft_history: bool = False
    semantic: bool = False


class KnowledgeCreate(Input):
    title: str = Field(min_length=1, max_length=240)
    content: str = Field(min_length=1, max_length=100000)
    source: str | None = Field(default=None, max_length=500)
    semantic: bool = False
