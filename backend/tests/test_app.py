from fastapi.testclient import TestClient

from app.main import create_app


def test_static_spa_and_api_boundaries(config, factory):
    config.frontend_dist.mkdir()
    (config.frontend_dist / "index.html").write_text("<html>SPA</html>")
    (config.frontend_dist / "asset.js").write_text("console.log('asset')")
    with TestClient(create_app(config, factory)) as client:
        assert client.get("/tasks/123").text == "<html>SPA</html>"
        assert client.get("/asset.js").text == "console.log('asset')"
        assert client.get("/api/v1/unknown").status_code == 404
        assert client.get("/docs").status_code == 200
        assert client.get("/openapi.json").json()["openapi"]
        assert client.get("/api/v1/lists").json()[0]["is_inbox"]
    # Defaults are idempotent across restarts.
    with TestClient(create_app(config, factory)) as client:
        assert len(client.get("/api/v1/lists").json()) == 1
