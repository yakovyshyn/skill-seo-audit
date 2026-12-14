# SEO checklist

Single source of audit items. `scripts/score.py` parses IDs, priorities and categories from this file, so keep the item line format exactly: `- **ID** · P0 · text`, and category headings as `## N. Name (KEY)`.

Priorities are set **only by the impact on organic search** — how well the site gets crawled, indexed and found for its target queries:

- **P0** — stops pages from being crawled or indexed, or from ranking for their target queries at all (closed indexing, orphaned or thin landing pages, duplicates competing with each other, broken URLs), or breaks how the site appears in results.
- **P1** — noticeably lowers rankings or click-through from results (weak titles/descriptions, poor internal linking, weak relevance signals, missing structured data for rich results, local SEO signals).
- **P2** — small or indirect SEO effect, other search engines and services, UX and conversion items that influence SEO only through user behaviour.

Conversion and UX problems (broken booking, wrong CTA, missing reviews) are reported, but they are scored low and listed after the SEO problems unless they directly affect crawling, indexing or ranking.

"How" at the end of each item names the data source: `probe` — `seo_probe.py`, `browser` — `browser_checks.cjs`, `code` — reading the project, `judge` — your judgement of the content.

## Contents

1. Rendering & indexability (RND)
2. Head basics (HEAD)
3. Social (SOC)
4. Content & semantics (CNT)
5. URL structure (URL)
6. Schema.org (SCH)
7. robots.txt (ROB)
8. sitemap.xml (MAP)
9. llms.txt (LLM)
10. Multilingual (I18N)
11. Performance (PERF)
12. Security & services (SEC)
13. Page elements (PGE)

---

## 1. Rendering & indexability (RND)

- **RND-01** · P0 · SEO-relevant content (title, meta, canonical, hreflang, JSON-LD, H1, main text, links) is in the server HTML response before any JS runs (SSR/SSG). How: probe, code (`ssr: false` = fail).
- **RND-02** · P0 · Every URL loaded directly returns its own unique metadata, not the homepage defaults. How: probe (compare title/description/canonical across pages).
- **RND-03** · P1 · Client-side navigation fully updates the head: `html lang`, title, description, canonical, robots, og, hreflang, JSON-LD; matches a direct load; no duplicate tags or leftovers from the previous page. How: browser.
- **RND-04** · P1 · After history "back" the head is restored to the previous page. How: browser.
- **RND-05** · P1 · Hydration does not change H1, main text, links or meta compared to raw HTML; no hydration mismatch in the console. How: browser.
- **RND-06** · P0 · Correct HTTP statuses: 200 for live pages, real 404/410 for missing ones (no soft-404 with status 200), 301 for permanent redirects, no redirect chains. How: probe.
- **RND-07** · P0 · No accidental `noindex` in production (meta or `X-Robots-Tag`); staging is closed from indexing (basic auth or noindex). How: probe, code.
- **RND-08** · P1 · One host version: https, www or non-www, one trailing-slash rule; all other variants 301 to the main one. How: probe (`site` → host_variants).
- **RND-09** · P0 · Internal links are real `<a href>`, not click handlers on div/button; no `href="#"` or `javascript:` for navigation. How: probe, browser (clickableWithoutLink), code.
- **RND-10** · P1 · Text behind tabs, accordions, "show more" is in the HTML from the start, not loaded after a click. How: browser.
- **RND-11** · P1 · HTTPS everywhere, no mixed content. How: probe, browser.
- **RND-12** · P1 · Mobile viewport has the same content, meta and links as desktop (Google indexes the mobile version). Site builders (Wix, Tilda…) serve different HTML to Googlebot-mobile and desktop UAs: check both (`seo_probe.py page` does it by default, see `ua_variants`). How: probe, browser.
- **RND-13** · P0 · No orphan pages: every indexable page — above all every sitemap URL — is reachable from the home page through real `<a href>` links in the HTML (ideally ≤ 3 clicks). A page that exists only in the sitemap is "not on the site" for users and gets almost no internal link weight. > 10 % orphans among sitemap URLs = fail. How: probe (`site` → `link_graph`).
- **RND-14** · P1 · Internal links lead straight to the final page: no links to 4xx/5xx (broken) and no links to URLs that redirect (update the href to the final URL, especially after migrations and slug changes). How: probe (`link_graph.broken_links`, `links_to_redirects` with the pages that link to them).
- **RND-16** · P1 · Images, stylesheets and scripts the pages use load without errors (no 4xx/5xx, no failed requests): Google renders pages with these files, so a broken CSS/JS file can hide content or links from the rendered version, and broken images drop out of Image search. Third-party files count when the page needs them to render. How: probe (`site` → `resources.broken` with the pages that use them), browser (`direct[].failedResources`).
- **RND-17** · P1 · No uncaught JavaScript exceptions on page load. A thrown error during render or hydration can leave content, links or head tags unrendered for Google and users. Warnings and errors from third-party widgets that do not affect content are not a fail; say which script throws. How: browser (`direct[].uncaughtExceptions`, `consoleErrors`).
- **RND-15** · P1 · The HTML of a page is under 2 MB: Googlebot processes only the first 2 MB of an HTML file and ignores the rest (links, text, JSON-LD at the end). Large inline state (`__NUXT__`, `__NEXT_DATA__`, inline SVG sprites, huge catalogues) is the usual cause; > 1.2 MB is a warning. How: probe (`html_bytes`, `link_graph.large_html`, `page_stats.html_over_1_2mb`).

## 2. Head basics (HEAD)

- **HEAD-01** · P0 · `<html lang>` present and correct: ISO 639-1 language (`uk`, not `ua`), region after a hyphen (`en-GB`), matches the content language. How: probe.
- **HEAD-02** · P1 · `<meta charset="utf-8">` and `<meta name="viewport" content="width=device-width, initial-scale=1">`. How: probe.
- **HEAD-03** · P0 · `<title>` unique per page, reflects its content, roughly 50–60 characters. How: probe, judge.
- **HEAD-04** · P1 · `<meta name="description">` unique, roughly 140–160 characters. How: probe, judge.
- **HEAD-05** · P0 · `<link rel="canonical">`: absolute URL, self-referencing on indexable pages, points only to a URL with status 200, not noindex and not blocked in robots.txt, whose own canonical is itself (no chains A → B → C, no loops A ↔ B); no utm/sort parameters; matches the sitemap URL and `og:url`. How: probe.
- **HEAD-06** · P0 · `meta robots` / `X-Robots-Tag`: index, follow on landing pages (recommended to state explicitly); `noindex` on service pages (account, cart, checkout, auth, internal search, filter duplicates); `noindex` is never combined with a canonical pointing elsewhere. How: probe, judge.
- **HEAD-07** · P1 · Favicon: `<link rel="icon">` (svg or png, square, size a multiple of 48 px), `/favicon.ico` at the root as fallback, `apple-touch-icon` 180×180. How: probe.
- **HEAD-08** · P2 · Recommended: web manifest and `theme-color`. How: probe.
- **HEAD-09** · P1 · No duplicates in head: one title, one description, one canonical, one meta robots. How: probe, browser.
- **HEAD-11** · P1 · HTML structure Google can parse: `<!DOCTYPE html>`, one `<html>`, `<head>` and `<body>`; `<head>` contains only head elements (meta, link, title, style, script, noscript, base, template). Any other element there (`<img>`, `<div>`, `<iframe>`, text — often injected by a tag manager or a widget) ends the head for Google, and every tag after it — canonical, robots, hreflang, description — is ignored. SEO tags after such an element = fail (the score is capped, see `scoring.md`). Duplicate `id` attributes are a minor note. How: probe (`html_validity`, `page_stats.seo_tags_after_head_break`).
- **HEAD-10** · P1 · Canonical consistency: every signal names the same URL as the canonical — internal links, sitemap `<loc>`, hreflang targets (HTML and sitemap), `og:url`, redirect targets. Internal links must point to the canonical URL, not to parameter/duplicate variants whose canonical is elsewhere (each such link spends crawl budget and splits signals). A few deliberate parameter links (filters, deep links into a tool) are acceptable when the variant is canonicalised; links from the main navigation or on every page are not. How: probe (`link_graph.links_to_non_canonical`, `sitemap.hreflang_target_problems`, SOC-01 og:url flag).

## 3. Social (SOC)

Open Graph is read by Facebook, LinkedIn, Telegram, Viber, Slack, Discord.

- **SOC-01** · P2 · `og:title`, `og:description`, `og:type`, `og:url` (= canonical), `og:site_name`; unique per page. How: probe.
- **SOC-02** · P2 · `og:image`: absolute https URL, 1200×630, plus `og:image:width`, `og:image:height`, `og:image:alt`. How: probe.
- **SOC-03** · P2 · `og:locale` with an underscore (`uk_UA`); multilingual sites add `og:locale:alternate`. How: probe.
- **SOC-04** · P2 · `twitter:card` = `summary_large_image`. How: probe.
- **SOC-05** · P2 · Recommended: `twitter:title`, `twitter:description`, `twitter:image` (X uses OG only as a fallback; other services may not). How: probe.

## 4. Content & semantics (CNT)

- **CNT-01** · P1 · One `<h1>` per page, logical h2–h6 hierarchy without skipped levels. Count H1 in both the Googlebot-mobile and desktop HTML and use the larger number. Several H1s on the home page or in a template shared by many pages = fail (not partial). How: probe.
- **CNT-02** · P1 · Meaningful images: descriptive `alt`, explicit `width`/`height`, `loading="lazy"` below the fold but not on the main (LCP) image. How: probe, browser.
- **CNT-03** · P1 · Decorative images and icons: `alt=""` + `aria-hidden="true"`; inline SVG — `aria-hidden="true"`. The empty `alt=""` is required: without it the HTML is invalid and screen readers read out the file name. How: probe, judge.
- **CNT-04** · P2 · Recommended: WebP or AVIF, compressed without visible quality loss. How: probe.
- **CNT-05** · P0 · SEO text fits the page type. A landing page with < 150 words of its own text (navigation, header and footer excluded) is thin; thin landing pages on most of the site = fail. Landing page (home, category, listing, product, service, landing, article): has unique text matching search intent; if not — recommend what to write about, rough length, placement, internal links to add. Service page (account, cart, checkout, auth, thank-you): no text needed, page must be `noindex`. How: judge. SEO impact: thin landing pages end up "Crawled – currently not indexed" or never rank; thin pages on most of the site = P0 fail.
- **CNT-06** · P1 · No duplicate content under different URLs (filters, sorting, parameters). How: probe, judge.
- **CNT-07** · P1 · Pagination: every page self-canonical (not pointing to page 1), links between pages are `<a href>`. Google ignores `rel=prev/next`. How: probe.
- **CNT-08** · P1 · Trust pages exist and are linked from every page (footer): About (who runs the site), Contact (real email/phone/form, address for businesses), Privacy policy, Terms. YMYL niches (health, finance, legal, gambling, safety) also need the policy that niche expects: editorial / medical review policy, responsible gambling with 18+ and help resources, licences and disclosures. `Organization` has `sameAs` (official profiles) and contact data. YMYL sites: raised to P0 (`"ymyl": true`). How: probe (`trust.links_from_home`, `trust.organization`), judge.
- **CNT-09** · P2 · Authorship and freshness on content pages (articles, guides, research, reviews): a visible author or responsible team with a page about them, a visible publication/update date that matches `datePublished`/`dateModified`, and links to primary sources for factual claims (studies, official data, regulators). YMYL sites: raised to P1. How: probe (`eeat`, `page_stats.with_author/with_date_modified/with_external_links`), judge.
- **CNT-10** · P1 · No keyword cannibalization: two indexable pages in the same language do not target the same query (near-identical title + H1 and intent). Pairs built from one template for different entities (Fibonacci vs D'Alembert) are fine. Fix: merge and 301, or re-target one page and link between them. How: probe (`sitemap.cannibalization_candidates`, `likely_template_siblings`), judge.

- **CNT-11** · P2 · Semantic HTML: the main content is inside `<main>` (one per page), articles in `<article>`, navigation in `<nav>`, with header/footer outside `<main>`. Search engines and AI answer engines use landmarks to separate content from boilerplate and to pick passages to quote; a page built only from `<div>`s is harder to extract. How: probe (`semantic.landmarks`, `main_share` = share of words inside `<main>`).
- **CNT-12** · P2 · Accessible names that search also reads: every link has text, an image with `alt`, or `aria-label` (icon links otherwise pass no anchor text); buttons have a name; `<iframe>` has `title`; form fields have a label. Only these few checks: they overlap with SEO, the rest of accessibility is outside the score. How: probe (`a11y`, `page_stats.with_unnamed_links`).

## 5. URL structure (URL)

- **URL-01** · P0 · One page — one URL. Variants (case, trailing slash, `index.html`, parameters) resolve to the main URL via 301 or canonical instead of serving a 200 duplicate. How: probe.
- **URL-02** · P1 · Lowercase only; uppercase URLs 301 to lowercase or return 404. How: probe.
- **URL-03** · P1 · Words separated by hyphens `-`, not underscores `_` and not run together. How: probe (sitemap url_rules).
- **URL-04** · P0 · Latin letters, digits, hyphens only. **No Cyrillic or any other non-ASCII characters in URLs**, neither raw nor percent-encoded (`/стрижка` = `/%D1%81%D1%82…`): every such indexable URL is a fail, never "acceptable because Google can read it". Transliterate (`/strizhka-kare`) and 301 the old URL. No spaces or special characters. How: probe (`url_rules.non_ascii_or_percent`, flag URL-04).
- **URL-05** · P1 · Short, readable slug describing the content (`/best-coffee-brands`, not `/articles/12345`). How: judge.
- **URL-06** · P2 · Recommended: shallow nesting that mirrors site structure and matches breadcrumbs. How: judge.

## 6. Schema.org (SCH)

- **SCH-01** · P1 · `Organization` (name, url, logo, sameAs, contactPoint) on the homepage; if on every page — with the same `@id`. How: probe.
- **SCH-02** · P1 · `WebSite` (name, alternateName, url) on the homepage — affects the site name shown in results. How: probe.
- **SCH-03** · P2 · Recommended: entities linked via `@id` (Organization ↔ WebSite ↔ WebPage); `SearchAction` — Google no longer shows it, but the markup is valid and other systems may use it. How: probe.
- **SCH-04** · P1 · Landing pages carry markup for their type (see table below). How: probe, judge.
- **SCH-05** · P0 · Every value in the markup (price, availability, rating, name, dates, breadcrumbs) matches visible content; no markup for invisible content. The probe compares name, telephone, price, review count and street address with the page text (`schema_text_drift`); confirm each hit on the page — a value may be visible in another form (translated street name, price "from"). How: probe, judge.
- **SCH-06** · P1 · Validity: JSON parses, required fields present, dates in ISO 8601, currency in ISO 4217, absolute URLs, no duplicate entities with conflicting data. How: probe, judge.
- **SCH-07** · P1 · JSON-LD is in the SSR HTML, not added only on the client. How: probe, browser.
- **SCH-08** · P2 · Markup relies only on types that still produce a Google rich result or carry real meaning; types whose rich result was removed (`HowTo`, `ClaimReview`, `SpecialAnnouncement`; `FAQPage` since 2026-05-07) are harmless but should not be sold as a ranking or SERP feature, and effort goes to supported types. Recommended properties present per type (probe `schema_fields.missing_recommended`). How: probe, judge.
- **SCH-09** · P1 · Entity consistency across pages: one `@id` = one entity with the same `@type`, name and url everywhere; Organization/WebSite are the same on every page; no conflicting duplicates of the same entity (two Organizations with different names); Microdata/RDFa does not contradict JSON-LD. How: probe (`sitemap.jsonld_id_conflicts`, `rdfa_types`, `microdata_itemtypes`).

| Page type | Schema |
|---|---|
| Any nested page | `BreadcrumbList` (matches visible breadcrumbs) |
| Product | `Product` + `Offer` (price, priceCurrency, availability); `AggregateRating`/`Review` — only real reviews visible on the page |
| Category, listing | `CollectionPage` + `ItemList` |
| Article, blog | `Article` / `BlogPosting` (headline, author, datePublished, dateModified, image) |
| Video | `VideoObject` (name, thumbnailUrl, uploadDate, contentUrl or embedUrl) |
| Local business | `LocalBusiness` |
| Event | `Event` |
| Job | `JobPosting` |
| FAQ | `FAQPage` — recommended (P2) when the FAQ is visible: Google stopped showing FAQ rich results on 2026-05-07, but the markup still helps understand content |
| How-to | `HowTo` — recommended (P2) for real step-by-step instructions; Google removed the rich result |

`MediaObject` — prefer a specific subtype: `ImageObject`, `VideoObject`, `AudioObject`. Manual validation tools: Rich Results Test, validator.schema.org.

## 7. robots.txt (ROB)

- **ROB-01** · P0 · Available at `/robots.txt`, status 200, `text/plain`. How: probe.
- **ROB-02** · P0 · Does not block the whole site (`Disallow: /` for `*` in production) and does not block CSS, JS or images needed for rendering. How: probe.
- **ROB-03** · P1 · `Disallow` for service sections based on the real site structure: account, cart, checkout, auth, internal search, API, sort/filter/utm parameters. How: probe, code, judge.
- **ROB-04** · P0 · robots.txt blocks crawling, not indexing. The main tool to keep pages out of the index is `noindex`; a page already indexed must not be blocked in robots.txt until it drops out. Canonical and hreflang never point to blocked URLs. How: probe, judge.
- **ROB-05** · P1 · `Sitemap:` directive with an absolute URL (several sitemaps — several lines). How: probe.
- **ROB-06** · P2 · Recommended: a deliberate policy for AI bots, decided per purpose — **search/citation** bots (OAI-SearchBot, Claude-SearchBot, PerplexityBot) decide whether pages can be cited in AI answers, **training** bots and tokens (GPTBot, ClaudeBot, CCBot, Google-Extended, Applebot-Extended) decide model training, **user-triggered** fetchers (ChatGPT-User, Claude-User, Perplexity-User) may ignore robots.txt. Blocking search bots by accident (a blanket rule meant for training) = fail. How: probe (`robots.ai_bots`: purpose and whether `/` is allowed), judge.

## 8. sitemap.xml (MAP)

- **MAP-01** · P0 · Available at the URL from robots.txt (or `/sitemap.xml`, `/sitemap_index.xml`), status 200, valid XML. How: probe.
- **MAP-02** · P0 · Only canonical, indexable URLs with status 200 that are real, linked pages of the site: no redirects, 404s, noindex pages, non-canonical URLs, parameters, service pages, leftover/duplicate pages or orphans not linked from the site; and every linked indexable page is in the sitemap. How: probe (every URL when ≤ 500, `link_graph`).
- **MAP-03** · P0 · Absolute URLs with the same protocol, host and trailing slash as the canonical. How: probe.
- **MAP-04** · P1 · `<lastmod>` is the real content change date in ISO 8601, not the generation time repeated for every URL. How: probe.
- **MAP-05** · P2 · Recommended: `<priority>` and `<changefreq>` — Google ignores them, but other search engines and crawlers may use them. How: probe.
- **MAP-06** · P1 · At most 50,000 URLs and 50 MB per file; more — use a sitemap index. How: probe.
- **MAP-07** · P0 · Multilingual site: every language version is present. How: probe.
- **MAP-08** · P2 · Recommended: `xhtml:link rel="alternate" hreflang` in the sitemap; if hreflang is both in head and sitemap, they match. How: probe.
- **MAP-09** · P2 · Recommended: separate image/video sitemaps when media matter for search. How: probe, judge.
- **MAP-10** · P2 · Recommended: IndexNow for Bing, Yandex, Seznam, Naver — a key file and a ping on publish/update (CMS plugin, Cloudflare Crawler Hints, or a build/deploy hook). Matters more when the audience uses Bing or Yandex (RU/UA/KZ/BY, Copilot/ChatGPT search uses Bing's index). The probe cannot see the key file name: check the CMS, Cloudflare settings or code (`grep -ri indexnow`), or ask. How: code, judge.

## 9. llms.txt (LLM)

- **LLM-01** · P2 · Recommended. Google Search officially does not use llms.txt (no effect on ranking or AI Overviews); Lighthouse checks it in an experimental agentic-browsing audit. If present — briefly describes the product, up to date, links to key pages. How: probe, judge.

## 10. Multilingual (I18N)

Single-language site — mark every item `na`.

- **I18N-01** · P0 · Each language version has its own URL (subfolder, subdomain or domain), not a cookie/JS switch without a URL change. How: probe, browser.
- **I18N-02** · P0 · Every page has the full set of `<link rel="alternate" hreflang>` for all language versions, including itself. How: probe.
- **I18N-03** · P0 · Reciprocity: if A points to B, B points back to A. How: probe.
- **I18N-04** · P0 · hreflang points to canonical URLs with status 200. How: probe.
- **I18N-05** · P1 · `hreflang="x-default"` points to the default version or a language picker. How: probe.
- **I18N-06** · P0 · Each language version's canonical points to itself, not to the main language. How: probe.
- **I18N-07** · P0 · hreflang codes: ISO 639-1 language + optional ISO 3166-1 alpha-2 region after a hyphen (`uk`, `uk-UA`, `en-GB`). Errors: `ua`, `en-UK`, `uk_UA`, region without language. How: probe.
- **I18N-08** · P1 · Locale consistency: `html lang` (`uk`), hreflang (`uk`/`uk-UA`), `og:locale` (`uk_UA`), JSON-LD `inLanguage`. The code in the i18n config or URL prefix may differ from ISO (`/ua/`), but attributes must use ISO. Flag every mismatch. How: probe, code.
- **I18N-09** · P0 · No automatic redirect by IP or Accept-Language (Googlebot crawls mostly from the US without Accept-Language). A suggestion banner is fine. How: browser, code.
- **I18N-10** · P1 · Everything translated and localized: title, description, OG, alt, JSON-LD, date, currency and number formats. How: probe, judge.
- **I18N-11** · P1 · Language switcher is an `<a href>` to the same page in the other language, not to the homepage. How: browser.
- **I18N-12** · P1 · Content parity between language versions: the same sections (comparable H2/H3 count), comparable text length (ratio ~0.65–1.5 to the main language), the same JSON-LD types, translated title/description/alt/JSON-LD, no untranslated blocks or missing FAQ/tables. A thinner translation competes badly and can be treated as low-quality or machine-translated scaled content. How: probe (`sitemap.i18n_parity`), judge.

## 11. Performance (PERF)

- **PERF-01** · P1 · Core Web Vitals at the 75th percentile: LCP ≤ 2.5 s, INP ≤ 200 ms, CLS ≤ 0.1. Field data (CrUX, PageSpeed Insights) outranks lab data. How: browser (approximate), judge.
- **PERF-03** · P2 · Lab diagnostics (Lighthouse, mobile): no render-blocking CSS/JS in the critical path, Total Blocking Time ≤ 200 ms (lab proxy for INP), no oversized images or large unused JS on landing pages. Optional: needs Lighthouse; otherwise `unchecked`. How: lighthouse (`scripts/lighthouse_summary.py`).
- **PERF-02** · P2 · Recommended: compression (brotli/gzip) and `Cache-Control` for static assets. How: probe.

## 12. Security & services (SEC)

- **SEC-01** · P2 · Recommended: `Strict-Transport-Security`, `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `Referrer-Policy` headers. How: probe.
- **SEC-02** · P2 · Recommended: site verified in Google Search Console and Bing Webmaster Tools, sitemap submitted, SEO specialist has access. The skill only sees the verification meta tag or file; the rest is a manual check. How: probe, judge.
- **SEC-03** · P2 · Recommended: analytics (GA4, GTM) loaded asynchronously, not blocking render. How: probe.

## 13. Page elements (PGE)

What a page must contain for its type and search intent. Judge every item against the page context from SKILL.md step 3 (business, page type, intent, target query): the matrix below says what is expected where. An element that the context does not call for is `na` for that page, not a fail. Evidence comes from `page_elements.cjs` (rendered DOM, desktop + mobile) plus your own look at the page.

- **PGE-01** · P1 · Each landing page has one clear primary intent and target query (e.g. "airtouch Ivano-Frankivsk"), and title, H1, first screen and main text all serve that intent; no two pages target the same query. How: judge (context).
- **PGE-02** · P2 · Nested pages (category, product/service, article) show visible breadcrumbs as `<a href>` links to the parent levels, matching the site structure and `BreadcrumbList`. How: browser (page_elements → breadcrumbs).
- **PGE-03** · P2 · Commercial landing pages (service, product, category, home of a service business) have a visible FAQ answering the real questions behind the query (price factors, duration, contraindications, aftercare, booking), present in the HTML, not loaded on click. How: browser (page_elements → faq), judge.
- **PGE-04** · P2 · Social proof where the decision is made: real reviews/testimonials (name or source, date) on the home page and service/product pages, or a link to Google reviews; `Review`/`AggregateRating` markup only for reviews visible on the page. How: browser (page_elements → reviews), judge. (Reviews matter for conversion and for Google Business Profile; on-site reviews have little direct ranking effect.)
- **PGE-05** · P2 · Trust and expertise (E-E-A-T) for the niche: who does the work (team, masters, author), experience, certificates, brands/materials used, portfolio or before/after — on the page or one click away. How: browser (page_elements → trust), judge. (Raise to P1 for YMYL niches: health, finance, legal.)
- **PGE-06** · P1 · Local business: full NAP (name, address, phone), opening hours and a map on the contact page and in the footer of every page; identical to Schema.org and Google Business Profile; phone is a `tel:` link. How: browser (page_elements → nap), judge. (Local SEO: NAP consistency feeds the local pack and Google Business Profile trust.)
- **PGE-07** · P2 · The primary call to action matches the intent and the business model (book / call / buy / request a quote), is visible on the first screen on mobile and leads to a working flow. E.g. a hair salon service page needs "Book", not "Add to cart" with a quantity field. How: browser (page_elements → ctas), judge. (Conversion item: report it, but it does not change crawling or ranking.)
- **PGE-08** · P2 · Service/product pages carry the decision facts: price or "from" price and what it depends on, duration or delivery time, what is included, conditions; the same facts as on the price list. How: browser (page_elements → facts), judge.
- **PGE-09** · P1 · Contextual internal links in the main content (outside header/footer): price list → service pages, service → related services and its category, home → key services; descriptive anchors, not "more". How: browser (page_elements → contentLinks).
- **PGE-10** · P2 · Recommended: real media relevant to the page — photos of the actual work/product/premises, video; not stock or decorative only. How: browser (page_elements → media), judge.
- **PGE-11** · P2 · Above the fold on mobile: the H1 (or the page's main heading) and a sentence saying what the page offers are visible without scrolling. How: browser (page_elements → firstScreen).

Expected elements by page type (✓ required · ○ recommended · — not needed):

| Element | Home | Category / listing | Service / product | Article | Contacts | Price list |
|---|---|---|---|---|---|---|
| Primary intent (PGE-01) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Breadcrumbs (PGE-02) | — | ✓ | ✓ | ✓ | ○ | ○ |
| FAQ (PGE-03) | ○ | ✓ | ✓ | ○ | — | ○ |
| Reviews (PGE-04) | ✓ | ○ | ✓ | — | ○ | — |
| Trust / E-E-A-T (PGE-05) | ✓ | ○ | ✓ | ✓ (author) | — | — |
| NAP + hours + map (PGE-06, local) | footer | footer | footer | footer | ✓ full | footer |
| Primary CTA (PGE-07) | ✓ | ✓ | ✓ | ○ | ✓ | ✓ |
| Decision facts (PGE-08) | — | ○ ("from" prices) | ✓ | — | — | ✓ |
| Contextual links (PGE-09) | ✓ | ✓ | ✓ | ✓ | — | ✓ |
| Real media (PGE-10) | ✓ | ○ | ✓ | ○ | ○ (premises) | — |
| First screen (PGE-11) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |

Score a PGE item over the pages where the matrix requires it: `ratio` = pages that have it / pages that need it (applying the < 0.5 → fail rule).

### Manual check (not scored)

For P0 pages, advise: GSC → URL Inspection → Live test → view the HTML Googlebot received. This is the final confirmation, because the bot can see something different from local tools. Google's Mobile-Friendly Test is retired — use Lighthouse or Playwright instead.
