# /// script
# requires-python = ">=3.12"
# dependencies = ["httpx>=0.27"]
# ///
import argparse
import os
import base64
import csv
import json
import logging
import re
import xml.etree.ElementTree as ET
import httpx

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

INVALID_KEYS = {
    "",
    "SYSTEMOBJECT",
    "SYSTEM.OBJECT[]",
    "NA",
    "N/A",
    "NONE",
    "NULL",
    "UNKNOWN",
    "DOESNOTAPPLY",
}

NS = "{urn:ebay:apis:eBLBaseComponents}"

def get_oauth_token() -> str:
    app_id = os.environ.get("EBAY_APP_ID")
    cert_id = os.environ.get("EBAY_CERT_ID")
    ref_token = os.environ.get("EBAY_REFRESH_TOKEN")
    
    if not (app_id and cert_id and ref_token):
        raise RuntimeError("Missing eBay credentials in environment")

    creds = base64.b64encode(f"{app_id}:{cert_id}".encode()).decode()
    res = httpx.post(
        "https://api.ebay.com/identity/v1/oauth2/token",
        headers={
            "Authorization": f"Basic {creds}",
            "Content-Type": "application/x-www-form-urlencoded"
        },
        data={"grant_type": "refresh_token", "refresh_token": ref_token},
        timeout=20.0
    )
    res.raise_for_status()
    token = res.json().get("access_token")
    if not token:
        raise RuntimeError("Failed to obtain OAuth token")
    return token

def fetch_all_active_listings(token: str) -> list[dict]:
    app_id = os.environ.get("EBAY_APP_ID")
    cert_id = os.environ.get("EBAY_CERT_ID")
    dev_id = os.environ.get("EBAY_DEV_ID", "")
    
    headers = {
        "X-EBAY-API-COMPATIBILITY-LEVEL": "1199",
        "X-EBAY-API-DEV-NAME": dev_id,
        "X-EBAY-API-APP-NAME": app_id,
        "X-EBAY-API-CERT-NAME": cert_id,
        "X-EBAY-API-SITEID": "100",
        "X-EBAY-API-CALL-NAME": "GetMyeBaySelling",
        "X-EBAY-API-IAF-TOKEN": token,
        "Content-Type": "text/xml; charset=utf-8"
    }

    all_items = []
    page = 1
    while True:
        req_xml = f"""<?xml version="1.0" encoding="utf-8"?>
<GetMyeBaySellingRequest xmlns="urn:ebay:apis:eBLBaseComponents">
  <ActiveList>
    <Include>true</Include>
    <Pagination>
      <EntriesPerPage>200</EntriesPerPage>
      <PageNumber>{page}</PageNumber>
    </Pagination>
  </ActiveList>
  <DetailLevel>ReturnAll</DetailLevel>
</GetMyeBaySellingRequest>"""

        r = httpx.post("https://api.ebay.com/ws/api.dll", headers=headers, content=req_xml.encode("utf-8"), timeout=35.0)
        r.raise_for_status()
        root = ET.fromstring(r.text)
        items = root.findall(f".//{NS}ActiveList/{NS}ItemArray/{NS}Item")
        if not items:
            break
        
        for it in items:
            item_id = it.findtext(f"{NS}ItemID")
            title = it.findtext(f"{NS}Title", "").strip()
            price = it.findtext(f"{NS}BuyItNowPrice") or it.findtext(f"{NS}SellingStatus/{NS}CurrentPrice", "0.0")
            sku = it.findtext(f"{NS}SKU", "")
            gallery = it.findtext(f"{NS}PictureDetails/{NS}GalleryURL", "")
            picture_urls = [p.text for p in it.findall(f".//{NS}PictureDetails/{NS}PictureURL") if p.text]

            qty_avail_txt = it.findtext(f"{NS}QuantityAvailable")
            if qty_avail_txt is not None and qty_avail_txt.strip().isdigit():
                quantity = int(qty_avail_txt.strip())
            else:
                total_qty = int(it.findtext(f"{NS}Quantity", "1") or "1")
                sold_qty = int(it.findtext(f"{NS}SellingStatus/{NS}QuantitySold", "0") or "0")
                quantity = max(0, total_qty - sold_qty)

            if quantity <= 0:
                continue

            # Use high-res image
            image_url = ""
            if picture_urls:
                image_url = picture_urls[0]
            elif gallery:
                # Upgrade gallery thumbnail to high-res s-l1600.jpg
                image_url = re.sub(r's-l\d+\.jpg$', 's-l1600.jpg', gallery)
                if image_url == gallery and '/s-l' not in gallery:
                    image_url = gallery.rstrip('/') + '/s-l1600.jpg'
            
            all_items.append({
                "item_id": item_id,
                "title": title,
                "sku": sku,
                "price": float(price),
                "quantity": quantity,
                "image_url": image_url
            })
        
        total_pages = int(root.findtext(f".//{NS}ActiveList/{NS}PaginationResult/{NS}TotalNumberOfPages", "1"))
        if page >= total_pages:
            break
        page += 1

    return all_items

def clean_brand(title: str) -> str:
    known_brands = [
        "Dorman Help", "Dorman", "KD Lamp Co.", "KD Lamp", "Grote", "TRW", 
        "Motorcraft", "ACDelco", "AC Delco", "Tomco", "Permatex", "Champ Service",
        "Perfect Parts", "Motormite", "Dietz", "Bendix", "Standard Motor Products",
        "Standard", "Raybestos", "Moog", "Wagner", "Carter", "Holley", "Standard Plus"
    ]
    for b in known_brands:
        if b.lower() in title.lower():
            return b
    return "WNCPARTSLINGERS"

def _resolve_canonical_key(raw: dict, seen_keys: set[str]) -> str | None:
    raw_candidate = str(raw.get("clean_mpn") or raw.get("mpn") or "").strip()
    cleaned = re.sub(r"[^a-zA-Z0-9._-]", "", raw_candidate)
    eid = str(raw.get("ebay_item_id") or "").strip()

    if cleaned.upper() in INVALID_KEYS:
        if eid and eid not in seen_keys:
            return eid
        return None

    if cleaned not in seen_keys:
        return cleaned
    if eid:
        disambiguated = f"{cleaned}-{eid}"
        if disambiguated not in seen_keys:
            return disambiguated
    return None


def load_product_lookup(active_ids: set[str] | None = None) -> dict[str, tuple[str, str]]:
    """Map ebay_item_id -> (brand, canonical_slug) matching src/lib/catalog.ts."""
    products_path = os.path.join(os.path.dirname(__file__), "..", "src", "data", "products.json")
    lookup: dict[str, tuple[str, str]] = {}
    if not os.path.exists(products_path):
        return lookup
    try:
        seen_keys: set[str] = set()
        with open(products_path, "r", encoding="utf-8") as f:
            for p in json.load(f):
                eid = str(p.get("ebay_item_id") or "").strip()
                if not eid or (active_ids is not None and eid not in active_ids):
                    continue
                key = _resolve_canonical_key(p, seen_keys)
                if not key or key in seen_keys:
                    continue
                seen_keys.add(key)
                brand = str(p.get("brand") or "").strip()
                lookup[eid] = (brand, key)
    except Exception:
        pass
    return lookup


def generate_tsv(items: list[dict], output_path: str):
    active_ids = {str(it["item_id"]).strip() for it in items if it.get("item_id")}
    product_lookup = load_product_lookup(active_ids)
    fieldnames = [
        "id",
        "title",
        "description",
        "link",
        "image_link",
        "price",
        "availability",
        "condition",
        "brand",
        "google_product_category"
    ]
    
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, delimiter="\t", lineterminator="\n")
        writer.writerow(fieldnames)
        
        for it in items:
            item_id = it["item_id"]
            title = it["title"]
            price_str = f"{it['price']:.2f} USD"
            matched_brand, canonical_slug = product_lookup.get(str(item_id), ("", str(item_id)))
            # Canonical link on claimed domain
            link = f"https://wncpartslingers.com/parts/{canonical_slug}/"
            image_link = it["image_url"] or "https://wncpartslingers.com/favicon.svg"
            brand = matched_brand or clean_brand(title)
            desc = f"Authentic New Old Stock (NOS) / OEM component: {title}. Dispatched within 24 hours with automatic combined shipping from WNCPARTSLINGERS in Hendersonville, NC."
            
            writer.writerow([
                item_id,
                title[:150],
                desc[:950],
                link,
                image_link,
                price_str,
                "in stock",
                "new",
                brand,
                "Vehicles & Parts > Vehicle Parts & Accessories > Motor Vehicle Parts"
            ])

def main():
    parser = argparse.ArgumentParser(description="Build Pinterest TSV feed and active eBay items JSON.")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Regenerate public/catalog.tsv from existing src/data/active_ebay_items.json without calling eBay API",
    )
    args = parser.parse_args()

    json_path = r"D:\partslingers-web\src\data\active_ebay_items.json"
    if args.offline:
        with open(json_path, "r", encoding="utf-8") as f:
            items = json.load(f)
        print(f"Loaded {len(items)} active items offline from {json_path}.")
    else:
        existing_cloudinary: dict[str, str] = {}
        if os.path.exists(json_path):
            try:
                with open(json_path, "r", encoding="utf-8") as f:
                    for old in json.load(f):
                        old_id = str(old.get("item_id") or "").strip()
                        old_img = str(old.get("image_url") or "").strip()
                        if old_id and "res.cloudinary.com" in old_img:
                            existing_cloudinary[old_id] = old_img
            except Exception:
                pass

        print("Authenticating with eBay API via Doppler session...")
        token = get_oauth_token()
        print("Fetching active listings...")
        items = fetch_all_active_listings(token)
        for it in items:
            iid = str(it.get("item_id") or "").strip()
            if iid in existing_cloudinary:
                it["image_url"] = existing_cloudinary[iid]
        print(f"Retrieved {len(items)} active items from eBay Motors.")
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(items, f, indent=2)
        print(f"Saved active items JSON at {json_path}")

    os.makedirs(r"D:\partslingers-web\public", exist_ok=True)
    tsv_path = r"D:\partslingers-web\public\catalog.tsv"
    generate_tsv(items, tsv_path)
    print(f"Generated Pinterest Product Feed at {tsv_path} with {len(items)} items.")


if __name__ == "__main__":
    main()
