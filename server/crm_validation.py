"""Allowlisted CRM inputs shared by JSON and contact CSV."""

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import (
    AwareDatetime, BaseModel, ConfigDict, EmailStr, Field, HttpUrl, StrictBool,
    TypeAdapter, ValidationError, field_validator, model_validator,
)

Label = Annotated[str, Field(min_length=1, max_length=150, pattern=r"^[^\x00-\x1f]+$")]
Key = Annotated[str, Field(pattern="^[a-z][a-z0-9_]{0,47}$")]
Position = Annotated[int, Field(strict=True, ge=0, le=1000000)]
Currency = Annotated[str, Field(pattern="^[A-Z]{3}$")]
CORE = {"contacts", "companies", "leads", "deals"}
DEFAULTS = {name: name.title() for name in (
    "contacts", "companies", "leads", "deals", "appointments", "resources",
    "products", "tasks", "notes", "pipelines", "stages", "activities", "tags",
)}


def phone(value):
    if not isinstance(value, str) or not re.fullmatch(r"\+?[\d ().-]{7,40}", value, re.ASCII):
        raise ValueError("Invalid phone")
    digits = re.sub(r"\D", "", value)
    if not 7 <= len(digits) <= 15:
        raise ValueError("Invalid phone")
    # Preserve an explicitly supplied international prefix for telephony. Older
    # records that omit '+' remain ambiguous and are not dialled automatically.
    return ("+" if value.startswith("+") else "") + digits


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_max_length=10000)


class ScopedInput(Input):
    branch_id: UUID | None = None


class Named(ScopedInput):
    name: Label


class RecordInput(Named):
    custom: dict[Key, object] = Field(default_factory=dict, max_length=100)


class ContactInput(RecordInput):
    email: EmailStr | None = None
    phone: str | None = None
    company_id: UUID | None = None
    preference: Label | None = None

    @field_validator("phone")
    @classmethod
    def normalize(cls, value):
        return phone(value) if value is not None else None

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value):
        return value.casefold() if value else None


class CompanyInput(RecordInput):
    website: HttpUrl | None = None


class LeadInput(RecordInput):
    contact_id: UUID
    source: Label | None = None
    status: Literal["new", "qualified", "converted", "lost"] = "new"
    priority: Literal["low", "normal", "high", "urgent"] = "normal"
    assignee_id: UUID | None = None


class DealInput(RecordInput):
    contact_id: UUID
    pipeline_id: UUID
    stage_id: UUID
    value: Decimal = Field(ge=0, max_digits=18, decimal_places=2, allow_inf_nan=False)
    currency: Currency
    expected_close: date | None = None
    assignee_id: UUID | None = None
    lost_reason: Label | None = None


class PipelineInput(Named):
    description: str = Field(default="", max_length=2000)


class StageInput(Named):
    pipeline_id: UUID
    position: Position
    category: Literal["open", "won", "lost"] = "open"
    status: Literal["active", "inactive"] = "active"


class Linked(ScopedInput):
    contact_id: UUID


class NoteInput(Linked):
    body: str = Field(min_length=1)


class TagLink(Linked):
    tag_id: UUID


class WorkInput(Linked):
    name: Label
    due_at: AwareDatetime
    status: Literal["open", "done", "cancelled"] = "open"
    assignee_id: UUID | None = None


class SourceInput(Linked):
    kind: Literal["call", "message", "appointment"]
    external_id: UUID


class ObjectInput(Input):
    key: Key
    name: Label
    plural: Label


class CustomInput(RecordInput):
    object_id: UUID
    contact_id: UUID | None = None
    company_id: UUID | None = None
    deal_id: UUID | None = None


class Limits(Input):
    min_length: Annotated[int, Field(strict=True, ge=0, le=10000)] | None = None
    max_length: Annotated[int, Field(strict=True, ge=1, le=10000)] | None = None
    minimum: Decimal | None = None
    maximum: Decimal | None = None


class FieldInput(Input):
    entity: Key
    key: Key
    label: Label
    kind: Literal["text", "long_text", "integer", "decimal", "currency", "boolean",
                  "date", "datetime", "single_select", "multi_select", "phone", "email", "url"]
    required: StrictBool = False
    choices: list[Label] = Field(default_factory=list, max_length=100)
    rules: Limits = Field(default_factory=Limits)
    position: Position = 0

    @model_validator(mode="after")
    def valid_rules(self):
        select = self.kind in {"single_select", "multi_select"}
        if select != bool(self.choices) or len(set(self.choices)) != len(self.choices):
            raise ValueError("Invalid choices")
        rules = self.rules
        if rules.minimum is not None or rules.maximum is not None:
            if self.kind not in {"integer", "decimal", "currency"}:
                raise ValueError("Numeric rules require numbers")
            if rules.minimum is not None and rules.maximum is not None and rules.minimum > rules.maximum:
                raise ValueError("Invalid bounds")
        if rules.min_length is not None or rules.max_length is not None:
            cap = {"text": 255, "long_text": 10000}.get(self.kind, 0)
            if not cap or not (rules.min_length or 0) <= (rules.max_length or cap) <= cap:
                raise ValueError("Invalid length")
        return self


SCHEMAS = {
    "contacts": ContactInput, "companies": CompanyInput, "leads": LeadInput, "deals": DealInput,
    "pipelines": PipelineInput, "stages": StageInput, "tags": Named, "contact-tags": TagLink,
    "notes": NoteInput, "tasks": WorkInput, "follow-ups": WorkInput, "objects": ObjectInput,
    "fields": FieldInput, "records": CustomInput, "sources": SourceInput,
}


def validate_input(schema, values):
    try:
        return schema.model_validate(values)
    except ValidationError as exc:
        fields = [str(e["loc"][0]) for e in exc.errors() if e["loc"] and e["loc"][0] in schema.model_fields]
        raise HTTPException(422, "Invalid or unexpected fields" + (" " + ", ".join(fields) if fields else "")) from None


def typed_value(field, value):
    kind, choices, rules = field.kind, field.choices, field.rules
    if kind == "boolean" and type(value) is bool:
        return value
    if kind in {"integer", "decimal", "currency"}:
        if kind == "currency":
            if not isinstance(value, dict) or set(value) != {"amount", "currency"}:
                raise ValueError
            currency = TypeAdapter(Currency).validate_python(value["currency"])
            value = value["amount"]
        if kind == "integer" and type(value) is not int:
            raise ValueError
        if isinstance(value, bool) or not re.fullmatch(r"-?[0-9]{1,18}(\.[0-9]{1,8})?", str(value)):
            raise ValueError
        number = Decimal(str(value))
        if rules.get("minimum") is not None and number < Decimal(rules["minimum"]):
            raise ValueError
        if rules.get("maximum") is not None and number > Decimal(rules["maximum"]):
            raise ValueError
        if kind == "currency":
            if number.as_tuple().exponent < -2:
                raise ValueError
            return {"amount": str(number), "currency": currency}
        return int(number) if kind == "integer" else str(number)
    if kind == "multi_select":
        if isinstance(value, list) and all(isinstance(v, str) and v in choices for v in value):
            if len(set(value)) == len(value) and (value or not field.required):
                return value
        raise ValueError
    if not isinstance(value, str) or not value.strip() or "\0" in value or len(value) > 10000:
        raise ValueError
    if kind == "single_select" and value in choices:
        return value
    if kind in {"text", "long_text"}:
        cap = 255 if kind == "text" else 10000
        if (rules.get("min_length") or 0) <= len(value) <= (rules.get("max_length") or cap):
            return value
    if kind == "date":
        return date.fromisoformat(value).isoformat()
    if kind == "datetime":
        dt = datetime.fromisoformat(value)
        if dt.tzinfo:
            return dt.isoformat()
    if kind == "phone":
        return phone(value)
    if kind == "email":
        return TypeAdapter(EmailStr).validate_python(value).casefold()
    if kind == "url":
        return str(TypeAdapter(HttpUrl).validate_python(value))
    raise ValueError


def custom_values(definitions, supplied, previous):
    result = dict(previous)
    active = {field.key: field for field in definitions}
    if supplied.keys() - active.keys():
        raise HTTPException(422, "Unknown or archived custom field.")
    for key, field in active.items():
        value = supplied.get(key, previous.get(key))
        if value is None and not field.required:
            result.pop(key, None)
            continue
        try:
            result[key] = typed_value(field, value)
        except (ValueError, InvalidOperation, OverflowError):
            raise HTTPException(422, f"Invalid or missing custom field {key}.") from None
    return result

