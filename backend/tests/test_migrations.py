from alembic.command import upgrade
from alembic.config import Config
from alembic.script import ScriptDirectory
from _pytest.capture import CaptureFixture

from app.core.config import BACKEND_DIR

EXPECTED_TABLES = [
    "organizations",
    "parts",
    "part_aliases",
    "users",
    "inventory_imports",
    "inventory_import_rows",
    "notifications",
    "part_requests",
    "verification_logs",
    "inventory",
    "supplier_offers",
    "reservations",
    "transactions",
]


def test_alembic_single_head_and_no_hardcoded_url() -> None:
    ini_path = BACKEND_DIR / "alembic.ini"
    assert ini_path.exists()
    ini_text = ini_path.read_text(encoding="utf-8")
    assert "driver://user:pass" not in ini_text

    cfg = Config(str(ini_path))
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    assert len(heads) == 1


def test_alembic_offline_sql_contains_all_12_tables(capsys: CaptureFixture[str]) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    upgrade(cfg, "head", sql=True)
    sql_output = capsys.readouterr().out

    assert "CREATE EXTENSION IF NOT EXISTS pgcrypto;" in sql_output
    assert "CREATE EXTENSION IF NOT EXISTS postgis;" in sql_output
    assert "CREATE EXTENSION IF NOT EXISTS pg_trgm;" in sql_output
    for table in EXPECTED_TABLES:
        assert f"CREATE TABLE {table}" in sql_output
