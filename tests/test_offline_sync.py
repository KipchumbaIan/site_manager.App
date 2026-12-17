def test_offline_client_origin_can_access_api_preflight(client):
    response = client.options(
        "/api/auth/me",
        headers={
            "Origin": "https://localhost",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "https://localhost"


def test_offline_client_origin_can_read_authenticated_api(client, admin):
    response = client.get(
        "/api/sites",
        headers={**admin, "Origin": "https://localhost"},
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "https://localhost"


def test_idempotency_key_prevents_duplicate_expenses(client, admin):
    headers = {**admin, "Idempotency-Key": "cd81ba9e-f428-4e16-a134-40fdfbb90e31"}
    body = {
        "site_id": 1,
        "expense_date": "2026-01-15",
        "category": "Transport",
        "amount": 125,
        "payment_method": "cash",
    }

    first = client.post("/api/expenses", json=body, headers=headers)
    second = client.post("/api/expenses", json=body, headers=headers)

    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    assert len(client.get("/api/expenses", headers=admin).json()["expenses"]) == 1


def test_idempotency_key_rejects_a_different_request(client, admin):
    headers = {**admin, "Idempotency-Key": "5e8a70ad-8552-4c79-8fb0-2ca952b5df42"}
    body = {
        "site_id": 1,
        "expense_date": "2026-01-15",
        "category": "Transport",
        "amount": 125,
        "payment_method": "cash",
    }

    assert client.post("/api/expenses", json=body, headers=headers).status_code == 201
    body["amount"] = 250
    response = client.post("/api/expenses", json=body, headers=headers)

    assert response.status_code == 409
    assert "different request" in response.json()["detail"]
    assert len(client.get("/api/expenses", headers=admin).json()["expenses"]) == 1
