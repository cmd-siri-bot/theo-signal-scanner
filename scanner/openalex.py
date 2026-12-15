"""Shared OpenAlex helpers."""

API = "https://api.openalex.org/"


def short_id(url: str | None) -> str:
    return (url or "").rsplit("/", 1)[-1]


def fetch_all(client, filter_text: str, select: str, entity: str = "works") -> list[dict]:
    """Fetch every page of a list. Cursor paging, because numbered pages can repeat or skip records."""
    results, cursor = {}, "*"
    while cursor:
        data = client.get_json(API + entity, {
            "filter": filter_text, "select": select, "per_page": 100, "cursor": cursor})
        results.update((item["id"], item) for item in data["results"])
        cursor = data["meta"].get("next_cursor") if data["results"] else None
    return list(results.values())
