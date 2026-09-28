from datetime import timedelta
from threading import Event

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.types import utcnow
from app.main import create_app
from app.models import DriveFile, TaskAttachment
from app.services import drive
from app.services.scheduler import purge_trash


def put_file(config, path, content=b"hello"):
    file = config.data_dir / "drive" / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(content)
    return file


def post(client, url, **body):
    response = client.post("/api/v1" + url, json=body)
    assert response.status_code in (200, 201), response.text
    return response.json()


def listed(client, path="", root="drive"):
    response = client.get("/api/v1/drive/list", params={"root": root, "path": path})
    assert response.status_code == 200, response.text
    return response.json()["entries"]


@pytest.mark.parametrize(
    "path", ["..", "../secret", "/etc/passwd", "a/../b", "./a", "a//b", "a/", "a\0b"]
)
def test_invalid_paths(client, path):
    for endpoint in ("list", "raw"):
        response = client.get(f"/api/v1/drive/{endpoint}", params={"path": path})
        assert 400 <= response.status_code < 500
    response = client.post("/api/v1/drive/folders", json={"path": path})
    assert 400 <= response.status_code < 500


def test_symlinks_hidden_everywhere(api, client, config, factory):
    put_file(config, "visible.txt")
    outside = config.data_dir / "secret.txt"
    outside.write_text("private")
    root = config.data_dir / "drive"
    (root / "escape").symlink_to(outside)
    (root / "inside").symlink_to(root / "visible.txt")
    (root / "folder").symlink_to(config.data_dir, target_is_directory=True)
    assert [item["name"] for item in listed(client)] == ["visible.txt"]
    for path in ("escape", "inside", "folder/secret.txt"):
        assert client.get("/api/v1/drive/raw", params={"path": path}).status_code == 404
        assert client.post("/api/v1/drive/delete", json={"paths": [path]}).status_code == 404
    with factory() as db:
        drive.reconcile(db)
        assert list(db.scalars(select(DriveFile.path))) == ["visible.txt"]


def test_listing_metadata_sort_and_search(api, client, config):
    put_file(config, "b.txt")
    put_file(config, "A.md", "中文".encode())
    put_file(config, "z/unknown.xyzunknown")
    put_file(config, "Dir/other")
    rows = listed(client)
    assert [row["name"] for row in rows] == ["Dir", "z", "A.md", "b.txt"]
    assert all(row["id"] and row["root"] == "drive" and row["mtime"].endswith("Z") for row in rows)
    assert rows[0]["size"] is None and rows[0]["mime"] is None
    assert rows[2]["mime"] == "text/markdown" and rows[2]["size"] == 6
    assert api.get(f"/drive/files/{rows[2]['id']}") == rows[2]
    assert api.get("/drive/search", q="a.MD") == [rows[2]]
    assert len(api.get("/drive/search", q="D", limit=1)) == 1
    assert client.get("/api/v1/drive/search", params={"q": ""}).status_code == 422
    assert listed(client, "z")[0]["mime"] is None
    assert client.get("/api/v1/drive/list", params={"path": "absent"}).status_code == 404
    assert client.get("/api/v1/drive/list", params={"path": "b.txt"}).status_code == 400
    assert client.get("/api/v1/drive/files/missing").status_code == 404


def test_mkdir_rename_and_move(api, client, config):
    top = post(client, "/drive/folders", path="top")
    child = post(client, "/drive/folders", path="top/child")
    other = post(client, "/drive/folders", path="other")
    assert client.post("/api/v1/drive/folders", json={"path": "top"}).status_code == 409
    assert client.post("/api/v1/drive/folders", json={"path": "no/child"}).status_code == 404
    assert client.post("/api/v1/drive/rename", json={"path": "", "name": "new"}).status_code == 400
    assert (
        client.post("/api/v1/drive/rename", json={"path": "top", "name": "other"}).status_code
        == 409
    )
    renamed = post(client, "/drive/rename", path="top", name="renamed")
    assert renamed["id"] == top["id"]
    assert api.get(f"/drive/files/{child['id']}")["path"] == "renamed/child"
    for to in ("renamed", "renamed/child"):
        assert (
            client.post("/api/v1/drive/move", json={"paths": ["renamed"], "to": to}).status_code
            == 400
        )
    moved = post(client, "/drive/move", paths=["renamed"], to="other")[0]
    assert moved["id"] == top["id"] and moved["path"] == "other/renamed"
    assert api.get(f"/drive/files/{child['id']}")["path"] == "other/renamed/child"
    assert post(client, "/drive/move", paths=["other"], to="")[0]["id"] == other["id"]
    put_file(config, "one/a")
    put_file(config, "two/a")
    response = client.post("/api/v1/drive/move", json={"paths": ["one/a", "two/a"], "to": ""})
    assert response.status_code == 409 and "a" in response.json()["detail"]
    assert (config.data_dir / "drive/one/a").exists()
    put_file(config, "other/a")
    response = client.post("/api/v1/drive/move", json={"paths": ["one/a", "two"], "to": "other"})
    assert response.status_code == 409
    assert (config.data_dir / "drive/two").exists()


@pytest.mark.parametrize("name", ["", ".", "..", "a/b", "a\0b", "中" * 86])
def test_invalid_names(api, client, name):
    post(client, "/drive/folders", path="folder")
    assert (
        client.post("/api/v1/drive/rename", json={"path": "folder", "name": name}).status_code
        == 422
    )
    assert (
        client.post("/api/v1/drive/uploads", json={"dir": "", "name": name, "size": 0}).status_code
        == 422
    )


def test_trash_restore_and_conflict(api, client, config):
    put_file(config, "parent/dir/a.md", b"123")
    put_file(config, "parent/dir/nested/b", b"45678")
    row = listed(client, "parent")[0]
    descendants = listed(client, "parent/dir")
    post(client, "/drive/delete", paths=[row["path"], row["path"] + "/a.md"])
    item = api.get("/drive/trash")[0]
    assert item["id"] == row["id"] and item["size"] == 8
    assert item["path"] == "parent/dir" and item["deleted_at"]
    assert not (config.data_dir / "drive/parent/dir").exists()
    assert (config.data_dir / "trash" / row["id"] / "dir/a.md").read_bytes() == b"123"
    assert client.get(f"/api/v1/drive/files/{row['id']}").status_code == 404
    restored = post(client, f"/drive/trash/{row['id']}/restore")
    assert restored["id"] == row["id"] and restored["path"] == "parent/dir"
    assert listed(client, restored["path"]) == descendants
    post(client, "/drive/delete", paths=[restored["path"]])
    post(client, "/drive/folders", path=restored["path"])
    restored = post(client, f"/drive/trash/{row['id']}/restore")
    assert restored["path"] == "parent/dir (1)"
    assert api.get(f"/drive/files/{descendants[1]['id']}")["path"] == "parent/dir (1)/a.md"
    assert api.get("/drive/trash") == []


def test_restore_missing_parents_and_filename_conflict(api, client, config, factory):
    path = put_file(config, "a/b/file.txt")
    row = listed(client, "a/b")[0]
    post(client, "/drive/delete", paths=[row["path"]])
    path.parent.rmdir()
    path.parent.parent.rmdir()
    with factory() as db:
        drive.reconcile(db)
    restored = post(client, f"/drive/trash/{row['id']}/restore")
    assert restored["path"] == row["path"]
    assert listed(client)[0]["id"] and listed(client, "a")[0]["id"]
    post(client, "/drive/delete", paths=[row["path"]])
    put_file(config, row["path"], b"new")
    assert post(client, f"/drive/trash/{row['id']}/restore")["path"] == "a/b/file (1).txt"
    assert path.read_bytes() == b"new"


def test_purge_by_id_empty_and_age(api, client, config, factory):
    for name in ("a", "b", "c"):
        put_file(config, name)
    rows = listed(client)
    post(client, "/drive/delete", paths=[row["path"] for row in rows])
    api.delete(f"/drive/trash/{rows[0]['id']}")
    assert not (config.data_dir / "trash" / rows[0]["id"]).exists()
    assert client.delete(f"/api/v1/drive/trash/{rows[0]['id']}").status_code == 404
    with factory() as db:
        db.get(DriveFile, rows[1]["id"]).deleted_at = utcnow() - timedelta(days=31)
        db.commit()
    purge_trash(factory, config)
    assert [item["id"] for item in api.get("/drive/trash")] == [rows[2]["id"]]
    api.delete("/drive/trash")
    assert api.get("/drive/trash") == []
    with factory() as db:
        assert list(db.scalars(select(DriveFile))) == []


def test_reconcile_external_changes_preserve_ids_and_cascade(api, client, config, factory):
    file = put_file(config, "folder/a.md")
    with factory() as db:
        drive.reconcile(db)
    folder = listed(client)[0]
    child = listed(client, "folder")[0]
    task = api.task()
    post(client, f"/tasks/{task['id']}/attachments", file_id=child["id"])
    file.parent.rename(file.parent.with_name("renamed"))
    with factory() as db:
        drive.reconcile(db)
    assert listed(client)[0]["id"] == folder["id"]
    assert listed(client, "renamed")[0]["id"] == child["id"]
    (config.data_dir / "drive/renamed/a.md").unlink()
    with factory() as db:
        drive.reconcile(db)
        assert db.get(DriveFile, child["id"]) is None
        assert list(db.scalars(select(TaskAttachment))) == []
    assert api.get(f"/tasks/{task['id']}")["attachment_count"] == 0


def test_sync_dir_detects_external_move(api, client, config):
    file = put_file(config, "old/child/file")
    old = listed(client)[0]
    child = listed(client, "old")[0]
    leaf = listed(client, "old/child")[0]
    file.parent.parent.rename(config.data_dir / "drive/new")
    assert listed(client)[0]["id"] == old["id"]
    assert api.get(f"/drive/files/{child['id']}")["path"] == "new/child"
    assert api.get(f"/drive/files/{leaf['id']}")["path"] == "new/child/file"


def test_sync_does_not_delete_rows(api, client, config, factory):
    file = put_file(config, "gone")
    row = listed(client)[0]
    file.unlink()
    assert listed(client) == []
    with factory() as db:
        assert db.get(DriveFile, row["id"]) is not None
        drive.reconcile(db)
        assert db.get(DriveFile, row["id"]) is None


def test_raw_range_download_unicode_and_openapi(api, client, config):
    put_file(config, "报告.md", b"0123456789")
    response = client.get(
        "/api/v1/drive/raw", params={"path": "报告.md"}, headers={"Range": "bytes=2-5"}
    )
    assert response.status_code == 206 and response.content == b"2345"
    assert response.headers["content-range"] == "bytes 2-5/10"
    assert response.headers["content-type"] == "text/markdown; charset=utf-8"
    assert response.headers["content-disposition"].startswith("inline; filename*=utf-8''")
    response = client.get("/api/v1/drive/raw", params={"path": "报告.md", "download": True})
    assert response.headers["content-disposition"].startswith("attachment;")
    assert client.get("/api/v1/drive/raw", params={"path": ""}).status_code == 404
    assert client.get("/api/v1/drive/raw", params={"path": "gone"}).status_code == 404
    schema = client.get("/openapi.json").json()["paths"]
    binary = schema["/api/v1/drive/raw"]["get"]["responses"]["200"]["content"]
    assert binary["application/octet-stream"]["schema"]["format"] == "binary"
    body = schema["/api/v1/drive/uploads/{id}/chunks/{n}"]["put"]["requestBody"]
    assert body["content"]["application/octet-stream"]["schema"]["format"] == "binary"


def test_import_agent_files_directories_and_hidden_entries(api, client, config):
    agent = config.data_dir / "agent"
    (agent / "result/nested/.git").mkdir(parents=True)
    (agent / "result/.git").write_text("secret")
    (agent / "result/nested/.git/secret").write_text("secret")
    (agent / "result/a.md").write_text("report")
    (agent / "result/nested/b").write_text("nested")
    (agent / "result/link").symlink_to(agent / "result/a.md")
    assert all(row["id"] is None for row in listed(client, "result", "agent"))
    assert [row["name"] for row in listed(client, "result", "agent")] == ["nested", "a.md"]
    for path in ("result/.git", "result/nested/.git/secret", "result/link"):
        assert (
            client.get("/api/v1/drive/raw", params={"root": "agent", "path": path}).status_code
            == 404
        )
        assert client.post("/api/v1/drive/import", json={"path": path}).status_code == 404
    imported = post(client, "/drive/import", path="result")
    assert imported["path"] == "Agent 产出/result"
    target = config.data_dir / "drive" / imported["path"]
    assert (target / "a.md").read_text() == "report"
    assert not (target / ".git").exists() and not (target / "link").exists()
    assert not (target / "nested/.git").exists()
    assert listed(client, imported["path"] + "/nested")[0]["id"]
    assert post(client, "/drive/import", path="result")["path"] == "Agent 产出/result (1)"
    assert (
        post(client, "/drive/import", path="result/a.md", to="deep/new")["path"] == "deep/new/a.md"
    )
    assert (
        post(client, "/drive/import", path="result/a.md", to="deep/new")["path"]
        == "deep/new/a (1).md"
    )
    assert (agent / "result/a.md").exists()


@pytest.mark.parametrize("operation", ["rename", "move", "restore"])
def test_destination_with_stale_index(api, client, config, operation):
    source = put_file(config, "item.txt", b"original")
    original = listed(client)[0]
    if operation == "restore":
        api.post("/drive/delete", paths=["item.txt"])
        target = put_file(config, "item.txt", b"replacement")
        listed(client)
    elif operation == "move":
        target = put_file(config, "destination/item.txt", b"replacement")
        listed(client, "destination")
    else:
        target = put_file(config, "renamed.txt", b"replacement")
        listed(client)
    target.unlink()
    if operation == "restore":
        result = api.post(f"/drive/trash/{original['id']}/restore")
    elif operation == "move":
        result = api.post("/drive/move", paths=["item.txt"], to="destination")[0]
    else:
        result = post(client, "/drive/rename", path="item.txt", name="renamed.txt")
    assert result["id"] == original["id"]
    assert target.read_bytes() == b"original"
    assert (
        api.get(f"/drive/files/{original['id']}")["path"]
        == target.relative_to(source.parent).as_posix()
    )


def test_startup_creates_storage_and_reconciles(config, factory):
    put_file(config, "external.txt")
    with TestClient(create_app(config, factory)):
        assert all((config.data_dir / name).is_dir() for name in ("drive", "trash", "uploads"))
    with factory() as db:
        assert list(db.scalars(select(DriveFile.path))) == ["external.txt"]


def test_startup_reconciliation_does_not_block(config, factory, monkeypatch):
    entered, release = Event(), Event()

    def scan(*_args):
        entered.set()
        assert release.wait(5)

    monkeypatch.setattr("app.main.drive_reconcile", scan)
    with TestClient(create_app(config, factory)) as client:
        try:
            assert entered.wait(2)
            assert client.get("/api/v1/settings").status_code == 200
        finally:
            release.set()
