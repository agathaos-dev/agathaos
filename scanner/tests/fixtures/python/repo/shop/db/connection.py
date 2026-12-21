"""The database. Only shop.repo may reference it (only_via)."""


def connect(url: str) -> dict[str, str]:
    return {"url": url}
