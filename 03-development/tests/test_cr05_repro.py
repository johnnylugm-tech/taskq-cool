"""CR-05 repro: a valid long name did not fit PostgreSQL's unique index.

this suite has no PostgreSQL, so the DDL is checked as generated offline.
"""

import contextlib
import io
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


def _name_index(monkeypatch, url):
    monkeypatch.setenv("TASKQ_DB_URL", url)
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        command.upgrade(
            Config(str(ALEMBIC_INI), output_buffer=buffer), "v1:v2", sql=True
        )
    return [line for line in buffer.getvalue().splitlines() if "ix_tasks_name" in line]


@pytest.mark.parametrize(
    ("url", "indexed"),
    [
        (
            "postgresql+pg8000://u:p@localhost/x",
            r"sha256(decode(replace(name, '\', '\\'), 'escape'))",
        ),
        ("sqlite:///x.db", "name"),
    ],
)
def test_cr05_unique_index_fits_every_valid_name(monkeypatch, url, indexed):
    assert _name_index(monkeypatch, url) == [
        f"CREATE UNIQUE INDEX ix_tasks_name ON tasks ({indexed});"
    ]
