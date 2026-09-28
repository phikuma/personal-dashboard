from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import pytest

from app.core.types import utcnow
from app.models import UploadSession
from app.services import drive
from app.services.scheduler import purge_trash


def chunk(client, upload, n, content):
    return client.put(
        f"/api/v1/drive/uploads/{upload['id']}/chunks/{n}",
        content=content,
        headers={"Content-Type": "application/octet-stream"},
    )


def test_upload_out_of_order_resume_and_complete(api, client, config):
    blocks = [b"a" * drive.CHUNK_SIZE, b"b" * drive.CHUNK_SIZE, b"last"]
    before = utcnow()
    upload = api.post("/drive/uploads", dir="", name="报告.md", size=sum(map(len, blocks)))
    assert upload["chunk_size"] == 10 * 1024 * 1024
    assert upload["chunk_count"] == 3 and upload["received"] == []
    assert before + timedelta(hours=24) <= datetime.fromisoformat(upload["expires_at"])
    assert datetime.fromisoformat(upload["expires_at"]) <= utcnow() + timedelta(hours=24)
    part = config.data_dir / "uploads" / f"{upload['id']}.part"
    assert part.stat().st_size == upload["size"]
    for n, received in ((2, [2]), (0, [0, 2])):
        response = chunk(client, upload, n, blocks[n])
        assert response.status_code == 200, response.text
        assert response.json()["received"] == received
    assert api.get(f"/drive/uploads/{upload['id']}")["received"] == [0, 2]
    complete = f"/api/v1/drive/uploads/{upload['id']}/complete"
    assert client.post(complete).status_code == 409
    assert chunk(client, upload, 1, blocks[1]).json()["received"] == [0, 1, 2]
    assert chunk(client, upload, 0, blocks[0]).json()["received"] == [0, 1, 2]
    result = client.post(complete)
    assert result.status_code == 200, result.text
    entry = result.json()
    assert entry["path"] == "报告.md" and entry["mime"] == "text/markdown"
    assert entry["size"] == upload["size"] and entry["id"]
    assert (config.data_dir / "drive/报告.md").read_bytes() == b"".join(blocks)
    assert api.get(f"/drive/files/{entry['id']}") == entry
    assert not part.exists()
    assert client.get(f"/api/v1/drive/uploads/{upload['id']}").status_code == 404


def test_wrong_lengths_and_indices_require_retry(api, client, config, monkeypatch):
    monkeypatch.setattr(drive, "CHUNK_SIZE", 4)
    upload = api.post("/drive/uploads", dir="", name="file", size=6)
    for n in (-1, 2):
        assert chunk(client, upload, n, b"abcd").status_code == 400
    for n, body in ((0, b"abc"), (0, b"abcde"), (1, b"x"), (1, b"xyz")):
        assert chunk(client, upload, n, body).status_code == 400
        assert api.get(f"/drive/uploads/{upload['id']}")["received"] == []
    assert chunk(client, upload, 0, b"abcd").status_code == 200
    assert chunk(client, upload, 1, b"ef").status_code == 200
    assert chunk(client, upload, 0, b"x").status_code == 400
    assert api.get(f"/drive/uploads/{upload['id']}")["received"] == [1]
    assert client.post(f"/api/v1/drive/uploads/{upload['id']}/complete").status_code == 409
    assert chunk(client, upload, 0, b"ABCD").status_code == 200
    api.post(f"/drive/uploads/{upload['id']}/complete")
    assert (config.data_dir / "drive/file").read_bytes() == b"ABCDef"


@pytest.mark.parametrize("name, renamed", [("file.txt", "file (1).txt"), ("file", "file (1)")])
def test_upload_conflict_zero_bytes_and_cancel(api, client, config, name, renamed):
    original = config.data_dir / "drive" / name
    original.write_bytes(b"original")
    upload = api.post("/drive/uploads", dir="", name=name, size=0)
    assert upload["chunk_count"] == 0 and upload["received"] == []
    assert chunk(client, upload, 0, b"").status_code == 400
    result = api.post(f"/drive/uploads/{upload['id']}/complete")
    assert result["path"] == renamed and result["size"] == 0
    assert (config.data_dir / "drive" / renamed).read_bytes() == b""
    assert original.read_bytes() == b"original"
    upload = api.post("/drive/uploads", dir="", name=name, size=1)
    part = config.data_dir / "uploads" / f"{upload['id']}.part"
    assert api.delete(f"/drive/uploads/{upload['id']}") == {"ok": True}
    assert not part.exists()
    assert client.get(f"/api/v1/drive/uploads/{upload['id']}").status_code == 404


def test_upload_expiry_and_cleanup(api, client, factory, config):
    expired = api.post("/drive/uploads", dir="", name="expired", size=1)
    active = api.post("/drive/uploads", dir="", name="active", size=1)
    with factory() as db:
        db.get(UploadSession, expired["id"]).expires_at = utcnow() - timedelta(seconds=1)
        db.commit()
    url = f"/api/v1/drive/uploads/{expired['id']}"
    assert client.get(url).status_code == 404
    assert chunk(client, expired, 0, b"x").status_code == 404
    assert client.post(url + "/complete").status_code == 404
    purge_trash(factory, config)
    assert not (config.data_dir / "uploads" / f"{expired['id']}.part").exists()
    assert (config.data_dir / "uploads" / f"{active['id']}.part").exists()
    assert api.get(f"/drive/uploads/{active['id']}") == active
    with factory() as db:
        assert db.get(UploadSession, expired["id"]) is None


def test_upload_directory_validation_and_unknown_session(api, client, config):
    (config.data_dir / "drive/file").write_text("file")
    for directory, expected in (("missing", 404), ("file", 400), ("../agent", 422)):
        response = client.post(
            "/api/v1/drive/uploads", json={"dir": directory, "name": "a", "size": 0}
        )
        assert response.status_code == expected
    assert (
        client.post("/api/v1/drive/uploads", json={"dir": "", "name": "a", "size": -1}).status_code
        == 422
    )
    assert client.get("/api/v1/drive/uploads/missing").status_code == 404
    assert client.delete("/api/v1/drive/uploads/missing").status_code == 404
    upload = api.post("/drive/uploads", dir="", name="a", size=0)
    root = config.data_dir / "drive"
    root.rename(config.data_dir / "old-drive")
    root.symlink_to(config.data_dir / "old-drive", target_is_directory=True)
    assert client.post(f"/api/v1/drive/uploads/{upload['id']}/complete").status_code == 404


def test_parallel_chunks_keep_all_receipts(api, client, config, monkeypatch):
    monkeypatch.setattr(drive, "CHUNK_SIZE", 4)
    upload = api.post("/drive/uploads", dir="", name="parallel", size=12)
    blocks = [b"aaaa", b"bbbb", b"cccc"]
    with ThreadPoolExecutor(max_workers=3) as pool:
        responses = list(pool.map(lambda n: chunk(client, upload, n, blocks[n]), range(3)))
    assert all(response.status_code == 200 for response in responses)
    assert api.get(f"/drive/uploads/{upload['id']}")["received"] == [0, 1, 2]
    api.post(f"/drive/uploads/{upload['id']}/complete")
    assert (config.data_dir / "drive/parallel").read_bytes() == b"".join(blocks)


@pytest.mark.parametrize("name", ["中" * 83 + ".md", "a." + "x" * 253])
def test_upload_conflict_at_name_byte_limit(api, config, name):
    original = config.data_dir / "drive" / name
    original.write_bytes(b"original")
    upload = api.post("/drive/uploads", dir="", name=name, size=0)
    result = api.post(f"/drive/uploads/{upload['id']}/complete")
    assert " (1)" in result["name"]
    assert len(result["name"].encode("utf-8")) <= 255
    assert original.read_bytes() == b"original"
    assert (config.data_dir / "drive" / result["path"]).read_bytes() == b""


def test_concurrent_chunks_all_recorded(api, client, config):
    blocks = [bytes([65 + n]) * drive.CHUNK_SIZE for n in range(3)] + [b"tail"]
    upload = api.post("/drive/uploads", dir="", name="并发.bin", size=sum(map(len, blocks)))
    with ThreadPoolExecutor(4) as pool:
        responses = list(pool.map(lambda n: chunk(client, upload, n, blocks[n]), range(4)))
    assert all(r.status_code == 200 for r in responses), [r.text for r in responses]
    assert api.get(f"/drive/uploads/{upload['id']}")["received"] == [0, 1, 2, 3]
    result = client.post(f"/api/v1/drive/uploads/{upload['id']}/complete")
    assert result.status_code == 200, result.text
    assert (config.data_dir / "drive" / "并发.bin").read_bytes() == b"".join(blocks)
