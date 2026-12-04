"""Column mapping: the LLM proposes, deterministic code disposes.

1. A proposer (LLM, or a heuristic synonym matcher when offline) looks at a
   table's header, five sample rows and surrounding text, and proposes:
     - which source column feeds each canonical field,
     - how raw enum values map to canonical ones ("GND" -> "GROUND"),
     - the control totals the document states (line count, invoice total).
2. ``validate`` then checks, with no model involved:
     - every required field is mapped to a real, unique column,
     - every row parses to the declared type,
     - every enum value maps to an allowed value,
     - row count equals the stated line count,
     - the sum of the total column equals the stated invoice total (to the cent),
       with credit and adjustment lines counted as negative money, not skipped.
3. Only a mapping that passes every check produces trusted rows. Rejected
   mappings are logged with reasons (``runs/rejected_mappings.jsonl``).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from agents.llm import call_structured, detect_provider
from sightline.ingest.tables import RawTable

REJECTION_LOG = Path(__file__).resolve().parents[2] / "runs" / "rejected_mappings.jsonl"


@dataclass
class FieldSpec:
    name: str
    type: str  # str | int | decimal | date | enum | dimensions
    required: bool = True
    description: str = ""
    synonyms: list[str] = field(default_factory=list)
    enum: list[str] = field(default_factory=list)
    enum_synonyms: dict[str, list[str]] = field(default_factory=dict)
    default: Any = None


@dataclass
class CanonicalSchema:
    name: str
    fields: list[FieldSpec]
    total_field: str  # field whose column sum must equal the stated total
    # charge fields that should add up to total_field on (almost) every line; empty = no check
    line_sum_fields: list[str] = field(default_factory=list)
    line_sum_min_share: float = 0.8  # below this share of agreeing lines, the mapping is wrong, not the bill

    def get(self, name: str) -> FieldSpec:
        return next(f for f in self.fields if f.name == name)


@dataclass
class Mapping:
    columns: dict[str, str | None]
    value_maps: dict[str, dict[str, str]]
    control_totals: dict[str, Any]
    proposed_by: str


@dataclass
class ValidationResult:
    ok: bool
    errors: list[str]
    rows: list[dict[str, Any]]  # typed canonical rows (only meaningful if ok)


# ---------------------------------------------------------------------------
# Proposers
# ---------------------------------------------------------------------------
def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


_VOCAB = {
    "trk": "tracking", "trck": "tracking", "no": "number", "num": "number", "#": "number",
    "pkg": "package", "dt": "date", "shp": "ship", "svc": "service", "serv": "service",
    "dest": "destination", "orig": "origin", "zn": "zone", "wt": "weight", "wgt": "weight",
    "act": "actual", "bld": "billed", "bill": "billed", "dim": "dimensions", "dims": "dimensions",
    "len": "length", "wid": "width", "ht": "height", "hgt": "height", "resi": "residential",
    "res": "residential", "addr": "address", "corr": "correction", "corrn": "correction",
    "acc": "accessorial", "accy": "accessorial", "frt": "freight", "fsc": "fuel",
    "chg": "charge", "chrg": "charge", "amt": "amount", "desc": "description", "cnee": "consignee",
    "billable": "billed", "lbs": "weight", "lb": "weight", "kg": "weight", "transport": "transportation",
    "trans": "transportation", "transp": "transportation", "postal": "zip", "postcode": "zip", "post": "zip",
    "resid": "residential", "oz": "weight", "sur": "surcharge", "surch": "surcharge", "fix": "correction",
    "misc": "other", "miscellaneous": "other",
}
_UNIT_EVIDENCE = {"lb": "weight", "lbs": "weight", "kg": "weight", "oz": "weight", "in": "dimensions"}
_STOPWORDS = {"to", "from", "of", "the", "a", "an", "and", "for", "in", "is"}
_INCH_UNITS = {"in", "inch", "inches"}  # a bracketed dimension unit must be one of these or a layout label
_YES = {"y", "yes"}
_NO = {"n", "no"}
_GENERIC = {"charge", "weight"}  # shared by many fields, so alone they never decide
_WEAK = {"number", "date"}  # same: never the only overlap ("#", "No", "Number" are row indexes)
_DIM_FIELDS = {"length", "width", "height"}  # a "(in)" unit on their header is explained by the field
_WEIGHT_UNITS = {"kg": "kg", "kgs": "kg", "oz": "oz", "ozs": "oz", "lb": "lb", "lbs": "lb"}
# Contract-specified factor, owner-specified: 2.20462 (truncated from 2.2046226). Do not "correct" it; the
# contract weights are whole pounds and the audit must reproduce the carrier's arithmetic.
KG_TO_LB = Decimal("2.20462")


def _header_words(h: str) -> tuple[list[str], list[str]]:
    """Lowercase word tokens of a header before abbreviation expansion, and the bracketed unit tokens."""
    h = h[:256]  # headers are untrusted; bound the regex work
    units = [u.lower() for b in re.findall(r"\(([^)]*)\)|\[([^\]]*)\]", h) for u in re.findall(r"[A-Za-z]+", "".join(b))]
    bare = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", h)
    bare = re.sub(r"\b[LWH]\s?[xX×]\s?[LWH]\s?[xX×]\s?[LWH]\b", " dims ", bare, flags=re.I)  # "LxWxH"
    words = re.findall(r"#|[A-Z]?[a-z]+|[A-Z]+(?![a-z])|[0-9]+", bare)
    return [w.lower() for w in words], units


def tokenize_header(h: str) -> tuple[list[str], list[str]]:
    """Lowercase word tokens of a header (camelCase and punctuation split, '#' kept,
    abbreviations expanded) and the bracketed unit tokens, which are not word tokens."""
    low, units = _header_words(h)
    out: list[str] = []
    for i, w in enumerate(low):
        if w == "code" and out and low[i - 1] in ("postal", "post", "zip") and out[-1] == "zip":
            continue  # "postal code", "post code", "zip code" are one idea: zip
        out.append(_VOCAB.get(w, w))
    return out, units


def _bad_dim_unit(h: str) -> bool:
    """A dimension header whose bracketed unit is not inches or a layout label (lxwxh, l x w x h, lwh);
    the rules are in inches, so never map it."""
    return any(u not in _INCH_UNITS and not re.fullmatch(r"[lwhx]+", u) for u in tokenize_header(h)[1])


def _yes_no_flag(col: str, f: FieldSpec) -> bool:
    """Y/N/Yes/No values are an address-type flag only under a header that says residential."""
    return f.type == "enum" and "residential" in _header_tokens(col)


def _header_tokens(h: str) -> set[str]:
    tokens, units = tokenize_header(h)
    return {*tokens, *(_UNIT_EVIDENCE[u] for u in units if u in _UNIT_EVIDENCE)} - _STOPWORDS


def _col_values(table: RawTable, col: str) -> list[str]:
    i = table.header.index(col)
    return [r.values[i] for r in table.rows if i < len(r.values) and r.values[i].strip()]


def _values_fit(table: RawTable, col: str, f: FieldSpec) -> bool:
    vals = _col_values(table, col)
    ok_enum = {_norm(x) for c, s in f.enum_synonyms.items() for x in (c, *s)} | {_norm(x) for x in f.enum}
    if _yes_no_flag(col, f) and len(f.enum) == 2:
        ok_enum |= _YES | _NO
    if f.name.endswith("_zip") and not all(re.fullmatch(r"\d{5}(-\d{4})?", v.strip()) for v in vals):
        return False  # str values would confirm anything; a zip column must hold zips
    try:
        for v in vals:
            if f.type == "enum" and _norm(v) in ok_enum:
                continue
            if f.type == "date":  # either slash order parses here; validate still gates ambiguity
                try:
                    parse_date(v, "MDY")
                except ValueError:
                    parse_date(v, "DMY")
                continue
            _parse(v, f, {})
    except ValueError:
        return False
    return bool(vals)


def _dims_ok(v: str) -> bool:
    try:
        parse_dimensions(v)
    except ValueError:
        return False
    return True


def _token_pass(table: RawTable, schema: CanonicalSchema, columns: dict[str, str | None], used: set[str]) -> None:
    """Map still-unmapped fields to unused headers by token overlap: mutual unique best only, then
    only if the column's values parse as the field type. Values alone never create a mapping."""
    fields = [f for f in schema.fields if not columns[f.name]]
    heads = [h for h in table.header if h not in used]
    # one combined dimensions column feeds length, width and height together
    dims = [h for h in heads if _header_tokens(h) == {"dimensions"} and not _bad_dim_unit(h)
            and (v := _col_values(table, h))
            and all(_dims_ok(x) for x in v)]
    if len(dims) == 1 and _DIM_FIELDS <= {f.name for f in fields}:
        columns.update({n: dims[0] for n in _DIM_FIELDS})
        used.add(dims[0])
        fields = [f for f in fields if f.name not in _DIM_FIELDS]
        heads.remove(dims[0])
    # "net" is freight only when it is the one net column beside a discount column
    net_ok = (sum("net" in _header_tokens(h) for h in heads) == 1
              and any("discount" in _header_tokens(h) for h in heads))
    ftok = {f.name: {t for c in [f.name.replace("_", " "), *f.synonyms] for t in tokenize_header(c)[0]} for f in fields}
    # generic and weak tokens add to a score but cannot start one: at least one specific token must overlap.
    # Every header token must be explained by the field's own tokens (empty residual), so "Invoice Date" is
    # not ship_date and "Length Charge" is not length.
    # A bare weight header is evidence for actual weight; a column whose values do not fit scores 0.
    def sc(f: FieldSpec, h: str) -> int:
        if f.name in _DIM_FIELDS and _bad_dim_unit(h):
            return 0
        ht = _header_tokens(h)
        if ht == {"zip"} and f.name.endswith("_zip") and f.name != "dest_zip":
            return 0  # a bare postal column is the destination; an origin needs its own word
        o = ftok[f.name] & ht
        blocked = _GENERIC | _WEAK | (set() if net_ok and "freight" in ftok[f.name] else {"net"})
        evidence = o - blocked or (ht == {"weight"} and "actual" in ftok[f.name])
        explained = not ht - ftok[f.name] - ({"dimensions"} if f.name in _DIM_FIELDS else set())
        if "description" in _header_tokens(f.name.replace("_", " ")) and "description" not in ht:
            return 0  # a description field needs the word: "Other Acc" is the fee, "Acc Desc" its text
        return len(o) if evidence and explained and _values_fit(table, h, f) else 0

    score = {(f.name, h): sc(f, h) for f in fields for h in heads}

    def best(cands: dict[str, int]) -> str | None:
        top = sorted(cands.items(), key=lambda kv: kv[1], reverse=True)[:2]
        return top[0][0] if top and top[0][1] > 0 and (len(top) == 1 or top[1][1] < top[0][1]) else None

    for f in fields:
        h = best({h: score[f.name, h] for h in heads})
        if h and h not in used and best({g.name: score[g.name, h] for g in fields}) == f.name:
            columns[f.name] = h
            used.add(h)


def propose_heuristic(table: RawTable, schema: CanonicalSchema) -> Mapping:
    headers = {_norm(h): h for h in table.header}
    columns: dict[str, str | None] = {}
    used: set[str] = set()
    for f in schema.fields:
        hit = None
        for cand in [f.name, *f.synonyms]:
            h = headers.get(_norm(cand))
            if h and h not in used:
                hit = h
                break
        columns[f.name] = hit
        if hit:
            used.add(hit)
    _token_pass(table, schema, columns, used)
    value_maps: dict[str, dict[str, str]] = {}
    for f in schema.fields:
        if f.type != "enum" or not columns.get(f.name):
            continue
        idx = table.header.index(columns[f.name])
        vm = {}
        res = next((c for c in f.enum if _norm(c).startswith("res")), None)
        other = [c for c in f.enum if c != res]
        flag = _yes_no_flag(columns[f.name], f) and res and len(other) == 1
        for raw in {r.values[idx] for r in table.rows if idx < len(r.values)}:
            for canon, syns in f.enum_synonyms.items():
                if _norm(raw) in {_norm(canon), *(_norm(s) for s in syns)}:
                    vm[raw] = canon
            if flag and _norm(raw) in _YES | _NO:
                vm[raw] = res if _norm(raw) in _YES else other[0]
        value_maps[f.name] = vm
    return Mapping(columns, value_maps, extract_control_totals(table.context_text), "heuristic")


_MONEY = r"\$?[ \t]{0,5}([0-9][0-9,]*\.[0-9]{2})"


def extract_control_totals(text: str) -> dict[str, Any]:
    """Pull stated control totals out of free text. Returns only numbers that
    literally appear in the text."""
    out: dict[str, Any] = {"line_count": None, "total_amount": None, "invoice_id": None, "invoice_date": None}
    m = re.search(r"(?:line count|shipment lines|total shipments|total count|lines)[\s:=,]{0,40}(\d+)", text, re.I)
    if m:
        out["line_count"] = int(m.group(1))
    m = re.search(r"(?:invoice total|amount due|total due|total)[\s:=,]{0,40}" + _MONEY, text, re.I)
    if m:
        out["total_amount"] = m.group(1).replace(",", "")
    m = re.search(r"invoice[ \t]{0,5}(?:no\.?|number|#)[\s:=,]{0,40}([A-Z0-9][A-Z0-9-]{3,})", text, re.I)
    if m:
        out["invoice_id"] = m.group(1)
    found, errs = _banner_dates(text)
    if len(set(found)) == 1 and not errs:
        out["invoice_date"] = found[0]
    return out


_DATE_TOKEN = (r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|\d{1,2}-[A-Za-z]{3}-\d{4}"
               r"|[A-Za-z]{3} \d{1,2}, \d{4}|\d{4}\b")
# bounded on purpose: the text is untrusted, so no unbounded or overlapping quantifiers
_DATE_LABEL = re.compile(r"invoice[\s_]{1,5}date[ \t]{0,20}[:=,]?[ \t]{0,20}([^\n]{0,80})", re.I)


def _banner_dates(text: str) -> tuple[list[str], list[str]]:
    """ISO dates and error messages for every 'Invoice Date' label in the text.
    Blank, '-' and 'n/a' after a label are quiet; anything else unreadable is an error."""
    found: list[str] = []
    errs: list[str] = []
    for lab in _DATE_LABEL.finditer(text):
        seg = lab.group(1).lstrip(":=- \t")  # leftover label punctuation: "Invoice Date: : 2026-11-13"
        tok = re.match(_DATE_TOKEN, seg)
        try:
            if tok:
                found.append(parse_date(tok.group()).isoformat())
                continue
            word = re.split(r"[,|;]", seg)[0].strip()
            if not re.match(r"[0-9A-Za-z]", word):
                continue  # "...within 90 days of invoice date." is prose, not a label with a value
            if word.lower() not in ("", "-", "n/a"):
                raise ValueError(f"unsupported format {word[:80]!r}")
        except ValueError as e:
            errs.append(str(e))
    return found, errs


def _invoice_date_errors(text: str, ct: dict[str, Any] | None) -> list[str]:
    found, errs = _banner_dates(text)
    out = [f"invoice date in the document cannot be read: {e}" for e in errs[:3]]
    if len(set(found)) > 1:
        out.append("invoice date appears more than once with different values")
    proposed = (ct or {}).get("invoice_date")
    if proposed:
        try:
            iso = parse_date(str(proposed)).isoformat()
        except ValueError as e:
            out.append(f"invoice date proposed by the mapper cannot be read: {e}")
        else:
            if set(found) != {iso}:
                out.append("invoice date proposed by the mapper disagrees with, or is absent from, the document")
    return out


_SLASH = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})")
_MIDNIGHT = re.compile(r"(?<=\d)[ T]00:00(?::00)?$")


def _slash_evidence(v: str) -> str | None:
    """'MDY' if the second part is >12, 'DMY' if the first is, else None."""
    m = _SLASH.fullmatch(v.strip())
    if not m:
        return None
    a, b = int(m.group(1)), int(m.group(2))
    return "MDY" if b > 12 and a <= 12 else "DMY" if a > 12 and b <= 12 else None


def parse_date(raw: str, slash: str | None = None) -> date:
    """Parse YYYY-MM-DD, MM/DD/YYYY, DD-Mon-YYYY or Mon DD, YYYY. A bare year is
    rejected. A slash date is read in the given order ('MDY' or 'DMY'); with no
    order it must be self-resolving (a part >12), otherwise it is ambiguous and
    raises rather than guessing."""
    v = _MIDNIGHT.sub("", raw.strip())  # a spreadsheet date cell exported as "2026-11-13 00:00:00"
    m = _SLASH.fullmatch(v)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        order = slash or _slash_evidence(v)
        if order is None and not (a > 12 and b > 12 or 0 in (a, b)):
            raise ValueError(f"ambiguous date {v[:80]!r}: could be MM/DD or DD/MM")
        try:
            return date(y, b, a) if order == "DMY" else date(y, a, b)
        except ValueError:
            raise ValueError(f"not a valid date: {v[:80]!r}") from None
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%b %d, %Y"):
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"not a date: {v[:80]!r}")


_DIM_UNIT = re.compile(r"(?:in|\")\s*$", re.IGNORECASE)
_DIM_NUM = re.compile(r"[0-9]+(?:\.[0-9]+)?")


def parse_dimensions(raw: str) -> tuple[Decimal, Decimal, Decimal]:
    """Split a combined 'L x W x H' cell (separator x, X or ×; optional trailing
    in/IN/") into three positive Decimals. Anything else raises ValueError."""
    v = raw.strip()
    if len(v) > 200:
        raise ValueError(f"dimensions value too long ({len(v)} chars): {v[:80]!r}")
    parts = [p.strip() for p in re.split(r"[xX×]", _DIM_UNIT.sub("", v))]
    if len(parts) != 3 or not all(_DIM_NUM.fullmatch(p) for p in parts):
        raise ValueError(f"not a length x width x height value: {v[:80]!r}")
    dims = tuple(Decimal(p) for p in parts)
    if any(d <= 0 for d in dims):
        raise ValueError(f"dimensions must be positive: {v[:80]!r}")
    return dims  # type: ignore[return-value]


MAPPING_SCHEMA = {
    "type": "object",
    "properties": {
        "columns": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "field": {"type": "string"},
                    "source_column": {"type": ["string", "null"]},
                },
                "required": ["field", "source_column"],
            },
        },
        "value_maps": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "field": {"type": "string"},
                    "raw": {"type": "string"},
                    "canonical": {"type": "string"},
                },
                "required": ["field", "raw", "canonical"],
            },
        },
        "control_totals": {
            "type": "object",
            "properties": {
                "line_count": {"type": ["integer", "null"]},
                "total_amount": {"type": ["string", "null"]},
                "invoice_id": {"type": ["string", "null"]},
                "invoice_date": {"type": ["string", "null"]},
            },
            "required": ["line_count", "total_amount", "invoice_id", "invoice_date"],
        },
    },
    "required": ["columns", "value_maps", "control_totals"],
}

MAPPER_SYSTEM = (
    "You map columns of an uploaded table onto a fixed canonical schema. "
    "Use only the header names given; never invent a column. If no column "
    "fits a field, use null. For enum fields, map each distinct raw value "
    "you see to one allowed canonical value. Copy control totals (line "
    "count, invoice total, invoice id, invoice date) exactly as they appear "
    "in the surrounding text; use null if they are not stated. Do not "
    "compute anything. Deterministic code will verify every part of your "
    "answer against the full file before it is trusted."
)


def propose_llm(table: RawTable, schema: CanonicalSchema) -> Mapping:
    enum_values = {}
    for f in schema.fields:
        if f.type == "enum":
            # distinct raw values (bounded) so the model can build a value map
            try:
                idx = table.header.index(propose_heuristic(table, schema).columns.get(f.name) or "")
                enum_values[f.name] = sorted({r.values[idx] for r in table.rows})[:30]
            except ValueError:
                enum_values[f.name] = []
    payload = {
        "canonical_fields": [
            {"field": f.name, "type": f.type, "required": f.required, "description": f.description,
             **({"allowed": f.enum} if f.enum else {})}
            for f in schema.fields
        ],
        "source_file": table.source_file,
        "header": table.header,
        "sample_rows": table.sample(5),
        "distinct_enum_values_seen": enum_values,
        "surrounding_text": table.context_text[:3000],
    }
    res = call_structured(
        system=MAPPER_SYSTEM,
        user_content=json.dumps(payload, indent=1),
        tool_name="propose_mapping",
        tool_description="Propose a column mapping, enum value maps and stated control totals.",
        input_schema=MAPPING_SCHEMA,
        agent="mapper",
    )
    d = res.data
    columns = {c["field"]: c["source_column"] for c in d["columns"]}
    vmaps: dict[str, dict[str, str]] = {}
    for v in d["value_maps"]:
        vmaps.setdefault(v["field"], {})[v["raw"]] = v["canonical"]
    return Mapping(columns, vmaps, d["control_totals"], f"llm:{res.model}")


# ---------------------------------------------------------------------------
# Deterministic validation
# ---------------------------------------------------------------------------
_MAX_CELL = 64  # longest money cell we will look at; longer is not an amount
_MAX_EXP = 15   # |Decimal.adjusted()| bound: rules out 1E+999999999 and friends


def parse_money(raw: str) -> Decimal:
    """Parse an amount the way billing exports actually write it.

    Credits and adjustments are negative money, and exports spell that several
    ways: ``-12.50``, ``($12.50)``, ``12.50-``, ``12.50 CR``, ``-$12.50``,
    ``$-12.50`` or a Unicode minus. All of them come back negative. Anything
    that still isn't a number raises, so the row is rejected rather than
    silently dropped; a dropped credit line would make the computed total
    disagree with the stated invoice total, which the reconciliation catches.
    """
    if len(raw) > _MAX_CELL:
        raise ValueError(f"not a number (value too long, {len(raw)} chars): {raw[:80]!r}")
    v = raw.strip().replace("−", "-").replace(",", "").replace("$", "").replace(" ", "")
    neg = False
    if v.startswith("(") and v.endswith(")"):
        neg, v = True, v[1:-1]
    body = v[:-1] if v.endswith(".") else v  # credit suffix: CR, CREDIT, optional dot, any case
    for suffix in ("credit", "cr"):
        if body.lower().endswith(suffix):
            neg, v = True, body[: -len(suffix)]
            break
    if v.endswith("-") and not v.startswith("-"):
        neg, v = True, v[:-1]
    try:
        d = Decimal(v)
    except InvalidOperation as e:
        raise ValueError(f"not a number: {raw[:80]!r}") from e
    if not d.is_finite() or abs(d.adjusted()) > _MAX_EXP:
        raise ValueError(f"not a number: {raw[:80]!r}")
    return -abs(d) if neg else d


def _to_pounds(weight: Decimal, header: str | None) -> Decimal:
    """Weight fields are pounds. A header naming kg or oz is converted, then rounded up to a whole pound.
    Units are read from the same tokens as tokenize_header (so WeightKG works). A header naming more than
    one unit ("lb/oz") is ambiguous and is refused rather than guessed."""
    low, units = _header_words(header or "")
    named = {_WEIGHT_UNITS[w] for w in (*low, *units) if w in _WEIGHT_UNITS}
    if len(named) > 1:
        raise ValueError(f"ambiguous weight unit in header {(header or '')[:80]!r}: names {sorted(named)}")
    if named == {"kg"}:
        return (weight * KG_TO_LB).to_integral_value(rounding=ROUND_CEILING)
    if named == {"oz"}:
        return (weight / 16).to_integral_value(rounding=ROUND_CEILING)
    return weight


def _parse(value: str, spec: FieldSpec, vmap: dict[str, str], slash: str | None = None) -> Any:
    v = value.strip()
    if v == "":
        if spec.required:
            raise ValueError("empty")
        if spec.type == "decimal" and spec.default is not None:
            return Decimal(str(spec.default))
        return spec.default
    if spec.type == "dimensions":
        return parse_dimensions(v)
    if spec.type == "str":
        if spec.name.endswith("_zip") and re.fullmatch(r"\d{5}-\d{4}", v):
            return v[:5]  # ZIP+4: rates and zones key on the 5-digit ZIP
        return v
    if spec.type == "int":
        return int(v.replace(",", ""))
    if spec.type == "decimal":
        return parse_money(v)
    if spec.type == "date":
        return parse_date(v, slash)
    if spec.type == "enum":
        canon = vmap.get(v, v)
        if canon not in spec.enum:
            raise ValueError(f"unmapped enum value {v[:80]!r}")
        return canon
    raise ValueError(f"unknown type {spec.type}")


def validate(table: RawTable, schema: CanonicalSchema, mapping: Mapping) -> ValidationResult:
    errors: list[str] = []
    # 1. structural checks
    for f in schema.fields:
        col = mapping.columns.get(f.name)
        if col is None:
            # a default is only a fallback for an unmapped column; blank cells in a mapped required field still fail
            if f.required and f.default is None:
                errors.append(f"required field '{f.name}' is not mapped")
        elif col not in table.header:
            errors.append(f"field '{f.name}' mapped to non-existent column '{col}'")
    # length, width and height may share one combined dimensions column; no other fields may share
    dim_cols = {mapping.columns.get(n) for n in _DIM_FIELDS}
    shared = dim_cols.pop() if len(dim_cols) == 1 else None
    mapped = [c for n, c in mapping.columns.items() if c and not (shared and n in _DIM_FIELDS)]
    mapped += [shared] if shared else []
    dupes = {c for c in mapped if mapped.count(c) > 1}
    if dupes:
        errors.append(f"columns mapped to more than one field: {sorted(dupes)}")
    for fname, vmap in mapping.value_maps.items():
        spec = next((f for f in schema.fields if f.name == fname), None)
        bad = [v for v in vmap.values() if spec and spec.enum and v not in spec.enum]
        if bad:
            errors.append(f"value map for '{fname}' targets values outside the enum: {bad}")
    if errors:
        return ValidationResult(False, errors, [])

    # 2. row-level type checks
    idx = {f.name: table.header.index(c) for f in schema.fields if (c := mapping.columns.get(f.name))}
    orders: dict[str, str | None] = {}
    for f in schema.fields:
        if f.type != "date" or f.name not in idx:
            continue
        vals = [r.values[idx[f.name]] for r in table.rows if idx[f.name] < len(r.values)]
        seen = {e for v in vals if (e := _slash_evidence(v))}
        if len(seen) == 1:
            orders[f.name] = seen.pop()
        elif any(_SLASH.fullmatch(v.strip()) for v in vals):
            errors.append(f"field '{f.name}': slash dates are ambiguous (cannot tell MM/DD from DD/MM)")
    errors.extend(_invoice_date_errors(table.context_text, mapping.control_totals))
    if errors:
        return ValidationResult(False, errors, [])
    rows: list[dict[str, Any]] = []
    for r in table.rows:
        row: dict[str, Any] = {"_file": table.source_file, "_location": r.location}
        for f in schema.fields:
            raw = r.values[idx[f.name]] if f.name in idx and idx[f.name] < len(r.values) else ""
            try:
                if shared and f.name in _DIM_FIELDS and raw.strip():
                    val = parse_dimensions(raw)[("length", "width", "height").index(f.name)]
                else:
                    val = _parse(raw, f, mapping.value_maps.get(f.name, {}), orders.get(f.name))
                    if val is not None and f.type == "decimal" and f.name.endswith("weight"):
                        val = _to_pounds(val, mapping.columns[f.name])
                if f.type == "dimensions":
                    # one cell becomes <name>_length/_width/_height; a blank optional cell gives three Nones
                    for part, d in zip(("length", "width", "height"), val or (None,) * 3, strict=True):
                        row[f"{f.name}_{part}"] = d
                else:
                    row[f.name] = val
            except (ValueError, ArithmeticError) as e:  # ArithmeticError: decimal InvalidOperation/Overflow
                errors.append(f"{r.location}: field '{f.name}': {e}")
        rows.append(row)
    if errors:
        return ValidationResult(False, errors[:20] + ([f"... {len(errors) - 20} more"] if len(errors) > 20 else []), [])

    # 3. control totals: row count and money total must reconcile
    ct = mapping.control_totals or {}
    if ct.get("line_count") is None:
        errors.append("no stated line count found; cannot verify row count")
    elif int(ct["line_count"]) != len(rows):
        errors.append(f"row count {len(rows)} != stated line count {ct['line_count']}")
    if ct.get("total_amount") is None:
        errors.append("no stated total found; cannot verify totals")
    else:
        try:
            stated = parse_money(str(ct["total_amount"]))
            computed = sum((row[schema.total_field] or Decimal(0) for row in rows), Decimal(0))
            if abs(computed - stated) > Decimal("0.005"):
                errors.append(f"sum of '{schema.total_field}' {computed} != stated total {stated}")
        except (ValueError, ArithmeticError) as e:  # unreadable stated total, or decimal Overflow/InvalidOperation
            errors.append(f"cannot reconcile the stated total: {e}")
    if schema.line_sum_fields and rows:
        agree = sum(
            1 for row in rows
            if row.get(schema.total_field) is not None and abs(
                sum((row.get(f) or Decimal(0) for f in schema.line_sum_fields), Decimal(0)) - row[schema.total_field]
            ) <= Decimal("0.005")
        )
        if agree < schema.line_sum_min_share * len(rows):
            errors.append(f"charges add up to the line total on only {agree} of {len(rows)} lines; "
                          "a charge column is probably unmapped or mis-mapped")
    # anti-hallucination: stated numbers must literally appear in the source text
    for key in ("line_count", "total_amount", "invoice_id"):
        val = ct.get(key)
        if val is not None and str(val) not in table.context_text.replace(",", ""):
            errors.append(f"control total '{key}'={val} does not appear in the document text")
    return ValidationResult(not errors, errors, rows if not errors else [])


def log_rejection(table: RawTable, mapping: Mapping, errors: list[str], log_path: Path = REJECTION_LOG) -> dict:
    entry = {
        "at": datetime.now().isoformat(timespec="seconds"),
        "file": table.source_file,
        "proposed_by": mapping.proposed_by,
        "columns": mapping.columns,
        "errors": errors,
    }
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a") as f:
        f.write(json.dumps(entry, default=str) + "\n")
    return entry


def ingest_table(table: RawTable, schema: CanonicalSchema, rejections: list[dict]) -> tuple[list[dict], Mapping]:
    """Try the LLM proposer (if a provider is configured), then the heuristic
    proposer. Return trusted rows from the first mapping that validates."""
    proposers = [propose_heuristic] if detect_provider() == "mock" else [propose_llm, propose_heuristic]
    last: Mapping | None = None
    for proposer in proposers:
        try:
            mapping = proposer(table, schema)
        except Exception as e:  # a proposer failing is itself a rejection
            rejections.append({"file": table.source_file, "proposed_by": proposer.__name__, "errors": [repr(e)]})
            continue
        last = mapping
        result = validate(table, schema, mapping)
        if result.ok:
            for row in result.rows:
                row["_invoice_id"] = mapping.control_totals.get("invoice_id")
                d = mapping.control_totals.get("invoice_date")
                row["_invoice_date"] = parse_date(str(d)).isoformat() if d else None  # validated above
            return result.rows, mapping
        rejections.append(log_rejection(table, mapping, result.errors))
    raise MappingRejected(table.source_file, rejections, last)


class MappingRejected(Exception):
    def __init__(self, file: str, rejections: list[dict], mapping: Mapping | None):
        super().__init__(f"No mapping for {file} passed validation: "
                         + "; ".join(e for r in rejections if r.get("file") == file for e in r["errors"][:3]))
        self.file = file
        self.rejections = rejections
        self.mapping = mapping


__all__ = ["FieldSpec", "CanonicalSchema", "Mapping", "validate", "ingest_table", "MappingRejected",
           "propose_heuristic", "tokenize_header", "propose_llm", "extract_control_totals", "date"]
