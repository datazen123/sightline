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
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from agents.llm import call_structured, detect_provider
from sightline.ingest.tables import RawTable

REJECTION_LOG = Path(__file__).resolve().parents[2] / "runs" / "rejected_mappings.jsonl"


@dataclass
class FieldSpec:
    name: str
    type: str  # str | int | decimal | date | enum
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
    value_maps: dict[str, dict[str, str]] = {}
    for f in schema.fields:
        if f.type != "enum" or not columns.get(f.name):
            continue
        idx = table.header.index(columns[f.name])
        vm = {}
        for raw in {r.values[idx] for r in table.rows if idx < len(r.values)}:
            for canon, syns in f.enum_synonyms.items():
                if _norm(raw) in {_norm(canon), *(_norm(s) for s in syns)}:
                    vm[raw] = canon
        value_maps[f.name] = vm
    return Mapping(columns, value_maps, extract_control_totals(table.context_text), "heuristic")


_DIRECTION = {"to": "to", "dest": "to", "destination": "to", "from": "from", "orig": "from", "origin": "from"}
_MONEY_SHAPE = re.compile(r"\d\.\d{2}(?!\d)")


def _tokens(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", s.lower())


def _direction(words: list[str]) -> set[str]:
    return {_DIRECTION[w] for w in words if w in _DIRECTION}


def _abbreviates(header: str, spec: FieldSpec) -> bool:
    """A header word (3+ letters) is an in-order shortening of a canonical field-name token."""
    return any(len(h) >= 3 and h[0] == f[0] and len(h) <= len(f) and re.fullmatch(".*".join(h) + ".*", f)
               for h in _tokens(header) for f in _tokens(spec.name))


def _enum_map(spec: FieldSpec, values: list[str]) -> dict[str, str] | None:
    """raw -> canonical for every distinct value, or None if any value fits no canonical one."""
    canon = {**{c: [] for c in spec.enum}, **spec.enum_synonyms}
    vm = {raw: c for raw in set(values) for c, syns in canon.items() if _norm(raw) in {_norm(c), *map(_norm, syns)}}
    return vm if len(vm) == len(set(values)) else None


def _decimals(values: list[str]) -> list[Decimal] | None:
    try:
        return [parse_money(v) for v in values]
    except ValueError:
        return None


def _fits(spec: FieldSpec, header: str, values: list[str]) -> bool:
    """Do the column's values look like this field? Header words only break ties (direction, abbreviation)."""
    v = [x.strip() for x in values if x.strip()]
    toks = set(_tokens(spec.name))
    if not v:
        return False
    if spec.type == "date":
        if not all(_abbreviates(header, FieldSpec(t, "str")) for t in toks):
            return False
        try:
            return all(datetime.strptime(x, "%Y-%m-%d") for x in v)
        except ValueError:
            return False
    if spec.type == "enum":
        return _enum_map(spec, v) is not None
    if "zip" in toks:
        return all(re.fullmatch(r"\d{5}", x) for x in v) and _direction(_tokens(header)) == _direction(list(toks))
    if "zone" in toks:
        return _abbreviates(header, spec) and all(re.fullmatch(r"\d", x) and 2 <= int(x) <= 8 for x in v)
    if "tracking" in toks:
        return all(re.fullmatch(r"[A-Za-z0-9]{2,}", x) and re.search(r"\d", x)
                   and (re.search(r"[A-Za-z]", x) or len(x) >= 10) for x in v)
    # no content signal for this field: header abbreviation of the canonical token plus a parseable type
    ok = {"decimal": lambda: _decimals(v) is not None, "int": lambda: all(x.isdigit() for x in v)}.get(spec.type, lambda: True)
    return _abbreviates(header, spec) and ok()


def propose_by_content(table: RawTable, schema: CanonicalSchema) -> Mapping:
    """Offline proposer for unseen headers: run the heuristic, then fill still-unmapped required fields
    from what the column values look like. Two equally good columns for a field means no guess;
    ``validate`` stays the gate. Fee roles (fuel, residential, ...) need header-token evidence plus
    parseable values; value shape alone never maps one."""
    base = propose_heuristic(table, schema)
    columns, value_maps = dict(base.columns), {k: dict(v) for k, v in base.value_maps.items()}
    data: dict[str, list[str]] = {}
    for i, h in enumerate(table.header):  # mappings are keyed by header name; first duplicate wins, as in header.index
        data.setdefault(h, [r.values[i] if i < len(r.values) else "" for r in table.rows])
    used = lambda: {c for c in columns.values() if c}  # noqa: E731
    money = lambda h: (d := [x.strip() for x in data[h] if x.strip()]) and all(  # noqa: E731
        _MONEY_SHAPE.search(x) for x in d) and _decimals(d) is not None
    missing = [f for f in schema.fields if f.required and f.default is None and not columns.get(f.name)]
    if len(table.rows) < 2:  # one row is too little evidence to infer a column's role from its values
        missing = []
    weights = {"actual": None, "billed": None}
    for f in missing:
        t = set(_tokens(f.name))
        if "weight" in t and f.type == "decimal" and t & weights.keys():
            weights[(t & weights.keys()).pop()] = f.name
    for f in [*(f for f in missing if f.name != schema.total_field and f.name not in weights.values()),
              *(f for f in missing if f.name == schema.total_field)]:
        cands = [h for h in data if h not in used()]
        if f.name == schema.total_field:
            cands = [h for h in cands if money(h)]
            charges = [h for g in schema.fields if g.type == "decimal" and g.name != f.name
                       and (h := columns.get(g.name)) and money(h)]
            if len(cands) > 1 and charges:
                rows = list(zip(*(data[c] for c in charges), strict=True))
                cands = [h for h in cands if sum(
                    1 for x, r in zip(data[h], rows, strict=True)
                    if (a := _decimals([x, *r])) and a[0] == sum(a[1:], Decimal(0))) >= 0.95 * len(rows)]
        else:
            cands = [h for h in cands if _fits(f, h, data[h])]
            if len(cands) > 1:
                cands = [h for h in cands if _abbreviates(h, f)]
        if len(cands) == 1:
            columns[f.name] = cands[0]
            if f.type == "enum":
                value_maps[f.name] = _enum_map(f, [x.strip() for x in data[cands[0]] if x.strip()]) or {}
    # billed weight is never below actual weight: accept only a single column pair that satisfies it
    act, bil = weights["actual"], weights["billed"]
    if act or bil:
        # weight evidence must be in the header (weight, wt, wgt, lb, lbs, kg); value shape alone is not enough
        free = [h for h in data if h not in used() and any(
            t in {"wt", "lb", "lbs", "kg"} or _abbreviates(t, FieldSpec("weight", "str")) for t in _tokens(h))]
        pre_a, pre_b = columns.get("actual_weight"), columns.get("billed_weight")

        def numeric(h):  # per-row Decimal (None for blank cells); None if no cell or any non-blank cell fails to parse
            cells = [x.strip() for x in data[h]]
            parsed = _decimals([x for x in cells if x])
            if not parsed:
                return None
            it = iter(parsed)
            return [next(it) if x else None for x in cells]

        # a header-mapped weight column stays in play so any pair is checked against it
        nums = {h: d for h in [*free, *(c for c in (pre_a, pre_b) if c in data)] if (d := numeric(h)) is not None}
        # a column that is numeric-looking ("10 lb") or only partly parseable ("n/a") might be the real one: refuse to guess
        part = lambda h: any(_decimals([x]) is not None for x in data[h] if x.strip())  # noqa: E731
        unparsed = any(part(h) or (any(x.strip() for x in data[h])
                                   and all(re.match(r"[\s$(+\-−]*\d", x) for x in data[h] if x.strip()))
                       for h in free if h not in nums)
        pairs = [] if unparsed else [
            (x, y) for x in nums for y in nums if x != y and nums[x] != nums[y]
            and all(b >= a for a, b in zip(nums[x], nums[y], strict=True) if a is not None and b is not None)
            and (not pre_a or x == pre_a) and (not pre_b or y == pre_b)]
        if len(pairs) == 1:
            known = {f.name for f in schema.fields}
            for name, col in (("actual_weight", pairs[0][0]), ("billed_weight", pairs[0][1])):
                name = {"actual_weight": act, "billed_weight": bil}[name] or name
                if name in known:
                    columns[name] = columns.get(name) or col
    return Mapping(columns, value_maps, base.control_totals, "content")


_MONEY = r"\$?\s*([0-9][0-9,]*\.[0-9]{2})"


def extract_control_totals(text: str) -> dict[str, Any]:
    """Pull stated control totals out of free text. Returns only numbers that
    literally appear in the text."""
    out: dict[str, Any] = {"line_count": None, "total_amount": None, "invoice_id": None, "invoice_date": None}
    m = re.search(r"(?:line count|shipment lines|lines)\s*[:=,]?\s*(\d+)", text, re.I)
    if m:
        out["line_count"] = int(m.group(1))
    m = re.search(r"(?:invoice total|amount due|total due|total)\s*[:=,]?\s*" + _MONEY, text, re.I)
    if m:
        out["total_amount"] = m.group(1).replace(",", "")
    m = re.search(r"invoice\s*(?:no\.?|number|#)\s*[:=,]?\s*([A-Z0-9][A-Z0-9-]{3,})", text, re.I)
    if m:
        out["invoice_id"] = m.group(1)
    m = re.search(r"invoice date\s*[:=,]?\s*(\d{4}-\d{2}-\d{2})", text, re.I)
    if m:
        out["invoice_date"] = m.group(1)
    return out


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
_CREDIT_SUFFIX = re.compile(r"\s*(CR|CREDIT)\.?$", re.IGNORECASE)


def parse_money(raw: str) -> Decimal:
    """Parse an amount the way billing exports actually write it.

    Credits and adjustments are negative money, and exports spell that several
    ways: ``-12.50``, ``($12.50)``, ``12.50-``, ``12.50 CR``, ``-$12.50``,
    ``$-12.50`` or a Unicode minus. All of them come back negative. Anything
    that still isn't a number raises, so the row is rejected rather than
    silently dropped; a dropped credit line would make the computed total
    disagree with the stated invoice total, which the reconciliation catches.
    """
    v = raw.strip().replace("−", "-").replace(",", "").replace("$", "").replace(" ", "")
    neg = False
    if v.startswith("(") and v.endswith(")"):
        neg, v = True, v[1:-1]
    m = _CREDIT_SUFFIX.search(v)
    if m:
        neg, v = True, v[: m.start()]
    if v.endswith("-") and not v.startswith("-"):
        neg, v = True, v[:-1]
    try:
        d = Decimal(v)
    except InvalidOperation as e:
        raise ValueError(f"not a number: {raw!r}") from e
    if not d.is_finite():
        raise ValueError(f"not a number: {raw!r}")
    return -abs(d) if neg else d


def _parse(value: str, spec: FieldSpec, vmap: dict[str, str]) -> Any:
    v = value.strip()
    if v == "":
        if spec.required and spec.default is None:
            raise ValueError("empty")
        return spec.default
    if spec.type == "str":
        return v
    if spec.type == "int":
        return int(v.replace(",", ""))
    if spec.type == "decimal":
        return parse_money(v)
    if spec.type == "date":
        for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d-%b-%Y"):
            try:
                return datetime.strptime(v, fmt).date()
            except ValueError:
                pass
        raise ValueError(f"not a date: {v!r}")
    if spec.type == "enum":
        canon = vmap.get(v, v)
        if canon not in spec.enum:
            raise ValueError(f"unmapped enum value {v!r}")
        return canon
    raise ValueError(f"unknown type {spec.type}")


def validate(table: RawTable, schema: CanonicalSchema, mapping: Mapping) -> ValidationResult:
    errors: list[str] = []
    # 1. structural checks
    for f in schema.fields:
        col = mapping.columns.get(f.name)
        if col is None:
            if f.required and f.default is None:
                errors.append(f"required field '{f.name}' is not mapped")
        elif col not in table.header:
            errors.append(f"field '{f.name}' mapped to non-existent column '{col}'")
    mapped = [c for c in mapping.columns.values() if c]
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
    rows: list[dict[str, Any]] = []
    for r in table.rows:
        row: dict[str, Any] = {"_file": table.source_file, "_location": r.location}
        for f in schema.fields:
            raw = r.values[idx[f.name]] if f.name in idx and idx[f.name] < len(r.values) else ""
            try:
                row[f.name] = _parse(raw, f, mapping.value_maps.get(f.name, {}))
            except ValueError as e:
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
        stated = parse_money(str(ct["total_amount"]))
        computed = sum((row[schema.total_field] or Decimal(0) for row in rows), Decimal(0))
        if abs(computed - stated) > Decimal("0.005"):
            errors.append(f"sum of '{schema.total_field}' {computed} != stated total {stated}")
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
    offline = [propose_heuristic, propose_by_content]
    proposers = offline if detect_provider() == "mock" else [propose_llm, *offline]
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
                row["_invoice_date"] = mapping.control_totals.get("invoice_date")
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
           "propose_heuristic", "propose_by_content", "propose_llm", "extract_control_totals", "date"]
