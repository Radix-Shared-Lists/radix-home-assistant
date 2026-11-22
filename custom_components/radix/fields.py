"""V1 spec §7.2: due from the kind's `due` field; the other visible fields as read-only "Label: value" lines.

Mirrors the API's FieldDisplay: Yes/No, option labels, member names. An odd value reads as its raw text, never an error."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any


def role_field(kind: dict, role: str) -> dict | None:
    return next((f for f in kind.get("fields", []) if f.get("role") == role and not f.get("hidden")), None)


def _label(field: dict, option_id: Any) -> str:
    for option in field.get("options") or []:
        if option.get("id") == option_id:
            return option.get("label", str(option_id))
    return str(option_id)


def format_value(field: dict, value: Any, people: list[dict]) -> str | None:
    if value is None or value == "" or value == []:
        return None
    kind = field.get("type")
    if kind == "bool" and isinstance(value, bool):
        return "Yes" if value else "No"
    if kind == "number" and isinstance(value, (int, float)) and not isinstance(value, bool):
        if value != value or abs(value) == float("inf"):
            return str(value)
        return f"{value:.10f}".rstrip("0").rstrip(".")
    if kind == "choice":
        if field.get("multi"):
            return ", ".join(_label(field, v) for v in value) if isinstance(value, list) else str(value)
        return _label(field, value) if isinstance(value, str) else str(value)
    if kind == "person" and isinstance(value, str):
        return next((p.get("displayName", "Someone") for p in people if p.get("userId") == value), "Someone")
    return str(value)


def due(kind: dict, item: dict) -> date | datetime | None:
    field = role_field(kind, "due")
    raw = (item.get("fields") or {}).get(field["key"]) if field else None
    if not isinstance(raw, str):
        return None
    try:
        return date.fromisoformat(raw) if field["type"] == "date" else datetime.fromisoformat(raw)
    except ValueError:
        return None


def description(kind: dict, item: dict, people: list[dict]) -> str | None:
    due_field = role_field(kind, "due")
    values = item.get("fields") or {}
    lines = []
    for field in kind.get("fields", []):
        if field.get("hidden") or (due_field and field["key"] == due_field["key"]):
            continue
        text = format_value(field, values.get(field["key"]), people)
        if text:
            lines.append(f"{field['label']}: {text}")
    return "\n".join(lines) or None
