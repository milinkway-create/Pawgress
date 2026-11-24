"""Final-answer boundary for model output and legacy chat display."""

from __future__ import annotations

import json
import re

ANSWER_SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string", "minLength": 1, "maxLength": 1200}},
    "required": ["answer"],
    "additionalProperties": False,
}

_REASONING = re.compile(
    r"(?im)^\s*(?:we are given|we (?:need|are to) (?:respond|answer)|let['’]s (?:draft|think)|"
    r"(?:proposed response|response style|response structure|check word count|thinking process)\s*:|"
    r"(?:the user (?:is|wants|asked)|the question (?:asks|is)|let me (?:think|analy[sz]e|draft)|"
    r"i (?:need to|should|must) (?:respond|answer|draft|think|ensure|check))\b|"
    r"(?:思考过程|分析过程|让我们分析)\s*[:：]?)"
)
_TAG = re.compile(r"<\s*(/?)\s*(think|analysis|reasoning)\s*>", re.I)
_INTERNAL_TASK_ID = re.compile(
    r"(?i)\s*(?:\(\s*)?[\"']?task[_ ]id[\"']?\s*:\s*[\"']?[A-Za-z0-9_-]+[\"']?\s*\)?"
)


def _natural_language(text):
    """Hide internal task identifiers if a model accidentally adds one to a reply."""
    return re.sub(r"\s+([,.;:!?])", r"\1", _INTERNAL_TASK_ID.sub("", text)).strip()


def _without_reasoning(text):
    """Unclosed reasoning is hidden too; never guess its contents are final."""
    out, depth, cursor = [], 0, 0
    for tag in _TAG.finditer(text):
        if not depth:
            out.append(text[cursor : tag.start()])
        if tag.group(1):
            depth = max(0, depth - 1)
        else:
            depth += 1
        cursor = tag.end()
    if not depth:
        out.append(text[cursor:])
    return "".join(out).strip()


def public_text(text, *, allow_proposed=False):
    """Project old messages safely without changing their underlying records."""
    if not isinstance(text, str):
        return ""
    # Some older templates omit the opening think tag but retain its closer.
    if not re.search(r"<\s*(?:think|analysis|reasoning)\s*>", text, re.I):
        closers = list(re.finditer(r"<\s*/\s*(?:think|analysis|reasoning)\s*>", text, re.I))
        if closers:
            text = text[closers[-1].end() :]
    clean = _without_reasoning(text)
    final = re.search(r"<final>(.*?)</final>", clean, re.I | re.S)
    if final:
        clean = final.group(1).strip()
    if _REASONING.search(clean):
        # Recover only an explicitly labelled final section, never a guessed draft.
        final = re.search(
            r"(?im)^\s*(?:final answer|final response|最终回答|最终答复)\s*[:：]\s*", clean
        )
        if final:
            clean = clean[final.end() :].strip()
        elif allow_proposed:
            proposed = re.search(r"(?im)^\s*proposed response\s*:\s*", clean)
            if not proposed:
                return ""
            blocks = []
            for block in re.split(r"\n\s*\n", clean[proposed.end() :].strip()):
                if not re.match(r"^[-*]\s", block):
                    break
                blocks.append(block)
            clean = "\n\n".join(blocks)
        else:
            return ""
    return "" if _REASONING.search(clean) else _natural_language(clean)


def decode_answer(raw):
    """Fresh replies must use the final-only envelope, never a raw model transcript."""
    if not isinstance(raw, str):
        raise ValueError("No final answer was returned.")
    try:
        data = json.loads(_without_reasoning(raw))
    except (ValueError, TypeError) as exc:
        raise ValueError("The model did not return a final answer.") from exc
    if not isinstance(data, dict) or set(data) != {"answer"} or not isinstance(data["answer"], str):
        raise ValueError("The model did not return a final answer.")
    if not 1 <= len(data["answer"]) <= 1200:
        raise ValueError("The final answer must be concise.")
    answer = public_text(data["answer"])
    if not answer:
        raise ValueError("The model returned drafting text instead of a final answer.")
    return answer
