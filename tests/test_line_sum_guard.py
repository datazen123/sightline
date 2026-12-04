"""A mapping that leaves a fee column unmapped makes most lines 'not add up'. That must be rejected,
not turned into dozens of false line_total_mismatch findings."""

from sightline.ingest.mapping import CanonicalSchema, FieldSpec, Mapping, validate
from sightline.ingest.tables import RawRow, RawTable

SCHEMA = CanonicalSchema(
    name="t", total_field="total",
    fields=[FieldSpec("id", "str"), FieldSpec("a", "decimal"),
            FieldSpec("b", "decimal", required=False, default=0), FieldSpec("total", "decimal")],
    line_sum_fields=["a", "b"],
)


def _table(rows):
    return RawTable("t.csv", ["ID", "A", "B", "Total"],
                    [RawRow(f"row {i}", r) for i, r in enumerate(rows, 2)],
                    f"Line Count: {len(rows)}\nTotal: {sum(float(r[3]) for r in rows):.2f}")


ROWS = [["x1", "5.00", "1.00", "6.00"], ["x2", "5.00", "1.00", "6.00"], ["x3", "5.00", "1.00", "6.00"],
        ["x4", "5.00", "1.00", "6.00"], ["x5", "5.00", "1.00", "9.00"]]


def test_one_bad_line_in_five_is_a_finding_not_a_rejection():
    m = Mapping({"id": "ID", "a": "A", "b": "B", "total": "Total"}, {}, {"line_count": 5, "total_amount": "33.00"}, "t")
    assert validate(_table(ROWS), SCHEMA, m).ok


def test_unmapped_fee_column_rejects_the_mapping():
    m = Mapping({"id": "ID", "a": "A", "b": None, "total": "Total"}, {}, {"line_count": 5, "total_amount": "33.00"}, "t")
    res = validate(_table(ROWS), SCHEMA, m)
    assert not res.ok
    assert any("add up" in e for e in res.errors)
