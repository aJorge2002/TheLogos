"""Checks a finished page the way a careful reviewer would before showing it to anyone.

Web Studio runs these on the HTML it just wrote and shows the result with the site. They read the page
itself, not the data it was built from, so they also catch a fault in the page builder. Each check is
``pass``, ``warn`` (something only the owner can add, such as a phone number) or ``fail``.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from backend.agora.sitebuilder import contrast

MAX_TITLE, MAX_DESCRIPTION = 70, 170
MAX_PAGE_BYTES = 3_000_000  # page and photos together: about 5 s on a slow phone connection


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lang = self.title = self.description = ""
        self.viewport = False
        self.headings: list[int] = []
        self.images: list[dict[str, str | None]] = []
        self.links: list[str] = []
        self.ids: list[str] = []
        self.loads: list[str] = []  # everything the browser would fetch
        self.scripts = 0
        self.landmarks: set[str] = set()
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if a.get("id"):
            self.ids.append(a["id"] or "")
        if tag == "html":
            self.lang = a.get("lang") or ""
        elif tag == "title":
            self._in_title = True
        elif tag == "meta":
            if a.get("name") == "description":
                self.description = a.get("content") or ""
            self.viewport = self.viewport or a.get("name") == "viewport"
        elif re.fullmatch(r"h[1-6]", tag):
            self.headings.append(int(tag[1]))
        elif tag == "img":
            self.images.append(a)
            self.loads.append(a.get("src") or "")
        elif tag == "a":
            self.links.append(a.get("href") or "")
        elif tag == "script" and a.get("type") != "application/ld+json":
            self.scripts += 1
        elif tag in ("link", "iframe", "source", "video", "audio", "embed"):
            self.loads.append(a.get("href") or a.get("src") or "")
        if tag in ("header", "nav", "main", "footer"):
            self.landmarks.add(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data


def check_page(html: str, folder: Path, *, accent: str, ink: str, facts: dict[str, Any]) -> list[dict[str, str]]:
    """``folder`` holds the page's images; ``accent``/``ink`` are the button colours; ``facts`` the known contacts."""
    page = _Page()
    page.feed(html)
    results: list[dict[str, str]] = []

    def add(label: str, problem: str = "", *, ok: str = "", warn: bool = False) -> None:
        results.append({"label": label, "status": ("warn" if warn else "fail") if problem else "pass", "detail": problem or ok})

    jumps = [f"h{a} to h{b}" for a, b in zip(page.headings, page.headings[1:]) if b > a + 1]
    one = page.headings.count(1)
    add("Headings", "; ".join(filter(None, [f"{one} main headings" if one != 1 else "", f"levels skipped: {', '.join(jumps)}" if jumps else ""])),
        ok=f"One main heading, {len(page.headings)} in order")

    absent = [i.get("src") or "?" for i in page.images if not (folder / (i.get("src") or "?")).is_file()]
    silent = [i.get("src") or "?" for i in page.images if not (i.get("alt") or "").strip()]
    add("Images", "; ".join(filter(None, [f"missing files: {', '.join(absent)}" if absent else "", f"no description: {', '.join(silent)}" if silent else ""])),
        ok=f"{len(page.images)} images, all present and described")

    dead = sorted({link for link in page.links if link.startswith("#") and link[1:] not in page.ids} | ({"an empty link"} if "" in page.links else set()))
    add("Links", f"lead nowhere: {', '.join(dead)}" if dead else "", ok=f"{len(page.links)} links, all lead somewhere")

    repeated = sorted({i for i in page.ids if page.ids.count(i) > 1})
    lacking = sorted({"header", "nav", "main", "footer"} - page.landmarks)
    add("Structure", "; ".join(filter(None, [f"repeated ids: {', '.join(repeated)}" if repeated else "", f"no {', '.join(lacking)}" if lacking else "",
                                             "" if page.lang else "no language set", "" if page.viewport else "not set up for phones"])),
        ok="Landmarks, language and phone layout set")

    ratio = contrast(accent, ink)
    add("Contrast", f"button text is {ratio:.1f}:1, below 4.5:1" if ratio < 4.5 else "", ok=f"Button text is {ratio:.1f}:1")

    outside = [u for u in page.loads if re.match(r"(https?:)?//", u)] + re.findall(r"url\(\s*['\"]?(?:https?:)?//[^)]*", html)
    add("Self-contained", "; ".join(filter(None, [f"loads from elsewhere: {', '.join(outside[:3])}" if outside else "", f"{page.scripts} scripts" if page.scripts else ""])),
        ok="No scripts and no outside requests")

    title, description = page.title.strip(), page.description.strip()
    add("Search result", "; ".join(filter(None, [
        "no title" if not title else f"title is {len(title)} characters" if len(title) > MAX_TITLE else "",
        "no description" if not description else f"description is {len(description)} characters" if len(description) > MAX_DESCRIPTION else ""])),
        ok="Title and description fit")

    weight = len(html.encode()) + sum((folder / (i.get("src") or "")).stat().st_size for i in page.images if (folder / (i.get("src") or "?")).is_file())
    add("Weight", f"{weight / 1e6:.1f} MB with photos" if weight > MAX_PAGE_BYTES else "", ok=f"{weight / 1e6:.1f} MB with photos")

    schemes = {"phone": "tel:", "email": "mailto:"}
    unlinked = [k for k, scheme in schemes.items() if facts.get(k) and not any(link.startswith(scheme) for link in page.links)]
    unknown = [label for key, label in (("phone", "phone number"), ("email", "email address"), ("location", "town or address")) if not facts.get(key)]
    if unlinked:
        add("Contact details", f"not clickable: {', '.join(unlinked)}")
    else:
        add("Contact details", f"still to add: {', '.join(unknown)}" if unknown else "", ok="Phone, email and town are on the page", warn=True)
    return results
