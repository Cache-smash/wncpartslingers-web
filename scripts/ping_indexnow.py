# /// script
# requires-python = ">=3.12"
# dependencies = ["httpx>=0.27"]
# ///
"""Submit all canonical URLs in dist/sitemap-0.xml to IndexNow (Bing, DuckDuckGo, Yahoo, Yandex)."""

import argparse
import logging
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import httpx

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

INDEXNOW_KEY = "df518197a0544be61f5152bf179ebd66"
HOST = "wncpartslingers.com"
KEY_LOCATION = f"https://{HOST}/{INDEXNOW_KEY}.txt"
DEFAULT_SITEMAP = Path(r"D:\partslingers-web\dist\sitemap-0.xml")


def extract_urls(sitemap_path: Path) -> list[str]:
    if not sitemap_path.exists():
        raise FileNotFoundError(f"Sitemap not found: {sitemap_path}")
    tree = ET.parse(sitemap_path)
    root = tree.getroot()
    urls: list[str] = []
    for elem in root.iter():
        if elem.tag.endswith("loc") and elem.text:
            urls.append(elem.text.strip())
    return urls


def ping_indexnow(urls: list[str], dry_run: bool = False) -> int:
    if not urls:
        print("No URLs found in sitemap.")
        return 0
    if dry_run:
        print(f"[DRY RUN] Would submit {len(urls)} URLs to IndexNow using key {INDEXNOW_KEY}.")
        return 0

    chunk_size = 10_000
    with httpx.Client(timeout=30.0) as client:
        for i in range(0, len(urls), chunk_size):
            batch = urls[i : i + chunk_size]
            payload = {
                "host": HOST,
                "key": INDEXNOW_KEY,
                "keyLocation": KEY_LOCATION,
                "urlList": batch,
            }
            resp = client.post("https://api.indexnow.org/indexnow", json=payload)
            print(f"IndexNow batch {i // chunk_size + 1} ({len(batch)} URLs) -> HTTP {resp.status_code}")
            if resp.status_code not in (200, 202):
                print(f"IndexNow response body: {resp.text[:300]}")
                return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Ping IndexNow with sitemap URLs.")
    parser.add_argument("--sitemap", type=Path, default=DEFAULT_SITEMAP)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    urls = extract_urls(args.sitemap)
    return ping_indexnow(urls, dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
