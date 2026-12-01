"""A bounded, user-written final screen condition; no model-inferred goal."""
from __future__ import annotations

import json
import re

from ..recorder import steps as schema

_PACKAGE = r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+"
_MARKER = re.compile(
    r'(?:\A|[;\n])\s*(?:(?:ожидаемый\s+)?результат\s*:\s*текст'
    r'|в\s+конце\s+должен\s+появиться\s+текст'
    r'|expected\s+(?:result|outcome)\s*:\s*text)\s*', re.I)
_QUOTED = re.compile(r'("(?:[^"\\\n]|\\.)*"|«[^«»\n]+»|“[^“”\n]+”)')
_SELECTOR = re.compile(
    r'^(text|packageName)=("(?:[^"\\]|\\.)*"), (text|packageName)=("(?:[^"\\]|\\.)*")$')

PROMPT = (
    " A final outcome is optional. Never invent its text or Android package. "
    "Only the explicit user outcome supplied below may become the LAST step: "
    '{"kind":"wait","args":{"timeout":20,"on_fail":"fail"},'
    '"any":["text=\\\"exact user text\\\", packageName=\\\"explicit.package\\\""]}. '
    "No extra fields, optional flag, retries, or alternate selectors. "
    "If no explicit outcome is supplied, do not add this final wait; "
    "leave the outcome for manual entry, or ask a clarification if your response format allows questions. "
    "Ordinary intermediate waits are not proof of the final result. "
)


class OutcomeError(ValueError):
    pass


def _inside_quote(prefix):
    closes, escaped = [], False
    for char in prefix:
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif closes and char == closes[-1]:
            closes.pop()
        elif char in {'"', "'", '«', '“'}:
            closes.append({'"': '"', "'": "'", '«': '»', '“': '”'}[char])
    return bool(closes)


def explicit(task: str):
    """Recognise a complete, anchored outcome clause; ambiguity stays manual."""
    markers = list(_MARKER.finditer(task))
    if len(markers) != 1:
        return None
    prefix = task[:markers[0].start()]
    # A quoted/fenced example or a payload introduced by ':' is not an
    # instruction. Ambiguous negation/example context stays in the manual UI.
    if _inside_quote(prefix) or '```' in task or re.search(r':\s*$', prefix):
        return None
    if re.search(r'\b(?:введи|ввести|напиши|запиши|type|enter)\b[^;\n]*\b(?:текст|text)\b', prefix, re.I):
        return None
    quoted = _QUOTED.match(task, markers[0].end())
    if not quoted:
        return None
    token = quoted.group(0)
    try:
        text = json.loads(token) if token.startswith('"') else token[1:-1]
    except ValueError:
        return None
    if not text.strip() or len(text) > 500 or text != text.strip():
        return None
    suffix = re.split(r'[;\n]', task[quoted.end():], maxsplit=1)[0]
    app = re.fullmatch(r'\s*(?:в приложении|in app)\s+(' + _PACKAGE + r')\s*[.!]?\s*', suffix, re.I)
    if not app:
        return None
    # Never infer the app from packages in actions, typed data, or model output.
    source = task[:quoted.start()] + task[quoted.end():]
    if re.search(r"(?<![\w.])(?:не|not|never|don't|example|sample|пример\w*|образец)(?![\w.])", source, re.I):
        return None
    return {"text": text, "package": app.group(1)}


def prompt(task: str):
    return PROMPT + "Explicit user outcome: " + json.dumps(explicit(task), ensure_ascii=False) + "."


def wait(value):
    return {"kind": "wait", "args": {"timeout": 20, "on_fail": "fail"}, "any": [
        'text=' + json.dumps(value["text"], ensure_ascii=False)
        + ', packageName=' + json.dumps(value["package"], ensure_ascii=False)]}


def read_wait(raw):
    """Accept only the existing wizard's exact, non-optional final wait shape."""
    if (not isinstance(raw, dict) or set(raw) != {"kind", "args", "any"}
            or raw.get("kind") != "wait" or raw.get("args") != {"timeout": 20, "on_fail": "fail"}
            or not isinstance(raw.get("any"), list) or len(raw["any"]) != 1
            or not isinstance(raw["any"][0], str)):
        return None
    match = _SELECTOR.fullmatch(raw["any"][0])
    if not match or match[1] == match[3]:
        return None
    try:
        values = {match[1]: json.loads(match[2]), match[3]: json.loads(match[4])}
    except ValueError:
        return None
    if (not values["text"].strip() or len(values["text"]) > 500
            or values["text"] != values["text"].strip()
            or not re.fullmatch(_PACKAGE, values["packageName"])):
        return None
    return {"text": values["text"], "package": values["packageName"]}


def finish(steps, raw_steps, task, *, limit, vision=False):
    expected = explicit(task)
    final = raw_steps[-1]
    # Text drafting already supports general waits. Keep them intact, except a
    # final text+package result claim, which must be exact and user-grounded.
    candidate = (final.get("kind") == "wait" and (
        vision or ((expected or steps[-1].get("args", {}).get("timeout") == 20)
                   and any(isinstance(s, str) and "packageName" in s and "text=" in s
                           for s in final.get("any") or []))))
    if vision and any(s.get("kind") == "wait" for s in raw_steps[:-1]):
        raise OutcomeError("проверка результата должна быть последним шагом")
    if candidate:
        actual = read_wait(final)
        if not actual or not expected or actual != expected:
            raise OutcomeError("финальная проверка не совпадает с явно заданным результатом; "
                               "укажите результат: текст «…» и приложение в описании задачи")
        # Canonical ordering/escaping matches aiExpectedRead without changing UI.
        steps[-1] = schema.normalize_step(wait(expected))
    elif expected:
        if len(steps) >= limit:
            raise OutcomeError(f"вместе с проверкой результата больше {limit} шагов; сократите задачу")
        steps.append(schema.normalize_step(wait(expected)))
    return steps
