# /// script
# requires-python = ">=3.12"
# dependencies = ["httpx>=0.27"]
# ///
"""
scripts/enrich_from_ebay.py
Fetches ItemSpecifics, ItemCompatibilityList, and ShippingDetails/ShippingPackageDetails
for all active listings in src/data/active_ebay_items.json via eBay Trading API GetItem,
and writes compressed enrichment data to src/data/ebay_enrichment.json.
"""

import argparse
import asyncio
import base64
import json
import logging
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import httpx

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

NS = {"e": "urn:ebay:apis:eBLBaseComponents"}

ACTIVE_ITEMS_PATH = Path(r"D:\partslingers-web\src\data\active_ebay_items.json")
OUTPUT_PATH = Path(r"D:\partslingers-web\src\data\ebay_enrichment.json")

INTERCHANGE_FIELDS = {
    "Interchange Part Number": "Interchange",
    "OE/OEM Part Number": "OE/OEM",
    "Superseded Part Number": "Superseded",
    "Other Part Number": "Other",
}

EXCLUDED_SPEC_KEYS = {
    "Brand",
    "Manufacturer Part Number",
    "Interchange Part Number",
    "OE/OEM Part Number",
    "Superseded Part Number",
    "Other Part Number",
    "UPC",
    "EAN",
}

INVALID_VALUES = {
    "",
    "DOES NOT APPLY",
    "DOESNOTAPPLY",
    "N/A",
    "NA",
    "NONE",
    "NULL",
    "UNKNOWN",
    "UNIVERSAL",
    "SYSTEMOBJECT",
    "SYSTEM.OBJECT[]",
}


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
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data={"grant_type": "refresh_token", "refresh_token": ref_token},
        timeout=20.0,
    )
    res.raise_for_status()
    token = res.json().get("access_token")
    if not token:
        raise RuntimeError("Failed to obtain eBay OAuth access token")
    return token


def compress_years(years: set[int]) -> str:
    if not years:
        return ""
    sorted_years = sorted(years)
    ranges: list[str] = []
    start = prev = sorted_years[0]
    for y in sorted_years[1:]:
        if y == prev + 1:
            prev = y
        else:
            ranges.append(str(start) if start == prev else f"{start}-{prev}")
            start = prev = y
    ranges.append(str(start) if start == prev else f"{start}-{prev}")
    return ", ".join(ranges)


def simplify_engine(raw_engine: str) -> str:
    s = re.sub(r"\s+", " ", str(raw_engine or "")).strip()
    if not s or s.upper() in INVALID_VALUES:
        return ""
    # Extract displacement + cylinder config like "4.7L V8", "5.7L V8", "3.8L V6", "2.4L L4"
    disp = re.search(r"(\d+\.\d+L)", s, re.IGNORECASE)
    cyl = re.search(r"\b([VLWIH]\d{1,2})\b", s, re.IGNORECASE)
    if disp and cyl:
        return f"{disp.group(1).upper()} {cyl.group(1).upper()}"
    if disp:
        return disp.group(1).upper()
    if len(s) <= 24:
        return s
    return s[:24].rstrip()


def to_float(val: str | None) -> float | None:
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def parse_item_xml(xml_text: str) -> dict[str, Any]:
    root = ET.fromstring(xml_text)
    ack = root.findtext(".//e:Ack", "", NS)
    if ack not in ("Success", "Warning"):
        err_msg = root.findtext(".//e:Errors/e:ShortMessage", "Unknown eBay error", NS)
        raise RuntimeError(f"GetItem Ack={ack}: {err_msg}")

    # Collect raw ItemSpecifics
    raw_specs: dict[str, list[str]] = {}
    for nvl in root.findall(".//e:ItemSpecifics/e:NameValueList", NS):
        name = (nvl.findtext("e:Name", "", NS) or "").strip()
        if not name:
            continue
        vals = [v.text.strip() for v in nvl.findall("e:Value", NS) if v.text and v.text.strip()]
        if vals:
            raw_specs[name] = vals

    own_mpns: set[str] = set()
    for mpn_val in raw_specs.get("Manufacturer Part Number", []):
        for part in re.split(r"[,;]", mpn_val):
            cleaned = part.strip().upper()
            if cleaned:
                own_mpns.add(cleaned)

    # Interchanges
    interchanges: list[dict[str, str]] = []
    seen_interchange_nums: set[str] = set()
    for field_name, label in INTERCHANGE_FIELDS.items():
        for raw_val in raw_specs.get(field_name, []):
            for token in re.split(r"[,;]", raw_val):
                part_num = token.strip()
                upper = part_num.upper()
                if not part_num or upper in INVALID_VALUES or upper in own_mpns:
                    continue
                if upper in seen_interchange_nums:
                    continue
                seen_interchange_nums.add(upper)
                interchanges.append({"brand": label, "part_number": part_num})

    # Clean specifications
    specifications: dict[str, str] = {}
    for k, vals in raw_specs.items():
        if k in EXCLUDED_SPEC_KEYS:
            continue
        clean_vals = [v for v in vals if v.upper() not in INVALID_VALUES]
        if clean_vals:
            specifications[k] = ", ".join(clean_vals)

    # Compressed vehicle fitments grouped by (Make, Model)
    grouped_fitment: dict[tuple[str, str], dict[str, Any]] = {}
    for compat in root.findall(".//e:ItemCompatibilityList/e:Compatibility", NS):
        row_data: dict[str, str] = {}
        for nvl in compat.findall("e:NameValueList", NS):
            k = (nvl.findtext("e:Name", "", NS) or "").strip()
            v = (nvl.findtext("e:Value", "", NS) or "").strip()
            if k and v:
                row_data[k] = v
        make = row_data.get("Make", "").strip()
        model = row_data.get("Model", "").strip()
        if not make or not model:
            continue
        key = (make, model)
        entry = grouped_fitment.setdefault(key, {"years": set(), "engines": []})
        year_str = row_data.get("Year", "").strip()
        if year_str.isdigit():
            y = int(year_str)
            if 1900 <= y <= 2100:
                entry["years"].add(y)
        eng = simplify_engine(row_data.get("Engine", ""))
        if eng and eng not in entry["engines"] and len(entry["engines"]) < 6:
            entry["engines"].append(eng)

    fitments: list[dict[str, Any]] = []
    for (make, model), data in sorted(grouped_fitment.items(), key=lambda kv: (kv[0][0].lower(), kv[0][1].lower())):
        years_str = compress_years(data["years"])
        if not years_str:
            continue
        fitments.append({
            "make": make,
            "model": model,
            "years": years_str,
            "engines": data["engines"],
        })

    # Shipping details
    sd = root.find(".//e:ShippingDetails", NS)
    pkg = root.find(".//e:ShippingPackageDetails", NS)
    ship_type = (sd.findtext("e:ShippingType", "", NS) if sd is not None else "") or ""
    ship_service = (sd.findtext(".//e:ShippingServiceOptions/e:ShippingService", "", NS) if sd is not None else "") or ""
    flat_cost = to_float(sd.findtext(".//e:ShippingServiceOptions/e:ShippingServiceCost", None, NS)) if sd is not None else None
    free_shipping_flag = (sd.findtext(".//e:ShippingServiceOptions/e:FreeShipping", "", NS) if sd is not None else "").strip().lower()
    policy_id = (root.findtext(".//e:SellerProfiles/e:SellerShippingProfile/e:ShippingProfileID", "", NS) or "").strip()
    policy_name = (root.findtext(".//e:SellerProfiles/e:SellerShippingProfile/e:ShippingProfileName", "", NS) or "").strip()
    free_shipping = (
        (free_shipping_flag == "true")
        or (flat_cost is not None and flat_cost == 0.0)
        or (policy_id in {"268993108017", "243215649017"})
    )

    wmaj = to_float(pkg.findtext("e:WeightMajor", None, NS)) if pkg is not None else None
    wmin = to_float(pkg.findtext("e:WeightMinor", None, NS)) if pkg is not None else None
    weight_oz: float | None = None
    if wmaj is not None or wmin is not None:
        weight_oz = round((wmaj or 0.0) * 16.0 + (wmin or 0.0), 2)

    dim_l = to_float(pkg.findtext("e:PackageLength", None, NS)) if pkg is not None else None
    dim_w = to_float(pkg.findtext("e:PackageWidth", None, NS)) if pkg is not None else None
    dim_d = to_float(pkg.findtext("e:PackageDepth", None, NS)) if pkg is not None else None
    dims = [dim_l, dim_w, dim_d] if (dim_l and dim_w and dim_d) else None

    return {
        "interchanges": interchanges,
        "specifications": specifications,
        "fitments": fitments,
        "shipping": {
            "type": ship_type or None,
            "service": ship_service or None,
            "flat_cost": flat_cost,
            "free_shipping": free_shipping,
            "policy_id": policy_id or None,
            "policy_name": policy_name or None,
            "weight_oz": weight_oz,
            "dims": dims,
        },
    }


async def fetch_item(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    headers: dict[str, str],
    item_id: str,
) -> tuple[str, dict[str, Any] | None, str | None]:
    req_xml = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<GetItemRequest xmlns="urn:ebay:apis:eBLBaseComponents">'
        f"<ItemID>{item_id}</ItemID>"
        "<IncludeItemSpecifics>true</IncludeItemSpecifics>"
        "<IncludeItemCompatibilityList>true</IncludeItemCompatibilityList>"
        "</GetItemRequest>"
    )
    async with sem:
        last_err = None
        for attempt in range(3):
            try:
                resp = await client.post(
                    "https://api.ebay.com/ws/api.dll",
                    headers=headers,
                    content=req_xml.encode("utf-8"),
                )
                if resp.status_code in (429, 500, 502, 503, 504):
                    last_err = f"HTTP {resp.status_code}"
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue
                resp.raise_for_status()
                parsed = parse_item_xml(resp.text)
                return item_id, parsed, None
            except Exception as exc:
                last_err = f"{type(exc).__name__}: {exc}"
                await asyncio.sleep(1.0 * (attempt + 1))
        return item_id, None, last_err


async def main_async(only_missing: bool = False) -> None:
    active_items = json.loads(ACTIVE_ITEMS_PATH.read_text(encoding="utf-8"))
    active_id_set = {str(item["item_id"]).strip() for item in active_items if item.get("item_id")}

    results: dict[str, dict[str, Any]] = {}
    pruned_count = 0
    if only_missing and OUTPUT_PATH.exists():
        existing_raw = json.loads(OUTPUT_PATH.read_text(encoding="utf-8"))
        for k, v in existing_raw.items():
            if k in active_id_set:
                results[k] = v
            else:
                pruned_count += 1
        item_ids = [iid for iid in active_id_set if iid not in results]
        if not item_ids:
            if pruned_count > 0:
                OUTPUT_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")
            print(f"Enrichment up to date ({len(results)} active items, pruned {pruned_count} ended items).")
            return
    else:
        item_ids = list(active_id_set)

    token = get_oauth_token()
    app_id = os.environ.get("EBAY_APP_ID", "")
    cert_id = os.environ.get("EBAY_CERT_ID", "")
    dev_id = os.environ.get("EBAY_DEV_ID", "")

    headers = {
        "X-EBAY-API-COMPATIBILITY-LEVEL": "1199",
        "X-EBAY-API-DEV-NAME": dev_id,
        "X-EBAY-API-APP-NAME": app_id,
        "X-EBAY-API-CERT-NAME": cert_id,
        "X-EBAY-API-SITEID": "100",
        "X-EBAY-API-CALL-NAME": "GetItem",
        "X-EBAY-API-IAF-TOKEN": token,
        "Content-Type": "text/xml; charset=utf-8",
    }

    print(f"Fetching GetItem enrichment for {len(item_ids)} active eBay listings (only_missing={only_missing}, pruned={pruned_count})...")

    sem = asyncio.Semaphore(8)
    errors: list[tuple[str, str]] = []

    async with httpx.AsyncClient(timeout=30.0) as client:
        tasks = [fetch_item(client, sem, headers, iid) for iid in item_ids]
        for coro in asyncio.as_completed(tasks):
            iid, data, err = await coro
            if data is not None:
                results[iid] = data
            else:
                errors.append((iid, err or "unknown"))

    OUTPUT_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")

    with_interchanges = sum(1 for v in results.values() if v.get("interchanges"))
    with_fitments = sum(1 for v in results.values() if v.get("fitments"))
    with_specs = sum(1 for v in results.values() if v.get("specifications"))
    with_shipping = sum(
        1
        for v in results.values()
        if (v.get("shipping", {}).get("weight_oz") is not None)
        or (v.get("shipping", {}).get("flat_cost") is not None)
    )
    with_free_shipping = sum(1 for v in results.values() if v.get("shipping", {}).get("free_shipping") is True)

    print(f"Saved enrichment to {OUTPUT_PATH}")
    print(f"Fetched: {len(results)} / {len(item_ids)} | Errors: {len(errors)}")
    print(f"With interchanges: {with_interchanges}")
    print(f"With fitments: {with_fitments}")
    print(f"With specifications: {with_specs}")
    print(f"With weight_oz or flat_cost: {with_shipping}")
    print(f"With free_shipping: {with_free_shipping}")
    if errors:
        print("Sample errors:", errors[:5])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Enrich active eBay listings via GetItem.")
    parser.add_argument(
        "--only-missing",
        action="store_true",
        help="Prune ended items and only fetch GetItem for newly added active_ebay_items",
    )
    cli_args = parser.parse_args()
    asyncio.run(main_async(only_missing=cli_args.only_missing))
