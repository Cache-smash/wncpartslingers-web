// @ts-check
import fs from 'node:fs';
import { defineConfig } from 'astro/config';
import sitemap from '@astrojs/sitemap';
import tailwindcss from '@tailwindcss/vite';

const productsRaw = JSON.parse(
  fs.readFileSync(new URL('./src/data/products.json', import.meta.url), 'utf-8')
);

const duplicateAliasUrls = new Set(
  productsRaw
    .filter((p) => p?.ebay_item_id && String(p.ebay_item_id) !== String(p.clean_mpn || p.mpn))
    .map((p) => `https://wncpartslingers.com/parts/${String(p.ebay_item_id).trim()}/`)
);

// https://astro.build/config
export default defineConfig({
  site: 'https://wncpartslingers.com',
  integrations: [
    sitemap({
      filter: (page) => !duplicateAliasUrls.has(page),
    }),
  ],
  vite: {
    plugins: [tailwindcss()],
  },
});
