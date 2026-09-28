import httpx


def send(bark_url, title, body, public_base_url=None, task_id=None):
    payload = {"title": title, "body": body, "group": "reminder", "level": "timeSensitive"}
    if public_base_url and task_id:
        payload["url"] = f"{public_base_url.rstrip('/')}/tasks/{task_id}"
    response = httpx.post(bark_url, json=payload, timeout=10)
    response.raise_for_status()
