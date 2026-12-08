"""Approved local transport for Ollama on the host or the private Compose network."""

import httpx

LOCAL_HOSTS = frozenset(
    {"127.0.0.1", "::1", "localhost", "host.docker.internal", "ollama"}
)


def local_ollama_url(value: str) -> httpx.URL:
    try:
        url = httpx.URL(value)
    except httpx.InvalidURL as exc:
        raise ValueError("Invalid local Ollama endpoint") from exc
    if (
        url.scheme != "http"
        or url.host not in LOCAL_HOSTS
        or url.path not in ("", "/")
        or url.userinfo
        or url.query
        or url.fragment
    ):
        raise ValueError("Ollama must use HTTP on an approved local host")
    return url
