#!/usr/bin/env node
/*
 * Browser-level SEO checks with Playwright (things raw HTML cannot show).
 *
 * Usage:
 *   node browser_checks.cjs --base https://example.com --urls /,/catalog,/en/ [--max-nav 6] [--out browser.json]
 *                           [--no-mobile] [--no-i18n] [--timeout 30000]
 *
 * Checks:
 *   direct      raw HTML vs hydrated DOM (RND-05, SCH-07), console hydration warnings, mixed content (RND-11),
 *               JavaScript errors and uncaught exceptions (RND-17), resources that fail to load (RND-16)
 *   navigation  client-side clicks: head after nav vs direct load, duplicates, leftovers (RND-03); back button (RND-04)
 *   clickable   pointer elements that are not links/buttons — navigation without <a href>? (RND-09)
 *   hidden      text that appears only after clicking tabs/accordions/"show more" (RND-10)
 *   mobile      mobile vs desktop: meta, H1, links, text (RND-12); lab LCP/CLS (PERF-01, CNT-02 lazy LCP)
 *   i18n        language switcher links to the same page (I18N-11); Accept-Language redirects (I18N-09)
 *
 * Playwright resolution: require('playwright') → require('@playwright/test'). If neither is found, install
 * into a cache dir and run with NODE_PATH (see SKILL.md).
 */
'use strict';

let pw;
try { pw = require('playwright'); } catch (e) {
  try { pw = require('@playwright/test'); } catch (e2) {
    console.error(JSON.stringify({
      error: 'playwright-not-found',
      hint: 'npm i --prefix ~/.cache/seo-audit playwright && npx --prefix ~/.cache/seo-audit playwright install chromium && NODE_PATH=~/.cache/seo-audit/node_modules node browser_checks.cjs ...',
    }));
    process.exit(2);
  }
}
const { chromium, devices } = pw;
const fs = require('fs');

// ---------- args ----------
const argv = process.argv.slice(2);
const opt = (name, def) => { const i = argv.indexOf(`--${name}`); return i >= 0 ? argv[i + 1] : def; };
const flag = (name) => argv.includes(`--${name}`);
const BASE = (opt('base') || '').replace(/\/$/, '');
if (!/^https?:\/\//.test(BASE)) { console.error('--base must be an absolute http(s) URL'); process.exit(1); }
const ORIGIN = new URL(BASE).origin;
const URLS = (opt('urls', '/') || '/').split(',').map(s => s.trim()).filter(Boolean).slice(0, 15)
  .map(u => /^https?:\/\//.test(u) ? u : ORIGIN + (u.startsWith('/') ? u : '/' + u));
const MAX_NAV = parseInt(opt('max-nav', '6'), 10);
const TIMEOUT = parseInt(opt('timeout', '30000'), 10);
const OUT = opt('out');

const norm = (u) => { try { const x = new URL(u); x.hash = ''; return x.href.replace(/\/$/, '') || x.href; } catch (e) { return u; } };

// ---------- in-page snapshot (serialised into the page; must be self-contained) ----------
function snap(arg) {
  const fromHtml = !!(arg && arg.html);
  const doc = fromHtml ? new DOMParser().parseFromString(arg.html, 'text/html') : document;
  const baseUrl = fromHtml ? arg.url : location.href;
  const q = (s) => Array.from(doc.querySelectorAll(s));
  const abs = (h) => { try { return new URL(h, baseUrl).href; } catch (e) { return h; } };
  const metaC = (sel) => q(sel).map(m => m.getAttribute('content'));
  const ld = q('script[type="application/ld+json"]').map(s => {
    try {
      const t = [];
      (function walk(o) {
        if (Array.isArray(o)) o.forEach(walk);
        else if (o && typeof o === 'object') { if (o['@type']) [].concat(o['@type']).forEach(x => t.push(String(x))); Object.values(o).forEach(walk); }
      })(JSON.parse(s.textContent));
      return t.sort().join('+') || '(no @type)';
    } catch (e) { return 'INVALID_JSON'; }
  }).sort();
  const og = {};
  q('meta[property^="og:"]').forEach(m => { const k = m.getAttribute('property'); (og[k] = og[k] || []).push(m.getAttribute('content')); });
  let text = '';
  if (doc.body) {
    const clone = doc.body.cloneNode(true);
    clone.querySelectorAll('script,style,noscript,template').forEach(n => n.remove());
    text = (clone.textContent || '').replace(/\s+/g, ' ').trim();
  }
  return {
    url: baseUrl,
    lang: doc.documentElement.getAttribute('lang'),
    title: (q('head title')[0] || {}).textContent || '',
    titleCount: q('head title').length,
    description: metaC('meta[name="description"]'),
    robots: metaC('meta[name="robots"]'),
    canonical: q('link[rel="canonical"]').map(l => abs(l.getAttribute('href'))),
    hreflang: q('link[rel="alternate"][hreflang]').map(l => `${l.getAttribute('hreflang')} ${abs(l.getAttribute('href'))}`).sort(),
    og,
    jsonld: ld,
    h1: q('h1').map(h => (h.textContent || '').replace(/\s+/g, ' ').trim()),
    links: q('a[href]').length,
    textLength: text.length,
    text: arg && arg.withText ? text.slice(0, 400000) : undefined,
  };
}

const FIELDS = ['lang', 'title', 'description', 'robots', 'canonical', 'hreflang', 'og:title', 'og:description', 'og:url', 'og:locale', 'jsonld', 'h1'];
const pick = (s, f) => {
  if (!s) return undefined;
  if (f.startsWith('og:')) return JSON.stringify((s.og || {})[f] || []);
  const v = s[f];
  return Array.isArray(v) ? JSON.stringify(v) : v;
};
function compare(a, b, fields = FIELDS) {
  const diffs = [];
  for (const f of fields) {
    const va = pick(a, f), vb = pick(b, f);
    if (va !== vb) diffs.push({ field: f, a: va, b: vb });
  }
  return diffs;
}
function duplicates(s) {
  const d = {};
  if (s.titleCount > 1) d.title = s.titleCount;
  if (s.description.length > 1) d.description = s.description.length;
  if (s.canonical.length > 1) d.canonical = s.canonical.length;
  if (s.robots.length > 1) d.robots = s.robots.length;
  for (const [k, v] of Object.entries(s.og || {})) if (v.length > 1 && !/image|alternate/.test(k)) d[k] = v.length;
  const ldCounts = {};
  s.jsonld.forEach(t => { ldCounts[t] = (ldCounts[t] || 0) + 1; });
  for (const [k, v] of Object.entries(ldCounts)) if (v > 1) d[`jsonld:${k}`] = v;
  return d;
}

// ---------- helpers ----------
// Googlebot sends no Accept-Language; strip it so language auto-redirects don't hide the default locale.
async function likeGooglebot(ctx) {
  await ctx.route('**/*', (route) => {
    const h = { ...route.request().headers() };
    delete h['accept-language'];
    route.continue({ headers: h }).catch(() => {});
  });
}
async function settle(page) {
  await page.waitForLoadState('networkidle', { timeout: 10000 }).catch(() => {});
  await page.waitForTimeout(600);
}

async function openDirect(context, url) {
  const page = await context.newPage();
  const consoleMsgs = [];
  const insecure = [];
  const pageErrors = [];
  const failed = [];
  page.on('console', m => { if (['error', 'warning'].includes(m.type())) consoleMsgs.push(`${m.type()}: ${m.text().slice(0, 300)}`); });
  page.on('pageerror', e => pageErrors.push(String(e && e.message || e).slice(0, 300)));
  page.on('request', r => { if (url.startsWith('https:') && r.url().startsWith('http:')) insecure.push(r.url()); });
  page.on('response', r => {
    const st = r.status();
    if (st >= 400) failed.push({ url: r.url().slice(0, 200), status: st, type: r.request().resourceType(), sameOrigin: r.url().startsWith(ORIGIN) });
  });
  page.on('requestfailed', r => {
    const why = (r.failure() && r.failure().errorText) || 'failed';
    if (!/ERR_ABORTED/.test(why)) failed.push({ url: r.url().slice(0, 200), status: why, type: r.resourceType(), sameOrigin: r.url().startsWith(ORIGIN) });
  });
  let resp;
  try { resp = await page.goto(url, { waitUntil: 'networkidle', timeout: TIMEOUT }); }
  catch (e) {
    try { resp = await page.goto(url, { waitUntil: 'load', timeout: TIMEOUT }); }
    catch (e2) { await page.close(); return { url, error: e2.message.split('\n')[0] }; }
  }
  await page.waitForTimeout(800);
  let rawHtml = null;
  try { rawHtml = resp ? await resp.text() : null; } catch (e) { /* body unavailable */ }
  const hydrated = await page.evaluate(snap, null);
  const raw = rawHtml ? await page.evaluate(snap, { html: rawHtml, url: resp.url(), withText: true }) : null;
  return { page, url, status: resp ? resp.status() : null, finalUrl: page.url(), raw, hydrated, console: consoleMsgs, insecure, pageErrors, failed };
}

// ---------- checks ----------
async function directChecks(context, out, cache) {
  for (const url of URLS) {
    const d = await openDirect(context, url);
    if (d.error) { out.direct.push({ url, error: d.error }); continue; }
    cache.set(norm(d.finalUrl), d.hydrated);
    const rawVsHydrated = d.raw ? compare(d.raw, d.hydrated) : [{ field: 'raw', a: 'unavailable' }];
    const linkRatio = d.raw && d.hydrated.links ? +(d.raw.links / d.hydrated.links).toFixed(2) : null;
    const textRatio = d.raw && d.hydrated.textLength ? +(d.raw.textLength / d.hydrated.textLength).toFixed(2) : null;
    const hydrationWarnings = d.console.filter(m => /hydrat|did not match|mismatch/i.test(m));

    // hidden content behind tabs / accordions / "show more"
    let hidden = null;
    if (d.raw && d.raw.text) {
      const rawText = d.raw.text;
      const clicked = await d.page.evaluate(() => {
        const sel = '[role="tab"][aria-selected="false"], [aria-expanded="false"], details:not([open]) > summary';
        const more = Array.from(document.querySelectorAll('button, [role="button"]'))
          .filter(b => /показати|більше|розгорнути|детальніше|show more|read more|load more|ещё|еще|подробнее|więcej/i.test(b.textContent || ''));
        const els = Array.from(document.querySelectorAll(sel)).concat(more).slice(0, 8);
        let n = 0;
        for (const el of els) { try { el.click(); n++; } catch (e) { /* ignore */ } }
        return n;
      });
      await d.page.waitForTimeout(1200);
      if (norm(d.page.url()) !== norm(d.finalUrl)) { await d.page.goBack().catch(() => {}); await settle(d.page); }
      const lines = await d.page.evaluate(() => (document.body ? document.body.innerText : '').split('\n').map(s => s.replace(/\s+/g, ' ').trim()).filter(s => s.length >= 40));
      const notInRaw = [...new Set(lines)].filter(l => !rawText.includes(l)).slice(0, 10).map(s => s.slice(0, 160));
      hidden = { clickedElements: clicked, textNotInRawHtml: notInRaw };
    }

    const clickable = await d.page.evaluate(() => {
      const skip = ['a', 'button', 'input', 'select', 'textarea', 'label', 'summary', 'option', 'html', 'body', 'svg', 'path', 'img', 'video', 'iframe'];
      const res = [];
      for (const el of document.querySelectorAll('body *')) {
        if (res.length >= 25) break;
        const tag = el.tagName.toLowerCase();
        if (skip.includes(tag) || el.closest('a,button,label,summary,[role="button"],[role="tab"]')) continue;
        if (getComputedStyle(el).cursor !== 'pointer') continue;
        const p = el.parentElement;
        if (p && getComputedStyle(p).cursor === 'pointer' && !p.closest('a,button')) continue; // report outermost only
        const r = el.getBoundingClientRect();
        if (!r.width || !r.height) continue;
        res.push({ tag, role: el.getAttribute('role'), text: (el.innerText || '').trim().slice(0, 60), html: el.outerHTML.slice(0, 160) });
      }
      return res;
    });

    out.direct.push({
      url, finalUrl: d.finalUrl, status: d.status,
      rawVsHydrated, linkRatioRawToHydrated: linkRatio, textRatioRawToHydrated: textRatio,
      rawJsonld: d.raw ? d.raw.jsonld : null, hydratedJsonld: d.hydrated.jsonld,
      duplicatesInHydratedHead: duplicates(d.hydrated),
      hydrationWarnings, consoleErrors: d.console.filter(m => m.startsWith('error')).slice(0, 10),
      uncaughtExceptions: d.pageErrors.slice(0, 10),
      failedResources: [...new Map(d.failed.filter(f => f.url !== d.finalUrl).map(f => [f.url + ' ' + f.status, f])).values()].slice(0, 25),
      insecureRequests: d.insecure.slice(0, 10),
      hiddenContent: hidden,
      clickableWithoutLink: clickable,
    });
    await d.page.close();
  }
}

async function navigationCheck(context, out, cache) {
  const start = URLS[0];
  const page = await context.newPage();
  try { await page.goto(start, { waitUntil: 'networkidle', timeout: TIMEOUT }); }
  catch (e) { await page.goto(start, { waitUntil: 'load', timeout: TIMEOUT }).catch(() => {}); }
  await settle(page);
  const preferred = new Set(URLS.map(norm));
  const visited = new Set([norm(page.url())]);
  const history = [];
  let prev = await page.evaluate(snap, null);
  const steps = [];

  for (let i = 0; i < MAX_NAV; i++) {
    const cands = await page.evaluate((origin) => Array.from(document.querySelectorAll('a[href]')).map((a, idx) => ({
      idx, href: a.href, target: a.target,
      visible: !!(a.offsetWidth || a.offsetHeight || a.getClientRects().length),
    })).filter(x => x.visible && x.target !== '_blank' && x.href.startsWith(origin) && !x.href.includes('#')
      && !/\.(pdf|jpe?g|png|webp|svg|zip|xml|txt)(\?|$)/i.test(x.href)), ORIGIN);
    const unvisited = cands.filter(c => !visited.has(norm(c.href)));
    const cand = unvisited.find(c => preferred.has(norm(c.href))) || unvisited[0];
    if (!cand) break;
    visited.add(norm(cand.href));
    await page.evaluate(() => { window.__seoAuditMarker = 1; });
    const before = page.url();
    const link = page.locator('a[href]').nth(cand.idx);
    try {
      await Promise.all([
        page.waitForURL(u => norm(u.href) !== norm(before), { timeout: 15000 }),
        link.click({ timeout: 5000 }).catch(() => link.evaluate(el => el.click())),
      ]);
    } catch (e) { steps.push({ from: prev.url, to: cand.href, error: 'click did not navigate: ' + e.message.split('\n')[0] }); continue; }
    await settle(page);
    const clientSide = await page.evaluate(() => window.__seoAuditMarker === 1);
    const after = await page.evaluate(snap, null);
    let direct = cache.get(norm(after.url));
    if (!direct) {
      const d = await openDirect(context, after.url);
      if (!d.error) { direct = d.hydrated; cache.set(norm(after.url), direct); await d.page.close(); }
    }
    const diffs = direct ? compare(after, direct) : [{ field: 'direct', a: 'unavailable' }];
    const leftovers = direct ? diffs.filter(df => pick(after, df.field) === pick(prev, df.field)).map(df => df.field) : [];
    steps.push({ from: prev.url, to: after.url, clientSide, diffsVsDirectLoad: diffs, leftoversFromPreviousPage: leftovers, duplicates: duplicates(after) });
    history.push(prev);
    prev = after;
  }

  let back = null;
  if (history.length) {
    const expected = history[history.length - 1];
    await page.goBack().catch(() => {});
    await settle(page);
    const now = await page.evaluate(snap, null);
    back = { expectedUrl: expected.url, actualUrl: now.url, diffs: compare(now, expected) };
  }
  out.navigation = { start, steps, back };
  await page.close();
}

async function mobileAndPerf(browser, out, cache) {
  const device = devices['Pixel 7'] || devices['Pixel 5'];
  const ctx = await browser.newContext({ ...device, bypassCSP: true });
  await likeGooglebot(ctx);
  await ctx.addInitScript(() => {
    window.__seoPerf = { lcp: null, lcpEl: null, cls: 0 };
    try {
      new PerformanceObserver(l => {
        for (const e of l.getEntries()) {
          window.__seoPerf.lcp = Math.round(e.renderTime || e.loadTime || e.startTime);
          const el = e.element;
          window.__seoPerf.lcpEl = el ? { tag: el.tagName.toLowerCase(), src: (el.currentSrc || el.src || '').slice(0, 150), loading: el.getAttribute && el.getAttribute('loading') } : null;
        }
      }).observe({ type: 'largest-contentful-paint', buffered: true });
      new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__seoPerf.cls += e.value; })
        .observe({ type: 'layout-shift', buffered: true });
    } catch (e) { /* unsupported */ }
  });
  for (const url of URLS) {
    const page = await ctx.newPage();
    try { await page.goto(url, { waitUntil: 'load', timeout: TIMEOUT }); }
    catch (e) { out.mobile.push({ url, error: e.message.split('\n')[0] }); await page.close(); continue; }
    await settle(page);
    await page.mouse.wheel(0, 400).catch(() => {});
    await page.waitForTimeout(1500);
    const m = await page.evaluate(snap, null);
    const perf = await page.evaluate(() => window.__seoPerf);
    const desk = cache.get(norm(page.url()));
    out.mobile.push({
      url,
      diffsVsDesktop: desk ? compare(m, desk, ['title', 'description', 'robots', 'canonical', 'hreflang', 'jsonld', 'h1']) : null,
      linkRatioMobileToDesktop: desk && desk.links ? +(m.links / desk.links).toFixed(2) : null,
      textRatioMobileToDesktop: desk && desk.textLength ? +(m.textLength / desk.textLength).toFixed(2) : null,
    });
    out.perf.push({ url, labMobile: { lcpMs: perf && perf.lcp, cls: perf ? +perf.cls.toFixed(3) : null, lcpElement: perf && perf.lcpEl }, note: 'lab, single run — not CrUX field data' });
    await page.close();
  }
  await ctx.close();
}

async function i18nChecks(browser, context, out, cache) {
  const parseAlt = (snapObj) => (snapObj ? snapObj.hreflang : []).map(x => { const [lang, ...rest] = x.split(' '); return { lang, href: rest.join(' ') }; });
  out.i18n = { switcher: [], switchClick: null, acceptLanguage: [] };
  const allLangs = new Set();
  let anyAlternates = false;

  for (const url of URLS.slice(0, 6)) {
    const own = cache.get(norm(url));
    const alts = parseAlt(own);
    alts.forEach(a => allLangs.add(a.lang));
    const alternates = alts.filter(a => a.lang.toLowerCase() !== 'x-default' && norm(a.href) !== norm(url));
    if (!alternates.length) continue;
    anyAlternates = true;
    const page = await context.newPage();
    await page.goto(url, { waitUntil: 'load', timeout: TIMEOUT }).catch(() => {});
    await settle(page);
    const anchors = await page.evaluate(() => Array.from(document.querySelectorAll('a[href]')).map((a, idx) => ({ idx, href: a.href, text: (a.textContent || '').trim().slice(0, 30) })));
    for (const alt of alternates) {
      const match = anchors.find(a => norm(a.href) === norm(alt.href));
      const altU = new URL(alt.href);
      const seg = altU.pathname.split('/').filter(Boolean)[0] || '';
      const prefix = /^[a-z]{2}([-_][a-z]{2})?$/i.test(seg) ? seg : '';
      const roots = match ? [] : anchors.filter(a => {
        try {
          const u = new URL(a.href);
          if (u.host !== altU.host || norm(a.href) === norm(url)) return false;
          const parts = u.pathname.split('/').filter(Boolean);
          return prefix ? (parts[0] === prefix && parts.length <= 1) : parts.length === 0;
        } catch (e) { return false; }
      }).slice(0, 5).map(a => a.href);
      out.i18n.switcher.push({ page: url, lang: alt.lang, expected: alt.href, linkFound: !!match, linkText: match ? match.text : null, switcherLinksToRootInstead: roots });
      if (match && !out.i18n.switchClick) {
        try {
          await Promise.all([page.waitForURL(u => norm(u.href) !== norm(url), { timeout: 15000 }), page.locator('a[href]').nth(match.idx).click({ timeout: 5000 })]);
          await settle(page);
          const s2 = await page.evaluate(snap, null);
          out.i18n.switchClick = { from: url, expected: alt.href, landed: s2.url, sameAsExpected: norm(s2.url) === norm(alt.href), lang: s2.lang, canonical: s2.canonical, ogLocale: (s2.og['og:locale'] || [])[0] || null };
        } catch (e) { out.i18n.switchClick = { from: url, error: e.message.split('\n')[0] }; }
      }
    }
    await page.close();
  }
  if (!anyAlternates) { out.i18n.note = 'no hreflang alternates on checked pages — single-language site or hreflang missing'; return; }

  const langs = [...new Set(['en-US', ...allLangs].filter(l => /^[a-z]{2}/i.test(l) && l.toLowerCase() !== 'x-default'))].slice(0, 6);
  for (const target of [...new Set([ORIGIN + '/', URLS[0]])]) {
    for (const l of langs) {
      const ctx = await browser.newContext({ locale: l, extraHTTPHeaders: { 'Accept-Language': `${l},${l.split('-')[0]};q=0.9` } });
      const p = await ctx.newPage();
      let resp = null;
      try { resp = await p.goto(target, { waitUntil: 'load', timeout: TIMEOUT }); await p.waitForTimeout(1000); } catch (e) { /* ignore */ }
      const chain = [];
      let r = resp ? resp.request() : null;
      while (r && r.redirectedFrom()) { chain.unshift(r.redirectedFrom().url()); r = r.redirectedFrom(); }
      out.i18n.acceptLanguage.push({ requested: target, acceptLanguage: l, finalUrl: p.url(), redirected: norm(p.url()) !== norm(target), serverRedirectChain: chain });
      await ctx.close();
    }
  }
}

(async () => {
  const out = { base: BASE, urls: URLS, direct: [], navigation: null, mobile: [], perf: [], i18n: null, errors: [] };
  const browser = await chromium.launch();
  const context = await browser.newContext({ viewport: { width: 1366, height: 900 }, bypassCSP: true });
  await likeGooglebot(context);
  const cache = new Map();
  const run = async (name, fn) => { try { await fn(); } catch (e) { out.errors.push(`${name}: ${e.message.split('\n')[0]}`); } };
  await run('direct', () => directChecks(context, out, cache));
  await run('navigation', () => navigationCheck(context, out, cache));
  if (!flag('no-mobile')) await run('mobile', () => mobileAndPerf(browser, out, cache));
  if (!flag('no-i18n')) await run('i18n', () => i18nChecks(browser, context, out, cache));
  await browser.close();
  const json = JSON.stringify(out, null, 2);
  if (OUT) { fs.writeFileSync(OUT, json); console.log(`saved ${OUT} (${json.length} bytes)`); } else console.log(json);
})();
