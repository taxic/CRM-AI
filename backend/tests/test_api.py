from .conftest import UNREACHABLE_DB_URL, FakeOllama, make_settings, requires_db


def test_liveness(make_client):
    r = make_client().get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.headers["x-request-id"]


def test_request_id_is_propagated(make_client):
    r = make_client().get("/api/health", headers={"x-request-id": "abc123"})
    assert r.headers["x-request-id"] == "abc123"


def test_unknown_route_uses_error_envelope(make_client):
    r = make_client().get("/api/nope")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"


def test_ollama_health_ok(make_client, fake_ollama):
    r = make_client(ollama=fake_ollama).get("/api/health/ollama")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["provider"]["reachable"] is True
    assert body["cloud_models_enabled"] is False


def test_ollama_health_503_when_down(make_client):
    r = make_client(ollama=FakeOllama(down=True)).get("/api/health/ollama")
    assert r.status_code == 503
    assert r.json()["status"] == "unavailable"


def test_db_health_503_when_unreachable(make_client):
    r = make_client(settings=make_settings(database_url=UNREACHABLE_DB_URL)).get("/api/health/db")
    assert r.status_code == 503
    assert r.json()["status"] == "unavailable"


def test_status_unavailable_without_db(make_client, fake_ollama):
    settings = make_settings(database_url=UNREACHABLE_DB_URL)
    r = make_client(settings=settings, ollama=fake_ollama).get("/api/status")
    assert r.status_code == 200
    assert r.json()["status"] == "unavailable"


def test_cors_allows_frontend_origin(make_client):
    r = make_client().options(
        "/api/health",
        headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"},
    )
    assert r.headers.get("access-control-allow-origin") == "http://localhost:3000"


@requires_db
def test_db_health_ok(make_client):
    r = make_client().get("/api/health/db")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok"
    assert body["server_version"].startswith("16")


@requires_db
def test_status_ok_with_db_and_ollama(make_client, fake_ollama):
    r = make_client(ollama=fake_ollama).get("/api/status")
    assert r.json()["status"] == "ok", r.text
