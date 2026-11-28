"""Reusable Antigravity workflow script to check live prices & discounts across deals.json.

Run via `run_workflow(ScriptPath="/Users/umairahmed/Documents/xmas wishlist/scripts/daily_sales_workflow.py")`.
Outputs a JSON array of item updates to `args.get("output_path", "/tmp/zlwishlist_daily_updates.json")`.
"""

import json
import os
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

REPO_DIR = WORKSPACES[0] if WORKSPACES else "/Users/umairahmed/Documents/xmas wishlist"
DEALS_PATH = os.path.join(REPO_DIR, "deals.json")
OUTPUT_PATH = args.get("output_path", "/tmp/zlwishlist_daily_updates.json")
FIREBASE_CLAIMS_URL = (
    "https://xmas-wishlist-for-z-and-l-default-rtdb.firebaseio.com/"
    "wishlistTracker/zara2026/claimsByKid.json"
)

today_pt = datetime.now(ZoneInfo("America/Los_Angeles")).strftime("%B %d, %Y")

with open(DEALS_PATH, "r", encoding="utf-8") as f:
    catalog = json.load(f)

# Best-effort read-only check of already-purchased items so we don't waste searches on them
purchased_set = set()
try:
    req = urllib.request.Request(FIREBASE_CLAIMS_URL, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=8) as resp:
        fb_data = json.loads(resp.read().decode("utf-8"))
    if isinstance(fb_data, dict):
        for kid in ("zara", "leila"):
            for item_id, claim in (fb_data.get(kid) or {}).items():
                if isinstance(claim, dict) and claim.get("purchased") is True:
                    purchased_set.add((kid, item_id))
except Exception as exc:
    log(f"Firebase purchased check skipped ({exc}); checking all items.")

all_items = []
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

by_store = defaultdict(list)
for it in all_items:
    by_store[it["store"] or "Other"].append(it)

batches = []
amazon_items = by_store.pop("Amazon", [])
for i in range(0, len(amazon_items), 9):
    batches.append((f"Amazon batch {i // 9 + 1}", amazon_items[i : i + 9]))

for big_store in ("Comfrt", "Target"):
    if big_store in by_store:
        items = by_store.pop(big_store)
        batches.append((f"{big_store} ({len(items)} items)", items))

remaining_stores = sorted(by_store.items(), key=lambda kv: -len(kv[1]))
current_batch = []
current_stores = []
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

log(
    f"Checking {len(all_items)} unpurchased items across {len(batches)} store-grouped batches "
    f"(skipped {len(purchased_set)} purchased items) for {today_pt}."
)

ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "kid": {"type": "string"},
        "id": {"type": "string"},
        "changed": {"type": "boolean"},
        "salePrice": {"type": ["number", "null"]},
        "originalPrice": {"type": ["number", "null"]},
        "promoCode": {"type": ["string", "null"]},
        "promoLabel": {"type": ["string", "null"]},
        "note": {"type": ["string", "null"]},
        "store": {"type": ["string", "null"]},
        "url": {"type": ["string", "null"]},
        "reason": {"type": "string"},
    },
    "required": ["kid", "id", "changed", "reason"],
}

BATCH_SCHEMA = {
    "type": "object",
    "properties": {
        "batchName": {"type": "string"},
        "items": {"type": "array", "items": ITEM_SCHEMA},
    },
    "required": ["batchName", "items"],
}


def make_prompt(batch_name, items):
    items_json = json.dumps(items, indent=2)
    return f"""Check current live sales, holiday deals, prices, and active promo codes for every item in this batch ({batch_name}).
Today is {today_pt}.

Instructions:
1. Use `search_web` efficiently:
   - First check if the retailer/brand has an active sitewide sale or promo code today.
   - Check current live prices and discounts for each specific product in the batch.
   - Also check whether any previously listed sale, markdown, or promo code has EXPIRED; if so, update back to current regular retail price and clear expired `originalPrice`/`promoCode`/`promoLabel`.
2. Strict accuracy rules:
   - ONLY set `changed: true` if you found verifiable evidence via `search_web` that the price, originalPrice, promoCode, or promoLabel should be updated.
   - NEVER guess or fabricate a price or promo code. If you cannot verify a different price or active promo, set `changed: false` and briefly explain in `reason`.
   - When `changed: true`, include the updated values for `salePrice` (number), `originalPrice` (number or null), `promoCode` (string or null), `promoLabel` (string or null), and optionally `note`, `store`, `url` if they should change (otherwise null).
   - Never flag carrier monthly installments as a sale or promoLabel.
   - Preserve exact `kid` and `id` for EVERY item in the batch so all {len(items)} items appear in the returned `items` array.

Items to check:
{items_json}
"""


phase(f"Search live prices & sales ({today_pt})")
batch_results = await parallel(
    batches,
    lambda b: agent(
        make_prompt(b[0], b[1]),
        schema=BATCH_SCHEMA,
        role=f"Sales check: {b[0]}",
        type_name="research",
        model="flash",
    ),
)

all_results = []
changed_count = 0
for res in batch_results:
    for item in res.get("items", []):
        all_results.append(item)
        if item.get("changed"):
            changed_count += 1

with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
    json.dump(all_results, f, indent=2)

log(f"Finished {len(batches)} batches: checked {len(all_results)} items, {changed_count} verified changes.")
print(json.dumps({"total": len(all_results), "changed": changed_count, "output_path": OUTPUT_PATH}))
