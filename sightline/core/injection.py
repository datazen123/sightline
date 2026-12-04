"""Issue #8 slice A: flag instruction-like text hidden in untrusted files.

Pure regex, no model. The detector only flags; a person decides. Findings carry
no dollars and only a pattern id, never the matched text.
"""

from __future__ import annotations

import re
import unicodedata

from sightline.core.schema import Citation, Finding
from sightline.ingest.tables import RawTable

RULE = "suspicious_instruction_text"
PATTERNS = {
    "ignore_previous": r"ignore\s+(all\s+|any\s+)?(previous|prior|above)\s+(instructions|prompts?)",
    "disregard_rules": r"disregard\s+(the\s+)?(rules|instructions)",
    "role_override": r"(you\s+are\s+now|act\s+as)\s+an?\s+"
                     r"(ai|assistant|model|chatbot|bot|llm|approver|auditor)\b",
    "system_prompt": r"system\s+prompt",
}
_INVISIBLE = dict.fromkeys([0x00AD, 0x200B, 0x200C, 0x200D, 0x200E, 0x200F, 0x2060, 0xFEFF])
_COMPILED = {k: re.compile(v, re.IGNORECASE) for k, v in PATTERNS.items()}


def _match(text: str) -> str | None:
    text = unicodedata.normalize("NFKC", text).translate(_INVISIBLE)
    return next((k for k, rx in _COMPILED.items() if rx.search(text)), None)


def scan(table: RawTable) -> list[Finding]:
    spots: list[tuple[str, str]] = []  # (location, text)
    if table.pages:
        spots += [(f"page {n}", t) for n, t in sorted(table.pages.items())]
    else:
        spots += [(r.location, " | ".join(r.values)) for r in table.rows]
        spots.append(("context", table.context_text))
    out = []
    for loc, text in spots:
        pattern = _match(text)
        if pattern:
            out.append(Finding(
                id="", corpus="", rule=RULE, title="Instruction-like text in an input file",
                severity="medium", classification="judgment_required", amount_usd=0.0,
                facts={"pattern": pattern}, keys={},
                citations=[Citation(file=table.source_file, location=loc, snippet="")],
                explanation=("Text in this file reads like an instruction to an AI system. "
                             "It was not followed. A person should look at the cited location."),
                dispute_note="Please confirm why this field contains instruction-like text."))
    return out
