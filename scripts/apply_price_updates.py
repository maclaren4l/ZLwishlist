#!/usr/bin/env python3
"""Validate and apply daily price/discount updates to deals.json.

Guardrails:
  1. Never adds, removes, or renames any item `id` (preserves Firebase claims).
  2. Optionally queries Firebase RTDB (read-only) to freeze prices on items
     already marked `purchased: true` so shoppers' historical subtotals stay accurate.
  3. Validates all numeric prices and clears invalid `originalPrice <= salePrice`.
  4. Always updates `lastVerified` and `lastVerifiedDisplay` in Pacific Time.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parent.parent
DEALS_PATH = REPO_ROOT / "deals.json"
FIREBASE_CLAIMS_URL = (
    "https://xmas-wishlist-for-z-and-l-default-rtdb.firebaseio.com/"
    "wishlistTracker/zara2026/claimsByKid.json"
)
PT_TZ = ZoneInfo("America/Los_Angeles")


def fetch_purchased_items() -> set[tuple[str, str]]:
    """Read-only fetch of purchased items from Firebase RTDB."""
    purchased: set[tuple[str, str]] = set()
    try:
        req = urllib.request.Request(FIREBASE_CLAIMS_URL, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if isinstance(data, dict):
            for kid in ("zara", "leila"):
                kid_claims = data.get(kid) or {}
                if isinstance(kid_claims, dict):
                    for item_id, claim in kid_claims.items():
                        if isinstance(claim, dict) and claim.get("purchased") is True:
                            purchased.add((kid, item_id))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        print(f"[WARN] Could not reach Firebase to check purchased items ({exc}); proceeding without freeze.")
    return purchased


def format_pt_display(dt: datetime) -> str:
    month_day_year = dt.strftime("%b %d, %Y").replace(" 0", " ")
    hour = dt.strftime("%I").lstrip("0") or "12"
    minute = dt.strftime("%M")
    ampm = dt.strftime("%p")
    tz_abbr = dt.strftime("%Z") or "PT"
    return f"{month_day_year} at {hour}:{minute} {ampm} {tz_abbr}"


def clean_price(val, field_name: str, item_id: str) -> float | None:
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"Invalid {field_name} for '{item_id}': {val!r}")
    num = round(float(val), 2)
    if num < 0 or num != num:  # negative or NaN
        raise ValueError(f"Out-of-range {field_name} for '{item_id}': {num}")
    return num


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply validated price updates to deals.json.")
    parser.add_argument("updates_json", help="Path to JSON array of proposed item updates.")
    parser.add_argument(
        "--no-firebase-freeze",
        action="store_true",
        help="Skip read-only Firebase check for already-purchased items.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and print changes without writing deals.json.",
    )
    args = parser.parse_args()

    with DEALS_PATH.open("r", encoding="utf-8") as f:
        catalog = json.load(f)

    kids = catalog.get("kids")
    if not isinstance(kids, dict) or "zara" not in kids or "leila" not in kids:
        print("[ERROR] deals.json is missing expected 'kids.zara' / 'kids.leila' structure.", file=sys.stderr)
        return 1

    original_ids = {
        kid: [item["id"] for item in kids[kid]["deals"]]
        for kid in ("zara", "leila")
    }

    with open(args.updates_json, "r", encoding="utf-8") as f:
        raw_updates = json.load(f)
    if not isinstance(raw_updates, list):
        print("[ERROR] Updates JSON must be a list of item update objects.", file=sys.stderr)
        return 1

    updates_map: dict[tuple[str, str], dict] = {}
    for entry in raw_updates:
        if isinstance(entry, dict) and entry.get("changed"):
            kid = entry.get("kid")
            item_id = entry.get("id")
            if kid in ("zara", "leila") and isinstance(item_id, str):
                updates_map[(kid, item_id)] = entry

    purchased_set = set() if args.no_firebase_freeze else fetch_purchased_items()
    if purchased_set:
        print(f"Found {len(purchased_set)} purchased item(s) in Firebase (prices frozen).")

    applied: list[str] = []
    frozen: list[str] = []
    warnings: list[str] = []

    for kid in ("zara", "leila"):
        for item in kids[kid]["deals"]:
            key = (kid, item["id"])
            upd = updates_map.get(key)
            if not upd:
                continue

            if key in purchased_set:
                frozen.append(f"{kid}/{item['id']} ({item['title']})")
                continue

            old_sale = item.get("salePrice")
            old_orig = item.get("originalPrice")
            old_code = item.get("promoCode")
            old_label = item.get("promoLabel")

            new_sale = clean_price(upd.get("salePrice"), "salePrice", item["id"])
            if new_sale is None:
                new_sale = old_sale

            new_orig = (
                clean_price(upd["originalPrice"], "originalPrice", item["id"])
                if "originalPrice" in upd
                else old_orig
            )
            if new_orig is not None and new_sale is not None and new_orig <= new_sale:
                new_orig = None

            new_code = upd["promoCode"] if "promoCode" in upd else old_code
            new_label = upd["promoLabel"] if "promoLabel" in upd else old_label
            if isinstance(new_code, str) and not new_code.strip():
                new_code = None
            if isinstance(new_label, str) and not new_label.strip():
                new_label = None

            # Flag unusually large swings for log visibility
            if old_sale and old_sale > 0 and new_sale and new_sale > 0:
                pct_delta = abs(new_sale - old_sale) / old_sale
                if pct_delta > 0.60:
                    warnings.append(
                        f"{kid}/{item['id']}: large price swing ${old_sale:.2f} -> ${new_sale:.2f} ({pct_delta*100:.0f}%)"
                    )

            item["salePrice"] = new_sale
            item["originalPrice"] = new_orig
            item["promoCode"] = new_code
            item["promoLabel"] = new_label

            if upd.get("note"):
                item["note"] = str(upd["note"]).strip()
            if upd.get("store"):
                item["store"] = str(upd["store"]).strip()
            if upd.get("url") and str(upd["url"]).startswith(("http://", "https://")):
                item["url"] = str(upd["url"]).strip()

            applied.append(
                f"- {kid}/{item['id']} ({item['store']}): "
                f"${old_sale or 0:.2f} -> ${new_sale or 0:.2f}"
                + (f" (orig ${new_orig:.2f})" if new_orig else "")
                + (f" [code: {new_code}]" if new_code else "")
                + (f" [{new_label}]" if new_label else "")
            )

    # Hard guardrail: IDs must be 100% identical before & after
    new_ids = {
        kid: [item["id"] for item in kids[kid]["deals"]]
        for kid in ("zara", "leila")
    }
    if new_ids != original_ids:
        print("[ERROR] Item ID mismatch detected! Aborting without writing.", file=sys.stderr)
        return 1

    now_pt = datetime.now(PT_TZ)
    catalog["lastVerified"] = now_pt.isoformat(timespec="seconds")
    catalog["lastVerifiedDisplay"] = format_pt_display(now_pt)

    print(f"Verified all {len(original_ids['zara']) + len(original_ids['leila'])} item IDs intact.")
    print(f"Timestamp: {catalog['lastVerifiedDisplay']}")
    print(f"Applied updates: {len(applied)} | Frozen (purchased): {len(frozen)}")
    for line in applied:
        print(line)
    if frozen:
        print("Skipped purchased items:", ", ".join(frozen))
    for w in warnings:
        print(f"[WARN] {w}")

    if not args.dry_run:
        tmp_path = DEALS_PATH.with_suffix(".json.tmp")
        with tmp_path.open("w", encoding="utf-8") as f:
            json.dump(catalog, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp_path, DEALS_PATH)
        print(f"Wrote updated {DEALS_PATH}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
