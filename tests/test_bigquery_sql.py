"""The storage layer promises SQL that runs on DuckDB locally and BigQuery in
production. These tests hold that promise without a cloud account: every
view must run on DuckDB, and must transpile to BigQuery Standard SQL with
sqlglot raising on anything it cannot express."""

import pytest
import sqlglot
from sqlglot.errors import ErrorLevel

from sightline.core import store


@pytest.mark.parametrize("name", sorted(store.VIEWS))
def test_view_transpiles_to_bigquery(name):
    (bq,) = sqlglot.transpile(store.VIEWS[name], read="duckdb", write="bigquery",
                              unsupported_level=ErrorLevel.RAISE)
    # and BigQuery's own parser reads it back
    sqlglot.parse_one(bq, read="bigquery", error_level=ErrorLevel.RAISE)


@pytest.mark.parametrize("name", sorted(store.TABLES))
def test_table_ddl_maps_to_bigquery_types(name):
    ddl = f"CREATE TABLE {name} ({store.TABLES[name]})"
    (bq,) = sqlglot.transpile(ddl, read="duckdb", write="bigquery", unsupported_level=ErrorLevel.RAISE)
    assert "VARCHAR" not in bq and "DOUBLE" not in bq.replace("FLOAT64", "")


def test_every_view_runs_on_duckdb():
    con = store.connect()
    for name in store.VIEWS:
        con.execute(f"SELECT * FROM {name}").fetchall()
    con.close()


def test_export_sql_prefixes_every_table_and_parses_as_bigquery():
    sql = store.export_sql("bigquery", "my-project.sightline")
    stmts = [s for s in sql.split(";") if s.strip() and "CREATE" in s]
    assert len(stmts) == len(store.TABLES) + len(store.VIEWS)
    for s in stmts:
        sqlglot.parse_one(s, read="bigquery", error_level=ErrorLevel.RAISE)
    assert "`my-project.sightline.pay_decisions`" in sql and " FROM findings" not in sql
