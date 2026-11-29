# 🎄 Zara & Leila's Christmas Wishlists — Sale Hub & 4-Person Gift Tracker

A zero-build web application (`index.html` + `deals.json`) hosted on **GitHub Pages**, backed by **Firebase Realtime Database** for live multi-user gift claiming, and updated automatically every morning in the cloud via **GitHub Actions + Gemini API (Google Search grounding)**.

* **Live Site:** `https://maclaren4l.github.io/ZLwishlist/`
* **GitHub Repository:** `https://github.com/maclaren4l/ZLwishlist`
* **Firebase Project ID:** `xmas-wishlist-for-z-and-l`
* **Realtime Database URL:** `https://xmas-wishlist-for-z-and-l-default-rtdb.firebaseio.com`

---

## 1. Architecture Overview

This project intentionally uses a **zero-build static architecture** with CDN-loaded dependencies so no `npm`, bundler, or build pipeline is required:

* **Application UI (`index.html`):** Tailwind CSS via CDN (`https://cdn.tailwindcss.com`) with custom festive palette tokens (`forest`, `cream`, `berry`, `gold`), Google Fonts (`Inter` and `Playfair Display`), and a live **"Prices last checked"** banner + disclaimer telling visitors that retailer prices/promos can change at any time.
* **Catalog & Deal Data (`deals.json`):** Loaded dynamically at startup via `fetch('./deals.json', { cache: 'no-store' })`. Keeping product prices and promos separate from `index.html` ensures daily automated price updates never touch `firebaseConfig`, sync logic, or UI code.
* **Real-Time Multi-User Sync:** Firebase JS SDK `v13.4.0` (`firebase-app.js` and `firebase-database.js`) imported via ES modules.
* **Offline / Fallback Persistence:** Automatic read/write mirroring to `localStorage` under `zara_leila_christmas_wishlist_v3` so the page remains usable even if Firebase is unreachable or rules expire.

---

## 2. Repository & File Structure

```text
ZLwishlist/
├── .github/workflows/
│   └── daily-price-check.yml         # Cloud daily 7:00 AM PST GitHub Actions workflow (no laptop needed)
├── index.html                        # Application UI, Firebase sync, and live price-check banner
├── deals.json                        # Wishlist catalog, prices, promos & lastVerified timestamp
├── scripts/
│   ├── cloud_price_check.py          # Gemini API + Google Search grounding price checker (GitHub Actions)
│   ├── apply_price_updates.py        # Validated deals.json updater (ID lock + purchased-item freeze)
│   ├── daily_sales_workflow.py       # Optional local Antigravity parallel live-sales workflow
│   └── rate_items.py                 # Local item-by-item Parent Satisfaction rating UI (saves to deals.json)
└── zlwishlist_project_maintenance_guide.md
```

---

## 3. Firebase Realtime Database Schema

All shared state lives under the root path `wishlistTracker/zara2026` in Firebase Realtime Database:

```json
{
  "wishlistTracker": {
    "zara2026": {
      "shoppers": [
        "Shopper 1",
        "Shopper 2",
        "Shopper 3",
        "Shopper 4"
      ],
      "claimsByKid": {
        "zara": {
          "airpods-4-anc": {
            "shopperIndex": 0,
            "purchased": true
          }
        },
        "leila": {
          "leila-lululemon-wristlet": {
            "shopperIndex": 2,
            "purchased": false
          }
        }
      },
      "claims": {
        "airpods-4-anc": {
          "shopperIndex": 0,
          "purchased": true
        }
      }
    }
  }
}
```

### Important Firebase Notes for Maintenance
1. **No Prices Stored in Firebase:** Firebase only stores shopper names and claim/purchased statuses. Shopper subtotals and `"Save X%"` badges are calculated in the browser from `deals.json`.
2. **Purchased-Item Price Freeze:** The daily price-check scripts do a read-only GET on `claimsByKid.json` and automatically skip updating prices on items already marked `purchased: true`, keeping shoppers' recorded subtotals accurate.
3. **Test Mode Expiration (30 Days):** Firebase Realtime Database *Test Mode* rules automatically expire 30 days after creation. If the header pill turns amber (`Syncing / Local Fallback`), open the [Firebase Console](https://console.firebase.google.com/) → **Build → Realtime Database → Rules** and update `.read` and `.write` (or extend the timestamp).
4. **Legacy Compatibility:** `claims` at the root of `wishlistTracker/zara2026` mirrors `claimsByKid/zara` so older cached browser sessions stay compatible.

---

## 4. How to Add, Edit, or Remove Deals Manually

Open `deals.json` and edit `kids.zara.deals` or `kids.leila.deals`. Each item follows this JSON schema:

```json
{
  "id": "unique-kebab-case-id",
  "title": "Product Name",
  "category": "Apparel & Shoes",
  "store": "Target",
  "salePrice": 24.99,
  "originalPrice": 39.99,
  "note": "Optional short description",
  "promoCode": "SAVE20",
  "promoLabel": "20% off sitewide",
  "url": "https://www.example.com/...",
  "goWishUrl": "https://gowish.com/...",
  "image": "https://img.gowish.com/...",
  "parentRating": "good"
}
```

### Parent Satisfaction Ratings (`parentRating`)
* Each item supports an optional `"parentRating"` field: `"good"` (`😊`), `"mid"` (`😐`), `"bad"` (`☹️`), or `null` (unrated — no badge shown).
* Ratings are preserved automatically during daily cloud price checks (`scripts/apply_price_updates.py`).
* **Easy Item-by-Item Rating Tool:** Run `python3 scripts/rate_items.py` locally to open a visual grid of Zara's and Leila's items where clicking 😊 / 😐 / ☹️ auto-saves directly to `deals.json`. Commit and push `deals.json` when finished to publish to GitHub Pages.

### How Discount Badges & Filters Work
* An item is automatically marked **On Sale** if **any** of these are true:
  * `originalPrice > salePrice` (renders a red **`Save X%`** badge and strikethrough original price)
  * `promoCode` is set (renders a gold copy-to-clipboard code box)
  * `promoLabel` is set (renders a promo callout banner or **`Deal`** badge)
* **Never rename or reuse an `id`:** Because claim states are keyed by `item.id` in Firebase (`claimsByKid/{kid}/{itemId}`), changing an existing item's `id` will orphan its claim in the database.
* **Categories are dynamic:** Adding a new `category` string automatically generates a corresponding filter tab in the UI.
* **GoWish Links:** Update `kids.zara.goWishUrl` or `kids.leila.goWishUrl` in `deals.json` if a GoWish shortlink changes.

---

## 5. Automated Daily Cloud Price Checks (GitHub Actions)

Prices, promo codes, and the webpage's **"Prices last checked"** timestamp are automatically refreshed in the cloud with no local machine required.

### How It Works
1. **Schedule:** `.github/workflows/daily-price-check.yml` runs every day at **7:00 AM PST** (`0 15 * * *` UTC).
2. **Holiday Cutoff:** Scheduled runs automatically stop after **December 19, 2026** so API credits aren't consumed after Christmas shopping wraps up. (Manual runs still work anytime.)
3. **Price Search (`scripts/cloud_price_check.py`):**
   * Queries Firebase (read-only) to skip already-purchased items.
   * Groups remaining items by store (~11–12 batches) and checks live prices & promo codes via **`gemini-3.5-flash-lite`** with **Google Search grounding** (5,000 free search grounding requests/month on Tier 1).
4. **Validation & Safety Guardrails (`scripts/apply_price_updates.py`):**
   * Hard-verifies that all 119 item `id`s match before and after (aborts on any ID mismatch).
   * Freezes prices on already-purchased items, validates numeric prices, and clears invalid `originalPrice <= salePrice`.
   * Updates `lastVerified` and `lastVerifiedDisplay` in `deals.json`.
5. **Auto-Deploy:** The workflow asserts that **only `deals.json`** changed, writes a run summary to the GitHub Actions UI, and commits & pushes to `main`—triggering GitHub Pages to redeploy automatically within 30–60 seconds.

### Required Secret & Manual Controls
* **API Key Secret:** `GEMINI_API_KEY` (from [Google AI Studio](https://aistudio.google.com/apikey) on a **Paid Tier 1** project) stored under **GitHub Repo → Settings → Secrets and variables → Actions**.
* **Run Manually Anytime:** Open **Actions → Daily Wishlist Price & Discount Check → Run workflow**.
  * Check **`dry_run`** to preview changes without committing.
  * Optionally override **`model`** (defaults to `gemini-3.5-flash-lite`).
* **Extending the Cutoff Date:** Edit `20261219` in `.github/workflows/daily-price-check.yml` if you want scheduled runs to continue past Dec 19, 2026.

---

## 6. Local Development & Deployment Workflow

### Running Locally in an IDE (VS Code / Cursor)
1. Clone the repository and pull latest daily price updates:
   ```bash
   git clone https://github.com/maclaren4l/ZLwishlist.git
   cd ZLwishlist
   git pull --rebase origin main
   ```
2. Because `index.html` uses `<script type="module">` and `fetch('./deals.json')`, open it with a local HTTP server rather than `file://` (e.g., VS Code **Live Server** extension, or `python3 -m http.server 8080` → `http://localhost:8080`).
   * *Note:* Any claims you toggle while testing locally will write to the live Firebase database (`xmas-wishlist-for-z-and-l`), so remember to reset test claims afterward.

### Deploying Manual Updates to GitHub Pages
1. Always pull first (`git pull --rebase origin main`) so you have the latest automated `deals.json` commit from GitHub Actions.
2. Save your changes to `deals.json`, `index.html`, or docs.
3. Commit and push to `main`:
   ```bash
   git add deals.json index.html zlwishlist_project_maintenance_guide.md
   git commit -m "Update wishlist deals"
   git push origin main
   ```
4. GitHub Actions (`pages build and deployment`) will automatically publish the updated site to `https://maclaren4l.github.io/ZLwishlist/` within 30–60 seconds.
