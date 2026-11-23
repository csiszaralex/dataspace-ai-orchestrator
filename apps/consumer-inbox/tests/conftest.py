import pytest
from fastapi.testclient import TestClient

from consumer_inbox.main import create_app


@pytest.fixture
def client() -> TestClient:
    """Minden teszt friss appot (és üres tárolót) kap."""
    return TestClient(create_app())
