import json
from pathlib import Path

import pytest

from atlas.adapters.uu import document_from_json

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture
def uu_sv():
    return document_from_json(load_fixture("uu_1MA013_sv.json"), "sv")


@pytest.fixture
def uu_en():
    return document_from_json(load_fixture("uu_1MA013_en.json"), "en")


@pytest.fixture
def uu_2007():
    return document_from_json(load_fixture("uu_1MA013_sv2007.json"), "sv")
