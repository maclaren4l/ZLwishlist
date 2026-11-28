#!/usr/bin/env python3
"""Cloud daily price & discount checker using Gemini API with Google Search grounding.

Reads `deals.json`, skips items already marked `purchased: true` in Firebase RTDB
(read-only), checks live prices and promo codes in store-grouped batches via
Google Search grounding, and writes verified updates to an output JSON file for
`scripts/apply_price_updates.py`.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parent.parent
DEALS_PATH = REPO_ROOT / "deals.json"
FIREBASE_CLAIMS_URL = (
    "https://xmas-wishlist-for-z-and-l-default-rtdb.firebaseio.com/"
    "wishlistTracker/zara2026/claimsByKid.json"
)
PT_TZ = ZoneInfo("America/Los_Angeles")
DEFAULT_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"


def fetch_purchased_items() -> set[tuple[str, str]]:
    """Read-only fetch of purchased items from Firebase RTDB."""
    purchased: set[tuple[str, str]] = set()
    try:
        req = urllib.request.Request(FIREBASE_CLAIMS_URL, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if isinstance(data, dict):
            for kid in ("zara", "leila"):
                kid_claims = data.get(kid) or {}
                if isinstance(kid_claims, dict):
                    for item_id, claim in kid_claims.items():
                        if isinstance(claim, dict) and claim.get("purchased") is True:
                            purchased.add((kid, item_id))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        print(f"[WARN] Could not reach Firebase to check purchased items ({exc}); checking all items.")
    return purchased


def build_batches(catalog: dict, purchased_set: set[tuple[str, str]]) -> list[tuple[str, list[dict]]]:
    """Pack unpurchased items into store-grouped batches of ~8-11 items."""
    all_items: list[dict] = []
    for kid in ("zara", "leila"):
        for item in catalog["kids"][kid]["deals"]:
            if (kid, item["id"]) in purchased_set:
                continue
            all_items.append({
                "kid": kid,
                "id": item["id"],
                "title": item.get("title"),
                "store": item.get("store"),
                "category": item.get("category"),
                "salePrice": item.get("salePrice"),
                "originalPrice": item.get("originalPrice"),
                "promoCode": item.get("promoCode"),
                "promoLabel": item.get("promoLabel"),
                "note": item.get("note"),
                "url": item.get("url"),
            })

    by_store: dict[str, list[dict]] = defaultdict(list)
    for it in all_items:
        by_store[it["store"] or "Other"].append(it)

    batches: list[tuple[str, list[dict]]] = []

    amazon_items = by_store.pop("Amazon", [])
    for i in range(0, len(amazon_items), 9):
        batches.append((f"Amazon batch {i // 9 + 1}", amazon_items[i : i + 9]))

    for big_store in ("Comfrt", "Target"):
        if big_store in by_store:
            items = by_store.pop(big_store)
            batches.append((f"{big_store} ({len(items)} items)", items))

    remaining_stores = sorted(by_store.items(), key=lambda kv: -len(kv[1]))
    current_batch: list[dict] = []
    current_stores: list[str] = []
    for store_name, items in remaining_stores:
        if current_batch and len(current_batch) + len(items) > 11:
            label = ", ".join(current_stores[:3]) + (
                f" +{len(current_stores) - 3}" if len(current_stores) > 3 else ""
            )
            batches.append((label, current_batch))
            current_batch = []
            current_stores = []
        current_batch.extend(items)
        current_stores.append(store_name)
    if current_batch:
        label = ", ".join(current_stores[:3]) + (
            f" +{len(current_stores) - 3}" if len(current_stores) > 3 else ""
        )
        batches.append((label, current_batch))

    return batches


def make_prompt(batch_name: str, items: list[dict], today_pt: str) -> str:
    items_json = json.dumps(items, indent=2)
    return f"""You are a meticulous holiday shopping price researcher.
Today is {today_pt}.
Use Google Search to check current live retail prices, active sales, holiday deals, and valid promo codes for every item in this batch ({batch_name}).

Instructions:
1. Search efficiently:
   - First check if the retailer/brand has an active sitewide sale or promo code today.
   - Check current live prices and discounts for each specific product in the batch.
   - Also check whether any previously listed sale, markdown, or promo code has EXPIRED; if so, update back to current regular retail price and set expired `originalPrice`, `promoCode`, and `promoLabel` to null.
2. Strict accuracy rules:
   - ONLY set `changed: true` if you found verifiable evidence via Google Search that `salePrice`, `originalPrice`, `promoCode`, or `promoLabel` should be updated.
   - NEVER guess or fabricate a price or promo code. If you cannot verify a different price or active promo, set `changed: false` and briefly explain why in `reason`.
   - When `changed: true`, include the updated numeric `salePrice`, `originalPrice` (number or null), `promoCode` (string or null), `promoLabel` (string or null), and optionally `note`, `store`, or `url` if they should change (otherwise null).
   - Never flag carrier monthly installments as a sale or promoLabel.
   - Preserve exact `kid` and `id` for EVERY item in the batch so all {len(items)} items appear in the returned `items` array.

Return ONLY valid JSON matching this structure:
{{
  "batchName": "{batch_name}",
  "items": [
    {{
      "kid": "zara or leila",
      "id": "exact-item-id",
      "changed": true,
      "salePrice": 29.99,
      "originalPrice": 49.99,
      "promoCode": null,
      "promoLabel": "40% Off Sale",
      "note": null,
      "store": null,
      "url": null,
      "reason": "Brief verification note"
    }}
  ]
}}

Items to check:
{items_json}
"""


def extract_json_object(raw_text: str) -> dict:
    """Parse JSON from direct output or markdown ```json ... ``` blocks."""
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]*\}", text)
        if not m:
            raise
        return json.loads(m.group(0))


def check_batch(
    client,
    model: str,
    batch_name: str,
    items: list[dict],
    today_pt: str,
    schema_cls,
) -> tuple[str, list[dict], Optional[str]]:
    """Run one store-grouped batch via Gemini with Google Search grounding + retries."""
    from google.genai import types

    prompt = make_prompt(batch_name, items, today_pt)
    search_tool = types.Tool(google_search=types.GoogleSearch())

    use_structured = True
    last_err: Optional[str] = None

    for attempt in range(1, 5):
        try:
            if use_structured:
                config = types.GenerateContentConfig(
                    tools=[search_tool],
                    response_mime_type="application/json",
                    response_schema=schema_cls,
                    temperature=0.1,
                )
            else:
                config = types.GenerateContentConfig(
                    tools=[search_tool],
                    temperature=0.1,
                )

            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config=config,
            )
            raw_text = response.text or ""
            parsed = extract_json_object(raw_text)
            returned_items = parsed.get("items", [])
            if not isinstance(returned_items, list):
                raise ValueError("Response JSON missing 'items' list")
            return batch_name, returned_items, None

        except Exception as exc:
            err_str = str(exc)
            last_err = err_str
            # If the model rejects combining google_search + response_schema, fall back cleanly
            if use_structured and ("INVALID_ARGUMENT" in err_str or "response_schema" in err_str or "response_mime_type" in err_str):
                print(f"[INFO] {batch_name}: falling back to text JSON parsing with Google Search grounding.")
                use_structured = False
                continue

            # Fail fast on non-retryable auth / missing-model errors
            if any(code in err_str for code in ("404 NOT_FOUND", "401 UNAUTHENTICATED", "403 PERMISSION_DENIED")):
                return batch_name, [], last_err

            # Backoff for rate limits (429) or transient 5xx / JSON parse glitches
            wait_s = min(60, 4 * (2 ** (attempt - 1)))
            print(f"[WARN] {batch_name} attempt {attempt}/4 failed ({err_str[:160]}); retrying in {wait_s}s...")
            time.sleep(wait_s)

    return batch_name, [], last_err


def main() -> int:
    parser = argparse.ArgumentParser(description="Check live wishlist prices via Gemini API + Google Search.")
    parser.add_argument("--output", default="/tmp/zlwishlist_daily_updates.json", help="Output path for updates JSON.")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"Gemini model name (default: {DEFAULT_MODEL}).")
    parser.add_argument("--workers", type=int, default=3, help="Max concurrent API requests (default: 3).")
    parser.add_argument("--no-firebase-freeze", action="store_true", help="Do not skip purchased items from Firebase.")
    parser.add_argument("--dry-run-batches", action="store_true", help="Print batch plan and exit without calling Gemini.")
    args = parser.parse_args()

    with DEALS_PATH.open("r", encoding="utf-8") as f:
        catalog = json.load(f)

    purchased_set = set() if args.no_firebase_freeze else fetch_purchased_items()
    batches = build_batches(catalog, purchased_set)
    total_to_check = sum(len(b[1]) for b in batches)
    today_pt = datetime.now(PT_TZ).strftime("%B %d, %Y")

    print(
        f"Prepared {len(batches)} store-grouped batches covering {total_to_check} unpurchased items "
        f"(skipped {len(purchased_set)} purchased items) for {today_pt}."
    )

    if args.dry_run_batches:
        for idx, (bname, bitems) in enumerate(batches, 1):
            print(f"  {idx:2d}. {bname}: {len(bitems)} items")
        return 0

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        print(
            "[ERROR] GEMINI_API_KEY environment variable is not set. "
            "Add it under GitHub Repo Settings -> Secrets and variables -> Actions.",
            file=sys.stderr,
        )
        return 1

    from google import genai
    from pydantic import BaseModel

    class ItemUpdate(BaseModel):
        kid: str
        id: str
        changed: bool
        salePrice: Optional[float] = None
        originalPrice: Optional[float] = None
        promoCode: Optional[str] = None
        promoLabel: Optional[str] = None
        note: Optional[str] = None
        store: Optional[str] = None
        url: Optional[str] = None
        reason: str

    class BatchResult(BaseModel):
        batchName: str
        items: list[ItemUpdate]

    client = genai.Client(api_key=api_key)
    all_results: list[dict] = []
    failed_batches: list[str] = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        future_map = {
            pool.submit(check_batch, client, args.model, bname, bitems, today_pt, BatchResult): bname
            for bname, bitems in batches
        }
        for future in concurrent.futures.as_completed(future_map):
            bname, items_out, err = future.result()
            if err:
                print(f"[ERROR] Batch failed after retries: {bname} — {err}", file=sys.stderr)
                failed_batches.append(bname)
            else:
                changed_in_batch = sum(1 for it in items_out if it.get("changed"))
                print(f"[OK] {bname}: {len(items_out)} items processed, {changed_in_batch} verified change(s).")
                all_results.extend(items_out)

    # Fail only if ALL batches failed (e.g. bad API key or outage)
    if batches and len(failed_batches) == len(batches):
        print("[ERROR] All batches failed; aborting without writing updates.", file=sys.stderr)
        return 1

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        json.dump(all_results, f, indent=2, ensure_ascii=False)
        f.write("\n")

    changed_total = sum(1 for r in all_results if r.get("changed"))
    print(
        f"Done: {len(all_results)} items checked, {changed_total} verified updates written to {out_path} "
        f"(failed batches: {len(failed_batches)})."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
