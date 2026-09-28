import httpx


def send(bark_url, title, body, public_base_url=None, task_id=None, *, group="reminder", path=None):
    """`path` is the in-app page opened when the push is tapped; defaults to the task."""
    payload = {"title": title, "body": body, "group": group, "level": "timeSensitive"}
    path = path or (f"/tasks/{task_id}" if task_id else None)
    if public_base_url and path:
        payload["url"] = public_base_url.rstrip("/") + path
    response = httpx.post(bark_url, json=payload, timeout=10)
    response.raise_for_status()
