"""Allowlisted official announcements and release calendar, isolated from probabilities."""

from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import re
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

SOURCES = {
    "Federal Reserve": "https://www.federalreserve.gov/feeds/press_all.xml",
    "SEC": "https://www.sec.gov/news/pressreleases.rss",
    "Coinbase Status": "https://status.coinbase.com/history.atom",
    "Kraken Status": "https://status.kraken.com/history.atom",
}
SCHEDULE = "https://www.bls.gov/schedule/news_release/bls.ics"


def published(value):
    if not value:
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            stamp = parsedate_to_datetime(value)
        except (ValueError, TypeError):
            return None
    return stamp.astimezone(timezone.utc) if stamp and stamp.tzinfo else None


def classify(source, title):
    if source.endswith("Status"):
        return "Exchange operations"
    if any(word in title.lower() for word in ("crypto", "digital asset", "stablecoin", "bitcoin")):
        return "Digital assets"
    if source == "Federal Reserve":
        return "Monetary policy and Fed"
    return "Regulatory and institutional"


def parse_announcements(source, raw, now):
    root = ElementTree.fromstring(raw)
    for item in [*root.findall("./channel/item"), *root.findall("{*}entry")][:40]:
        title = " ".join((item.findtext("title") or item.findtext("{*}title") or "").split())[:200]
        stamp = published(item.findtext("pubDate") or item.findtext("{*}published"))
        if title and stamp and now - timedelta(days=7) <= stamp <= now:
            age_hours = (now - stamp).total_seconds() / 3600
            yield {"source": source, "headline": title, "published": stamp.isoformat(),
                   "category": classify(source, title),
                   "age_hours": round(age_hours, 2), "freshness": "Recent" if age_hours <= 24 else "Older"}


def parse_release_calendar(raw, now):
    unfolded = re.sub(r"\r?\n[ \t]", "", raw.decode("utf-8"))
    for event in unfolded.split("BEGIN:VEVENT")[1:]:
        body = event.partition("END:VEVENT")[0]
        title = re.search(r"^SUMMARY:(.+)", body, re.M)
        start = re.search(r"^DTSTART(?:;TZID=([^:;]+))?:(\d{8}T\d{6})(Z)?\s*$", body, re.M)
        if not start or not title:
            continue
        label = title.group(1).strip()
        if not any(key in label.lower() for key in ("consumer price", "employment situation", "producer price",
                                                     "job openings")):
            continue
        zone, value, zulu = start.groups()
        if zulu:
            tz = timezone.utc
        elif zone in ("America/New_York", "US/Eastern", "US-Eastern"):
            tz = ZoneInfo("America/New_York")
        else:
            continue
        event_at = datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=tz).astimezone(timezone.utc)
        if now <= event_at <= now + timedelta(days=21):
            yield {"source": "BLS", "release": label[:160], "scheduled_utc": event_at.isoformat()}


def read_source(url, fetch=urlopen):
    request = Request(url, headers={"User-Agent": "Atlas Oracle market research", "Accept": "*/*"})
    with fetch(request, timeout=5) as response:
        final = urlsplit(response.geturl())
        if final.scheme != "https" or final.hostname != urlsplit(url).hostname:
            raise ValueError("Unverified feed origin")
        raw = response.read(1_000_001)
    if len(raw) > 1_000_000:
        raise ValueError("Feed exceeds size limit")
    return raw


def collect(now):
    from concurrent.futures import ThreadPoolExecutor

    rows, errors, releases = [], [], []
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = {name: pool.submit(read_source, url) for name, url in {**SOURCES, "BLS": SCHEDULE}.items()}
        for name, future in futures.items():
            try:
                raw = future.result()
                if name == "BLS":
                    releases.extend(parse_release_calendar(raw, now))
                else:
                    rows.extend(parse_announcements(name, raw, now))
            except (OSError, ValueError, ElementTree.ParseError):
                errors.append(name)
    entries = {}
    for row in sorted(rows, key=lambda item: item["published"], reverse=True):
        identity = (re.sub(r"[^a-z0-9]", "", row["headline"].lower()), row["published"][:10])
        entries.setdefault(identity, row)
    unique_releases = {(row["release"], row["scheduled_utc"]): row for row in releases}
    return list(entries.values())[:30], sorted(unique_releases.values(), key=lambda item: item["scheduled_utc"])[:12], errors
