#!/usr/bin/env node
/*
 * Page elements (PGE) — what a rendered page contains for a visitor: main text, outline,
 * breadcrumbs, FAQ, reviews, trust signals, NAP / hours / map, CTAs, decision facts,
 * contextual links, media and the mobile first screen. Signals with snippets, not verdicts.
 *
 * Usage:
 *   node page_elements.cjs --base https://site --urls /,/catalog,/product/x [--out elements.json]
 * Needs `playwright` (see SKILL.md for NODE_PATH install).
 */
const { chromium } = require('playwright');

function arg(name, def) {
  const i = process.argv.indexOf('--' + name);
  return i > -1 ? process.argv[i + 1] : def;
}
const base = (arg('base') || '').replace(/\/$/, '');
const urls = (arg('urls') || '/').split(',').map(s => s.trim()).filter(Boolean);
const out = arg('out');
if (!base) { console.error('--base is required'); process.exit(1); }

const MOBILE = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2,
  userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1' };
const DESKTOP = { viewport: { width: 1440, height: 900 },
  userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36' };

async function load(page, url) {
  const resp = await page.goto(url, { waitUntil: 'load', timeout: 60000 });
  await page.waitForTimeout(2500);
  // scroll to trigger lazy sections (Wix, Tilda, etc.)
  await page.evaluate(async () => {
    for (let y = 0; y < document.body.scrollHeight; y += 600) { window.scrollTo(0, y); await new Promise(r => setTimeout(r, 120)); }
    window.scrollTo(0, 0);
  });
  await page.waitForTimeout(1000);
  return resp ? resp.status() : null;
}

// Runs in the page. Generic selectors first, builder-specific ids (Wix) as fallbacks.
function extract() {
  const clean = s => (s || '').replace(/\s+/g, ' ').trim();
  const vis = el => { const r = el.getBoundingClientRect(); const cs = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none'; };
  const CHROME_SEL = 'header, footer, nav, [role=banner], [role=contentinfo], #SITE_HEADER, #SITE_FOOTER, #SITE_HEADER-placeholder';
  const inChrome = el => !!el.closest(CHROME_SEL);
  const snip = (t, re, n = 6, w = 90) => { const res = []; let m; const g = new RegExp(re.source, re.flags.includes('g') ? re.flags : re.flags + 'g');
    while ((m = g.exec(t)) && res.length < n) res.push(clean(t.slice(Math.max(0, m.index - w), m.index + m[0].length + w))); return res; };

  // main text without site chrome
  const clone = document.body.cloneNode(true);
  clone.querySelectorAll(CHROME_SEL + ', script, style, noscript, svg').forEach(e => e.remove());
  const mainText = clean(clone.innerText || clone.textContent);
  const fullText = clean(document.body.innerText);
  const footerEl = document.querySelector('footer, #SITE_FOOTER, [role=contentinfo]');
  const footerText = footerEl ? clean(footerEl.innerText) : '';

  const outline = [...document.querySelectorAll('h1,h2,h3')].filter(vis).map(h => `${h.tagName}: ${clean(h.innerText).slice(0, 90)}`).slice(0, 60);

  // JSON-LD types
  const ld = [];
  document.querySelectorAll('script[type="application/ld+json"]').forEach(s => {
    try { const walk = o => { if (Array.isArray(o)) o.forEach(walk); else if (o && typeof o === 'object') { if (o['@type']) ld.push([].concat(o['@type']).join('/')); Object.values(o).forEach(walk); } }; walk(JSON.parse(s.textContent)); } catch (e) {}
  });

  // breadcrumbs
  const bcEls = [...document.querySelectorAll('[aria-label*="breadcrumb" i], [class*="breadcrumb" i], [data-hook*="breadcrumb" i], [itemtype*="BreadcrumbList"]')].filter(vis);
  const bcText = bcEls.map(e => clean(e.innerText)).filter(Boolean).slice(0, 3);
  const bcPattern = snip(fullText, /(Головна|Главная|Home)\s*[\/›>»|]\s*\S+/i, 3, 40);
  const breadcrumbs = { found: bcEls.length > 0 || bcPattern.length > 0, elements: bcText, textPattern: bcPattern,
    links: bcEls.flatMap(e => [...e.querySelectorAll('a[href]')].map(a => clean(a.innerText) + ' → ' + a.getAttribute('href'))).slice(0, 8),
    schema: ld.includes('BreadcrumbList') };

  // FAQ
  const faqHead = [...document.querySelectorAll('h1,h2,h3,h4,h5,h6,p,span,div')].filter(e => e.children.length === 0 && /^(faq|часті питання|часто задавані|питання (і|та) відповіді|поширені питання|відповіді на питання|часті запитання|вопросы и ответы)/i.test(clean(e.innerText))).map(e => clean(e.innerText)).slice(0, 5);
  const details = document.querySelectorAll('details summary').length;
  const accordions = document.querySelectorAll('[aria-expanded]').length;
  const questions = snip(mainText, /[^.?!]{12,140}\?/g, 12, 0);
  const faq = { headings: faqHead, detailsSummary: details, ariaExpanded: accordions, questionSentences: questions, schema: ld.includes('FAQPage') };

  // reviews
  const reviewHeads = [...document.querySelectorAll('h1,h2,h3,h4,h5,h6')].filter(h => /відгук|отзыв|review|testimonial|клієнти про нас/i.test(h.innerText)).map(h => clean(h.innerText)).slice(0, 5);
  const reviewWidgets = [...document.querySelectorAll('iframe, [class*="review" i], [data-hook*="review" i], [class*="testimonial" i], [class*="elfsight" i]')].filter(vis).map(e => (e.tagName + ' ' + (e.getAttribute('src') || e.className || '')).slice(0, 120)).slice(0, 6);
  const reviews = { headings: reviewHeads, widgets: reviewWidgets, mentions: snip(mainText, /відгук|отзыв|review/i, 4, 60),
    schema: ld.filter(t => /Review|AggregateRating/.test(t)) };

  // trust / E-E-A-T
  const trust = {
    experience: snip(mainText, /(з|с|since)\s*20\d\d|\d+\s*(років|роки|лет|years)\s*(досвіду|опыта|experience)?/i, 4, 50),
    team: snip(mainText, /майстер|майстри|мастер|стиліст|колорист|трихолог|команда|team|експерт/i, 5, 50),
    certificates: snip(mainText, /сертифік|диплом|навчан|certif|award|нагород/i, 4, 50),
    brands: snip(mainText, /професійн\S* (косметик|барвник)|бренд|brand|Wella|L'Or[eé]al|Davines|Olaplex|Philip Martin|Dr\.? ?Sorbie|Schwarzkopf|Kevin Murphy/i, 4, 50),
    portfolio: snip(mainText, /до\s*(і|та|\/)\s*після|before\s*(&|and|\/)\s*after|наші роботи|портфоліо|portfolio/i, 4, 40),
  };

  // NAP, hours, map
  const tel = [...document.querySelectorAll('a[href^="tel:"]')].map(a => a.getAttribute('href'));
  const mail = [...document.querySelectorAll('a[href^="mailto:"]')].map(a => a.getAttribute('href'));
  const maps = [...document.querySelectorAll('iframe[src*="google.com/maps"], iframe[src*="maps.google"], iframe[title*="map" i], iframe[title*="карт" i], [class*="map" i] iframe, wix-iframe[title*="Google Maps"], [data-testid*="map" i]')].map(e => (e.getAttribute('src') || e.getAttribute('title') || e.tagName).slice(0, 100));
  const nap = {
    telLinks: [...new Set(tel)], mailto: [...new Set(mail)], maps: maps.slice(0, 3),
    phonesInText: [...new Set(fullText.match(/\+?3?8?\s?\(?0\d{2}\)?[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2}/g) || [])].slice(0, 4),
    address: snip(fullText, /(вул\.|вулиця|просп\.|проспект|ул\.|улица|street|str\.)\s*[^,\n]{2,40},?\s*\d+[^,\n]{0,6}/i, 3, 40),
    hours: snip(fullText, /(пн|вт|ср|чт|пт|сб|нд|понеділ|вівтор|субот|неділ|графік|години роботи|режим роботи|mon|tue|sat|sun)[^.]{0,40}\d{1,2}[:.]\d{2}\s*[-–—]\s*\d{1,2}[:.]\d{2}|\d{1,2}[:.]\d{2}\s*[-–—]\s*\d{1,2}[:.]\d{2}/i, 4, 40),
    inFooter: { phone: /\d{3}[\s-]?\d{2}[\s-]?\d{2}/.test(footerText), address: /(вул|вулиця|street|просп)/i.test(footerText),
      hours: /\d{1,2}[:.]\d{2}\s*[-–—]\s*\d{1,2}[:.]\d{2}/.test(footerText) },
  };

  // CTAs
  const ctaRe = /запис|записат|забронюв|book|замов|купити|buy|додати у кошик|add to cart|кошик|подзвон|зателефон|call|консультац|залишити заявку|заявк|order|contact us|зв.яз/i;
  const ctas = [...document.querySelectorAll('a, button, [role=button]')].filter(vis).filter(e => ctaRe.test(e.innerText || e.getAttribute('aria-label') || ''))
    .map(e => { const r = e.getBoundingClientRect(); return { text: clean(e.innerText || e.getAttribute('aria-label')).slice(0, 60), tag: e.tagName.toLowerCase(),
      href: e.getAttribute('href'), aboveFold: r.top + window.scrollY < window.innerHeight, inChrome: inChrome(e) }; });
  const seen = new Set();
  const ctasU = ctas.filter(c => { const k = c.text + c.href; if (seen.has(k)) return false; seen.add(k); return true; }).slice(0, 15);
  const qty = !!document.querySelector('input[type=number], [data-hook*="quantity" i], [aria-label*="кількість" i], [aria-label*="quantity" i]');

  // decision facts
  const facts = {
    prices: snip(mainText, /(від|от|from)?\s*\d[\d\s]{1,7}([.,]\d{2})?\s*(грн|₴|uah|\$|€)/i, 6, 30),
    duration: snip(mainText, /\d+([.,]\d)?\s*(хв|хвилин|год|години|годин|мин|час|min|hour|h)\b/i, 4, 40),
    included: snip(mainText, /входить|включ|included|у вартість|в стоимость/i, 3, 60),
    dependsOn: snip(mainText, /залежить від|зависит от|depends on|довжин|густот/i, 3, 60),
    quantityField: qty,
  };

  // contextual links in the main content
  const host = location.host;
  const contentLinks = [...document.querySelectorAll('a[href]')].filter(a => !inChrome(a) && vis(a)).map(a => ({ text: clean(a.innerText).slice(0, 60), href: a.href }))
    .filter(l => { try { const u = new URL(l.href); return u.host === host && u.pathname !== location.pathname; } catch (e) { return false; } });
  const linkSeen = new Set();
  const contentLinksU = contentLinks.filter(l => { if (linkSeen.has(l.href)) return false; linkSeen.add(l.href); return true; });

  // media
  const imgs = [...document.querySelectorAll('img')].filter(i => !inChrome(i) && vis(i) && i.getBoundingClientRect().width > 120);
  const media = { contentImages: imgs.length, withAlt: imgs.filter(i => (i.getAttribute('alt') || '').trim()).length,
    altSamples: imgs.map(i => i.getAttribute('alt')).filter(Boolean).slice(0, 6),
    video: [...document.querySelectorAll('video, iframe[src*="youtube"], iframe[src*="vimeo"], iframe[src*="instagram"], wix-video, [data-testid*="video" i]')].length };

  // first screen
  const h1 = [...document.querySelectorAll('h1')].filter(vis);
  const firstH1 = h1[0];
  const fold = window.innerHeight;
  const firstScreenText = clean([...document.querySelectorAll('h1,h2,h3,p,span')].filter(e => e.children.length === 0 && vis(e)
    && e.getBoundingClientRect().top + window.scrollY < fold && !inChrome(e)).map(e => e.innerText).join(' | ')).slice(0, 400);
  const firstScreen = { h1Count: h1.length, firstH1: firstH1 ? clean(firstH1.innerText).slice(0, 100) : null,
    firstH1AboveFold: firstH1 ? firstH1.getBoundingClientRect().top + window.scrollY < fold : false, text: firstScreenText };

  return { title: document.title, mainWords: mainText.split(' ').filter(Boolean).length, mainText: mainText.slice(0, 2500),
    outline, jsonldTypes: [...new Set(ld)], breadcrumbs, faq, reviews, trust, nap, ctas: ctasU, facts,
    contentLinks: { count: contentLinksU.length, samples: contentLinksU.slice(0, 15) }, media, firstScreen, footerText: footerText.slice(0, 400) };
}

(async () => {
  const browser = await chromium.launch();
  const result = { base, generated: new Date().toISOString(), pages: [] };
  for (const path of urls) {
    const url = path.startsWith('http') ? path : base + (path.startsWith('/') ? path : '/' + path);
    const entry = { url };
    try {
      for (const [name, opts] of [['desktop', DESKTOP], ['mobile', MOBILE]]) {
        const ctx = await browser.newContext({ ...opts, extraHTTPHeaders: {} });
        const page = await ctx.newPage();
        const status = await load(page, url);
        const data = await page.evaluate(extract);
        await ctx.close();
        if (name === 'desktop') { Object.assign(entry, { status }, data); }
        else { entry.mobile = { firstScreen: data.firstScreen, ctasAboveFold: data.ctas.filter(c => c.aboveFold && !c.inChrome),
          ctasAboveFoldAny: data.ctas.filter(c => c.aboveFold), mainWords: data.mainWords, outlineDiffers: JSON.stringify(data.outline) !== JSON.stringify(entry.outline) }; }
      }
    } catch (e) { entry.error = String(e.message || e).slice(0, 300); }
    result.pages.push(entry);
    process.stderr.write(`checked ${url}\n`);
  }
  await browser.close();
  const json = JSON.stringify(result, null, 2);
  if (out) { require('fs').writeFileSync(out, json); console.log(`saved ${out} (${json.length} bytes)`); } else console.log(json);
})();
