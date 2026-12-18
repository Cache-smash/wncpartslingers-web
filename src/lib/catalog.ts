import productsData from '../data/products.json';
import activeItemsData from '../data/active_ebay_items.json';
import ebayEnrichmentData from '../data/ebay_enrichment.json';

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

export interface FitmentRow {
  make: string;
  model: string;
  years: string;
  engines: string[];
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
  specifications: Record<string, string>;
  fitments: FitmentRow[];
  shippingCost: number;
  shippingType: 'Free' | 'Flat' | 'Calculated';
}

export interface AliasRedirect {
  aliasKey: string;
  product: CanonicalProduct;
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

function resolveShipping(enrich: any): { shippingCost: number; shippingType: 'Free' | 'Flat' | 'Calculated' } {
  const shipping = enrich?.shipping;
  if (shipping?.free_shipping === true || shipping?.policy_id === '268993108017' || shipping?.policy_id === '243215649017') {
    return { shippingCost: 0, shippingType: 'Free' };
  }
  if (shipping?.type === 'Flat' && typeof shipping.flat_cost === 'number' && Number.isFinite(shipping.flat_cost) && shipping.flat_cost >= 0) {
    return { shippingCost: shipping.flat_cost, shippingType: 'Flat' };
  }
  const weightOz = Number(shipping?.weight_oz) || 4;
  let shippingCost = 16.99;
  if (weightOz <= 4) shippingCost = 4.99;
  else if (weightOz <= 8) shippingCost = 5.99;
  else if (weightOz <= 12) shippingCost = 6.99;
  else if (weightOz <= 16) shippingCost = 7.99;
  else if (weightOz <= 32) shippingCost = 9.99;
  else if (weightOz <= 64) shippingCost = 12.99;
  return { shippingCost, shippingType: 'Calculated' };
}

const INVALID_KEYS = new Set([
  '',
  'SYSTEMOBJECT',
  'SYSTEM.OBJECT',
  'SYSTEM.OBJECT[]',
  'NA',
  'N/A',
  'NONE',
  'NULL',
  'UNKNOWN',
  'DOESNOTAPPLY',
  'WNCNA',
  'WNCSYSTEMOBJECT',
]);

function isInvalidIdentifier(raw: unknown): boolean {
  const str = String(raw ?? '').trim();
  if (!str) return true;
  const upper = str.toUpperCase();
  if (upper === 'WNC-NA' || upper.includes('SYSTEMOBJECT') || upper.includes('SYSTEM.OBJECT')) {
    return true;
  }
  const alnum = upper.replace(/[^A-Z0-9]/g, '');
  return INVALID_KEYS.has(alnum);
}

function sanitizeIdentifierChars(raw: string): string {
  return raw
    .replace(/[^A-Za-z0-9._-]+/g, '-')
    .replace(/-+/g, '-')
    .replace(/^[._-]+|[._-]+$/g, '');
}

function sanitizeSku(rawSku: unknown, fallbackKey: string, seenSkus: Set<string>, eid: string | null): string {
  const str = String(rawSku ?? '').trim();
  const fallbackBase = sanitizeIdentifierChars(`WNC-${fallbackKey}`) || `WNC-${eid || 'PART'}`;

  let base = isInvalidIdentifier(str) ? fallbackBase : sanitizeIdentifierChars(str);
  if (!base) {
    base = fallbackBase;
  }

  let candidate = base.slice(0, 50).replace(/[._-]+$/g, '') || fallbackBase.slice(0, 50);

  if (seenSkus.has(candidate.toUpperCase())) {
    const disambig = sanitizeIdentifierChars(eid || fallbackKey);
    if (disambig) {
      const suffix = `-${disambig}`;
      const maxBaseLen = Math.max(1, 50 - suffix.length);
      const trimmedBase = candidate.slice(0, maxBaseLen).replace(/[._-]+$/g, '') || candidate.slice(0, maxBaseLen);
      candidate = `${trimmedBase}${suffix}`;
    }
  }

  let counter = 2;
  const baseForCounter = candidate;
  while (seenSkus.has(candidate.toUpperCase())) {
    const suffix = `-${counter}`;
    const maxBaseLen = Math.max(1, 50 - suffix.length);
    const trimmedBase = baseForCounter.slice(0, maxBaseLen).replace(/[._-]+$/g, '') || baseForCounter.slice(0, maxBaseLen);
    candidate = `${trimmedBase}${suffix}`;
    counter += 1;
  }

  seenSkus.add(candidate.toUpperCase());
  return candidate;
}

function isPlaceholderMedia(m: any): boolean {
  const url = typeof m?.url === 'string' ? m.url.trim() : '';
  if (!url) return true;
  if (m?.media_source === 'placeholder') return true;
  if (url.includes('images.unsplash.com/photo-1763848843613')) return true;
  if (url.includes('placehold.co')) return true;
  return false;
}

function sanitizeSpecifications(rawSpecs: unknown): Record<string, string> {
  if (!rawSpecs || typeof rawSpecs !== 'object' || Array.isArray(rawSpecs)) return {};
  const cleaned: Record<string, string> = {};
  for (const [k, v] of Object.entries(rawSpecs as Record<string, unknown>)) {
    const key = String(k || '').trim();
    const val = typeof v === 'string' ? v.trim() : '';
    if (!key || !val) continue;
    if (INVALID_KEYS.has(val.toUpperCase()) || val.toLowerCase() === 'does not apply') continue;
    cleaned[key] = val;
  }
  return cleaned;
}

function mergeInterchanges(rawList: unknown, enrichList: unknown): InterchangeItem[] {
  const merged: InterchangeItem[] = [];
  const seen = new Set<string>();
  for (const src of [rawList, enrichList]) {
    if (!Array.isArray(src)) continue;
    for (const item of src) {
      const partNum = String(item?.part_number || '').trim();
      if (!partNum) continue;
      const key = partNum.toUpperCase();
      if (seen.has(key)) continue;
      seen.add(key);
      merged.push({
        brand: String(item?.brand || 'OE/OEM').trim(),
        part_number: partNum,
      });
    }
  }
  return merged;
}

function resolveCanonicalKey(raw: any, seenKeys: Set<string>): string | null {
  const rawCandidate = String(raw.clean_mpn || raw.mpn || '').trim();
  const cleaned = rawCandidate.replace(/[^a-zA-Z0-9._-]/g, '');
  const eid = raw.ebay_item_id ? String(raw.ebay_item_id).trim() : '';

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

let cachedCanonical: CanonicalProduct[] | null = null;
let cachedEbayMap: Map<string, CanonicalProduct> | null = null;
let cachedAliasRedirects: AliasRedirect[] | null = null;

function buildCatalog(): {
  products: CanonicalProduct[];
  ebayMap: Map<string, CanonicalProduct>;
  aliasRedirects: AliasRedirect[];
} {
  if (cachedCanonical && cachedEbayMap && cachedAliasRedirects) {
    return {
      products: cachedCanonical,
      ebayMap: cachedEbayMap,
      aliasRedirects: cachedAliasRedirects,
    };
  }

  const activeByItemId = new Map<string, any>();
  for (const item of activeItemsData as any[]) {
    if (item?.item_id) {
      activeByItemId.set(String(item.item_id), item);
    }
  }

  const seenKeys = new Set<string>();
  const seenSkus = new Set<string>();
  const matchedItemIds = new Set<string>();
  const canonicalList: CanonicalProduct[] = [];
  const ebayMap = new Map<string, CanonicalProduct>();

  for (const raw of productsData as any[]) {
    const eid = raw.ebay_item_id ? String(raw.ebay_item_id).trim() : null;
    const liveItem = eid ? activeByItemId.get(eid) : undefined;
    const liveQty = typeof liveItem?.quantity === 'number' ? liveItem.quantity : 1;
    if (!eid || !liveItem || liveQty <= 0) continue;

    const key = resolveCanonicalKey(raw, seenKeys);
    if (!key || seenKeys.has(key)) continue;
    seenKeys.add(key);

    const enrich = (ebayEnrichmentData as Record<string, any>)[eid];
    matchedItemIds.add(eid);

    const rawBrand = String(raw.brand || 'WNCPARTSLINGERS').trim();
    const normBrand = normalizeBrand(rawBrand);
    const category = String(raw.store_category || raw.department || 'Automotive Parts').trim() || 'Automotive Parts';

    const mediaList: MediaItem[] = Array.isArray(raw.media)
      ? raw.media
          .filter((m: any) => !isPlaceholderMedia(m))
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

    const sku = sanitizeSku(raw.sku || liveItem?.sku, key, seenSkus, eid);
    const rawMpnStr = String(raw.mpn || '').trim();
    const displayMpn = isInvalidIdentifier(rawMpnStr) ? sku : rawMpnStr;

    const price = liveItem?.price != null ? toNumericPrice(liveItem.price) : toNumericPrice(raw.price);
    const shippingInfo = resolveShipping(enrich);
    const prod: CanonicalProduct = {
      canonicalKey: key,
      canonicalUrl: `https://wncpartslingers.com/parts/${key}/`,
      brand: rawBrand,
      normalizedBrand: normBrand,
      brandSlug: slugify(normBrand),
      category,
      categorySlug: slugify(category),
      mpn: displayMpn,
      sku,
      title: String(raw.title || liveItem?.title || key),
      price,
      quantity: liveQty,
      condition_badge: String(raw.condition_badge || 'AUTHENTIC NOS'),
      description_markdown: String(raw.description_markdown || ''),
      ebay_item_id: eid,
      media: mediaList,
      interchanges: mergeInterchanges(raw.interchanges, enrich?.interchanges),
      specifications: sanitizeSpecifications({
        ...(enrich?.specifications && typeof enrich.specifications === 'object' ? enrich.specifications : {}),
        ...(raw.specifications && typeof raw.specifications === 'object' ? raw.specifications : {}),
      }),
      fitments: Array.isArray(enrich?.fitments) ? enrich.fitments : [],
      shippingCost: shippingInfo.shippingCost,
      shippingType: shippingInfo.shippingType,
    };

    canonicalList.push(prod);
    if (eid) {
      ebayMap.set(eid, prod);
    }
  }

  for (const item of activeItemsData as any[]) {
    const eid = String(item?.item_id || '').trim();
    const liveQty = typeof item?.quantity === 'number' ? item.quantity : 1;
    if (!eid || liveQty <= 0 || matchedItemIds.has(eid) || seenKeys.has(eid)) continue;
    seenKeys.add(eid);

    const enrich = (ebayEnrichmentData as Record<string, any>)[eid];
    const shippingInfo = resolveShipping(enrich);
    const sku = sanitizeSku(item.sku, eid, seenSkus, eid);
    const rawItemSku = String(item.sku || '').trim();
    const displayMpn = isInvalidIdentifier(rawItemSku) ? sku : rawItemSku;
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
      mpn: displayMpn,
      sku,
      title: String(item.title || eid),
      price: toNumericPrice(item.price),
      quantity: liveQty,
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
      interchanges: mergeInterchanges([], enrich?.interchanges),
      specifications: sanitizeSpecifications(enrich?.specifications),
      fitments: Array.isArray(enrich?.fitments) ? enrich.fitments : [],
      shippingCost: shippingInfo.shippingCost,
      shippingType: shippingInfo.shippingType,
    };

    canonicalList.push(prod);
    ebayMap.set(eid, prod);
  }

  const aliasRedirects: AliasRedirect[] = [];
  const seenAliases = new Set<string>();
  for (const [eid, prod] of ebayMap.entries()) {
    if (!eid || eid === prod.canonicalKey || seenKeys.has(eid) || seenAliases.has(eid)) continue;
    seenAliases.add(eid);
    aliasRedirects.push({ aliasKey: eid, product: prod });
  }

  cachedCanonical = canonicalList;
  cachedEbayMap = ebayMap;
  cachedAliasRedirects = aliasRedirects;
  return {
    products: cachedCanonical,
    ebayMap: cachedEbayMap,
    aliasRedirects: cachedAliasRedirects,
  };
}

export function getCanonicalProducts(): CanonicalProduct[] {
  return buildCatalog().products;
}

export function getEbayItemMap(): Map<string, CanonicalProduct> {
  return buildCatalog().ebayMap;
}

export function getAliasRedirects(): AliasRedirect[] {
  return buildCatalog().aliasRedirects;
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
  const targetMakes = new Set((product.fitments || []).map((f) => f.make.toLowerCase()));
  const scored: Array<{ item: CanonicalProduct; score: number }> = [];
  for (const candidate of getCanonicalProducts()) {
    if (candidate.canonicalKey === product.canonicalKey) continue;
    let score = 0;
    if (candidate.categorySlug === product.categorySlug) score += 3;
    if (candidate.brandSlug === product.brandSlug) score += 2;
    if (targetMakes.size > 0 && candidate.fitments?.some((f) => targetMakes.has(f.make.toLowerCase()))) {
      score += 2;
    }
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
