import productsData from '../data/products.json';
import activeItemsData from '../data/active_ebay_items.json';

export interface MediaItem {
  url: string;
  alt_text?: string;
  is_primary?: boolean;
  order?: number;
}

export interface InterchangeItem {
  brand?: string;
  part_number?: string;
}

export interface CanonicalProduct {
  canonicalKey: string;
  canonicalUrl: string;
  brand: string;
  normalizedBrand: string;
  brandSlug: string;
  category: string;
  categorySlug: string;
  mpn: string;
  sku: string;
  title: string;
  price: number;
  quantity: number;
  condition_badge: string;
  description_markdown: string;
  ebay_item_id: string | null;
  media: MediaItem[];
  interchanges: InterchangeItem[];
}

export interface BrandGroup {
  name: string;
  slug: string;
  count: number;
  items: CanonicalProduct[];
}

export interface CategoryGroup {
  name: string;
  slug: string;
  count: number;
  items: CanonicalProduct[];
}

const FALLBACK_IMAGE = 'https://placehold.co/600x600/181b22/f5f6f8?text=NOS+Part';

export function slugify(text: string): string {
  const cleaned = String(text || '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');
  return cleaned || 'general';
}

export function normalizeBrand(raw: unknown): string {
  const s = String(raw || '').trim();
  if (!s || ['other / unbranded', 'other', 'unbranded', 'unknown', 'n/a', 'na'].includes(s.toLowerCase())) {
    return 'Other / Unbranded';
  }
  const low = s.toLowerCase().replace(/[^a-z0-9]+/g, '');
  if (low === 'dormanhelp') return 'Dorman Help';
  if (low === 'dorman') return 'Dorman';
  if (low === 'acdelco') return 'ACDelco';
  if (low === 'trw' || low === 'trwserviceline') return 'TRW Service Line';
  if (low === 'champ' || low === 'champserviceline') return 'Champ Service Line';
  if (low === 'kdlamp' || low === 'kdlampco') return 'KD Lamp Co.';
  if (low === 'autoventshadeavs' || low === 'autoventshadesavs') return 'Auto Ventshade (AVS)';
  if (low === 'dormanhelpperfectparts') return 'Dorman, Help, Perfect Parts';
  if (low === 'plewsdivisionparkerautomotive') return 'Plews Division - Parker Automotive';
  return s;
}

function toNumericPrice(val: unknown): number {
  if (typeof val === 'number' && Number.isFinite(val)) return val;
  const parsed = Number(String(val ?? '').replace(/[^0-9.]/g, ''));
  return Number.isFinite(parsed) ? parsed : 0;
}

let cachedCanonical: CanonicalProduct[] | null = null;
let cachedEbayMap: Map<string, CanonicalProduct> | null = null;

function buildCatalog(): { products: CanonicalProduct[]; ebayMap: Map<string, CanonicalProduct> } {
  if (cachedCanonical && cachedEbayMap) {
    return { products: cachedCanonical, ebayMap: cachedEbayMap };
  }

  const activeByItemId = new Map<string, any>();
  for (const item of activeItemsData as any[]) {
    if (item?.item_id) {
      activeByItemId.set(String(item.item_id), item);
    }
  }

  const seenKeys = new Set<string>();
  const matchedItemIds = new Set<string>();
  const canonicalList: CanonicalProduct[] = [];
  const ebayMap = new Map<string, CanonicalProduct>();

  for (const raw of productsData as any[]) {
    const key = String(raw.clean_mpn || raw.mpn || '').trim();
    if (!key || seenKeys.has(key)) continue;
    seenKeys.add(key);

    const eid = raw.ebay_item_id ? String(raw.ebay_item_id).trim() : null;
    const liveItem = eid ? activeByItemId.get(eid) : undefined;
    if (eid) matchedItemIds.add(eid);

    const rawBrand = String(raw.brand || 'WNCPARTSLINGERS').trim();
    const normBrand = normalizeBrand(rawBrand);
    const category = String(raw.store_category || raw.department || 'Automotive Parts').trim() || 'Automotive Parts';

    const mediaList: MediaItem[] = Array.isArray(raw.media)
      ? raw.media
          .filter((m: any) => m && typeof m.url === 'string' && m.url.trim().length > 0)
          .map((m: any) => ({
            url: m.url.trim(),
            alt_text: m.alt_text || raw.title,
            is_primary: Boolean(m.is_primary),
            order: typeof m.order === 'number' ? m.order : 0,
          }))
      : [];

    if (mediaList.length === 0) {
      mediaList.push({
        url: liveItem?.image_url || FALLBACK_IMAGE,
        alt_text: raw.title,
        is_primary: true,
        order: 0,
      });
    }

    const price = liveItem?.price != null ? toNumericPrice(liveItem.price) : toNumericPrice(raw.price);
    const prod: CanonicalProduct = {
      canonicalKey: key,
      canonicalUrl: `https://wncpartslingers.com/parts/${key}/`,
      brand: rawBrand,
      normalizedBrand: normBrand,
      brandSlug: slugify(normBrand),
      category,
      categorySlug: slugify(category),
      mpn: String(raw.mpn || key),
      sku: String(raw.sku || liveItem?.sku || key),
      title: String(raw.title || liveItem?.title || key),
      price,
      quantity: typeof raw.quantity === 'number' ? raw.quantity : 1,
      condition_badge: String(raw.condition_badge || 'AUTHENTIC NOS'),
      description_markdown: String(raw.description_markdown || ''),
      ebay_item_id: eid,
      media: mediaList,
      interchanges: Array.isArray(raw.interchanges) ? raw.interchanges : [],
    };

    canonicalList.push(prod);
    if (eid) {
      ebayMap.set(eid, prod);
    }
  }

  for (const item of activeItemsData as any[]) {
    const eid = String(item?.item_id || '').trim();
    if (!eid || matchedItemIds.has(eid) || seenKeys.has(eid)) continue;
    seenKeys.add(eid);

    const normBrand = 'Other / Unbranded';
    const category = 'Automotive Parts';
    const prod: CanonicalProduct = {
      canonicalKey: eid,
      canonicalUrl: `https://wncpartslingers.com/parts/${eid}/`,
      brand: 'WNCPARTSLINGERS',
      normalizedBrand: normBrand,
      brandSlug: slugify(normBrand),
      category,
      categorySlug: slugify(category),
      mpn: String(item.sku || eid),
      sku: String(item.sku || eid),
      title: String(item.title || eid),
      price: toNumericPrice(item.price),
      quantity: 1,
      condition_badge: 'AUTHENTIC NOS',
      description_markdown: `Authentic New Old Stock (NOS) / OEM component: ${item.title}. Precision inspected and dispatched within 24 hours from Hendersonville, NC.`,
      ebay_item_id: eid,
      media: [
        {
          url: item.image_url || FALLBACK_IMAGE,
          alt_text: String(item.title || eid),
          is_primary: true,
          order: 0,
        },
      ],
      interchanges: [],
    };

    canonicalList.push(prod);
    ebayMap.set(eid, prod);
  }

  cachedCanonical = canonicalList;
  cachedEbayMap = ebayMap;
  return { products: cachedCanonical, ebayMap: cachedEbayMap };
}

export function getCanonicalProducts(): CanonicalProduct[] {
  return buildCatalog().products;
}

export function getEbayItemMap(): Map<string, CanonicalProduct> {
  return buildCatalog().ebayMap;
}

export function getBrandGroups(): BrandGroup[] {
  const map = new Map<string, BrandGroup>();
  for (const p of getCanonicalProducts()) {
    const existing = map.get(p.brandSlug);
    if (existing) {
      existing.items.push(p);
      existing.count += 1;
    } else {
      map.set(p.brandSlug, {
        name: p.normalizedBrand,
        slug: p.brandSlug,
        count: 1,
        items: [p],
      });
    }
  }
  return Array.from(map.values()).sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
}

export function getCategoryGroups(): CategoryGroup[] {
  const map = new Map<string, CategoryGroup>();
  for (const p of getCanonicalProducts()) {
    const existing = map.get(p.categorySlug);
    if (existing) {
      existing.items.push(p);
      existing.count += 1;
    } else {
      map.set(p.categorySlug, {
        name: p.category,
        slug: p.categorySlug,
        count: 1,
        items: [p],
      });
    }
  }
  return Array.from(map.values()).sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
}

export function getRelatedProducts(product: CanonicalProduct, limit = 6): CanonicalProduct[] {
  const scored: Array<{ item: CanonicalProduct; score: number }> = [];
  for (const candidate of getCanonicalProducts()) {
    if (candidate.canonicalKey === product.canonicalKey) continue;
    let score = 0;
    if (candidate.categorySlug === product.categorySlug) score += 3;
    if (candidate.brandSlug === product.brandSlug) score += 2;
    if (score > 0) {
      scored.push({ item: candidate, score });
    }
  }
  scored.sort((a, b) => b.score - a.score || a.item.title.localeCompare(b.item.title));
  if (scored.length >= limit) {
    return scored.slice(0, limit).map((s) => s.item);
  }
  const picked = new Set(scored.map((s) => s.item.canonicalKey));
  const result = scored.map((s) => s.item);
  for (const p of getCanonicalProducts()) {
    if (result.length >= limit) break;
    if (p.canonicalKey !== product.canonicalKey && !picked.has(p.canonicalKey)) {
      result.push(p);
      picked.add(p.canonicalKey);
    }
  }
  return result;
}
