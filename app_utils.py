from urllib.parse import urljoin, urlparse, urldefrag

SKIP_EXTENSIONS = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".zip",
    ".rar",
    ".7z",
    ".mp4",
    ".mp3",
    ".css",
    ".js",
    ".ico",
    ".woff",
    ".woff2",
}



def normalize_url(base_url: str, candidate: str) -> str | None:
    combined = urljoin(base_url, candidate)
    clean, _fragment = urldefrag(combined)
    parsed = urlparse(clean)
    if parsed.scheme not in {"http", "https"}:
        return None
    if any(parsed.path.lower().endswith(ext) for ext in SKIP_EXTENSIONS):
        return None
    return clean.rstrip("/") or clean



def same_host(url_a: str, url_b: str) -> bool:
    a = urlparse(url_a)
    b = urlparse(url_b)
    return a.hostname == b.hostname



def normalize_candidates(base_url: str, candidates: list[str]) -> list[str]:
    normalized: list[str] = []
    for candidate in candidates:
        if not candidate:
            continue
        candidate = candidate.strip()
        if not candidate or candidate.lower().startswith("javascript:"):
            continue
        maybe = normalize_url(base_url, candidate)
        if not maybe:
            continue
        if not same_host(base_url, maybe):
            continue
        normalized.append(maybe)
    return list(dict.fromkeys(normalized))
