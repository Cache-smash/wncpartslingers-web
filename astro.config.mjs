// @ts-check
import fs from 'node:fs';
import { defineConfig } from 'astro/config';
import sitemap from '@astrojs/sitemap';
import tailwindcss from '@tailwindcss/vite';

const INVALID_KEYS = new Set([
  '',
  'SYSTEMOBJECT',
  'SYSTEM.OBJECT[]',
  'NA',
  'N/A',
  'NONE',
  'NULL',
  'UNKNOWN',
  'DOESNOTAPPLY',
]);

function resolveCanonicalKey(raw, seenKeys) {
  const rawCandidate = String(raw?.clean_mpn || raw?.mpn || '').trim();
  const cleaned = rawCandidate.replace(/[^a-zA-Z0-9._-]/g, '');
  const eid = raw?.ebay_item_id ? String(raw.ebay_item_id).trim() : '';

  if (INVALID_KEYS.has(cleaned.toUpperCase())) {
    if (eid && !seenKeys.has(eid)) return eid;
    return null;
  }

  if (!seenKeys.has(cleaned)) return cleaned;
  if (eid) {
    const disambiguated = `${cleaned}-${eid}`;
    if (!seenKeys.has(disambiguated)) return disambiguated;
  }
  return null;
}

const productsRaw = JSON.parse(
  fs.readFileSync(new URL('./src/data/products.json', import.meta.url), 'utf-8')
);
const activeItemsRaw = JSON.parse(
  fs.readFileSync(new URL('./src/data/active_ebay_items.json', import.meta.url), 'utf-8')
);

const activeIds = new Set(
  activeItemsRaw
    .filter((item) => item?.item_id && (typeof item?.quantity !== 'number' || item.quantity > 0))
    .map((item) => String(item.item_id).trim())
);

const seenKeys = new Set();
const matchedItemIds = new Set();
const ebayToCanonical = new Map();

for (const raw of productsRaw) {
  const eid = raw?.ebay_item_id ? String(raw.ebay_item_id).trim() : '';
  if (!eid || !activeIds.has(eid)) continue;

  const key = resolveCanonicalKey(raw, seenKeys);
  if (!key || seenKeys.has(key)) continue;
  seenKeys.add(key);

  matchedItemIds.add(eid);
  ebayToCanonical.set(eid, key);
}

for (const item of activeItemsRaw) {
  const eid = String(item?.item_id || '').trim();
  const liveQty = typeof item?.quantity === 'number' ? item.quantity : 1;
  if (!eid || liveQty <= 0 || matchedItemIds.has(eid) || seenKeys.has(eid)) continue;
  seenKeys.add(eid);
  ebayToCanonical.set(eid, eid);
}

const excludedSitemapUrls = new Set(['https://wncpartslingers.com/404/']);
for (const [eid, canonicalKey] of ebayToCanonical.entries()) {
  if (eid && eid !== canonicalKey && !seenKeys.has(eid)) {
    excludedSitemapUrls.add(`https://wncpartslingers.com/parts/${eid}/`);
  }
}

// https://astro.build/config
export default defineConfig({
  site: 'https://wncpartslingers.com',
  trailingSlash: 'always',
  integrations: [
    sitemap({
      filter: (page) => !excludedSitemapUrls.has(page),
    }),
  ],
  vite: {
    plugins: [tailwindcss()],
  },
});
