"""One demo warehouse, built once and shared by every test that only reads."""

from __future__ import annotations

import pytest

from claims_pipeline import demo, warehouse


@pytest.fixture(scope="session")
def ws(tmp_path_factory):
    workspace = demo.generate(tmp_path_factory.mktemp("demo"))
    warehouse.build(workspace, log=lambda _: None)
    return workspace


@pytest.fixture
def con(ws):
    with warehouse.connect(ws, read_only=True) as connection:
        yield connection
