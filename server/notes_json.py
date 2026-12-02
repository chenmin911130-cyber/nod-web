"""Tolerant repair/normalization for model-generated notes JSON (pure, no I/O)."""

from __future__ import annotations

import json

NOTES_LIST_KEYS = (
    "takeaways",
    "keyPoints",
    "decisions",
    "importantDetails",
    "followUps",
    "revisionNotes",
)


def _candidate_text(raw: str) -> str | None:
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    # Strip a markdown code fence (```json ... ``` or ``` ... ```).
    if text.startswith("```"):
        first_newline = text.find("\n")
        if first_newline != -1:
            text = text[first_newline + 1:]
    if text.rstrip().endswith("```"):
        text = text.rstrip()[:-3]
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end < start:
        return None
    return text[start:end + 1]


def _remove_trailing_commas(text: str) -> str:
    out: list[str] = []
    in_string = False
    escaped = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == ",":
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j < n and text[j] in "}]":
                # Drop the comma; whitespace is handled on later iterations.
                i += 1
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def _remove_stray_empty_object_element(text: str) -> str:
    out: list[str] = []
    in_string = False
    escaped = False
    stack: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch in "{[":
            stack.append(ch)
            out.append(ch)
            i += 1
            continue
        if ch in "}]":
            if stack:
                stack.pop()
            out.append(ch)
            i += 1
            continue
        if ch == "," and stack and stack[-1] == "{":
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            if text.startswith('""', j):
                k = j + 2
                while k < n and text[k] in " \t\r\n":
                    k += 1
                if k < n and text[k] == "}":
                    # `,""` in object position immediately before `}`.
                    i = k
                    continue
        out.append(ch)
        i += 1
    return "".join(out)


def _try_loads(text: str) -> dict | None:
    try:
        value = json.loads(text)
    except Exception:
        return None
    return value if isinstance(value, dict) else None


def repair_json_text(raw: str) -> str | None:
    """Return the first repaired text that parses as a JSON object, else None."""
    try:
        candidate = _candidate_text(raw)
        if candidate is None:
            return None
        if _try_loads(candidate) is not None:
            return candidate
        repaired = _remove_trailing_commas(candidate)
        if _try_loads(repaired) is not None:
            return repaired
        repaired = _remove_stray_empty_object_element(repaired)
        if _try_loads(repaired) is not None:
            return repaired
        return None
    except Exception:
        return None


def raw_json_parses(raw: str) -> bool:
    """Whether the extracted JSON text already parsed without repair."""
    try:
        candidate = _candidate_text(raw)
        return candidate is not None and _try_loads(candidate) is not None
    except Exception:
        return False


def _string_list(value: object) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        if isinstance(item, str):
            text = item.strip()
            if text:
                out.append(text)
    return out


def _action_items(value: object) -> list[dict[str, str]]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    out: list[dict[str, str]] = []
    for item in value:
        if isinstance(item, str):
            text = item.strip()
            if text:
                out.append({"text": text})
            continue
        if not isinstance(item, dict):
            continue
        text = item.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        row = {"text": text.strip()}
        owner = item.get("owner")
        if isinstance(owner, str) and owner.strip():
            row["owner"] = owner.strip()
        out.append(row)
    return out


def _speakers(value: object) -> list[dict[str, str]]:
    if not isinstance(value, list):
        return []
    out: list[dict[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        label = item.get("label")
        name = item.get("name")
        if not isinstance(label, str) or not label.strip():
            continue
        if not isinstance(name, str) or not name.strip():
            continue
        evidence = item.get("evidence")
        out.append(
            {
                "label": label.strip(),
                "name": name.strip(),
                "evidence": evidence.strip() if isinstance(evidence, str) else "",
            }
        )
    return out


def normalize_notes(raw: str) -> str | None:
    """Validate/normalize model notes JSON, or None when it cannot be trusted."""
    try:
        repaired = repair_json_text(raw)
        if repaired is None:
            return None
        data = _try_loads(repaired)
        if data is None:
            return None
        summary = data.get("summary")
        if not isinstance(summary, str) or not summary.strip():
            return None
        normalized: dict[str, object] = {"summary": summary.strip()}
        for key in NOTES_LIST_KEYS:
            normalized[key] = _string_list(data.get(key))
        normalized["actionItems"] = _action_items(data.get("actionItems"))
        normalized["speakers"] = _speakers(data.get("speakers"))
        return json.dumps(normalized, ensure_ascii=False)
    except Exception:
        return None
