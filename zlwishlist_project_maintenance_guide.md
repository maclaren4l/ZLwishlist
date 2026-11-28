# 🎄 Zara & Leila's Christmas Wishlists — Sale Hub & 4-Person Gift Tracker

A zero-build, single-file web application (`index.html`) hosted on **GitHub Pages** and backed by **Firebase Realtime Database** for live, multi-user gift claiming and Black Friday / holiday deal tracking across both Zara and Leila's wishlists.

* **Live Site:** `https://maclaren4l.github.io/ZLwishlist/`
* **GitHub Repository:** `https://github.com/maclaren4l/ZLwishlist`
* **Firebase Project ID:** `xmas-wishlist-for-z-and-l`
* **Realtime Database URL:** `https://xmas-wishlist-for-z-and-l-default-rtdb.firebaseio.com`

---

## 1. Architecture Overview

This project intentionally uses a **single-file architecture** (`index.html`) with CDN-loaded dependencies so no `npm`, bundler, or build pipeline is required:

* **Styling:** Tailwind CSS via CDN (`https://cdn.tailwindcss.com`) with custom festive palette tokens (`forest`, `cream`, `berry`, `gold`) configured inline in `tailwind.config`.
* **Typography:** Google Fonts (`Inter` for UI/body and `Playfair Display` for headings).
* **Real-Time Multi-User Sync:** Firebase JS SDK `v13.4.0` (`firebase-app.js` and `firebase-database.js`) imported via ES modules.
* **Offline / Fallback Persistence:** Automatic read/write mirroring to `localStorage` under `zara_leila_christmas_wishlist_v3` so the page remains usable even if Firebase is unreachable or rules expire.

---

## 2. Repository & File Structure

```text
ZLwishlist/
├── .github/workflows/
│   └── daily-price-check.yml         # Cloud daily 7 AM PST GitHub Actions workflow (zero local machine needed)
├── index.html                        # Application UI, Firebase sync, and live price-check banner
├── deals.json                        # Wishlist catalog, prices, promos & lastVerified timestamp
├── scripts/
│   ├── cloud_price_check.py          # Gemini API + Google Search grounding price checker (for GitHub Actions)
│   ├── daily_sales_workflow.py       # Local Antigravity store-grouped parallel live-sales workflow
│   └── apply_price_updates.py        # Validated deals.json updater (ID lock + purchased-item freeze)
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
1. **Test Mode Expiration (30 Days):** Firebase Realtime Database *Test Mode* rules automatically expire 30 days after creation. If the header pill turns amber (`Syncing / Local Fallback`), open the [Firebase Console](https://console.firebase.google.com/) → **Build → Realtime Database → Rules** and update `.read` and `.write` (or extend the timestamp).
2. **Legacy Compatibility:** `claims` at the root of `wishlistTracker/zara2026` mirrors `claimsByKid/zara` so any older cached browser sessions stay compatible.

---

## 4. How to Add, Edit, or Remove Deals in Your IDE

Open `index.html` and locate the `KIDS_DATA` object inside `<script type="module">` (around **Section 2: VERIFIED BLACK FRIDAY / HOLIDAY SALE ITEMS FOR ZARA & LEILA**).

Each child (`zara` and `leila`) has a `deals` array. To add a new deal, append an object matching this schema:

```javascript
{
  id: 'unique-kebab-case-id',        // MUST be unique across the list (used as the Firebase claim key)
  title: 'Product Name',             // Displayed as card headline
  category: 'Apparel & Shoes',       // Auto-populates the category filter tabs
  store: 'Target',                   // Displayed on card & summary export
  salePrice: 24.99,                  // Numeric value used for shopper subtotals
  originalPrice: 39.99,              // Used to calculate "Save X%" badge
  note: 'Optional short description',// Set to null if not needed
  promoCode: 'SAVE20',               // Optional: renders copy-to-clipboard code box (or null)
  promoLabel: '20% off sitewide',    // Optional: renders promo callout badge (or null)
  url: 'https://www.example.com/...' // Direct retailer link
}
```

### Rules When Editing Deals
* **Never reuse an `id`:** Because claim states are keyed by `item.id` in Firebase (`claimsByKid/{kid}/{itemId}`), changing an existing item's `id` will orphan its existing claim in the database.
* **Categories are dynamic:** Adding a new `category` string automatically generates a corresponding filter tab in the UI.
* **GoWish Links:** Update `KIDS_DATA.leila.goWishUrl` in `index.html` if you generate a direct GoWish shortlink for Leila's list.

---

## 5. Local Development & Deployment Workflow

### Running Locally in an IDE (VS Code / Cursor)
1. Clone the repository:
   ```bash
   git clone https://github.com/maclaren4l/ZLwishlist.git
   cd ZLw补充-or-ZLwishlist
   ```
2. Because `index.html` uses `<script type="module">`, open it with a local HTTP server rather than `file://` (e.g., VS Code **Live Server** extension, or `python3 -m http.server 8080` → `http://localhost:8080`).
   * *Note:* Any claims you toggle while testing locally will write to the live Firebase database (`xmas-wishlist-for-z-and-l`), so remember to reset test claims afterward.

### Deploying Updates to GitHub Pages
1. Save your changes to `index.html`.
2. Commit and push to `main`:
   ```bash
   git add index.html README.md
   git commit -m "Update wishlist deals"
   git push origin main
   ```
3. GitHub Actions (`pages build and deployment`) will automatically publish the updated site to `https://maclaren4l.github.io/ZLwishlist/` within 30–60 seconds.