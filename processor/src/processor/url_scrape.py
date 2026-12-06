"""In-depth URL scraping for the knowledge repository.

Fetches an operator-provided URL, extracts the readable content (HTML -> text,
scripts/styles/nav stripped), and returns clean text suitable for chunking into
a KnowledgeRepo. This is the "scrape in depth" half of the knowledge repo —
the provided URLs carry context-specific detail (lab steps, tool setup,
scenario briefs) that the LAP doesn't have, and that content generation needs
to ground itself in.

Design:
  * stdlib + requests only (no headless browser in the default path; JS-heavy
    pages return their <noscript>/static content, which is usually the meat).
  * Respects timeouts + a sane user-agent; one failure never aborts the batch.
  * Returns a (url, title, text, ok, error) tuple so the caller can log + skip.
"""
from __future__ import annotations

import re
import html as _html
import urllib.request
import urllib.error
from dataclasses import dataclass


@dataclass
class ScrapeResult:
    url: str
    title: str = ""
    text: str = ""
    ok: bool = False
    error: str = ""
    bytes: int = 0


_TAG_STRIP_RE = re.compile(r"<(script|style|nav|header|footer|form|svg|noscript|iframe)[^>]*>.*?</\1>", re.S | re.I)
_BLOCK_RE = re.compile(r"</(p|div|li|tr|h[1-6]|section|article|table|pre|blockquote)>", re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"[ \t]+")
_MULTI_NL_RE = re.compile(r"\n{3,}")
_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)


def _clean_html(raw_html: str) -> str:
    """Strip scripts/styles/nav, block-level tags -> newlines, remaining tags,
    unescape entities, collapse whitespace."""
    t = _COMMENT_RE.sub(" ", raw_html)
    t = _TAG_STRIP_RE.sub(" ", t)
    t = _BLOCK_RE.sub("\n", t)
    t = _TAG_RE.sub(" ", t)
    t = _html.unescape(t)
    t = "\n".join(_WS_RE.sub(" ", line).strip() for line in t.splitlines())
    t = _MULTI_NL_RE.sub("\n\n", t)
    return t.strip()


def _title_from_html(raw_html: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", raw_html, re.S | re.I)
    if m:
        return _html.unescape(m.group(1)).strip()
    return ""


def scrape_url(url: str, timeout: int = 20, max_bytes: int = 2_000_000) -> ScrapeResult:
    """Fetch one URL + extract readable text. Never raises — returns ok=False
    on any failure so the caller can log + continue."""
    res = ScrapeResult(url=url)
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; TAFE-course-converter/1.0; +content-research)",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if "json" in ctype or "xml" in ctype or "api" in url.lower():
                # Not a human-readable page; still grab the body (may be useful JSON).
                body = resp.read(max_bytes).decode("utf-8", "ignore")
                res.text = body[:20000]
                res.ok = True
                res.bytes = len(body)
                return res
            raw = resp.read(max_bytes).decode("utf-8", "ignore")
            res.bytes = len(raw)
            res.title = _title_from_html(raw)
            res.text = _clean_html(raw)
            res.ok = bool(res.text.strip())
            if not res.ok:
                res.error = "no readable text extracted"
        return res
    except urllib.error.HTTPError as e:
        res.error = f"HTTP {e.code}"
        return res
    except urllib.error.URLError as e:
        res.error = f"URL error: {e.reason}"
        return res
    except Exception as e:  # noqa: BLE001 — never let one URL kill the batch
        res.error = f"{type(e).__name__}: {e}"
        return res


def scrape_many(urls: list[str], timeout: int = 20) -> list[ScrapeResult]:
    """Scrape a batch of URLs. Order-preserving; one failure never stops the rest."""
    out: list[ScrapeResult] = []
    for u in urls:
        out.append(scrape_url(u, timeout=timeout))
    return out
