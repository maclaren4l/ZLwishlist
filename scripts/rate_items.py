#!/usr/bin/env python3
"""Local item-by-item Parent Satisfaction rating tool for deals.json.

Usage:
    python3 scripts/rate_items.py
    python3 scripts/rate_items.py --port 8765 --no-browser

Opens a local visual webpage where you can mark each item in Zara's and Leila's
wishlists as:
  - "good" (😊 Parent Pick / Recommend)
  - "mid"  (😐 Mid)
  - "bad"  (☹️ Not Recommended)
  - null   (Unrated — click the active button again to clear)

Every click saves immediately and atomically to deals.json without modifying
item IDs, prices, or promo fields.
"""

from __future__ import annotations

import argparse
import json
import os
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEALS_PATH = REPO_ROOT / "deals.json"
VALID_RATINGS = {"good", "mid", "bad", None}
FILE_LOCK = threading.Lock()

HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Parent Satisfaction Rater — Zara &amp; Leila's Wishlists</title>
  <script src="https://cdn.tailwindcss.com"></script>
</head>
<body class="bg-[#fdfbf7] text-slate-800 antialiased min-h-screen">
  <header class="bg-[#123524] text-white border-b-4 border-[#cfa03c] sticky top-0 z-30 shadow-md">
    <div class="max-w-6xl mx-auto px-4 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <div>
        <div class="text-xs font-bold uppercase tracking-wider text-[#fbf3e0]/80">Local Admin Tool • Auto-saves to deals.json</div>
        <h1 class="text-xl sm:text-2xl font-bold tracking-tight">Parent Satisfaction Rater (Item by Item)</h1>
      </div>
      <div class="flex items-center gap-3">
        <span id="saveStatus" class="text-xs font-semibold px-3 py-1.5 rounded-full bg-white/10 border border-white/20 text-emerald-200">
          Ready
        </span>
        <span id="overallProgress" class="text-xs font-bold px-3 py-1.5 rounded-full bg-[#cfa03c] text-[#0a1f16]">
          0 / 0 Rated
        </span>
      </div>
    </div>
  </header>

  <main class="max-w-6xl mx-auto px-4 py-6 space-y-5">
    <!-- Kid Tabs -->
    <div class="grid grid-cols-2 gap-3" id="kidTabs"></div>

    <!-- Filters & Search -->
    <div class="bg-white rounded-2xl border border-[#efe7d6] p-4 flex flex-col md:flex-row md:items-center justify-between gap-3 shadow-xs">
      <div class="flex flex-wrap items-center gap-1.5" id="filterPills"></div>
      <input
        id="searchInput"
        type="text"
        placeholder="Search item title, store, or category..."
        class="w-full md:w-72 px-3.5 py-2 rounded-xl border border-slate-200 bg-[#fdfbf7] text-sm focus:outline-none focus:border-[#123524]"
      />
    </div>

    <!-- Items Grid -->
    <div id="itemsGrid" class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4"></div>
    <div id="emptyMsg" class="hidden bg-white rounded-2xl border border-[#efe7d6] p-10 text-center text-slate-500 text-sm">
      No items match this filter.
    </div>
  </main>

  <script>
    let catalog = null;
    let activeKid = 'zara';
    let activeFilter = 'all'; // 'all' | 'unrated' | 'good' | 'mid' | 'bad'
    let searchQuery = '';

    const FILTERS = [
      { id: 'all', label: 'All' },
      { id: 'unrated', label: 'Unrated' },
      { id: 'good', label: '😊 Parent Pick' },
      { id: 'mid', label: '😐 Mid' },
      { id: 'bad', label: '☹️ Not Recommended' }
    ];

    function setSaveStatus(text, isError = false) {
      const el = document.getElementById('saveStatus');
      el.textContent = text;
      el.className = isError
        ? 'text-xs font-semibold px-3 py-1.5 rounded-full bg-red-500/20 border border-red-300/50 text-red-100'
        : 'text-xs font-semibold px-3 py-1.5 rounded-full bg-white/10 border border-white/20 text-emerald-200';
    }

    function escapeHtml(str) {
      return String(str || '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
    }

    function formatPrice(val) {
      return val > 0 ? '$' + Number(val).toFixed(2) : 'Price varies';
    }

    async function loadDeals() {
      const resp = await fetch('/api/deals', { cache: 'no-store' });
      catalog = await resp.json();
      render();
    }

    async function setRating(kid, itemId, nextRating) {
      const deals = catalog.kids[kid].deals;
      const item = deals.find(d => d.id === itemId);
      if (!item) return;

      const resolved = item.parentRating === nextRating ? null : nextRating;
      const prev = item.parentRating;
      item.parentRating = resolved;
      render();
      setSaveStatus('Saving...');

      try {
        const resp = await fetch('/api/rate', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ kid, id: itemId, rating: resolved })
        });
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        setSaveStatus('Saved to deals.json ✓');
      } catch (err) {
        item.parentRating = prev;
        render();
        setSaveStatus('Save failed — retry', true);
        console.error(err);
      }
    }

    function render() {
      if (!catalog) return;

      const allDeals = [...catalog.kids.zara.deals, ...catalog.kids.leila.deals];
      const totalRated = allDeals.filter(d => d.parentRating).length;
      document.getElementById('overallProgress').textContent = `${totalRated} / ${allDeals.length} Rated`;

      // Kid Tabs
      const kidTabs = document.getElementById('kidTabs');
      kidTabs.innerHTML = ['zara', 'leila'].map(kId => {
        const kid = catalog.kids[kId];
        const isActive = activeKid === kId;
        const ratedCount = kid.deals.filter(d => d.parentRating).length;
        return `
          <button
            data-kid="${kId}"
            class="kid-tab px-4 py-3 rounded-2xl border text-left transition cursor-pointer flex items-center justify-between ${
              isActive
                ? 'bg-[#123524] text-white border-[#123524] shadow-sm'
                : 'bg-white text-slate-700 border-[#efe7d6] hover:bg-[#f8f4eb]'
            }"
          >
            <div>
              <div class="font-bold text-base">${kid.emoji} ${escapeHtml(kid.tabLabel)}</div>
              <div class="text-xs ${isActive ? 'text-emerald-100' : 'text-slate-500'}">
                ${ratedCount} of ${kid.deals.length} rated
              </div>
            </div>
            <span class="text-xs font-bold px-2.5 py-1 rounded-full ${
              isActive ? 'bg-[#cfa03c] text-[#0a1f16]' : 'bg-[#f8f4eb] text-slate-700'
            }">
              ${kid.deals.length - ratedCount} left
            </span>
          </button>
        `;
      }).join('');

      document.querySelectorAll('.kid-tab').forEach(btn => {
        btn.addEventListener('click', () => {
          activeKid = btn.dataset.kid;
          render();
        });
      });

      const deals = catalog.kids[activeKid].deals;
      const counts = {
        all: deals.length,
        unrated: deals.filter(d => !d.parentRating).length,
        good: deals.filter(d => d.parentRating === 'good').length,
        mid: deals.filter(d => d.parentRating === 'mid').length,
        bad: deals.filter(d => d.parentRating === 'bad').length
      };

      // Filter Pills
      const filterPills = document.getElementById('filterPills');
      filterPills.innerHTML = FILTERS.map(f => {
        const isActive = activeFilter === f.id;
        return `
          <button
            data-filter="${f.id}"
            class="filter-pill px-3 py-1.5 rounded-full text-xs font-semibold border transition cursor-pointer ${
              isActive
                ? 'bg-[#123524] text-white border-[#123524]'
                : 'bg-white text-slate-600 border-slate-200 hover:border-[#123524]'
            }"
          >
            ${f.label} (${counts[f.id]})
          </button>
        `;
      }).join('');

      document.querySelectorAll('.filter-pill').forEach(btn => {
        btn.addEventListener('click', () => {
          activeFilter = btn.dataset.filter;
          render();
        });
      });

      // Filtered List
      const q = searchQuery.trim().toLowerCase();
      const filtered = deals.filter(item => {
        if (activeFilter === 'unrated' && item.parentRating) return false;
        if (['good', 'mid', 'bad'].includes(activeFilter) && item.parentRating !== activeFilter) return false;
        if (q) {
          const hay = `${item.title} ${item.store} ${item.category} ${item.note || ''}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });

      const grid = document.getElementById('itemsGrid');
      const emptyMsg = document.getElementById('emptyMsg');
      if (filtered.length === 0) {
        grid.innerHTML = '';
        emptyMsg.classList.remove('hidden');
        return;
      }
      emptyMsg.classList.add('hidden');

      grid.innerHTML = filtered.map(item => {
        const r = item.parentRating;
        const borderClass =
          r === 'good' ? 'border-emerald-300 bg-emerald-50/30' :
          r === 'mid'  ? 'border-amber-300 bg-amber-50/30' :
          r === 'bad'  ? 'border-rose-300 bg-rose-50/30' :
                         'border-[#efe7d6] bg-white';

        return `
          <div class="rounded-2xl border p-4 flex flex-col justify-between gap-3 transition ${borderClass}">
            <div class="flex gap-3">
              ${item.image ? `
                <img
                  src="${item.image}"
                  alt="${escapeHtml(item.title)}"
                  loading="lazy"
                  referrerpolicy="no-referrer"
                  class="w-20 h-20 object-contain rounded-xl bg-white border border-slate-100 shrink-0 p-1"
                />
              ` : ''}
              <div class="min-w-0 flex-1">
                <div class="text-[11px] font-semibold text-slate-500 truncate">${escapeHtml(item.category)} • ${escapeHtml(item.store)}</div>
                <div class="font-bold text-sm text-slate-900 leading-snug mt-0.5">${escapeHtml(item.title)}</div>
                <div class="text-sm font-extrabold text-[#123524] mt-1">${formatPrice(item.salePrice)}</div>
              </div>
            </div>

            <div class="grid grid-cols-3 gap-2 pt-2 border-t border-slate-200/70">
              <button
                data-item-id="${escapeHtml(item.id)}"
                data-rating="good"
                class="rate-btn py-2 px-2 rounded-xl border text-xs font-bold transition cursor-pointer flex flex-col items-center gap-0.5 ${
                  r === 'good'
                    ? 'bg-emerald-700 text-white border-emerald-700 shadow-xs'
                    : 'bg-white text-slate-700 border-slate-200 hover:border-emerald-500 hover:bg-emerald-50'
                }"
              >
                <span class="text-lg leading-none">😊</span>
                <span>Good</span>
              </button>
              <button
                data-item-id="${escapeHtml(item.id)}"
                data-rating="mid"
                class="rate-btn py-2 px-2 rounded-xl border text-xs font-bold transition cursor-pointer flex flex-col items-center gap-0.5 ${
                  r === 'mid'
                    ? 'bg-amber-600 text-white border-amber-600 shadow-xs'
                    : 'bg-white text-slate-700 border-slate-200 hover:border-amber-500 hover:bg-amber-50'
                }"
              >
                <span class="text-lg leading-none">😐</span>
                <span>Mid</span>
              </button>
              <button
                data-item-id="${escapeHtml(item.id)}"
                data-rating="bad"
                class="rate-btn py-2 px-2 rounded-xl border text-xs font-bold transition cursor-pointer flex flex-col items-center gap-0.5 ${
                  r === 'bad'
                    ? 'bg-[#b0243d] text-white border-[#b0243d] shadow-xs'
                    : 'bg-white text-slate-700 border-slate-200 hover:border-rose-500 hover:bg-rose-50'
                }"
              >
                <span class="text-lg leading-none">☹️</span>
                <span>No</span>
              </button>
            </div>
          </div>
        `;
      }).join('');

      document.querySelectorAll('.rate-btn').forEach(btn => {
        btn.addEventListener('click', () => {
          setRating(activeKid, btn.dataset.itemId, btn.dataset.rating);
        });
      });
    }

    document.getElementById('searchInput').addEventListener('input', (e) => {
      searchQuery = e.target.value;
      render();
    });

    loadDeals();
  </script>
</body>
</html>
"""


class RatingHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/" or self.path.startswith("/?"):
            body = HTML_PAGE.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if self.path == "/api/deals":
            with FILE_LOCK:
                data = json.loads(DEALS_PATH.read_text(encoding="utf-8"))
            self._send_json(HTTPStatus.OK, data)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self) -> None:
        if self.path != "/api/rate":
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, json.JSONDecodeError):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON body"})
            return

        kid = payload.get("kid")
        item_id = payload.get("id")
        rating = payload.get("rating")

        if kid not in ("zara", "leila") or not isinstance(item_id, str) or rating not in VALID_RATINGS:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid kid, id, or rating"})
            return

        with FILE_LOCK:
            catalog = json.loads(DEALS_PATH.read_text(encoding="utf-8"))
            deals = catalog["kids"][kid]["deals"]
            target = next((d for d in deals if d.get("id") == item_id), None)
            if target is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Item '{item_id}' not found"})
                return

            target["parentRating"] = rating
            tmp_path = DEALS_PATH.with_suffix(".json.tmp")
            tmp_path.write_text(
                json.dumps(catalog, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            os.replace(tmp_path, DEALS_PATH)

        self._send_json(HTTPStatus.OK, {"ok": True, "kid": kid, "id": item_id, "rating": rating})


def main() -> int:
    parser = argparse.ArgumentParser(description="Local item-by-item Parent Satisfaction rater for deals.json.")
    parser.add_argument("--port", type=int, default=8765, help="Local port (default: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open the browser")
    args = parser.parse_args()

    url = f"http://127.0.0.1:{args.port}/"
    server = ThreadingHTTPServer(("127.0.0.1", args.port), RatingHandler)
    print(f"Parent Satisfaction Rater running at {url}")
    print(f"Edits save directly to: {DEALS_PATH}")
    print("Press Ctrl+C to stop.")

    if not args.no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
