import pytest
from fastapi.testclient import TestClient

from api.main import app

ORDER_BODY = (
    b'{"code": "AAPL", "price": 100, "quantity": 1,'
    b' "order_type": "limit", "direction": "Buy"}'
)


@pytest.fixture
def client() -> TestClient:
    return TestClient(app, base_url="http://localhost:8000")


@pytest.mark.parametrize(
    "origin",
    ["https://evil.example", "null", "", "http://localhost:5173.evil.example"],
)
@pytest.mark.parametrize(
    "path", ["/api/orders", "/api/orders/oco", "/api/orders/stop-limit"]
)
def test_order_from_another_site_is_refused(
    client: TestClient, path: str, origin: str
) -> None:
    response = client.post(
        path, content=ORDER_BODY, headers={"Origin": origin}
    )

    assert response.status_code == 403


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_every_state_changing_method_is_covered(
    client: TestClient, method: str
) -> None:
    response = client.request(
        method, "/health", headers={"Origin": "https://evil.example"}
    )

    assert response.status_code == 403


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Origin": "http://localhost:5173"},
        {"Origin": "http://127.0.0.1:5173"},
        {"Origin": "http://localhost:8000"},
    ],
)
def test_local_requests_reach_the_router(
    client: TestClient, headers: dict
) -> None:
    response = client.post("/health", headers=headers)

    assert response.status_code == 405


def test_preflight_of_the_ui_is_accepted(client: TestClient) -> None:
    response = client.options(
        "/api/orders",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    assert response.status_code == 200
    assert (
        response.headers["access-control-allow-origin"]
        == "http://localhost:5173"
    )


@pytest.mark.parametrize(
    "host, expected",
    [
        ("localhost:8000", 200),
        ("127.0.0.1:8000", 200),
        ("evil.example:8000", 400),
        ("localhost.evil.example", 400),
    ],
)
def test_only_local_hosts_are_served(
    client: TestClient, host: str, expected: int
) -> None:
    assert (
        client.get("/health", headers={"Host": host}).status_code == expected
    )


def test_a_second_foreign_origin_is_not_ignored(client: TestClient) -> None:
    response = client.post(
        "/health",
        headers=[
            ("Origin", "http://localhost:5173"),
            ("Origin", "https://evil.example"),
        ],
    )

    assert response.status_code == 403
