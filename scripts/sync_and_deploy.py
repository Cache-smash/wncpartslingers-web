# /// script
# requires-python = ">=3.12"
# dependencies = ["httpx>=0.27"]
# ///
"""One-command build, JSON-LD audit, gh-pages deploy, and IndexNow ping for wncpartslingers.com."""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(r"D:\partslingers-web")
DIST_DIR = REPO_ROOT / "dist"
TMP_WORKTREE = Path(r"D:\agy-scratch\tmp-gh-pages")


def run(cmd: list[str], cwd: Path = REPO_ROOT, allow_robocopy: bool = False) -> None:
    print(f"> {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=str(cwd))
    if allow_robocopy and proc.returncode <= 7:
        return
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(cmd)}")


def validate_dist() -> None:
    sitemap_index = DIST_DIR / "sitemap-index.xml"
    sitemap_zero = DIST_DIR / "sitemap-0.xml"
    if not sitemap_index.exists():
        raise RuntimeError("Missing dist/sitemap-index.xml")
    if not sitemap_zero.exists():
        raise RuntimeError("Missing dist/sitemap-0.xml")
    if not (DIST_DIR / "rss.xml").exists():
        raise RuntimeError("Missing dist/rss.xml")

    sitemap_xml = sitemap_zero.read_text(encoding="utf-8")
    if "/parts/SYSTEMOBJECT/" in sitemap_xml or "/parts/NA/" in sitemap_xml:
        raise RuntimeError("Invalid /parts/SYSTEMOBJECT/ or /parts/NA/ found in dist/sitemap-0.xml")

    index_html = (DIST_DIR / "index.html").read_text(encoding="utf-8")
    if 'href="/parts/${' in index_html:
        raise RuntimeError('Raw template literal href="/parts/${ found in dist/index.html')

    bad_link_re = re.compile(r'href="/(?:about|shipping|returns|contact|privacy|terms)"')
    for static_slug in ["about", "shipping", "returns", "contact", "privacy", "terms"]:
        page_path = DIST_DIR / static_slug / "index.html"
        if not page_path.exists():
            raise RuntimeError(f"Missing {page_path}")
        if bad_link_re.search(page_path.read_text(encoding="utf-8")):
            raise RuntimeError(f"Non-trailing-slash internal link found in {page_path}")

    sitemap_locs = re.findall(r"<loc>(https://wncpartslingers\.com/parts/([^/]+)/)</loc>", sitemap_xml)
    base_pages = [
        DIST_DIR / "index.html",
        DIST_DIR / "about" / "index.html",
        DIST_DIR / "contact" / "index.html",
        DIST_DIR / "brands" / "index.html",
        DIST_DIR / "categories" / "index.html",
    ]
    part_pages = [DIST_DIR / "parts" / slug / "index.html" for _, slug in sitemap_locs]

    ld_re = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.DOTALL)
    date_re = re.compile(r"^\d{4}-\d{2}-\d{2}$")
    sku_re = re.compile(r"^[A-Za-z0-9._-]{1,50}$")
    seen_skus: set[str] = set()

    for page in base_pages:
        raw = page.read_text(encoding="utf-8")
        blocks = ld_re.findall(raw)
        if not blocks:
            raise RuntimeError(f"No JSON-LD found in {page}")
        for blk in blocks:
            json.loads(blk)

    for page in part_pages:
        raw = page.read_text(encoding="utf-8")
        blocks = ld_re.findall(raw)
        if not blocks:
            raise RuntimeError(f"No JSON-LD found in {page}")
        parsed = [json.loads(blk) for blk in blocks]
        product_ld = next((b for b in parsed if isinstance(b, dict) and b.get("@type") == "Product"), None)
        if not product_ld:
            raise RuntimeError(f"Missing @type Product JSON-LD in {page}")
        for req_field in ("name", "sku", "mpn"):
            if not str(product_ld.get(req_field) or "").strip():
                raise RuntimeError(f"Missing Product.{req_field} in {page}")
        sku_val = str(product_ld.get("sku") or "").strip()
        if not sku_re.match(sku_val):
            raise RuntimeError(f"Invalid Product.sku format ({sku_val!r}) in {page}")
        if "system.object" in sku_val.lower() or sku_val.lower() in ("wnc-na", "na"):
            raise RuntimeError(f"Placeholder Product.sku ({sku_val!r}) in {page}")
        if sku_val.upper() in seen_skus:
            raise RuntimeError(f"Duplicate Product.sku ({sku_val!r}) in {page}")
        seen_skus.add(sku_val.upper())
        mpn_val = str(product_ld.get("mpn") or "").strip()
        if "system.object" in mpn_val.lower() or mpn_val.lower() in ("wnc-na", "na"):
            raise RuntimeError(f"Placeholder Product.mpn ({mpn_val!r}) in {page}")
        brand = product_ld.get("brand") or {}
        if not str(brand.get("name") or "").strip():
            raise RuntimeError(f"Missing Product.brand.name in {page}")
        images = product_ld.get("image")
        if not isinstance(images, list) or not images or not str(images[0]).strip():
            raise RuntimeError(f"Missing Product.image array in {page}")
        if any("placehold.co" in str(img).lower() for img in images):
            raise RuntimeError(f"Placeholder image found in Product.image in {page}")
        offers = product_ld.get("offers") or {}
        try:
            price_val = float(offers.get("price", 0))
        except (TypeError, ValueError) as exc:
            raise RuntimeError(f"Invalid offers.price in {page}") from exc
        if price_val <= 0:
            raise RuntimeError(f"Non-positive offers.price ({price_val}) in {page}")
        if offers.get("priceCurrency") != "USD":
            raise RuntimeError(f"Invalid offers.priceCurrency in {page}")
        if not date_re.match(str(offers.get("validFrom") or "")):
            raise RuntimeError(f"Invalid offers.validFrom in {page}")
        if not date_re.match(str(offers.get("priceValidUntil") or "")):
            raise RuntimeError(f"Invalid offers.priceValidUntil in {page}")
        shipping = offers.get("shippingDetails") or {}
        rate = shipping.get("shippingRate") or {}
        if rate.get("currency") != "USD" or rate.get("value") is None:
            raise RuntimeError(f"Missing offers.shippingDetails.shippingRate in {page}")
        ret = offers.get("hasMerchantReturnPolicy") or {}
        if ret.get("returnFees") != "https://schema.org/ReturnFeesCustomerResponsibility":
            raise RuntimeError(f"Invalid offers.hasMerchantReturnPolicy.returnFees in {page}")
        if ret.get("merchantReturnDays") != 30 or ret.get("applicableCountry") != "US":
            raise RuntimeError(f"Invalid offers.hasMerchantReturnPolicy window/country in {page}")

    total_validated = len(base_pages) + len(part_pages)
    print(f"Validated JSON-LD & SEO invariants across {total_validated} built pages ({len(sitemap_locs)} sitemap part URLs).")


def deploy_gh_pages() -> bool:
    if TMP_WORKTREE.exists():
        run(["git", "-C", str(REPO_ROOT), "worktree", "remove", "--force", str(TMP_WORKTREE)])
    run(["git", "-C", str(REPO_ROOT), "worktree", "add", str(TMP_WORKTREE), "gh-pages"])
    try:
        run(
            ["robocopy", str(DIST_DIR), str(TMP_WORKTREE), "/MIR", "/XF", ".git", "/XD", ".git", "/NFL", "/NDL", "/NJH", "/NJS"],
            allow_robocopy=True,
        )
        run(["git", "-C", str(TMP_WORKTREE), "add", "-A"])
        diff_proc = subprocess.run(["git", "-C", str(TMP_WORKTREE), "diff", "--cached", "--quiet"])
        if diff_proc.returncode == 0:
            print("No changes to deploy on gh-pages.")
            return False
        run(["git", "-C", str(TMP_WORKTREE), "commit", "-m", "Deploy updated storefront build"])
        run(["git", "-C", str(TMP_WORKTREE), "push", "origin", "gh-pages"])
        return True
    finally:
        run(["git", "-C", str(REPO_ROOT), "worktree", "remove", "--force", str(TMP_WORKTREE)])


def main() -> int:
    parser = argparse.ArgumentParser(description="Build, validate, deploy, and ping IndexNow.")
    parser.add_argument("--sync-ebay", action="store_true", help="Refresh active_ebay_items.json & catalog.tsv via Doppler")
    parser.add_argument("--skip-deploy", action="store_true")
    parser.add_argument("--skip-indexnow", action="store_true")
    args = parser.parse_args()

    if args.sync_ebay:
        run(["doppler", "run", "--", "uv", "run", str(REPO_ROOT / "scripts" / "build_pinterest_feed.py")])
        run(["doppler", "run", "--", "uv", "run", str(REPO_ROOT / "scripts" / "enrich_from_ebay.py"), "--only-missing"])

    run(["pnpm", "run", "build"])
    validate_dist()

    deployed = False
    if not args.skip_deploy:
        deployed = deploy_gh_pages()

    if not args.skip_indexnow and (deployed or args.skip_deploy):
        run(["uv", "run", str(REPO_ROOT / "scripts" / "ping_indexnow.py")])

    return 0


if __name__ == "__main__":
    sys.exit(main())
