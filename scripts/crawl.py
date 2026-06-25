#!/usr/bin/env python3
"""Crawl web novels chapter-by-chapter. Site-agnostic with per-host adapters."""

from __future__ import annotations

import argparse
import re
import sys
import time
import urllib.parse
from pathlib import Path

try:
    import cloudscraper
except ImportError:
    import subprocess

    subprocess.check_call([sys.executable, "-m", "pip", "install", "-q",
                           "cloudscraper", "beautifulsoup4", "lxml"])
    import cloudscraper

from bs4 import BeautifulSoup


def make_session(host: str):
    s = cloudscraper.create_scraper(
        browser={"browser": "chrome", "platform": "darwin", "desktop": True},
        delay=10,
    )
    s.headers.update({
        "Accept-Language": "en-US,en;q=0.9",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Upgrade-Insecure-Requests": "1",
    })
    return s


def fetch_url(session, url: str, retries: int = 5, timeout: int = 30) -> str:
    """GET with retry on Cloudflare 403/503."""
    last_err = None
    for attempt in range(retries):
        try:
            r = session.get(url, timeout=timeout)
            if r.status_code == 200 and "Just a moment" not in r.text[:500]:
                return r.text
            # Cloudflare challenge page or block
            last_err = f"HTTP {r.status_code} / Cloudflare challenge"
        except Exception as e:
            last_err = str(e)
        wait = 5 * (attempt + 1)
        time.sleep(wait)
    raise RuntimeError(f"Could not fetch {url} after {retries} attempts: {last_err}")


def write_chapter(path: Path, label: str, title: str, body: str) -> None:
    header = f"{'=' * 60}\n{label}\n{title}\n{'=' * 60}\n\n"
    path.write_text(header + body + "\n", encoding="utf-8")


# ---------- adapters ----------

class FanfictionNetAdapter:
    """fanfiction.net (and m.fanfiction.net)."""

    def __init__(self, url: str, session):
        self.url = url
        self.s = session
        parsed = urllib.parse.urlparse(url)
        m = re.search(r"/s/(\d+)(?:/(\d+))?", parsed.path)
        if not m:
            raise ValueError(f"Not a fanfiction.net story URL: {url}")
        self.story_id = m.group(1)
        self.start_chapter = int(m.group(2)) if m.group(2) else 1
        self.base = f"https://www.fanfiction.net/s/{self.story_id}"

    def chapter_url(self, n: int) -> str:
        return f"{self.base}/{n}/"

    def total_chapters(self) -> int:
        html = fetch_url(self.s, self.chapter_url(self.start_chapter))
        soup = BeautifulSoup(html, "lxml")
        sel = soup.select_one("#chap_select")
        if sel:
            opts = sel.select("option")
            if opts:
                return len(opts)
        return self.start_chapter

    def fetch(self, n: int) -> tuple[str, str, str]:
        html = fetch_url(self.s, self.chapter_url(n))
        soup = BeautifulSoup(html, "lxml")
        story = soup.select_one("#storytext")
        if not story:
            raise RuntimeError(f"ch{n}: no #storytext")
        body = story.get_text(separator="\n\n", strip=True)

        page_title = soup.find("title")
        title = page_title.text.split(",")[0].strip() if page_title else f"Chapter {n}"

        label = f"Chapter {n}"
        sel = soup.select_one("#chap_select")
        if sel:
            for opt in sel.select("option"):
                if opt.get("value") == str(n):
                    label = opt.text.strip()
                    break
        return label, title, body


class AO3Adapter:
    """archiveofourown.org."""

    def __init__(self, url: str, session):
        self.url = url
        self.s = session
        parsed = urllib.parse.urlparse(url)
        m = re.search(r"/works/(\d+)(?:/chapters/(\d+))?", parsed.path)
        if not m:
            raise ValueError(f"Not an AO3 work URL: {url}")
        self.work_id = m.group(1)
        self.start_chapter = 1
        self.chapter_ids: list[str] = []

    def _load_index(self):
        r = fetch_url(self.s, f"https://archiveofourown.org/works/{self.work_id}?view_full_work=true")
        soup = BeautifulSoup(r, "lxml")
        opts = soup.select("#chapter_index select option")
        self.chapter_ids = [o.get("value") for o in opts if o.get("value")]
        if not self.chapter_ids:
            # single-chapter work
            self.chapter_ids = [str(self.work_id)]

    def total_chapters(self) -> int:
        if not self.chapter_ids:
            self._load_index()
        return len(self.chapter_ids)

    def chapter_url(self, n: int) -> str:
        if not self.chapter_ids:
            self._load_index()
        cid = self.chapter_ids[n - 1]
        return f"https://archiveofourown.org/works/{self.work_id}/chapters/{cid}"

    def fetch(self, n: int) -> tuple[str, str, str]:
        r = fetch_url(self.s, self.chapter_url(n))
        soup = BeautifulSoup(r.text, "lxml")
        body_div = soup.select_one("div.userstuff") or soup.select_one("#chapters")
        if not body_div:
            raise RuntimeError(f"ch{n}: no .userstuff")
        body = body_div.get_text(separator="\n\n", strip=True)

        title_el = soup.select_one(".chapter .title") or soup.find("title")
        title = title_el.get_text(strip=True) if title_el else f"Chapter {n}"
        label = f"Chapter {n}"
        return label, title, body


class RoyalRoadAdapter:
    """royalroad.com."""

    def __init__(self, url: str, session):
        self.url = url
        self.s = session
        parsed = urllib.parse.urlparse(url)
        m = re.search(r"/fiction/(\d+)", parsed.path)
        if not m:
            raise ValueError(f"Not a Royal Road fiction URL: {url}")
        self.fiction_id = m.group(1)
        cm = re.search(r"/chapter/(\d+)/", parsed.path)
        self.start_chapter = 1  # resolved after loading chapter list
        self.chapter_urls: list[str] = []

    def _load_index(self):
        r = fetch_url(self.s, f"https://www.royalroad.com/fiction/{self.fiction_id}")
        soup = BeautifulSoup(r, "lxml")
        links = soup.select("a[href*='/chapter/']")
        seen, urls = [], []
        for a in links:
            href = a.get("href")
            if href and "/chapter/" in href and href not in seen:
                seen.append(href)
                urls.append(urllib.parse.urljoin("https://www.royalroad.com/", href))
        self.chapter_urls = urls

    def total_chapters(self) -> int:
        if not self.chapter_urls:
            self._load_index()
        return len(self.chapter_urls)

    def chapter_url(self, n: int) -> str:
        if not self.chapter_urls:
            self._load_index()
        return self.chapter_urls[n - 1]

    def fetch(self, n: int) -> tuple[str, str, str]:
        r = fetch_url(self.s, self.chapter_url(n))
        soup = BeautifulSoup(r.text, "lxml")
        body = soup.select_one(".chapter-content") or soup.select_one("div.chapter-content")
        if not body:
            raise RuntimeError(f"ch{n}: no .chapter-content")
        body = body.get_text(separator="\n\n", strip=True)
        t = soup.select_one("h1") or soup.find("title")
        title = t.get_text(strip=True) if t else f"Chapter {n}"
        return f"Chapter {n}", title, body


class GenericAdapter:
    """Fallback: extract longest <article>/<div> and follow rel=next."""

    NEXT_TEXT = re.compile(r"next|next chapter|下一章|次の章|下一页|次へ", re.I)

    def __init__(self, url: str, session):
        self.url = url
        self.s = session
        self._cache: dict[int, tuple[str, str, str, str | None]] = {}
        self._explored_to = 0

    def _extract(self, html: str) -> tuple[str, str, str, str | None]:
        soup = BeautifulSoup(html, "lxml")
        candidates = soup.select("article, div, section") or [soup]
        best, best_count = soup, 0
        for el in candidates:
            count = len(el.find_all("p", recursive=True))
            if count > best_count:
                best, best_count = el, count
        body = best.get_text(separator="\n\n", strip=True)
        t = soup.find("title")
        title = t.get_text(strip=True) if t else "Untitled"
        # next link
        next_url = None
        link = soup.select_one("link[rel='next']")
        if link and link.get("href"):
            next_url = urllib.parse.urljoin(self.url, link.get("href"))
        if not next_url:
            for a in soup.find_all("a"):
                href = a.get("href")
                if href and self.NEXT_TEXT.search(a.get_text()):
                    next_url = urllib.parse.urljoin(self.url, href)
                    break
        return f"Chapter {self._explored_to}", title, body, next_url

    def total_chapters(self) -> int:
        # walk the chain to count
        n = 0
        cur = self.url
        seen = set()
        while cur and cur not in seen:
            seen.add(cur)
            r = fetch_url(self.s, cur)
            self._explored_to = n + 1
            label, title, body, nxt = self._extract(r)
            self._cache[n + 1] = (label, title, body, nxt)
            n += 1
            cur = nxt
        return n

    def fetch(self, n: int) -> tuple[str, str, str]:
        if n in self._cache:
            label, title, body, _ = self._cache[n]
            return label, title, body
        # not pre-fetched: caller asked for n beyond what we explored
        raise RuntimeError(f"Generic adapter cannot jump to ch{n}; explore from start.")


ADAPTERS = {
    "fanfiction.net": FanfictionNetAdapter,
    "m.fanfiction.net": FanfictionNetAdapter,
    "archiveofourown.org": AO3Adapter,
    "www.archiveofourown.org": AO3Adapter,
    "royalroad.com": RoyalRoadAdapter,
    "www.royalroad.com": RoyalRoadAdapter,
}


def pick_adapter(url: str):
    host = urllib.parse.urlparse(url).netloc.lower()
    for h, cls in ADAPTERS.items():
        if host == h or host.endswith("." + h):
            return cls
    return GenericAdapter


def main():
    ap = argparse.ArgumentParser(description="Crawl web novel chapters.")
    ap.add_argument("--url", required=True, help="Story or chapter URL")
    ap.add_argument("--start", type=int, default=None, help="Start chapter (default: from URL or 1)")
    ap.add_argument("--end", type=int, default=None, help="End chapter (default: last)")
    ap.add_argument("--out", required=True, help="Output directory")
    ap.add_argument("--delay", type=float, default=1.5, help="Seconds between fetches")
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    cls = pick_adapter(args.url)
    session = make_session(urllib.parse.urlparse(args.url).netloc)
    adapter = cls(args.url, session)

    start = args.start if args.start is not None else getattr(adapter, "start_chapter", 1)
    total = adapter.total_chapters()
    end = args.end if args.end is not None else total
    if end < start:
        end = start

    print(f"Adapter: {cls.__name__}")
    print(f"Range: {start}–{end} of {total}")
    print(f"Output: {out}")

    combined_parts = []
    for n in range(start, end + 1):
        path = out / f"ch{n:03d}.txt"
        if path.exists() and path.stat().st_size > 100:
            print(f"[{n}/{end}] skip (exists)")
            combined_parts.append(path.read_text(encoding="utf-8"))
            continue
        print(f"[{n}/{end}] fetching...")
        label, title, body = adapter.fetch(n)
        write_chapter(path, label, title, body)
        print(f"  -> {label} ({len(body)} chars)")
        combined_parts.append(path.read_text(encoding="utf-8"))
        time.sleep(args.delay)

    (out / "full_text.txt").write_text("\n\n".join(combined_parts), encoding="utf-8")
    print(f"Done. {end - start + 1} chapters -> {out}")


if __name__ == "__main__":
    main()
