import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core.config import Config
from app.core.db import Base, make_engine
from app.main import create_app


@pytest.fixture
def config(tmp_path):
    return Config(data_dir=tmp_path, scheduler_enabled=False, frontend_dist=tmp_path / "dist")


@pytest.fixture
def factory(config):
    engine = make_engine(config.db_url)
    Base.metadata.create_all(engine)
    yield sessionmaker(engine, expire_on_commit=False)
    engine.dispose()


@pytest.fixture
def client(config, factory):
    with TestClient(create_app(config, factory)) as client:
        yield client


def post(client, path, **body):
    response = client.post("/api/v1" + path, json=body)
    assert response.status_code in (200, 201), response.text
    return response.json()


def patch(client, path, **body):
    response = client.patch("/api/v1" + path, json=body)
    assert response.status_code == 200, response.text
    return response.json()


def fetch(client, path, **params):
    response = client.get("/api/v1" + path, params=params)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def api(client):
    class API:
        def post(self, path, **body):
            return post(client, path, **body)

        def patch(self, path, **body):
            return patch(client, path, **body)

        def get(self, path, **params):
            return fetch(client, path, **params)

        def delete(self, path):
            response = client.delete("/api/v1" + path)
            assert response.status_code == 200, response.text
            return response.json()

        def task(self, title="task", **body):
            return self.post("/tasks", title=title, **body)

    return API()
