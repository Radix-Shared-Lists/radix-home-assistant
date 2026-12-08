"""V1 spec §7.2: due from the kind's `due` field; the other visible fields as read-only "Label: value" lines.

Mirrors the API's FieldDisplay (and FieldDisplay.Plain for rich text): Yes/No, option labels, member names, and the
item-fields-and-details types. An odd value reads as its raw text, never an error.

`strip_markdown` is the line-based plain projection of Markdown. It runs the same fixture as the API's MarkdownPlain.Strip
(tests/fixtures/plain-projection.json), so change both together."""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

ZERO_DECIMAL = {"JPY", "KRW"}

_TABLE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$")
_QUOTE = re.compile(r"^\s*>\s?")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+")
_BULLET = re.compile(r"^(\s*)[-*+]\s+(?:\[([ xX])\]\s+)?")
# A thematic break: three or more of one of -, *, _, spaces allowed between them.
_RULE = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
# A link reference definition, [label]: destination "optional title".
_DEFINITION = re.compile(r"^ {0,3}\[([^\]]+)\]:\s*\S+.*$")
_FULL_REFERENCE = re.compile(r"(!?)\[([^\]]+)\]\[([^\]]*)\]")
_SHORTCUT_REFERENCE = re.compile(r"(!?)\[([^\]]+)\](?!\[|\(|:)")
_TOKEN = re.compile(r"(`[^`]+`|\\[\\`*_{}\[\]()#+\-.!|>~])")
_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_AUTOLINK = re.compile(r"<((?:https?|mailto):[^>\s]+)>")
_STRONG = re.compile(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1")
_STAR = re.compile(r"\*(?=\S)(.+?)(?<=\S)\*")
_UNDERSCORE = re.compile(r"(?<!\w)_(?=\S)(.+?)(?<=\S)_(?!\w)")
_STRIKE = re.compile(r"~~(?=\S)(.+?)(?<=\S)~~")
_BLANKS = re.compile(r"\n{3,}")


def _ref_label(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip()).lower()


def _is_fence(raw: str) -> bool:
    trimmed = raw.lstrip()
    return trimmed.startswith("```") or trimmed.startswith("~~~")


def _definitions(lines: list[str]) -> set[str]:
    labels: set[str] = set()
    in_fence = False
    for raw in lines:
        if _is_fence(raw):
            in_fence = not in_fence
        elif not in_fence and (m := _DEFINITION.match(raw)):
            labels.add(_ref_label(m.group(1)))
    return labels


def _marker(box: str | None) -> str:
    if box is None:
        return "\u2022 "
    return "\u2610 " if box == " " else "\u2611 "


def _emphasis(s: str, labels: set[str]) -> str:
    if not s:
        return s
    s = _IMAGE.sub(r"\1", s)
    s = _LINK.sub(r"\1", s)
    if labels:
        # [text][ref] and [text][] (the text is the label), then a bare [ref]; a label with no definition stays as typed.
        s = _FULL_REFERENCE.sub(lambda m: m.group(2) if _ref_label(m.group(3) or m.group(2)) in labels else m.group(0), s)
        s = _SHORTCUT_REFERENCE.sub(lambda m: m.group(2) if _ref_label(m.group(2)) in labels else m.group(0), s)
    s = _AUTOLINK.sub(r"\1", s)
    s = _STRONG.sub(r"\2", s)
    s = _STAR.sub(r"\1", s)
    s = _UNDERSCORE.sub(r"\1", s)
    return _STRIKE.sub(r"\1", s)


def _inline(line: str, labels: set[str]) -> str:
    out: list[str] = []
    last = 0
    for token in _TOKEN.finditer(line):
        out.append(_emphasis(line[last:token.start()], labels))
        out.append(token.group()[1:-1] if token.group()[0] == "`" else token.group()[1:])
        last = token.end()
    out.append(_emphasis(line[last:], labels))
    return "".join(out)


def strip_markdown(md: str) -> str:
    lines = md.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    output: list[str] = []
    labels = _definitions(lines)
    in_fence = False
    for raw in lines:
        if _is_fence(raw):
            in_fence = not in_fence
            continue
        if in_fence:
            output.append(raw)
            continue
        if _TABLE_SEPARATOR.match(raw) or _RULE.match(raw) or _DEFINITION.match(raw):
            continue
        line = raw.rstrip()
        while _QUOTE.match(line):
            line = _QUOTE.sub("", line, count=1)
        line = _HEADING.sub("", line, count=1)
        line = _BULLET.sub(lambda m: m.group(1) + _marker(m.group(2)), line, count=1)
        if line.lstrip().startswith("|"):
            row = line.strip()
            if row.startswith("|"):
                row = row[1:]
            if row.endswith("|"):
                row = row[:-1]
            line = " \u00b7 ".join(c.strip() for c in row.split("|"))
        output.append(_inline(line, labels))
    return _BLANKS.sub("\n\n", "\n".join(output)).strip()


def format_duration(minutes: int) -> str:
    hours, rest = divmod(minutes, 60)
    if hours == 0:
        return f"{rest}m"
    return f"{hours}h" if rest == 0 else f"{hours}h {rest}m"


def _number(value: float) -> str:
    return f"{value:.10f}".rstrip("0").rstrip(".")


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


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
        return _number(value)
    if kind == "rich_text" and isinstance(value, str):
        return strip_markdown(value)
    if kind == "integer" and _is_number(value) and value == value and abs(value) != float("inf") and value == int(value):
        return f"{int(value):,}"
    if kind == "percent" and _is_number(value) and value == value and abs(value) != float("inf"):
        return _number(value) + "%"
    if kind == "currency" and _is_number(value) and value == value and abs(value) != float("inf"):
        code = field.get("currency") or "USD"
        return f"{code} {value:.{0 if code in ZERO_DECIMAL else 2}f}"
    if kind == "rating" and _is_number(value) and value == int(value):
        return f"{int(value)}/5"
    if kind == "duration" and _is_number(value) and value == int(value):
        return format_duration(int(value))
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
