from app.models import AgentRun
from app.runner.workspace import ensure_home, git, snapshot


def test_diff_files_and_patch(api, factory, config):
    home = ensure_home(config.data_dir)
    (home / "modified.txt").write_text("old\nkeep\n")
    (home / "deleted.txt").write_text("deleted\n")
    (home / "old\tname.txt").write_text("renamed contents\n")
    before = snapshot(home, "before")
    (home / "added\n中文.txt").write_text("one\ntwo\n")
    (home / "modified.txt").write_text("new\nkeep\nextra\n")
    (home / "deleted.txt").unlink()
    (home / "old\tname.txt").rename(home / "new\nname.txt")
    (home / "binary.bin").write_bytes(b"\x00\xff\x01")
    after = snapshot(home, "after")
    assert before != after
    assert git(home, "rev-parse", after + "^").strip() == before
    task = api.task()
    with factory() as db:
        run = AgentRun(
            task_id=task["id"],
            kind="execute",
            status="succeeded",
            commit_before=before,
            commit_after=after,
        )
        db.add(run)
        db.commit()
        run_id = run.id
    diff = api.get(f"/agent/runs/{run_id}/diff")
    files = {file["path"]: file for file in diff["files"]}
    expected = {
        "added\n中文.txt": (None, "added", 2, 0, False),
        "modified.txt": (None, "modified", 2, 1, False),
        "deleted.txt": (None, "deleted", 0, 1, False),
        "new\nname.txt": ("old\tname.txt", "renamed", 0, 0, False),
        "binary.bin": (None, "added", 0, 0, True),
    }
    assert set(files) == set(expected)
    for path, values in expected.items():
        assert files[path] == dict(
            zip(
                ("path", "old_path", "status", "additions", "deletions", "binary"),
                (path, *values),
                strict=True,
            )
        )
    assert not diff["truncated"] and "+extra\n" in diff["patch"]
    assert "Binary files" in diff["patch"]


def test_diff_truncation_and_empty_snapshot(api, factory, config):
    home = ensure_home(config.data_dir)
    before = snapshot(home, "before")
    empty = snapshot(home, "empty")
    assert before != empty
    assert git(home, "diff", before, empty) == ""
    (home / "large.txt").write_text("a" * 70 + "\n" + ("长文字" * 30 + "\n") * 6000)
    after = snapshot(home, "after")
    task = api.task()
    with factory() as db:
        run = AgentRun(task_id=task["id"], commit_before=before, commit_after=after)
        db.add(run)
        db.commit()
        run_id = run.id
    diff = api.get(f"/agent/runs/{run_id}/diff")
    full_patch = git(home, "diff", "--find-renames", "--no-color", before, after, "--")
    assert diff["truncated"] and diff["patch"].endswith("\n")
    assert 399_000 < len(diff["patch"]) <= 400_000
    assert full_patch.startswith(diff["patch"])
    assert diff["files"][0]["additions"] == 6001
