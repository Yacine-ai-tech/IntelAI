"""GraphQL KPI endpoint: sign-in required, role scoping applied, read only."""
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from src.api.server import app
from src.core.jwt_auth import TokenData, get_current_user

URL = "/api/v1/graphql"


@pytest.fixture()
def client(monkeypatch):
    from src.services import pg_store

    calls = []

    def metrics(**kwargs):
        calls.append(kwargs)
        return pd.DataFrame([{"period": "2027-01", "category": "People", "metric": "headcount",
                              "value": 12.0, "segment": None, "unit": "people"}])

    monkeypatch.setattr(pg_store, "get_available_categories", lambda: ["Finance", "People"])
    monkeypatch.setattr(pg_store, "get_kpi_metrics", metrics)
    monkeypatch.setitem(__import__("src.core.jwt_auth", fromlist=["x"]).ROLE_DEFINITIONS,
                        "hr_only", {"data_access": ["People"], "pages": ["hr"]})
    app.dependency_overrides[get_current_user] = lambda: TokenData(
        user_id="1", username="u", role="hr_only")
    yield TestClient(app), calls
    app.dependency_overrides.clear()


def ask(client, query):
    return client.post(URL, json={"query": query})


def test_sign_in_is_required():
    assert TestClient(app).post(URL, json={"query": "{ categories }"}).status_code in (401, 403)


def test_a_role_only_sees_its_own_categories(client):
    http, calls = client
    assert ask(http, "{ categories }").json()["data"] == {"categories": ["People"]}
    assert ask(http, '{ kpis(category: "Finance") { metric } }').json()["data"] == {"kpis": []}
    assert calls == []
    body = ask(http, "{ kpis(limit: 100000) { metric value } }").json()
    assert body["data"]["kpis"] == [{"metric": "headcount", "value": 12.0}]
    assert calls[0]["categories"] == ["People"] and calls[0]["limit"] == 500


def test_there_are_no_mutations(client):
    http, _ = client
    assert ask(http, "mutation { kpis { metric } }").json().get("errors")
