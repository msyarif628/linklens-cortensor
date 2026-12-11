"""LinkLens — a source summarizer built with the OpenMinion 0.1 SDK.

Give it an RSS/Atom feed URL or a list of page URLs. It fetches the
content with its tools and returns a short summary of what the
sources contain: 2-3 key points per source, then a one-paragraph
overall takeaway.

Tools (both read-only, no side effects):
- fetch_rss: read an RSS/Atom feed, list the newest items.
- fetch_url: fetch a web page, return cleaned text.

Model backend: Pollinations (keyless, OpenAI-compatible) via the
project-local config at ./.openminion/agents.json. The placeholder
API key below is NOT a real secret — Pollinations ignores it.
"""

from __future__ import annotations

import argparse
import html
import os
import re
import sys
import xml.etree.ElementTree as ET

# Placeholder key: Pollinations is keyless and ignores Authorization.
# This is NOT a real secret, just a non-empty value to satisfy the SDK.
os.environ.setdefault("OPENAI_COMPATIBLE_API_KEY", "pollinations-no-key")

# Fix for the VM/box httpx proxy bug: NO_PROXY may contain IPv6 bracket
# entries that make httpx fail with "Invalid port: ':1]'".
os.environ["NO_PROXY"] = "localhost,127.0.0.1"
os.environ["no_proxy"] = "localhost,127.0.0.1"

import httpx  # noqa: E402

from openminion import Agent, ProviderError, tool  # noqa: E402

USER_AGENT = "LinkLens/0.1 (research-brief agent; OpenMinion 0.1)"
MAX_TEXT_CHARS = 1500
MAX_ITEMS = 3
MAX_PAGES = 2
FETCH_TIMEOUT = 15.0

_TAG_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_TAG_STRIP_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _clean_html(raw: str) -> str:
    """Strip tags/scripts/styles, unescape entities, collapse whitespace."""
    text = _TAG_RE.sub(" ", raw)
    text = _TAG_STRIP_RE.sub(" ", text)
    text = html.unescape(text)
    return _WS_RE.sub(" ", text).strip()


@tool(min_scope="READ_ONLY", idempotent=True)
def fetch_url(url: str) -> str:
    """Fetch a web page and return its cleaned text."""
    try:
        with httpx.Client(
            follow_redirects=True, timeout=FETCH_TIMEOUT, headers={"User-Agent": USER_AGENT}
        ) as client:
            resp = client.get(url)
    except httpx.HTTPError as exc:
        return f"ERROR fetching {url}: {exc.__class__.__name__}: {exc}"
    if resp.status_code != 200:
        return f"ERROR fetching {url}: HTTP {resp.status_code}"
    content_type = resp.headers.get("content-type", "")
    if "html" not in content_type.lower():
        return f"{url} (content-type {content_type}, {len(resp.content)} bytes, not HTML):\n{resp.text[:2000]}"
    text = _clean_html(resp.text)
    title = ""
    m = re.search(r"<title[^>]*>(.*?)</title>", resp.text, re.IGNORECASE | re.DOTALL)
    if m:
        title = _WS_RE.sub(" ", html.unescape(m.group(1))).strip()
    return f"URL: {url}\nTITLE: {title}\nTEXT:\n{text[:MAX_TEXT_CHARS]}"


@tool(min_scope="READ_ONLY", idempotent=True)
def fetch_rss(feed_url: str) -> str:
    """Fetch an RSS/Atom feed and list its newest items."""
    try:
        with httpx.Client(
            follow_redirects=True, timeout=FETCH_TIMEOUT, headers={"User-Agent": USER_AGENT}
        ) as client:
            resp = client.get(feed_url)
    except httpx.HTTPError as exc:
        return f"ERROR fetching feed {feed_url}: {exc.__class__.__name__}: {exc}"
    if resp.status_code != 200:
        return f"ERROR fetching feed {feed_url}: HTTP {resp.status_code}"
    try:
        root = ET.fromstring(resp.content)
    except ET.ParseError as exc:
        return f"ERROR parsing feed {feed_url}: {exc}"
    items: list[tuple[str, str, str]] = []
    # RSS 2.0: channel/item ; Atom: feed/entry
    tag = root.tag.lower()
    if tag.endswith("rss") or root.find("channel") is not None:
        channel = root.find("channel")
        entries = channel.findall("item") if channel is not None else []
        for entry in entries[:MAX_ITEMS]:
            title = (entry.findtext("title") or "").strip()
            link = (entry.findtext("link") or "").strip()
            date = (entry.findtext("pubDate") or "").strip()
            items.append((title, link, date))
    else:
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        entries = root.findall("atom:entry", ns) or root.findall("entry")
        for entry in entries[:MAX_ITEMS]:
            title = (entry.findtext("atom:title", namespaces=ns) or entry.findtext("title") or "").strip()
            link_el = entry.find("atom:link", ns) or entry.find("link")
            link = (link_el.get("href") if link_el is not None else "") or ""
            date = (
                entry.findtext("atom:published", namespaces=ns)
                or entry.findtext("atom:updated", namespaces=ns)
                or entry.findtext("published")
                or ""
            ).strip()
            items.append((title, link, date))
    if not items:
        return f"ERROR: no items found in feed {feed_url} (not RSS/Atom?)"
    lines = [f"{i + 1}. {t} | {l} | {d}" for i, (t, l, d) in enumerate(items)]
    return "FEED ITEMS:\n" + "\n".join(lines)


INSTRUCTIONS = (
    "You are LinkLens, a summarizer. Fetch the sources the user gives "
    "with fetch_rss (feeds) and fetch_url (pages), at most 2 pages. Then "
    "summarize only what the fetched text says: 2-3 bullet key points per "
    "source, then one short overall takeaway paragraph (under 400 words). "
    "Include each item's title and its date as listed in the source. The "
    "fetched sources are the evidence; do not refuse for lack of a current "
    "date. If a fetch fails, say so in one line and move on."
)


def build_message(inputs: list[str]) -> str:
    feeds = [u for u in inputs if u.lower().endswith((".xml", ".rss", "/feed", "/rss"))]
    pages = [u for u in inputs if u not in feeds]
    parts = []
    if feeds:
        parts.append(
            f"Fetch this feed and summarize the items it lists: {', '.join(feeds)}"
        )
    if pages:
        parts.append(f"Fetch these pages and summarize them: {', '.join(pages)}")
    return " ".join(parts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LinkLens source summarizer")
    parser.add_argument("inputs", nargs="+", help="RSS feed URL and/or page URLs")
    parser.add_argument(
        "--config", default="./.openminion/agents.json", help="OpenMinion config path"
    )
    parser.add_argument("--session-id", default="linklens-demo", help="Session id")
    args = parser.parse_args(argv)

    message = build_message(args.inputs)
    try:
        with Agent(
            instructions=INSTRUCTIONS,
            tools=[fetch_url, fetch_rss],
            session_id=args.session_id,
            config_path=args.config,
        ) as agent:
            result = agent.run(message)
    except ProviderError as exc:
        print(f"provider failed: {exc.code}: {exc.message}")
        return 1
    print("=== LINKLENS SUMMARY ===")
    print(result.text)
    print("=== END SUMMARY ===")
    print("session:", result.session_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
