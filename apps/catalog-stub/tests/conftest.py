import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

FIXTURES = Path(__file__).parent / "fixtures"
os.environ.setdefault("STUB_SEED_FILE", str(FIXTURES / "mini_seed.json"))
os.environ.setdefault("STUB_BASE_URL", "http://localhost:8200/v1")

from catalog_stub import main  # noqa: E402
from catalog_stub.store import Store  # noqa: E402


@pytest.fixture
def store() -> Store:
    return Store(FIXTURES / "mini_seed.json")


@pytest.fixture
def client() -> TestClient:
    main.store.reset()
    return TestClient(main.app)
