# /// script
# requires-python = ">=3.12"
# dependencies = ["httpx>=0.27"]
# ///
"""Weekly PostHog analytics, conversion-leak audit, community post pack & Obsidian/Discord/Telegram report."""

import argparse
import datetime as dt
import json
import logging
import os
import sys
from pathlib import Path

import httpx

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

PRODUCTS_JSON = Path(r"D:\partslingers-web\src\data\products.json")
OBSIDIAN_DIR = Path(r"C:\Users\kbcha\Documents\Obsidian Vault\Session_Summaries")


def run_hogql(client: httpx.Client, project_id: str, api_key: str, query: str) -> list[list]:
    resp = client.post(
        f"https://us.posthog.com/api/projects/{project_id}/query/",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={"query": {"kind": "HogQLQuery", "query": query}},
        timeout=30.0,
    )
    resp.raise_for_status()
    return resp.json().get("results") or []


def fetch_posthog_metrics(project_id: str, api_key: str, days: int) -> dict:
    with httpx.Client() as client:
        summary_rows = run_hogql(
            client,
            project_id,
            api_key,
            f"""
            SELECT
                if(timestamp >= now() - INTERVAL {days} DAY, 'current', 'prior') AS period,
                count(DISTINCT person_id) AS unique_visitors,
                countIf(event = '$pageview') AS pageviews,
                countIf(event = 'part_viewed') AS part_views,
                countIf(event = 'ebay_outbound_click') AS ebay_clicks,
                countIf(event = 'catalog_search') AS searches,
                countIf(event = 'contact_click') AS contact_clicks
            FROM events
            WHERE timestamp >= now() - INTERVAL {days * 2} DAY
            GROUP BY period
            """,
        )
        referrers = run_hogql(
            client,
            project_id,
            api_key,
            f"""
            SELECT
                coalesce(nullIf(properties.$referring_domain, ''), '(direct / none)') AS ref,
                coalesce(properties.utm_source, '') AS utm_source,
                countIf(event = '$pageview') AS views,
                countIf(event = 'ebay_outbound_click') AS ebay_clicks
            FROM events
            WHERE timestamp >= now() - INTERVAL {days} DAY
            GROUP BY ref, utm_source
            ORDER BY views DESC
            LIMIT 12
            """,
        )
        leaks = run_hogql(
            client,
            project_id,
            api_key,
            f"""
            SELECT
                properties.mpn AS mpn,
                any(properties.title) AS title,
                countIf(event = 'part_viewed') AS views,
                countIf(event = 'ebay_outbound_click') AS clicks
            FROM events
            WHERE timestamp >= now() - INTERVAL {days} DAY
              AND properties.mpn IS NOT NULL
            GROUP BY mpn
            HAVING views >= 2
            ORDER BY views DESC, clicks ASC
            LIMIT 15
            """,
        )
        searches = run_hogql(
            client,
            project_id,
            api_key,
            f"""
            SELECT
                properties.query AS q,
                count() AS cnt,
                countIf(properties.zero_results = true) AS zero_cnt
            FROM events
            WHERE timestamp >= now() - INTERVAL {days} DAY
              AND event = 'catalog_search'
              AND properties.query IS NOT NULL
            GROUP BY q
            ORDER BY zero_cnt DESC, cnt DESC
            LIMIT 15
            """,
        )

    periods = {r[0]: r[1:] for r in summary_rows}
    return {
        "current": periods.get("current", [0, 0, 0, 0, 0, 0]),
        "prior": periods.get("prior", [0, 0, 0, 0, 0, 0]),
        "referrers": referrers,
        "leaks": leaks,
        "searches": searches,
    }


def build_community_post_pack(today_str: str) -> list[str]:
    if not PRODUCTS_JSON.exists():
        return []
    products = json.loads(PRODUCTS_JSON.read_text(encoding="utf-8"))
    groups = {
        "GM / Chevy / Pontiac / Corvette": ("fb_gm", ("chevy", "chevrolet", "camaro", "corvette", "firebird", "gm", "buick", "olds", "pontiac")),
        "Ford / Mustang / Mercury": ("fb_ford", ("ford", "mustang", "mercury", "pinto", "bronco", "f-100", "f150")),
        "Mopar / Dodge / Chrysler / Plymouth": ("fb_mopar", ("dodge", "chrysler", "plymouth", "mopar", "jeep")),
        "Heavy Truck, Trailer & Vintage Lighting": ("fb_truck", ("grote", "dietz", "yankee", "marker", "clearance", "trailer", "truck", "peterson")),
    }
    lines: list[str] = []
    for label, (utm, keywords) in groups.items():
        matches = [
            p
            for p in products
            if any(kw in f"{p.get('title', '')} {p.get('brand', '')}".lower() for kw in keywords)
        ][:4]
        if not matches:
            continue
        lines.append(f"### {label}")
        lines.append("```text")
        lines.append(f"Fresh NOS (New Old Stock) parts pulled from our Hendersonville, NC warehouse:")
        for p in matches:
            key = str(p.get("clean_mpn") or p.get("mpn"))
            price = float(p.get("price") or 0)
            lines.append(
                f"• {p.get('brand', '')} {p.get('mpn', '')} — {p.get('title', '')} (${price:.2f}) -> https://wncpartslingers.com/parts/{key}/?utm_source={utm}&utm_campaign=week_{today_str}"
            )
        lines.append("Ships within 24 hours · 30-day guarantee · Direct questions: (828) 671-0816")
        lines.append("```")
    return lines


def send_discord(msg: str) -> None:
    token = os.environ.get("DISCORD_BOT_TOKEN")
    channel_id = os.environ.get("DISCORD_ALERTS_CHANNEL_ID")
    if not (token and channel_id):
        print("Discord credentials missing in environment; skipping Discord delivery.")
        return
    resp = httpx.post(
        f"https://discord.com/api/v10/channels/{channel_id}/messages",
        headers={"Authorization": f"Bot {token}", "Content-Type": "application/json"},
        json={"content": msg[:1900]},
        timeout=15.0,
    )
    resp.raise_for_status()
    print(f"Discord notification sent (HTTP {resp.status_code}).")


def send_telegram(msg: str) -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not (token and chat_id):
        print("Telegram credentials missing in environment; skipping Telegram delivery.")
        return
    resp = httpx.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": msg[:4000]},
        timeout=15.0,
    )
    resp.raise_for_status()
    print(f"Telegram notification sent (HTTP {resp.status_code}).")


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate weekly WNCPARTSLINGERS growth report.")
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--project-id", default="782677")
    parser.add_argument("--notify", choices=["discord", "telegram", "both", "none"], default="discord")
    args = parser.parse_args()

    today_str = dt.date.today().isoformat()
    OBSIDIAN_DIR.mkdir(parents=True, exist_ok=True)
    report_path = OBSIDIAN_DIR / f"Weekly_Growth_{today_str}.md"

    ph_key = os.environ.get("POSTHOG_PERSONAL_API_KEY", "").strip()
    md: list[str] = [
        f"# WNCPARTSLINGERS Weekly Growth & Analytics Report ({today_str})",
        "",
        f"**Window:** Trailing {args.days} days vs. prior {args.days} days · **Site:** https://wncpartslingers.com",
        "",
    ]
    digest_lines: list[str] = [f"**WNCPARTSLINGERS Weekly Growth Report ({today_str})**"]

    if not ph_key:
        md.extend([
            "## 1. PostHog Analytics (Setup Pending)",
            "> `POSTHOG_PERSONAL_API_KEY` is not set in Doppler yet. Add a read-only Personal API Key (`Query: Read` scope) via `doppler secrets set POSTHOG_PERSONAL_API_KEY` so next Monday's run populates live funnel metrics automatically.",
            "",
        ])
        digest_lines.append("• PostHog read key not yet set (`doppler secrets set POSTHOG_PERSONAL_API_KEY` with `Query: Read`).")
    else:
        try:
            data = fetch_posthog_metrics(args.project_id, ph_key, args.days)
            cur = data["current"]
            pri = data["prior"]
            ctr = (cur[3] / cur[2] * 100) if cur[2] else 0.0
            md.extend([
                "## 1. Traffic & Conversion Summary",
                "| Metric | Current 7d | Prior 7d |",
                "| :--- | :---: | :---: |",
                f"| Unique Visitors | {cur[0]} | {pri[0]} |",
                f"| Pageviews (`$pageview`) | {cur[1]} | {pri[1]} |",
                f"| Part Views (`part_viewed`) | {cur[2]} | {pri[2]} |",
                f"| eBay Clicks (`ebay_outbound_click`) | {cur[3]} ({ctr:.1f}% CTR) | {pri[3]} |",
                f"| Catalog Searches (`catalog_search`) | {cur[4]} | {pri[4]} |",
                f"| Contact Clicks (`contact_click`) | {cur[5]} | {pri[5]} |",
                "",
            ])
            digest_lines.append(
                f"• Visitors: **{cur[0]}** (prior {pri[0]}) | Pageviews: **{cur[1]}** | Part Views: **{cur[2]}** | eBay Clicks: **{cur[3]}** ({ctr:.1f}% CTR)"
            )

            md.append("## 2. Top Traffic Sources & UTM Attribution")
            md.append("| Referrer / Domain | UTM Source | Pageviews | eBay Clicks |")
            md.append("| :--- | :--- | :---: | :---: |")
            for ref, utm, views, clicks in data["referrers"]:
                md.append(f"| {ref} | {utm or '-'} | {views} | {clicks} |")
            md.append("")

            leaks = [r for r in data["leaks"] if r[3] == 0]
            md.append("## 3. Conversion Leaks (Viewed >= 2x, 0 eBay Clicks)")
            if leaks:
                for mpn, title, views, clicks in leaks[:10]:
                    md.append(f"- **`{mpn}`** ({views} views, 0 clicks): {title}")
                digest_lines.append(f"• Top leak to audit: `{leaks[0][0]}` ({leaks[0][2]} views, 0 eBay clicks)")
            else:
                md.append("- No zero-click conversion leaks detected in this window.")
            md.append("")

            zero_searches = [r for r in data["searches"] if r[2] > 0]
            md.append("## 4. Catalog Searches & Missed Demand (`zero_results = true`)")
            if zero_searches:
                for q, cnt, zcnt in zero_searches[:10]:
                    md.append(f"- **`{q}`** — {zcnt} zero-result searches (out of {cnt} total)")
                digest_lines.append(f"• Missed search demand: `{zero_searches[0][0]}` ({zero_searches[0][2]}x zero-results)")
            else:
                md.append("- No zero-result catalog searches recorded in this window.")
            md.append("")
        except Exception as exc:
            md.extend([
                "## 1. PostHog Query Warning",
                f"> Failed to query PostHog API: `{exc}`",
                "",
            ])
            digest_lines.append(f"• PostHog query failed: {exc}")

    md.extend([
        "## 5. Next-Week AI Action Checklist",
        "1. **Audit Conversion Leaks:** Review eBay price, title keywords, and photo clarity for any part with `part_viewed >= 2` and `0` eBay clicks.",
        "2. **Fill Zero-Result Searches:** Check `wnc_parts_master` / warehouse shelves for any `zero_results = true` queries and add missing OE cross-references.",
        "3. **Google Search Console Quick Wins:** Check **Performance → Search results** for queries in positions 5–20 and tighten those MPN/fitment titles.",
        "4. **Distribute Community Post Pack:** Paste 2–3 blocks below into matching enthusiast groups (all links carry UTM tags for PostHog attribution).",
        "",
        "## 6. Ready-to-Paste Community Post Pack (UTM Tracked)",
        "",
    ])
    md.extend(build_community_post_pack(today_str))

    report_path.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"Wrote weekly growth report to {report_path}")

    digest_lines.append(f"• Full report & copy-paste post pack saved to Obsidian: `Weekly_Growth_{today_str}.md`")
    digest = "\n".join(digest_lines)

    if args.notify in ("discord", "both"):
        send_discord(digest)
    if args.notify in ("telegram", "both"):
        send_telegram(digest)

    return 0


if __name__ == "__main__":
    sys.exit(main())
