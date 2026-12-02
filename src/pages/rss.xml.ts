import rss from '@astrojs/rss';
import type { APIContext } from 'astro';
import { getCanonicalProducts } from '../lib/catalog';

export function GET(context: APIContext) {
  const products = getCanonicalProducts();
  const buildDate = new Date();

  return rss({
    title: 'WNCPARTSLINGERS | New Old Stock (NOS) Auto Parts Feed',
    description: 'Latest authentic New Old Stock (NOS) automotive components, vintage restoration hardware, and OEM replacement parts from Hendersonville, NC.',
    site: context.site || 'https://wncpartslingers.com',
    items: products.slice(0, 150).map((p) => ({
      title: `${p.normalizedBrand} ${p.mpn} — ${p.title} ($${p.price.toFixed(2)})`,
      pubDate: buildDate,
      description: p.description_markdown || `Genuine ${p.normalizedBrand} ${p.mpn} (${p.condition_badge}). Ships within 24 hours from Hendersonville, NC.`,
      link: `/parts/${p.canonicalKey}/`,
      categories: [p.normalizedBrand, p.category],
    })),
    customData: '<language>en-us</language>',
  });
}
