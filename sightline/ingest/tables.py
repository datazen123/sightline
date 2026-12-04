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
    return RawTable(path.name, header, rows, "\n".join(context))


_TOTAL_RE = re.compile(r"(grand\s+)?total:?", re.I)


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
    footer: list[str] = []

    def _numbers(r):
        return [c for c in r if isinstance(c, (int, float, Decimal)) and not isinstance(c, bool)]

    def _is_footer(k: int) -> bool:
        cells = [_clean(c) for c in body[k][1] if _clean(c)]
        return (
            _TOTAL_RE.fullmatch(cells[0]) is not None
            and bool(_numbers(body[k][1]))
            and all(sum(1 for c in r if _clean(c)) == 1 for _, r in body[k + 1:])
        )

    tot = next((k for k in range(len(body) - 1, -1, -1) if _is_footer(k)), None)
    if tot is not None:
        amount = Decimal(str(_numbers(body[tot][1])[-1]))
        footer = [f"Total: {amount:,.2f}"]
        footer += [": ".join(_clean(c) for c in r if _clean(c)) for _, r in body[tot + 1:]]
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
