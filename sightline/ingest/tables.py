"""Format readers: CSV / XLSX / PDF -> RawTable.

These know about file *formats*, never about a particular sender's layout.
Which column means what is decided later by the mapping layer.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from decimal import Decimal
from itertools import islice
from pathlib import Path


@dataclass
class RawRow:
    location: str          # "row 7", "Detail!R12", "page 2, row 5"
    values: list[str]


@dataclass
class RawTable:
    source_file: str
    header: list[str]
    rows: list[RawRow]
    context_text: str = ""  # text around the table (summary blocks, comments)
    pages: dict[int, str] = field(default_factory=dict)  # for PDFs: page -> text

    def sample(self, n: int = 5) -> list[list[str]]:
        return [r.values for r in self.rows[:n]]


def _clean(v) -> str:
    if v is None:
        return ""
    return str(v).replace("\n", " ").strip()


_DELIMS = ",;\t|"
_SNIFF_LINES = 20


def _is_numeric(s: str) -> bool:
    try:
        float(s.replace(",", ""))
    except ValueError:
        return False
    return True


_DATE_RE = re.compile(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{4}")


def _is_date(s: str) -> bool:
    return len(s) <= 10 and _DATE_RE.fullmatch(s) is not None


def find_header_row(rows: list[list[str]]) -> int | None:
    """Index of the first row with >=3 non-empty labels (not numbers or dates)."""
    for i, r in enumerate(rows):
        labels = [c for c in (_clean(x) for x in r) if c and not _is_numeric(c) and not _is_date(c)]
        if len(labels) >= 3:
            return i
    return None


def _sniff_delimiter(text: str) -> str:
    """Pick the delimiter giving the most consistent multi-field rows (quote-aware)."""
    sample = list(islice(io.StringIO(text, newline=""), _SNIFF_LINES))
    best, best_score = ",", (0, 0)
    for d in _DELIMS:
        try:
            counts = [len(r) for r in csv.reader(sample, delimiter=d) if r]
        except csv.Error:
            continue
        multi = [n for n in counts if n >= 2]
        if not multi:
            continue
        modal = max(set(multi), key=lambda n: (multi.count(n), n))
        score = (multi.count(modal), modal)
        if score > best_score:
            best, best_score = d, score
    return best


def read_csv(path: Path) -> RawTable:
    text = path.read_text(errors="replace")
    if not text.strip():
        return RawTable(path.name, [], [], "")
    # (physical start line, cells, is_comment) for every non-blank record
    recs: list[tuple[int, list[str], bool]] = []
    # StringIO(newline="") ends lines only at \n, \r\n or \r; str.splitlines also breaks on
    # U+2028, U+0085, form feed etc., which csv treats as ordinary cell characters.
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=_sniff_delimiter(text), strict=True)
    prev = 0
    try:
        for rec in reader:
            start, prev = prev + 1, reader.line_num
            cells = [_clean(c) for c in rec]
            if not any(cells):
                continue
            recs.append((start, cells, cells[0].startswith("#")))
    except csv.Error as e:
        # Never return a partial table: silently dropped rows understate totals.
        raise ValueError(
            f"{path.name!r}: CSV parsing stopped at the record starting on line {prev + 1} ({e}); "
            "later rows were not read. Fix or re-export the file."
        ) from e
    plain = [i for i, r in enumerate(recs) if not r[2]]
    h = find_header_row([recs[i][1] for i in plain])
    if h is None:
        h = 0 if plain else None
    # '#' rows are comments only before the header or when they are a single cell;
    # a multi-cell '#...' row after the header is data and must not be dropped.
    hdr_at = plain[h] if h is not None else len(recs)
    context: list[str] = []
    header: list[str] = []
    rows: list[RawRow] = []
    seen = -1  # index among non-comment records
    for i, (start, cells, hashed) in enumerate(recs):
        if hashed and (i < hdr_at or sum(1 for c in cells if c) == 1):
            context.append(",".join(c for c in cells if c).lstrip("# ").strip())
            continue
        seen += 1
        if seen == h:
            header = cells
        elif h is None or seen < h:
            context.append(",".join(c for c in cells if c))
        else:
            rows.append(RawRow(f"row {start}", cells))
    tot, footer = split_footer([r.values for r in rows])
    if tot is not None:
        rows = rows[:tot]
        context.extend(footer)
    return RawTable(path.name, header, rows, "\n".join(context))


_LABELS = {
    "grand total": "final", "invoice total": "final", "total due": "final",
    "total": "plain", "totals": "plain",
    "subtotal": "sub", "sub total": "sub", "sub-total": "sub",
    "total shipments": "count", "total count": "count",
}
_PRIORITY = {"plain": 1, "final": 2}  # which money row is the control total; subtotals never are


def _label_kind(label: str) -> str | None:
    """final / plain / sub / count for a footer label, None for anything else (a service name, an id)."""
    if len(label) > 40:
        return None
    return _LABELS.get(" ".join(label.lower().rstrip(": ").split()))


_NOTE_RE = re.compile(
    r"\([^()]{0,40}\)"  # "(2 lines)"
    r"|[0-9]{1,6}\s{0,3}(?:lines?|shipments?|packages?|pkgs?|pieces?|pcs|items?)"  # bare count: "42 lines"
    , re.IGNORECASE)
_COUNT_NOTE = re.compile(r"\(?\s*([0-9]{1,6})\s{0,3}(?:lines?|shipments?|packages?|pkgs?|pieces?|pcs|items?)\s*\)?", re.I)
_PAREN_INT = re.compile(r"\(\s*[0-9]{1,6}\s*\)")  # "(2)" is a note such as a line count, not minus two dollars


def _amount_cell(c: str, count: bool = False) -> Decimal | None:
    """An amount cell of a footer row; a count must be a non-negative whole number."""
    if _PAREN_INT.fullmatch(c):
        return None
    d = _money_cell(c)
    if d is not None and count and (d < 0 or d != d.to_integral_value()):
        return None
    return d


def _money_cell(c: str) -> Decimal | None:
    from sightline.ingest.mapping import parse_money  # lazy: mapping imports this module

    try:
        return parse_money(c)
    except ValueError:
        return None


def _fmt_count(d: Decimal) -> str:
    return str(int(d)) if d == d.to_integral_value() else str(d)


def split_footer(rows: list[list[str]]) -> tuple[int | None, list[str]]:
    """Shared CSV/XLSX footer rule. A footer row has a total label first, at least one amount (parse_money:
    plain, (negative), trailing minus...) and no other cells except further amounts or parenthetical notes
    such as "(2 lines)"; any other text (a service name, an id) is identity data and makes it a line.
    The footer is the contiguous block of such rows (stacked totals) followed only by single-cell notes.
    Returns (index of the first footer row or None, context lines for the footer rows and the notes)."""
    cells = [[c for c in r if c] for r in rows]

    def footer_row(k: int) -> bool:
        c = cells[k]
        return (
            len(c) >= 2
            and (kind := _label_kind(c[0])) is not None
            and any(_amount_cell(x, kind == "count") is not None for x in c[1:])
            and all(_amount_cell(x, kind == "count") is not None or _NOTE_RE.fullmatch(x) for x in c[1:])
        )

    last = next((k for k in range(len(rows) - 1, -1, -1)
                 if footer_row(k) and all(len(n) <= 1 for n in cells[k + 1:])), None)
    if last is None:
        return None, []
    first = last
    while first > 0 and footer_row(first - 1):
        first -= 1
    lines: list[str] = []
    best: tuple[int, Decimal] | None = None  # (label priority, amount) of the money row that is the control total
    for k in range(first, last + 1):
        kind = _label_kind(cells[k][0])
        amount = [d for x in cells[k][1:] if (d := _amount_cell(x, kind == "count")) is not None][-1]
        if kind == "count":  # a count, not money: never present it as the invoice total
            lines.append(f"{' '.join(cells[k][0].rstrip(': ').split())}: {_fmt_count(amount)}")
        elif kind != "sub" and (best is None or _PRIORITY[kind] >= best[0]):
            best = (_PRIORITY[kind], amount)  # grand/invoice/due beat a plain total; a later tie wins
    counts = {int(m.group(1)) for k in range(first, last + 1) for x in cells[k][1:] if (m := _COUNT_NOTE.fullmatch(x))}
    if len(counts) == 1 and not any(ln.lower().startswith(("total shipments", "total count")) for ln in lines):
        lines.append(f"Line Count: {counts.pop()}")  # "42 lines" beside the total is the stated line count
    if best is not None:
        lines.append(f"Total: {best[1]:,.2f}")
    return first, lines + [n[0] for n in cells[last + 1:] if n]


def read_xlsx(path: Path) -> RawTable:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    sheets = {ws.title: [list(r) for r in ws.iter_rows(values_only=True)] for ws in wb.worksheets}
    data_name = max(sheets, key=lambda k: len(sheets[k]))
    context_parts = []
    for name, grid in sheets.items():
        if name == data_name:
            continue
        for r in grid:
            cells = [_clean(c) for c in r if _clean(c)]
            if cells:
                context_parts.append(f"[{name}] " + ": ".join(cells))
    grid = sheets[data_name]
    header_idx = find_header_row([[_clean(c) for c in r] for r in grid])
    if header_idx is None:
        raise ValueError(f"{path.name!r}: no header row found on sheet {data_name!r}")
    for r in grid[:header_idx]:
        cells = [_clean(c) for c in r if _clean(c)]
        if cells:
            context_parts.append(": ".join(cells))
    header = [_clean(c) for c in grid[header_idx]]
    body = [
        (i, r) for i, r in enumerate(grid[header_idx + 1:], start=header_idx + 1)
        if any(_clean(c) for c in r)
    ]
    tot, footer = split_footer([[_clean(c) for c in r] for _, r in body])
    if tot is not None:
        body = body[:tot]
    rows = [RawRow(f"{data_name}!R{i + 1}", [_clean(c) for c in r][: len(header)]) for i, r in body]
    context_parts.extend(footer)
    return RawTable(path.name, header, rows, "\n".join(context_parts))


def read_pdf_table(path: Path) -> RawTable:
    import pdfplumber

    header: list[str] | None = None
    rows: list[RawRow] = []
    pages: dict[int, str] = {}
    with pdfplumber.open(path) as pdf:
        for pno, page in enumerate(pdf.pages, start=1):
            pages[pno] = page.extract_text() or ""
            for table in page.extract_tables():
                for rno, rec in enumerate(table, start=1):
                    vals = [_clean(c) for c in rec]
                    if header is None:
                        header = vals
                        continue
                    if vals == header or not any(vals):
                        continue
                    rows.append(RawRow(f"page {pno}, row {rno}", vals))
    # context = page-1 text above the table, plus any "total" lines at the end
    first = pages.get(1, "").splitlines()
    head0 = (header or [""])[0]
    cut = next((i for i, ln in enumerate(first) if head0 and ln.startswith(head0)), len(first))
    tail = [ln for ln in pages.get(max(pages) if pages else 1, "").splitlines()[-5:] if "total" in ln.lower()]
    context = "\n".join(first[:cut] + tail)
    return RawTable(path.name, header or [], rows, context, pages)


def read_any(path: Path) -> RawTable:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return read_csv(path)
    if suffix in (".xlsx", ".xlsm"):
        return read_xlsx(path)
    if suffix == ".pdf":
        return read_pdf_table(path)
    raise ValueError(f"Unsupported file type: {path.name!r}")
