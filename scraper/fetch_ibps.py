#!/usr/bin/env python3
"""
Automated IBPS Job Updates Scraper & Categorizer (Zero External Dependencies).

Uses only Python 3.12 standard library (urllib, html.parser, xml.etree) so it
runs instantaneously in GitHub Actions with zero pip install overhead.

Fetches latest notifications, admit cards/call letters, results/scorecards,
and important notices from official ibps.in pages (with automatic active-CRP
link discovery and WordPress REST API fallback), plus optional Google News
RSS fallback for resilience when ibps.in temporarily rate-limits CI runners.

Outputs:
  - data/updates.json    (merged, deduplicated, categorized updates)
  - data/feed.xml        (valid RSS 2.0 feed of the latest 50 updates)
  - data/status.json     (automation run telemetry & source health)
  - data/new_items.json  (newly discovered items from this run for alerts)
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import format_datetime, parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse, urlunparse

# Official seed entry points. Sub-pages (e.g., CRP-PO/MT-XVI, CRP-CSA-XVI)
# are discovered dynamically from homepage and category menus so year-to-year
# cycle rollovers require zero code changes.
BASE_URL = "https://www.ibps.in/"
SEED_PAGES = [
    "https://www.ibps.in/",
    "https://www.ibps.in/index.php/crp-po-mt/",
    "https://www.ibps.in/index.php/clerical-cadre/",
    "https://www.ibps.in/index.php/crp-rrbs/",
    "https://www.ibps.in/index.php/specialist-officers/",
    "https://www.ibps.in/index.php/career/",
]
WP_API_PAGES_URL = (
    "https://www.ibps.in/wp-json/wp/v2/pages"
    "?per_page=25&orderby=modified&order=desc"
    "&_fields=title,link,modified_gmt,content"
)
GOOGLE_NEWS_RSS_URL = (
    "https://news.google.com/rss/search"
    "?q=site:ibps.in+OR+%22IBPS%22+(result+OR+%22admit+card%22+OR+%22call+letter%22"
    "+OR+notification+OR+scorecard+OR+corrigendum+OR+vacancy)+when:7d"
    "&hl=en-IN&gl=IN&ceid=IN:en"
)

OFFICIAL_DOMAINS = {"ibps.in", "www.ibps.in", "ibpsreg.ibps.in", "cgrs.ibps.in"}
MAX_STORED_UPDATES = 400
MAX_DISCOVERED_PAGES = 16
MAX_RSS_ITEMS = 50
REQUEST_TIMEOUT = 22
REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-IN,en-GB;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip",
    "Cache-Control": "no-cache",
}

IGNORED_TEXT_EXACT = {
    "home",
    "overview",
    "about us",
    "organisation",
    "organization",
    "board",
    "governing board",
    "highlights",
    "strengths",
    "academics",
    "gallery",
    "contact us",
    "contact",
    "careers",
    "career",
    "tenders",
    "tender",
    "faq",
    "faqs",
    "privacy policy",
    "terms",
    "disclaimer",
    "sitemap",
    "site map",
    "rti",
    "csr",
    "archive",
    "archives",
    "read more",
    "view all",
    "more",
    "click here",
    "skip to content",
    "director's message",
    "former chairmen",
    "about the founders",
    "crp po/mt",
    "crp clerical cadre",
    "crp rrb",
    "crp rrbs",
    "crp specialist officer",
    "crp specialist officers",
    "crp - po/mt",
    "crp - clerical cadre",
    "crp - rrb",
    "crp - specialist officers",
    "common recruitment process",
    "back",
    "top",
    "menu",
    "search",
    "hindi",
    "english",
}

DISCOVERY_PATH_KEYWORDS = (
    "crp-",
    "crp_",
    "po-mt",
    "po_mt",
    "clerical",
    "clerk",
    "csa",
    "rrb",
    "specialist",
    "spl-",
    "notification",
    "corrigendum",
    "career",
    "recruitment",
    "result",
    "call-letter",
    "admit",
    "score",
    "tender",
)

UPDATE_KEYWORDS = (
    "crp",
    "po/mt",
    "po-mt",
    "clerk",
    "csa",
    "customer service associate",
    "rrb",
    "office assistant",
    "officer scale",
    "specialist officer",
    "spl-",
    "spl ",
    "result",
    "scorecard",
    "score card",
    "scores",
    "cut-off",
    "cutoff",
    "admit card",
    "call letter",
    "hall ticket",
    "interview",
    "preliminary",
    "prelims",
    "main exam",
    "mains",
    "allotment",
    "reserve list",
    "notification",
    "advertisement",
    "advt",
    "corrigendum",
    "vacancy",
    "vacancies",
    "annexure",
    "recruitment",
    "apply online",
    "registration",
    "handout",
    "information handout",
    "scribe",
    "aadhaar",
    "calendar",
    "tentative calendar",
    "caution",
    "fraud",
    "notice",
    "tender",
    "rfp",
    "walk-in",
    "cgrs",
    "grievance",
    "mock test",
    "process for arriving",
    "date of examination",
    "exam date",
    "extension",
    "revised",
    "shortlist",
    "waitlist",
    "pre-exam training",
)

MONTH_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

MARQUEE_CLASS_HINTS = ("marquee", "news-ticker", "ticker", "latest-updates", "scroll-news", "announcements")
CONTAINER_TAGS = {"li", "tr", "p"}
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}


class _AnchorExtractor(HTMLParser):
    """Lightweight stdlib HTML parser extracting links with context flags."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, bool, bool]] = []  # (tag, is_chrome, is_marquee)
        self.container_texts: list[list[str]] = []
        self.current_anchor: dict[str, Any] | None = None
        self.links: list[dict[str, Any]] = []
        self.in_ignored_block = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in {"script", "style", "noscript"}:
            self.in_ignored_block += 1
            return

        attr_map = {k.lower(): (v or "") for k, v in attrs}
        cls_id = f"{attr_map.get('class', '')} {attr_map.get('id', '')}".lower()

        is_chrome = tag in {"nav", "footer"} or (self.stack[-1][1] if self.stack else False)
        is_marquee = (
            tag == "marquee"
            or any(hint in cls_id for hint in MARQUEE_CLASS_HINTS)
            or (self.stack[-1][2] if self.stack else False)
        )

        if tag not in VOID_TAGS:
            self.stack.append((tag, is_chrome, is_marquee))

        if tag in CONTAINER_TAGS:
            self.container_texts.append([])

        if tag == "a" and "href" in attr_map:
            self.current_anchor = {
                "href": attr_map["href"],
                "parts": [],
                "in_chrome": is_chrome,
                "in_marquee": is_marquee,
                "container_depth": len(self.container_texts) - 1,
            }

    def handle_data(self, data: str) -> None:
        if self.in_ignored_block > 0:
            return
        if self.current_anchor is not None:
            self.current_anchor["parts"].append(data)
        if self.container_texts:
            self.container_texts[-1].append(data)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in {"script", "style", "noscript"}:
            self.in_ignored_block = max(0, self.in_ignored_block - 1)
            return

        if tag == "a" and self.current_anchor is not None:
            ctx_text = ""
            depth = self.current_anchor["container_depth"]
            if 0 <= depth < len(self.container_texts):
                ctx_text = " ".join(self.container_texts[depth])
            self.links.append(
                {
                    "href": self.current_anchor["href"],
                    "text": " ".join(self.current_anchor["parts"]),
                    "context_text": ctx_text,
                    "in_chrome": self.current_anchor["in_chrome"],
                    "in_marquee": self.current_anchor["in_marquee"],
                }
            )
            self.current_anchor = None

        if tag in CONTAINER_TAGS and self.container_texts:
            popped = self.container_texts.pop()
            # Propagate text upward if nested (e.g., <p> inside <li>)
            if self.container_texts:
                self.container_texts[-1].extend(popped)

        # Unwind tag stack safely on imperfect real-world HTML
        for idx in range(len(self.stack) - 1, -1, -1):
            if self.stack[idx][0] == tag:
                del self.stack[idx:]
                break


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(dt: datetime | None = None) -> str:
    value = dt or utc_now()
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def clean_text(raw: str) -> str:
    """Normalize whitespace, strip invisible chars and trailing 'New!' badges."""
    text = html.unescape(raw or "")
    text = re.sub(r"[\u200b\u200c\u200d\ufeff\xa0]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s*[\(\[]?\s*(?:new|NEW|New)\s*!?\s*[\)\]]?$", "", text).strip()
    return text


def is_official_host(host: str) -> bool:
    clean = (host or "").lower().split(":")[0]
    return clean in OFFICIAL_DOMAINS or clean.endswith(".ibps.in")


def normalize_url(url: str, base_url: str = BASE_URL) -> str:
    """Resolve relative URLs and strip fragments."""
    if not url:
        return ""
    stripped = url.strip()
    if stripped.lower().startswith(("javascript:", "mailto:", "tel:", "#")):
        return ""
    resolved = urljoin(base_url, stripped)
    parsed = urlparse(resolved)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    scheme = "https" if is_official_host(parsed.netloc) else parsed.scheme
    path = parsed.path or "/"
    return urlunparse((scheme, parsed.netloc.lower(), path, "", parsed.query, ""))


def _valid_date(year: int, month: int, day: int) -> bool:
    try:
        dt = datetime(year, month, day)
    except ValueError:
        return False
    return 2020 <= dt.year <= utc_now().year + 2


def extract_date(text: str, url: str = "") -> str | None:
    """Extract YYYY-MM-DD publication date from text or PDF filename."""
    haystacks = [text, url.rsplit("/", 1)[-1]]
    for hay in haystacks:
        if not hay:
            continue
        m = re.search(r"\b(0?[1-9]|[12]\d|3[01])[./-](0?[1-9]|1[0-2])[./-](20\d{2})\b", hay)
        if m:
            day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if _valid_date(year, month, day):
                return f"{year:04d}-{month:02d}-{day:02d}"

        m = re.search(
            r"\b(0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?\s+"
            r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|"
            r"jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|"
            r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)[,]?\s+(20\d{2})\b",
            hay,
            re.IGNORECASE,
        )
        if m:
            day, month, year = int(m.group(1)), MONTH_MAP[m.group(2).lower()], int(m.group(3))
            if _valid_date(year, month, day):
                return f"{year:04d}-{month:02d}-{day:02d}"

        m = re.search(
            r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|"
            r"jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|"
            r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+"
            r"(0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?[,]?\s+(20\d{2})\b",
            hay,
            re.IGNORECASE,
        )
        if m:
            month, day, year = MONTH_MAP[m.group(1).lower()], int(m.group(2)), int(m.group(3))
            if _valid_date(year, month, day):
                return f"{year:04d}-{month:02d}-{day:02d}"

        m = re.search(r"(?<!\d)(0?[1-9]|[12]\d|3[01])[._-](0?[1-9]|1[0-2])[._-](2\d)(?!\d)", hay)
        if m:
            day, month, year = int(m.group(1)), int(m.group(2)), 2000 + int(m.group(3))
            if _valid_date(year, month, day):
                return f"{year:04d}-{month:02d}-{day:02d}"

    return None


def detect_category(title: str, url: str = "") -> str:
    """Classify an update into one of the four Sarkari-style portal categories."""
    low = f"{title} {url}".lower()

    if any(
        kw in low
        for kw in (
            "scorecard",
            "score card",
            "scores of online",
            "result",
            "provisional allotment",
            "reserve list",
            "combined result",
            "cut-off",
            "cutoff",
            "cut off",
            "marks of",
            "shortlisted candidates",
            "selected candidates",
            "waitlist",
            "final allotment",
            "view scores",
            "resopcla",
            "scyda",
        )
    ):
        return "results"

    if any(
        kw in low
        for kw in (
            "admit card",
            "call letter",
            "hall ticket",
            "pre-exam training",
            "pre exam training",
            "interview call",
            "information handout",
            "mock link",
            "mock test",
            "download admit",
            "download call",
        )
    ):
        return "admit-card"

    if any(
        kw in low
        for kw in (
            "fraud alert",
            "caution",
            "fake website",
            "calendar",
            "tender",
            "rfp",
            "expression of interest",
            "cgrs",
            "grievance",
            "process for arriving",
            "aadhaar",
            "dcad_",
            "scribe declaration",
            "guidelines",
            "important notice",
            "notice dated",
            "corrigendum",
            "postponed",
            "cancellation",
            "press release",
            "frequently asked",
            "faq",
        )
    ) and not any(
        kw in low for kw in ("indicative vacanc", "vacancies revised", "apply online", "online registration")
    ):
        return "important-notices"

    if any(
        kw in low
        for kw in (
            "apply online",
            "recruitment",
            "notification",
            "advertisement",
            "advt",
            "vacancy",
            "vacancies",
            "indicative vacanc",
            "online registration",
            "extension of last date",
            "last date extended",
            "career",
            "walk-in",
            "application reprint",
            "reprint application",
            "post of",
            "engagement of",
        )
    ):
        return "latest-jobs"

    return "important-notices"


def detect_exam(title: str, url: str = "") -> str:
    """Identify the IBPS exam track for filtering."""
    low = f"{title} {url}".lower()
    if any(kw in low for kw in ("rrb", "regional rural", "office assistant", "officer scale", "rrbxv", "rrboaxv", "rrbxiv")):
        return "RRB"
    if any(kw in low for kw in ("csa", "customer service associate", "clerical", "clerk", "csaxvi", "csaxv")):
        return "Clerk / CSA"
    if any(kw in low for kw in ("specialist officer", "crp-spl", "crp spl", "spl-xv", "spl-xvi", "spl-xvii", "crpspx", "crp so", "ibps so")):
        return "SO"
    if any(kw in low for kw in ("po/mt", "po-mt", "probationary officer", "management trainee", "crppox", "ibps po")):
        return "PO / MT"
    return "Other / General"


def detect_crp_cycle(title: str) -> str | None:
    patterns = [
        r"\b(CRP[\s\-]+(?:PO/MT|CSA|RRBs?|SPL|Clerks?|Clerical(?:\s+Cadre)?)[\s\-]+[IVX]{2,5})\b",
        r"\b(CRP[\s\-]+[IVX]{2,5})\b",
    ]
    for pat in patterns:
        m = re.search(pat, title, re.IGNORECASE)
        if m:
            label = re.sub(r"\s+", " ", m.group(1)).strip().upper()
            return label.replace("RRBS", "RRBs").replace("CLERKS", "Clerks")
    return None


def extract_vacancies(title: str) -> str | None:
    m = re.search(r"\b(\d{1,3}(?:,\d{2,3})+|\d{3,6})\s+(?:indicative\s+)?(?:vacanc(?:y|ies)|posts?)\b", title, re.IGNORECASE)
    return m.group(1) if m else None


def detect_link_type(url: str, source_type: str = "official") -> str:
    if source_type == "press_alert":
        return "News"
    low = url.lower()
    if ".pdf" in low or "loadpdf.php" in low:
        return "PDF"
    if "ibpsreg.ibps.in" in low or "cgrs.ibps.in" in low:
        return "Portal"
    return "Notice"


def make_id(url: str, title: str) -> str:
    norm_t = re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()
    norm_u = re.sub(r"/+$", "", url.lower().strip())
    digest = hashlib.sha1(f"{norm_u}|{norm_t}".encode("utf-8")).hexdigest()[:12]
    return f"ibps-{digest}"


def is_noise_link(title: str, url: str) -> bool:
    if not title or not url:
        return True
    low_t = title.lower().strip(" -–—:•»›|")
    if low_t in IGNORED_TEXT_EXACT:
        return True
    if len(low_t) < 12 and ".pdf" not in url.lower():
        return True
    if low_t.startswith(("copyright", "powered by", "designed by", "skip to")):
        return True
    path_low = urlparse(url).path.lower()
    if path_low.endswith((".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".css", ".js", ".ico", ".zip")):
        return True
    return False


def is_relevant_update(title: str, url: str, from_marquee: bool = False) -> bool:
    if is_noise_link(title, url):
        return False
    low = f"{title} {url}".lower()
    if from_marquee or ".pdf" in low or "ibpsreg.ibps.in" in low or "cgrs.ibps.in" in low:
        return True
    return any(kw in low for kw in UPDATE_KEYWORDS)


def parse_ibps_html(page_html: str, page_url: str, scraped_at: str | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    """
    Parse an IBPS HTML page using stdlib HTMLParser and return
    (updates, discovered_subpage_urls).
    """
    parser = _AnchorExtractor()
    parser.feed(page_html)
    parser.close()

    now_iso = scraped_at or iso_utc()
    default_date = now_iso[:10]

    discovered: list[str] = []
    seen_disc: set[str] = set()
    updates: list[dict[str, Any]] = []
    seen_local: set[str] = set()

    for link in parser.links:
        href = normalize_url(link["href"], page_url)
        if not href:
            continue
        parsed = urlparse(href)
        title = clean_text(link["text"])

        # Sub-page discovery on ibps.in for automatic year-to-year CRP rollover
        if parsed.netloc in {"www.ibps.in", "ibps.in"} and ".pdf" not in parsed.path.lower():
            low_path = parsed.path.lower()
            low_text = title.lower()
            if (
                any(k in low_path or k in low_text for k in DISCOVERY_PATH_KEYWORDS)
                and not any(skip in low_path for skip in ("wp-admin", "wp-login", "feed", "tag/", "author/", "old"))
                and href not in seen_disc
                and href != page_url
            ):
                seen_disc.add(href)
                discovered.append(href)

        if link["in_chrome"] and not link["in_marquee"] and ".pdf" not in href.lower() and "ibpsreg.ibps.in" not in href.lower():
            continue

        if title.lower() in {"click here", "download", "view", "link", "here", "details"}:
            ctx = clean_text(link["context_text"])
            if 15 <= len(ctx) <= 260:
                title = ctx

        if not is_relevant_update(title, href, from_marquee=link["in_marquee"]):
            continue

        uid = make_id(href, title)
        if uid in seen_local:
            continue
        seen_local.add(uid)

        pub_date = extract_date(title, href)
        if not pub_date and link["context_text"]:
            pub_date = extract_date(clean_text(link["context_text"]), href)

        host = parsed.netloc.lower()
        official = is_official_host(host)
        source_type = "official" if official else "external"
        source_label = host.removeprefix("www.") if host else "ibps.in"

        updates.append(
            {
                "id": uid,
                "title": title[:280],
                "url": href,
                "category": detect_category(title, href),
                "exam": detect_exam(title, href),
                "crp_cycle": detect_crp_cycle(title),
                "published_date": pub_date or default_date,
                "first_seen": now_iso,
                "last_seen": now_iso,
                "source": source_label,
                "source_type": source_type,
                "link_type": detect_link_type(href, source_type),
                "vacancies": extract_vacancies(title),
                "verified": official,
                "summary": "",
            }
        )

    return updates, discovered


def parse_google_news_rss(xml_text: str, scraped_at: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    now_iso = scraped_at or iso_utc()
    items: list[dict[str, Any]] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return items

    for elem in root.findall("./channel/item")[: limit * 2]:
        raw_title = clean_text(elem.findtext("title") or "")
        link = normalize_url(elem.findtext("link") or "")
        pub_raw = elem.findtext("pubDate") or ""
        source_el = elem.find("source")
        publisher = clean_text(source_el.text if source_el is not None and source_el.text else "Press Alert")

        if not raw_title or not link or "ibps" not in raw_title.lower():
            continue

        title = re.sub(r"\s+-\s+[^-]{2,45}$", "", raw_title).strip() or raw_title
        pub_date = now_iso[:10]
        if pub_raw:
            try:
                pub_date = parsedate_to_datetime(pub_raw).astimezone(timezone.utc).strftime("%Y-%m-%d")
            except (TypeError, ValueError):
                extracted = extract_date(raw_title)
                if extracted:
                    pub_date = extracted

        is_official = is_official_host(urlparse(link).netloc)
        source_type = "official" if is_official else "press_alert"

        items.append(
            {
                "id": make_id(link, title),
                "title": title[:260],
                "url": link,
                "category": detect_category(title, link),
                "exam": detect_exam(title, link),
                "crp_cycle": detect_crp_cycle(title),
                "published_date": pub_date,
                "first_seen": now_iso,
                "last_seen": now_iso,
                "source": publisher if not is_official else urlparse(link).netloc.removeprefix("www."),
                "source_type": source_type,
                "link_type": detect_link_type(link, source_type),
                "vacancies": extract_vacancies(title),
                "verified": is_official,
                "summary": f"Reported via {publisher}. Always confirm details directly on www.ibps.in.",
            }
        )
        if len(items) >= limit:
            break

    return items


def fetch_url(url: str, retries: int = 1) -> tuple[str | None, str | None]:
    """Fetch URL with stdlib urllib + gzip support + polite retry."""
    last_err = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers=REQUEST_HEADERS)
        try:
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                charset = resp.headers.get_content_charset() or "utf-8"
                return raw.decode(charset, errors="replace"), None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
    return None, last_err


def _title_day_sig(title: str, pub_date: str) -> tuple[str, str]:
    norm = re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()
    return (norm[:90], (pub_date or "")[:10])


def merge_updates(
    existing: list[dict[str, Any]],
    incoming: list[dict[str, Any]],
    max_items: int = MAX_STORED_UPDATES,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    by_id: dict[str, dict[str, Any]] = {}
    by_title_day: dict[tuple[str, str], str] = {}

    for item in existing:
        item_id = item.get("id") or make_id(item.get("url", ""), item.get("title", ""))
        item["id"] = item_id
        by_id[item_id] = dict(item)
        by_title_day[_title_day_sig(item.get("title", ""), item.get("published_date", ""))] = item_id

    new_items: list[dict[str, Any]] = []

    for item in incoming:
        uid = item["id"]
        sig = _title_day_sig(item.get("title", ""), item.get("published_date", ""))

        if uid in by_id or sig in by_title_day:
            target_id = uid if uid in by_id else by_title_day[sig]
            prev = by_id[target_id]
            prev["last_seen"] = item.get("last_seen", prev.get("last_seen"))
            if item.get("verified") and not prev.get("verified"):
                prev.update(
                    {
                        "url": item["url"],
                        "source": item["source"],
                        "source_type": item["source_type"],
                        "link_type": item["link_type"],
                        "verified": True,
                    }
                )
            continue

        by_id[uid] = dict(item)
        by_title_day[sig] = uid
        new_items.append(dict(item))

    merged = list(by_id.values())
    merged.sort(
        key=lambda x: (
            x.get("published_date") or "",
            1 if x.get("verified") else 0,
            x.get("first_seen") or "",
        ),
        reverse=True,
    )
    return merged[:max_items], new_items


def generate_rss_xml(updates: list[dict[str, Any]], site_url: str = "https://www.ibps.in/") -> str:
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = "IBPS Job Alerts — Automated Category Updates"
    ET.SubElement(channel, "link").text = site_url
    ET.SubElement(channel, "description").text = (
        "Auto-updated every 2 hours via GitHub Actions with latest IBPS notifications, "
        "admit cards, call letters, results, and scorecards."
    )
    ET.SubElement(channel, "language").text = "en-in"
    ET.SubElement(channel, "lastBuildDate").text = format_datetime(utc_now())

    cat_labels = {
        "results": "Results & Scorecards",
        "admit-card": "Admit Card & Call Letter",
        "latest-jobs": "Latest Jobs & Notifications",
        "important-notices": "Important Notices",
    }

    for item in updates[:MAX_RSS_ITEMS]:
        el = ET.SubElement(channel, "item")
        ET.SubElement(el, "title").text = f"[{item.get('exam', 'IBPS')}] {item.get('title', '')}"
        ET.SubElement(el, "link").text = item.get("url", site_url)
        guid = ET.SubElement(el, "guid", {"isPermaLink": "false"})
        guid.text = item.get("id", "")
        ET.SubElement(el, "category").text = cat_labels.get(item.get("category", ""), "IBPS Updates")
        desc = item.get("summary") or (
            f"Category: {cat_labels.get(item.get('category', ''), 'Update')} | "
            f"Exam: {item.get('exam', 'IBPS')} | Source: {item.get('source', 'ibps.in')}"
        )
        ET.SubElement(el, "description").text = desc
        pub = item.get("first_seen") or ""
        try:
            dt = datetime.fromisoformat(pub.replace("Z", "+00:00"))
        except ValueError:
            dt = utc_now()
        ET.SubElement(el, "pubDate").text = format_datetime(dt)

    ET.indent(rss, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(rss, encoding="unicode") + "\n"


def send_telegram_alerts(new_items: list[dict[str, Any]], bot_token: str, chat_id: str, max_send: int = 8) -> int:
    if not new_items or not bot_token or not chat_id:
        return 0
    sent = 0
    cat_emoji = {
        "results": "📊 RESULT",
        "admit-card": "🎫 ADMIT CARD",
        "latest-jobs": "📢 JOB UPDATE",
        "important-notices": "📌 NOTICE",
    }
    for item in new_items[:max_send]:
        badge = cat_emoji.get(item.get("category", ""), "🔔 UPDATE")
        verified = "Official" if item.get("verified") else f"Press ({item.get('source', 'News')})"
        text = (
            f"<b>{badge} — {html.escape(item.get('exam', 'IBPS'))}</b>\n\n"
            f"{html.escape(item.get('title', ''))}\n\n"
            f"📅 Date: {html.escape(item.get('published_date', ''))}\n"
            f"🔗 Source: {html.escape(verified)}\n"
            f"<a href=\"{html.escape(item.get('url', ''))}\">Open Official Link ↗</a>"
        )
        payload = json.dumps(
            {
                "chat_id": chat_id,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{bot_token}/sendMessage",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                if 200 <= resp.status < 300:
                    sent += 1
        except (urllib.error.URLError, TimeoutError, OSError):
            continue
    return sent


def load_existing_updates(updates_path: Path) -> list[dict[str, Any]]:
    if not updates_path.exists():
        return []
    try:
        payload = json.loads(updates_path.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and isinstance(payload.get("updates"), list):
            return payload["updates"]
    except (OSError, json.JSONDecodeError):
        return []
    return []


def run_scraper(
    data_dir: Path,
    enable_news_fallback: bool = True,
    only_rss_gen: bool = False,
    dry_run: bool = False,
    send_telegram: bool = False,
    site_url: str = "https://www.ibps.in/",
) -> int:
    data_dir.mkdir(parents=True, exist_ok=True)
    updates_path = data_dir / "updates.json"
    feed_path = data_dir / "feed.xml"
    status_path = data_dir / "status.json"
    new_items_path = data_dir / "new_items.json"

    existing = load_existing_updates(updates_path)
    now_iso = iso_utc()

    if only_rss_gen:
        feed_xml = generate_rss_xml(existing, site_url=site_url)
        if not dry_run:
            feed_path.write_text(feed_xml, encoding="utf-8")
        print(f"[rss] Generated RSS feed with {min(len(existing), MAX_RSS_ITEMS)} entries.")
        return 0

    collected: list[dict[str, Any]] = []
    sources_report: list[dict[str, Any]] = []
    errors: list[str] = []
    visited_pages: set[str] = set()
    queue: list[str] = list(SEED_PAGES)
    official_found = 0

    while queue and len(visited_pages) < MAX_DISCOVERED_PAGES:
        target = queue.pop(0)
        if target in visited_pages:
            continue
        visited_pages.add(target)

        page_html, err = fetch_url(target, retries=1)
        if err or not page_html:
            errors.append(f"{target}: {err or 'empty response'}")
            continue

        page_updates, discovered = parse_ibps_html(page_html, target, scraped_at=now_iso)
        collected.extend(page_updates)
        official_found += len(page_updates)

        for link in discovered:
            if link not in visited_pages and link not in queue:
                queue.append(link)

        time.sleep(0.35)

    sources_report.append(
        {
            "name": "IBPS Official Website (ibps.in)",
            "status": "ok" if official_found > 0 else "unreachable",
            "items_found": official_found,
            "pages_checked": len(visited_pages),
        }
    )

    wp_found = 0
    wp_text, wp_err = fetch_url(WP_API_PAGES_URL, retries=1)
    if wp_text:
        try:
            pages = json.loads(wp_text)
            if isinstance(pages, list):
                for page in pages:
                    mod_date = (page.get("modified_gmt") or "")[:10] or now_iso[:10]
                    link = normalize_url(page.get("link") or "")
                    rendered = (page.get("content") or {}).get("rendered") or ""
                    if rendered and link:
                        sub_updates, _ = parse_ibps_html(rendered, link, scraped_at=f"{mod_date}T00:00:00Z")
                        for u in sub_updates:
                            u["first_seen"] = now_iso
                            u["last_seen"] = now_iso
                        collected.extend(sub_updates)
                        wp_found += len(sub_updates)
        except (ValueError, TypeError) as exc:
            errors.append(f"WP REST API parse error: {exc}")
    elif wp_err:
        errors.append(f"WP REST API: {wp_err}")

    sources_report.append(
        {
            "name": "IBPS WordPress REST API",
            "status": "ok" if wp_found > 0 else "unavailable",
            "items_found": wp_found,
        }
    )

    rss_found = 0
    if enable_news_fallback:
        rss_text, rss_err = fetch_url(GOOGLE_NEWS_RSS_URL, retries=1)
        if rss_text:
            rss_items = parse_google_news_rss(rss_text, scraped_at=now_iso, limit=20)
            collected.extend(rss_items)
            rss_found = len(rss_items)
        elif rss_err:
            errors.append(f"News RSS fallback: {rss_err}")

        sources_report.append(
            {
                "name": "Google News RSS (IBPS Fallback)",
                "status": "ok" if rss_found > 0 else "unavailable",
                "items_found": rss_found,
            }
        )

    merged, new_items = merge_updates(existing, collected)

    if official_found > 0 or wp_found > 0:
        overall_status = "healthy"
    elif rss_found > 0:
        overall_status = "fallback"
    else:
        overall_status = "degraded"

    status_payload = {
        "last_run_at": now_iso,
        "status": overall_status,
        "schedule": "Every 2 hours (cron: 17 */2 * * *)",
        "new_items_added": len(new_items),
        "total_items": len(merged),
        "pages_scraped": len(visited_pages),
        "sources": sources_report,
        "errors": errors[:12],
    }

    updates_payload = {
        "generated_at": now_iso,
        "source_note": (
            "Automated updates fetched from official ibps.in portals with news RSS fallback. "
            "Always verify details on www.ibps.in."
        ),
        "total_count": len(merged),
        "categories": ["results", "admit-card", "latest-jobs", "important-notices"],
        "updates": merged,
    }

    print(
        f"[ibps-scraper] status={overall_status} official={official_found} "
        f"wp={wp_found} rss={rss_found} new={len(new_items)} total={len(merged)}"
    )
    if errors:
        print(f"[ibps-scraper] notes: {len(errors)} source warnings (see status.json)")

    if dry_run:
        return 0

    status_path.write_text(json.dumps(status_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if new_items or not updates_path.exists():
        updates_path.write_text(json.dumps(updates_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        feed_path.write_text(generate_rss_xml(merged, site_url=site_url), encoding="utf-8")
        new_items_path.write_text(json.dumps(new_items, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    elif not feed_path.exists():
        feed_path.write_text(generate_rss_xml(merged, site_url=site_url), encoding="utf-8")

    if send_telegram and new_items:
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        sent = send_telegram_alerts(new_items, token, chat_id)
        if sent:
            print(f"[telegram] Sent {sent} new update alert(s).")

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch & categorize latest IBPS updates.")
    parser.add_argument("--data-dir", default="data", help="Output directory for JSON/XML data")
    parser.add_argument(
        "--disable-news-fallback",
        action="store_true",
        help="Scrape only official ibps.in sources without Google News RSS fallback",
    )
    parser.add_argument(
        "--only-rss-gen",
        action="store_true",
        help="Regenerate data/feed.xml from existing updates.json without network access",
    )
    parser.add_argument("--dry-run", action="store_true", help="Fetch and report without writing files")
    parser.add_argument("--send-telegram", action="store_true", help="Send Telegram alerts if secrets exist")
    parser.add_argument("--site-url", default=os.environ.get("SITE_URL", "https://www.ibps.in/"))
    args = parser.parse_args()

    return run_scraper(
        data_dir=Path(args.data_dir),
        enable_news_fallback=not args.disable_news_fallback,
        only_rss_gen=args.only_rss_gen,
        dry_run=args.dry_run,
        send_telegram=args.send_telegram,
        site_url=args.site_url,
    )


if __name__ == "__main__":
    sys.exit(main())
