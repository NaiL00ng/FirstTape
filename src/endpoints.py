"""One trust boundary for the financial services that receive credentials."""
from urllib.parse import urlsplit


def require_official(service: str, url: str) -> None:
    """Check the actual authority before attaching an API key or a contact header."""
    host = {"fred": "api.stlouisfed.org", "sec": "www.sec.gov"}[service]
    if isinstance(url, str) and url.isascii() and url.isprintable() and url == url.strip():
        parts = urlsplit(url)
        if (parts.scheme == "https" and parts.netloc.lower() in {host, host + ":443"}
                and not parts.query and not parts.fragment and "\\" not in url):
            return
    # Never echo the rejected URL. It may contain userinfo or query secrets.
    raise ValueError(f"{service}.url requires https://{host} without userinfo, query or fragment")
