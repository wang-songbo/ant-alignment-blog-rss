#!/usr/bin/env python3
"""Build an Atom feed for the Anthropic Alignment Science Blog.

The blog (https://alignment.anthropic.com/) has no feed of its own. This script
reads its index page, enriches new posts with metadata from the post pages
(Distill front matter: publishedDate, authors; og:image), remembers when each
post was first seen in state/posts.json, and writes docs/feed.xml.

Dates, in order of preference:
  1. publishedDate from the post page (day precision),
  2. the time this script first saw the post (hour precision, for new posts),
  3. for posts already listed when the feed was created: a time inside the
     month heading they are listed under, kept in the page's order.
"""
from __future__ import annotations

import argparse
import calendar
import json
import re
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse
from xml.etree import ElementTree as ET

from bs4 import BeautifulSoup

SITE = "https://alignment.anthropic.com/"
ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / "state" / "posts.json"
OUT_DIR = ROOT / "docs"
REPO = "wang-songbo/ant-alignment-blog-rss"
FEED_URL = "https://wang-songbo.github.io/ant-alignment-blog-rss/feed.xml"
USER_AGENT = f"alignment-blog-rss/1.0 (+https://github.com/{REPO})"
MIN_ENTRIES = 20          # refuse to publish if the page layout seems to have changed
MAX_META_ATTEMPTS = 3     # tries to read a post page before giving up on it
ATOM = "http://www.w3.org/2005/Atom"

MONTHS = {m: i for i, m in enumerate(calendar.month_name) if m}


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def fetch(url: str, timeout: int = 30) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode(r.headers.get_content_charset() or "utf-8", "replace")


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def month_bounds(label: str) -> tuple[datetime, datetime] | None:
    m = re.fullmatch(r"([A-Za-z]+)\s+(\d{4})", label.strip())
    if not m or m.group(1) not in MONTHS:
        return None
    year, month = int(m.group(2)), MONTHS[m.group(1)]
    start = datetime(year, month, 1, tzinfo=timezone.utc)
    last = calendar.monthrange(year, month)[1]
    end = datetime(year, month, last, 23, 59, 0, tzinfo=timezone.utc)
    return start, end


def parse_index(html: str) -> list[dict]:
    """Return listed posts, newest first, as the index page orders them."""
    soup = BeautifulSoup(html, "lxml")
    toc = soup.select_one("div.toc")
    if toc is None:
        raise SystemExit("Index page has no div.toc: layout changed?")
    posts, month = [], None
    for el in toc.find_all(["div", "a"], recursive=False):
        classes = el.get("class") or []
        if el.name == "div" and "date" in classes:
            month = clean(el.get_text())
            continue
        if el.name != "a" or not el.get("href"):
            continue
        title_el = el.find(["h3", "h2", "h4"])
        title = clean(title_el.get_text() if title_el else el.get_text())
        if not title:
            continue
        desc_el = el.select_one(".description")
        byline_el = el.select_one(".byline")
        posts.append({
            "url": urljoin(SITE, el["href"].strip()),
            "title": title,
            "summary": clean(desc_el.get_text()) if desc_el else "",
            "byline": clean(byline_el.get_text()) if byline_el else "",
            "kind": "paper" if "paper" in classes else "post",
            "month": month or "",
        })
    return posts


def parse_post_page(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    meta: dict = {}
    for sc in soup.find_all("script", type="text/json"):
        try:
            data = json.loads(sc.string or "")
        except ValueError:
            continue
        if isinstance(data, dict):
            if data.get("publishedDate"):
                meta["published"] = data["publishedDate"]
            names = [clean(a.get("author", "")) for a in data.get("authors") or [] if isinstance(a, dict)]
            if any(names):
                meta["authors"] = [n for n in names if n]
            break
    og = soup.find("meta", property="og:image")
    if og and og.get("content"):
        meta["image"] = urljoin(SITE, og["content"])
    return meta


def is_own_post(url: str) -> bool:
    return urlparse(url).netloc == urlparse(SITE).netloc


def resolve_dates(listed: list[dict], state: dict, bootstrap: bool, now: datetime) -> None:
    """Give every listed post a `published` time, kept in page order."""
    upper = now  # dates must not go past the newer post listed above
    for p in listed:
        rec = state[p["url"]]
        if not rec.get("published"):
            exact = rec.get("meta", {}).get("published")
            bounds = month_bounds(p["month"])
            if exact:
                dt = min(parse_iso(exact), parse_iso(rec["first_seen"]) if not bootstrap else now)
                rec["published"], rec["date_source"] = iso(dt), "page"
            elif not bootstrap or not rec.get("listed_at_bootstrap"):
                rec["published"], rec["date_source"] = rec["first_seen"], "first_seen"
            elif bounds:
                start, end = bounds
                dt = max(start, min(end, upper - timedelta(minutes=1)))
                rec["published"], rec["date_source"] = iso(dt), "month"
            else:
                rec["published"], rec["date_source"] = rec["first_seen"], "first_seen"
        upper = min(upper, parse_iso(rec["published"]))


def text_el(parent, tag, text=None, **attrs):
    el = ET.SubElement(parent, f"{{{ATOM}}}{tag}", {k.rstrip("_"): v for k, v in attrs.items()})
    if text is not None:
        el.text = text
    return el


def entry_html(p: dict, rec: dict) -> str:
    from html import escape
    parts = []
    if rec.get("meta", {}).get("image"):
        parts.append(f'<p><img src="{escape(rec["meta"]["image"])}" alt="" style="max-width:100%"/></p>')
    if p["summary"]:
        parts.append(f"<p>{escape(p['summary'])}</p>")
    authors = rec.get("meta", {}).get("authors")
    if authors:
        parts.append(f"<p><em>{escape(', '.join(authors))}</em></p>")
    elif p["byline"]:
        parts.append(f"<p><em>{escape(p['byline'])}</em></p>")
    host = urlparse(p["url"]).netloc
    parts.append(f'<p><a href="{escape(p["url"])}">Read on {escape(host)} →</a></p>')
    return "\n".join(parts)


def build_atom(listed: list[dict], state: dict) -> bytes:
    ET.register_namespace("", ATOM)
    feed = ET.Element(f"{{{ATOM}}}feed")
    text_el(feed, "title", "Alignment Science Blog (Anthropic)")
    text_el(feed, "subtitle", "Unofficial feed generated from alignment.anthropic.com. Not affiliated with Anthropic.")
    text_el(feed, "id", SITE)
    text_el(feed, "link", href=SITE, rel="alternate", type="text/html")
    text_el(feed, "link", href=FEED_URL, rel="self", type="application/atom+xml")
    text_el(feed, "icon", "https://www.anthropic.com/favicon.ico")
    author = text_el(feed, "author")
    text_el(author, "name", "Anthropic Alignment Science")
    text_el(feed, "generator", f"https://github.com/{REPO}")

    entries = sorted(listed, key=lambda p: state[p["url"]]["published"], reverse=True)
    latest = max((state[p["url"]].get("updated") or state[p["url"]]["published"]) for p in entries)
    text_el(feed, "updated", latest)  # derived from content, so unchanged runs produce identical files

    for p in entries:
        rec = state[p["url"]]
        e = text_el(feed, "entry")
        text_el(e, "title", p["title"], type="text")
        text_el(e, "id", p["url"])
        text_el(e, "link", href=p["url"], rel="alternate", type="text/html")
        text_el(e, "published", rec["published"])
        text_el(e, "updated", rec.get("updated") or rec["published"])
        authors = rec.get("meta", {}).get("authors")
        for name in authors or []:
            text_el(text_el(e, "author"), "name", name)
        if not authors and p["byline"]:
            text_el(text_el(e, "author"), "name", re.sub(r",?\s*\d{4}$", "", p["byline"]))
        if p["kind"] == "paper":
            text_el(e, "category", term="paper", label="Paper")
        if p["summary"]:
            text_el(e, "summary", p["summary"], type="text")
        text_el(e, "content", entry_html(p, rec), type="html")

    ET.indent(feed, space="  ")
    return b'<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(feed, encoding="utf-8") + b"\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--index-file", help="read the index page from this file instead of the web")
    ap.add_argument("--pages-dir", help="offline test: map post URLs to files in this dir (by slug)")
    ap.add_argument("--delay", type=float, default=1.0, help="seconds to wait between post page requests")
    args = ap.parse_args()

    now = utcnow()
    html = Path(args.index_file).read_text() if args.index_file else fetch(SITE)
    listed = parse_index(html)
    if len(listed) < MIN_ENTRIES:
        print(f"Only {len(listed)} posts found; refusing to publish (layout changed?)", file=sys.stderr)
        return 1
    seen_urls = set()
    listed = [p for p in listed if not (p["url"] in seen_urls or seen_urls.add(p["url"]))]

    state = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}
    bootstrap = not state
    new = [p for p in listed if p["url"] not in state]
    for p in new:
        state[p["url"]] = {"first_seen": iso(now), "listed_at_bootstrap": bootstrap}
    print(f"{len(listed)} listed, {len(new)} new{' (bootstrap)' if bootstrap else ''}")

    # Read post pages of our own site that we have not read yet (new posts, or earlier failures).
    for p in listed:
        rec = state[p["url"]]
        if not is_own_post(p["url"]) or "meta" in rec or rec.get("meta_attempts", 0) >= MAX_META_ATTEMPTS:
            continue
        try:
            if args.pages_dir:
                slug = urlparse(p["url"]).path.strip("/").replace("/", "_")
                f = Path(args.pages_dir) / f"{slug}.html"
                if not f.exists():
                    raise FileNotFoundError(f)
                page = f.read_text()
            else:
                page = fetch(p["url"])
                time.sleep(args.delay)
            rec["meta"] = parse_post_page(page)
            rec.pop("meta_attempts", None)
        except Exception as exc:  # keep going; retry on a later run
            rec["meta_attempts"] = rec.get("meta_attempts", 0) + 1
            print(f"  could not read {p['url']}: {exc}", file=sys.stderr)
            if rec["meta_attempts"] >= MAX_META_ATTEMPTS:
                rec["meta"] = {}

    # Title or summary edits on the index page count as updates of an existing entry.
    for p in listed:
        rec = state[p["url"]]
        snap = {"title": p["title"], "summary": p["summary"]}
        if rec.get("snapshot") and rec["snapshot"] != snap:
            rec["updated"] = iso(now)
        rec["snapshot"] = snap
        rec["month"] = p["month"]

    resolve_dates(listed, state, bootstrap, now)
    if bootstrap:
        for rec in state.values():
            rec.pop("listed_at_bootstrap", None)

    OUT_DIR.mkdir(exist_ok=True)
    (OUT_DIR / "feed.xml").write_bytes(build_atom(listed, state))
    STATE_FILE.parent.mkdir(exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
    print("wrote", OUT_DIR / "feed.xml")
    return 0


if __name__ == "__main__":
    sys.exit(main())
