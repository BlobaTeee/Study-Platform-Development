from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

from bs4 import BeautifulSoup

DEFAULT_PASTED_TITLE = "Pasted text"
MAX_TITLE = 80
_CHROME_TAGS = ("script", "style", "noscript", "nav", "header", "footer", "aside", "form", "iframe", "svg")
_INLINE_TAGS = ("a", "b", "i", "em", "strong", "span", "code", "u", "small", "sub", "sup", "mark", "abbr")


def _resolve(host: str) -> list[str]:
    try:
        return sorted({info[4][0] for info in socket.getaddrinfo(host, None)})
    except socket.gaierror:
        return []


def is_public_url(url: str) -> tuple[bool, str]:
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        return False, "Only http and https links can be added."
    host = parsed.hostname
    if not host:
        return False, "That link has no host."
    addresses = _resolve(host)
    if not addresses:
        return False, "That host could not be found."
    for raw in addresses:
        addr = ipaddress.ip_address(raw)
        if (addr.is_private or addr.is_loopback or addr.is_link_local
                or addr.is_reserved or addr.is_multicast or addr.is_unspecified):
            return False, "Links to private or local addresses cannot be added."
    return True, ""


def html_to_text(html: str) -> tuple[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    for tag in soup(_CHROME_TAGS):
        tag.decompose()
    for tag in soup(_INLINE_TAGS):
        tag.unwrap()
    soup.smooth()
    root = soup.body or soup
    text = root.get_text("\n", strip=True)
    return title, text


def default_title(text: str) -> str:
    first = next((line.strip() for line in (text or "").splitlines() if line.strip()), "")
    if not first:
        return DEFAULT_PASTED_TITLE
    if len(first) <= MAX_TITLE:
        return first
    cut = first[: MAX_TITLE - 1].rsplit(" ", 1)[0].rstrip()
    return f"{cut}…"
