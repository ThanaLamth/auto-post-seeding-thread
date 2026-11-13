from urllib.parse import parse_qs, urlencode, urlparse, urlunparse


def build_link(url: str, handle: str, post_key: str, source: str = "threads") -> str:
    parts = urlparse(url)
    query = parse_qs(parts.query)
    query.update({"utm_source": [source], "utm_medium": ["social"], "utm_campaign": [handle],
                  "utm_content": [post_key]})
    return urlunparse(parts._replace(query=urlencode(query, doseq=True)))


def utm_params(url: str) -> dict:
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}