import csv
import io

HEADER = [
    "Folder Name", "List Name", "Title", "Kind", "Tags", "Content", "Is Check list",
    "Start Date", "Due Date", "Reminder", "Repeat", "Priority", "Status", "Created Time",
    "Completed Time", "Order", "Timezone", "Is All Day", "Is Floating", "Column Name",
    "Column Order", "View Mode", "taskId", "parentId", "projectKind",
]  # fmt: skip
PREAMBLE = '\ufeff"Date: 2026-09-28+0000"\n"Version: 7.2"\n"Status: \n0 Normal\n2 Completed"\n'


def backup(*rows):
    out = io.StringIO()
    out.write(PREAMBLE)
    writer = csv.writer(out, quoting=csv.QUOTE_ALL)
    writer.writerow(HEADER)
    for id, row in enumerate(rows, 1):
        created = f"2025-01-01T00:00:{id:02}+0000"
        row = {"List Name": "工作", "Status": "0", "Timezone": "Asia/Shanghai",
               "Created Time": created, "taskId": str(id)} | row  # fmt: skip
        writer.writerow([row.get(key, "") for key in HEADER])
    return out.getvalue().encode()


def upload(client, data, dry_run=False):
    response = client.post(
        "/api/v1/import/dida",
        params={"dry_run": dry_run},
        files={"file": ("dida.csv", data, "text/csv")},
    )
    assert response.status_code == 200, response.text
    return response.json()


def by_title(api, list_id):
    return {task["title"]: task for task in api.get("/tasks", list_id=list_id, status="all")}


def test_import_maps_lists_sections_dates_and_status(client, api):
    data = backup(
        {"Title": "all day", "Start Date": "2026-04-12T16:00:00+0000",
         "Due Date": "2026-04-12T16:00:00+0000", "Is All Day": "true",
         "Column Name": "进行中", "Column Order": "2", "Order": "5", "Priority": "5",
         "Tags": "运维, 指令"},
        {"Title": "range", "Start Date": "2025-06-15T16:00:00+0000",
         "Due Date": "2025-06-18T16:00:00+0000", "Is All Day": "true", "Status": "2",
         "Completed Time": "2025-06-20T11:04:16+0000", "Column Name": "待办",
         "Column Order": "0", "Order": "1"},
        {"Title": "timed", "Start Date": "2026-05-03T07:00:00+0000",
         "Due Date": "2026-05-03T07:00:00+0000", "Is All Day": "false", "Status": "-1",
         "Completed Time": "2026-05-04T00:00:00+0000", "Column Name": "待办",
         "Column Order": "0", "Order": "0"},
        {"Title": "child", "parentId": "1", "Column Name": "进行中", "Column Order": "2"},
        {"Folder Name": "资料", "List Name": "笔记", "Kind": "NOTE", "projectKind": "NOTE",
         "Title": "note", "Content": "见附件![file](6a81/Mail%20desk.zip)\n![image](6a82/a.png)"},
        {"List Name": "Inbox", "Title": "inboxed"},
    )  # fmt: skip
    preview = upload(client, data, dry_run=True)
    assert preview["tasks"] == 6 and preview["dry_run"]
    assert [x["name"] for x in api.get("/lists")] == ["收集箱"]
    assert api.get("/tasks", list_id=api.get("/lists")[0]["id"], status="all") == []
    assert api.get("/tags") == [] and api.get("/folders") == []

    result = upload(client, data)
    assert result | {"lists": None} == preview | {"dry_run": False, "lists": None}
    assert result["open"] == 4 and result["done"] == 1 and result["wont_do"] == 1
    assert result["subtasks"] == 1 and result["notes"] == 1 and result["attachments"] == 2
    assert result["new_sections"] == 2 and result["new_tags"] == ["运维", "指令"]
    assert {x["name"]: (x["tasks"], x["created"]) for x in result["lists"]} == {
        "工作": (4, True),
        "笔记": (1, True),
        "收集箱": (1, False),
    }

    lists = {x["name"]: x for x in api.get("/lists")}
    work = lists["工作"]["id"]
    assert lists["笔记"]["folder_id"] == api.get("/folders")[0]["id"]
    sections = {x["name"]: x["id"] for x in api.get(f"/lists/{work}/sections")}
    assert list(sections) == ["待办", "进行中"]

    tasks = by_title(api, work)
    day = tasks["all day"]
    assert (day["is_all_day"], day["start_date"], day["due_date"]) == (True, None, "2026-04-13")
    assert day["priority"] == 5 and day["section_id"] == sections["进行中"]
    assert len(day["tag_ids"]) == 2 and day["created_at"] == "2025-01-01T00:00:01Z"
    # Dida's all-day ranges end at the midnight after the last day.
    span = tasks["range"]
    assert (span["start_date"], span["due_date"]) == ("2025-06-16", "2025-06-18")
    assert span["status"] == "done" and span["completed_at"] == "2025-06-20T11:04:16Z"
    timed = tasks["timed"]
    assert (timed["is_all_day"], timed["start_at"], timed["due_at"]) == (
        False,
        None,
        "2026-05-03T07:00:00Z",
    )
    assert timed["status"] == "wont_do" and timed["timezone"] == "Asia/Shanghai"
    assert [t["title"] for t in api.get("/tasks", list_id=work, status="all")][:2] == [
        "timed",
        "range",
    ]
    child = tasks["child"]
    assert child["parent_id"] == day["id"] and child["section_id"] is None
    assert day["subtask_total"] == 1

    note = by_title(api, lists["笔记"]["id"])["note"]
    assert note["content"] == "见附件📎 Mail desk.zip\n🖼 a.png"
    assert "inboxed" in by_title(api, lists["收集箱"]["id"])


def test_reminders_repeats_and_long_titles(client, api):
    data = backup(
        {"Title": "future", "Start Date": "2099-01-01T01:00:00+0000",
         "Due Date": "2099-01-01T01:00:00+0000", "Is All Day": "false",
         "Reminder": "-PT15M,PT0S", "Repeat": "RRULE:FREQ=WEEKLY;INTERVAL=1;TT_SKIP=HOLIDAY"},
        {"Title": "past", "Start Date": "2020-01-01T01:00:00+0000",
         "Due Date": "2020-01-01T01:00:00+0000", "Is All Day": "false", "Reminder": "PT0S"},
        {"Title": "all day", "Start Date": "2098-12-31T16:00:00+0000",
         "Due Date": "2098-12-31T16:00:00+0000", "Is All Day": "true",
         "Reminder": "TRIGGER:P0DT9H0M0S,TRIGGER:-P0DT15H0M0S",
         "Repeat": "ERULE:NAME=CUSTOM;BYDATE=20990101"},
        {"Title": "长" * 600},
    )  # fmt: skip
    result = upload(client, data)
    assert result["reminders"] == 5 and result["repeats"] == 1
    assert result["warnings"] == ["1 个重复规则无法识别，已去掉重复"]
    tasks = by_title(api, api.get("/lists")[1]["id"])

    future = tasks["future"]
    assert future["repeat_rule"] == "FREQ=WEEKLY;INTERVAL=1"
    assert [(r["offset_minutes"], r["next_fire_at"]) for r in future["reminders"]] == [
        (15, "2099-01-01T00:45:00Z"),
        (0, "2099-01-01T01:00:00Z"),
    ]
    # Already past: kept, but counted as sent so the import doesn't set off a burst of pushes.
    assert [(r["offset_minutes"], r["next_fire_at"]) for r in tasks["past"]["reminders"]] == [
        (0, None)
    ]
    all_day = tasks["all day"]
    assert all_day["repeat_rule"] is None
    # 09:00 on the day, and 09:00 the day before.
    assert [r["offset_minutes"] for r in all_day["reminders"]] == [0, 24 * 60]
    assert all_day["reminders"][0]["next_fire_at"] == "2099-01-01T01:00:00Z"

    long = next(title for title in tasks if title.startswith("长"))
    assert long == "长" * 100 + "…"
    assert tasks[long]["content"] == "长" * 600


def test_reimport_skips_what_is_there(client, api):
    same = {"Title": "月报", "Created Time": "2024-09-23T02:23:36+0000", "Status": "2"}
    data = backup(
        {"Title": "parent"},
        {"Title": "sub", "parentId": "1"},
        same,
        same,
        same,
    )
    assert upload(client, data)["tasks"] == 5
    again = upload(client, data)
    assert (again["tasks"], again["skipped"], again["lists"]) == (0, 5, [])
    # One more occurrence of the repeating task and a new subtask under the existing parent.
    more = backup(
        {"Title": "parent"},
        {"Title": "sub", "parentId": "1"},
        same,
        same,
        same,
        same,
        {"Title": "sub 2", "parentId": "1", "Created Time": "2025-02-01T00:00:00+0000"},
    )
    result = upload(client, more)
    assert (result["tasks"], result["skipped"], result["subtasks"]) == (2, 5, 1)
    tasks = api.get("/tasks", list_id=api.get("/lists")[1]["id"], status="all")
    assert sum(t["title"] == "月报" for t in tasks) == 4
    parent = next(t for t in tasks if t["title"] == "parent")
    assert parent["subtask_total"] == 2
    assert len(api.get("/lists")) == 2


def test_rejects_other_files(client):
    for data in (b"a,b\n1,2\n", "日期,标题\n".encode("gbk")):
        response = client.post("/api/v1/import/dida", files={"file": ("x.csv", data, "text/csv")})
        assert response.status_code == 422
