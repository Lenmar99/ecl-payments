from db.store import SPEC_TABLES, connect, migrate, table_columns


def test_migrations_create_every_spec_table() -> None:
    con = connect(":memory:")
    applied = migrate(con)
    assert applied == [
        "0001_init",
        "0002_capital_staging",
        "0003_merchant_liability",
        "0004_overlays",
        "0005_history_and_reconciliation",
        "0006_stress_and_monitoring",
        "0007_roles_and_audit_chain",
        "0008_parameter_requests",
        "0009_us_gaap",
    ]
    for table in (*SPEC_TABLES, "write_offs", "data_snapshots", "run_results_us_gaap"):
        assert table_columns(con, table), f"missing table {table}"


def test_migrations_are_idempotent() -> None:
    con = connect(":memory:")
    migrate(con)
    assert migrate(con) == []


def test_money_columns_are_integer_cents() -> None:
    con = connect(":memory:")
    migrate(con)
    rows = con.execute(
        "SELECT table_name, column_name, data_type FROM information_schema.columns "
        "WHERE column_name LIKE '%\\_cents' ESCAPE '\\'"
    ).fetchall()
    assert rows
    assert {r[2] for r in rows} == {"BIGINT"}, rows
