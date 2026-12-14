---
name: seo-audit
description: Technical SEO audit of a website with a 0–100 score and concrete fixes. Works from a live URL, from the project code (Nuxt/Vue, Next and others — reads configs, runs build/generate and checks the output), or both, plus Playwright browser checks (client-side navigation, hydration, language switcher, mobile). Covers SSR rendering, head/meta, canonical, robots, Open Graph, Schema.org, robots.txt, sitemap, hreflang and multilingual setup, URLs, images, performance. Use it whenever the user asks to check SEO, run an SEO audit, check whether a site is ready for indexing, review meta tags, hreflang, sitemap or robots.txt, or assess a site before release — even if the word "audit" is not used, and in any language (e.g. a request written in Ukrainian or Russian).
---

# SEO audit

The score and every priority are about one thing: **how well the site will be crawled, indexed and found in organic search**. Always rank problems by their impact on SEO; conversion and UX issues come after, marked as such.

Give the user three things: a 0–100 score, a prioritized list of problems with evidence, and ready-to-apply fixes (with file and line when there is code). Check the site the way a search bot sees it: raw HTML without JS on a direct URL load. Browser checks add what raw HTML cannot show.

Skill files:

- `references/checklist.md` — every item with its ID and priority (P0/P1/P2). Read it fully before analysing: these are the scoring criteria.
- `references/scoring.md` — how to fill in results and how the score is computed.
- `references/fixes-nuxt.md` — where and how to fix things in Nuxt (and briefly other frameworks). Read it when writing fixes.
- `scripts/seo_probe.py` — raw HTML of pages (`page`) and site level (`site`: robots, sitemap, host variants, 404, llms.txt, headers). Python 3 stdlib only.
- `scripts/browser_checks.cjs` — Playwright checks.
- `scripts/page_elements.cjs` — page elements by type (breadcrumbs, FAQ, reviews, trust, NAP, CTA, facts, links, media, first screen).
- `scripts/lighthouse_summary.py` — optional: SEO-relevant summary of Lighthouse JSON reports (lab metrics, render-blocking, image and JS savings).
- `scripts/score.py` — score from `results.json`.

Below, `$SKILL` is the directory containing this file.

## 1. Determine the input

The user may give a URL, a project (current directory or a path), or both. If unclear, ask one question. If only a project is given, ask whether there is a production URL (it gives real statuses, redirects and robots) but don't block on it: work with the local build.

Record the mode in results: `url`, `project`, `url+project`, plus `+browser` if Playwright ran.

Keep working files (script JSON, results.json) in a temp directory outside the project so the repository stays clean:

```bash
W=${TMPDIR:-/tmp}/seo-audit; mkdir -p "$W"
```

Write the report and talk to the user in the user's language; this file is in English only for the model.

## 2. Project mode: preparation

1. Detect the framework and versions from `package.json` / the lock file. Read the config (`nuxt.config.*`, i18n config, SEO modules, `routeRules`, `app.head`), the `pages/` structure, layouts, and where the head is built. Note where each thing is defined — you will need it for fixes.
2. Determine the rendering mode. `ssr: false` for the whole site means RND-01 = fail (blocker) right away, but continue the audit: the other items matter too.
3. Collect routes: `pages/`, dynamic routes (take real slugs from the sitemap, fixtures or the API), language prefixes.
4. Build and run the production build, not the dev server — dev renders differently:
   - SSR: `npm run build` → `PORT=<port> node .output/server/index.mjs` (or `npm run preview`) in the background;
   - SSG: `npm run generate` → `python3 -m http.server <port> -d .output/public` in the background, or analyse the files directly: `seo_probe.py page .output/public/catalog/index.html --url-for-file https://site/catalog`.
   If env variables are missing, take them from `.env.example` or ask. If the build fails, show the error and try obvious environment fixes (install dependencies), but don't touch project code without permission.
5. Use the local server base URL (`http://localhost:<port>`) for all scripts. Absolute URLs in canonical/hreflang/og on a local build may point to the production domain — that's expected; check they are consistent with the `siteUrl` setting.

## 3. Context first: the business and every page

Before judging any page, decide what it is for. The same page can be fine for one business and broken for another (a cart on a hair-salon service page, no FAQ on a category, no hours on a local business). Write `$W/context.json`:

```json
{
  "business": {"type": "local service business — hair colouring salon", "location": "Ivano-Frankivsk, UA",
               "audience": "women 20–50 in the city", "conversion": "booking by phone / online booking",
               "language": "uk", "query_examples": ["hair colouring ivano-frankivsk", "airtouch ivano-frankivsk"]},
  "pages": [
    {"url": "/", "type": "home", "intent": "navigational + commercial (local)", "target_query": "hair colouring salon ivano-frankivsk",
     "expected": ["PGE-01", "PGE-04", "PGE-05", "PGE-06 footer", "PGE-07", "PGE-09", "PGE-10", "PGE-11"]}
  ]
}
```

1. **Business** — from the home page, about page, contacts, llms.txt, Schema.org: niche, business model (local service / e-commerce / SaaS / media), location, audience, the conversion action (call, booking, purchase, lead form). Decide whether the niche is **YMYL** (health, medicine, finance, insurance, legal, gambling, safety, news on such topics) and put `"ymyl": true` into both `context.json` → `business` and `results.json`: it raises the trust items (CNT-08 → P0, CNT-09 and PGE-05 → P1).
2. **Each page in the sample** — type (home, category, service/product, article, contacts, price list, legal, service page such as cart), search intent (informational / commercial / transactional / navigational / local), the query cluster it should rank for, and whether it should be indexed at all.
3. **Expected elements** — take them from the matrix in `checklist.md` → "Page elements (PGE)" and adjust to the business (e.g. a local business needs hours and a map; a booking business needs a "Book" CTA, not a cart).

Show this context in the report (table "Page context") before the findings, so the reader can see what each page was judged against. Every PGE, CNT-05 and SCH-04 verdict refers to it.

## 3b. Page sample

A full crawl is not needed — a representative sample of 10–30 pages is:

- homepage (in every language);
- 1–2 pages of each type: category/listing, product/service, article, static page, a page with pagination or a filter;
- service pages: account, cart, checkout, auth, search — to verify noindex;
- for multilingual sites — the same pages in other languages.

Sources: sitemap, homepage navigation, project routes. Note each page's type — CNT-05 and SCH-04 depend on it.

## 4. Data collection

```bash
python3 -I $SKILL/scripts/seo_probe.py site <base-url> --out $W/site.json
python3 -I $SKILL/scripts/seo_probe.py page <url1> <url2> ... --out $W/pages.json
```

What `site` gives beyond the basics — use all of it, it covers the whole site, not just your sample:

- `sitemap.sample_checked` — **every** sitemap URL when there are ≤ 500 (`check_mode: full`): status, canonical, noindex, title, description presence, H1 count, word count, non-ASCII URL. `sitemap.page_stats` sums them up: base the `ratio` of HEAD-04, CNT-01, CNT-05, URL-04 on these numbers.
- `link_graph` — a crawl from the home page over real `<a href>` links. `orphans` are sitemap URLs the site never links to (RND-13, MAP-02): open a few to see what they are (old copies, a hidden shop catalog, test pages) and say so in the report. `linked_but_not_in_sitemap` → MAP-02.
- `link_graph.broken_links` / `links_to_redirects` → RND-14, with `linked_from` (up to 3 pages that carry the link): name them in the fix. `links_to_non_canonical` → HEAD-10: group by pattern (e.g. `?game=` links from the home page) — one point per pattern, not per URL; links to noindex pages are listed with `noindex: true` and are fine when deliberate. `large_html` → RND-15.
- `sitemap.page_stats` also counts `with_author`, `with_date_modified`, `with_external_links` (CNT-09), `html_over_1_2mb` (RND-15), `schema_missing_required` (SCH-06).
- `sitemap.cannibalization_candidates` → CNT-10. Pairs with `likely_template_siblings: true` share a template but name different entities (two betting systems, two cities) — usually fine; judge the rest by intent, not by words alone.
- `sitemap.i18n_parity` → I18N-12 (text length ratio, H2/H3 count, JSON-LD types, untranslated title/description per language pair). `sitemap.hreflang_target_problems` → HEAD-10 / I18N-04.
- `sitemap.jsonld_id_conflicts` → SCH-09.
- `trust.links_from_home` (about, contact, privacy, terms, editorial, responsible) and `trust.organization` (sameAs, contact data) → CNT-08. Pattern matching can miss pages with unusual names: open the footer before calling something missing.
- `robots.ai_bots` — every known AI bot with its purpose (search / training / user / token) and whether `/` is allowed → ROB-06.
- `resources` → RND-16: images, CSS and JS used by the home page and checked sitemap pages (same-origin first, `--resource-limit`), with `broken` entries and the pages that use them. A broken third-party file matters only if the page needs it to render.
- `sitemap.canonical_chains` → HEAD-05: canonicals pointing to a URL that redirects, fails, is noindex, or canonicalises further (chain or loop).
- `sitemap.schema_text_drift` → SCH-05: JSON-LD values (name, telephone, price, review count, street) not found in the page text. Open the page and confirm: a value may be shown in another language or format.
- `sitemap.page_stats` also has `without_title`, `under_20_words`, `seo_tags_after_head_break` (HEAD-11), `without_main` (CNT-11), `with_unnamed_links` (CNT-12), `status_4xx_not_404` (MAP-02).
- `indexnow` → MAP-10: the probe cannot see the key file; `cloudflare: true` means Crawler Hints may already send IndexNow (ask or check the dashboard). In project mode `grep -ri indexnow`.

`page` fetches every URL as Googlebot-mobile and as a desktop browser (`--ua both`). `ua_variants` lists differences; site builders often serve different HTML, and DevTools in the user's browser shows the desktop one. Report H1 counts and other values from the version the user will check, and mention when the two differ.

In `url+project` mode run both sets — for production and for the local build: a difference between them (e.g. noindex or a different canonical host in production via env) is a finding of its own.

Every page in `page` output also has `schema_fields` (missing required/recommended properties per type, types without a Google rich result → SCH-06/08), `eeat` (author, dates, `<time>`), `external_domains`, `trust_links`, `rdfa_types`, `html_bytes`, `html_validity` (doctype, duplicate html/head/body, `head_break` — the first element that ends `<head>` for Google — and `seo_tags_after_head_break` → HEAD-11), `semantic` (landmarks, `main_share` → CNT-11), `a11y` (links/buttons without a name, iframes without title, unlabelled fields → CNT-12), `resources`, `schema_text_drift` (SCH-05).

`flags` in the output are quick automatic hints tagged with the item ID. They are not verdicts: verify them and add your own analysis. `site.json` also has a top-level `flags` list; `pages.json` has a `summary` with duplicate titles/descriptions and hreflang reciprocity problems.

### Browser checks (Playwright)

```bash
node $SKILL/scripts/browser_checks.cjs --base <base-url> --urls /,/catalog,/product/x,/en/ --out $W/browser.json
```

The first URL in `--urls` is where navigation starts, so use a page with a menu. The script strips Accept-Language like Googlebot does. If `playwright` is not found:

```bash
npm i --prefix ~/.cache/seo-audit playwright && npx --prefix ~/.cache/seo-audit playwright install chromium
NODE_PATH=~/.cache/seo-audit/node_modules node $SKILL/scripts/browser_checks.cjs ...
```

Page elements (PGE) — rendered DOM, desktop and mobile:

```bash
NODE_PATH=~/.cache/seo-audit/node_modules node $SKILL/scripts/page_elements.cjs --base <base-url> --urls /,/catalog,/product/x --out $W/elements.json
```

For every URL it returns `mainText` (header/footer removed), `outline`, `breadcrumbs`, `faq`, `reviews`, `trust`, `nap`, `ctas` (with `aboveFold` on mobile), `facts` (prices, durations), `contentLinks`, `media`, `firstScreen`. These are signals with snippets, not verdicts: read `mainText` and the snippets, compare with `context.json`, then decide PGE-01…11. Check at least one page of every type, including pages that exist only in the sitemap.

### Lighthouse (optional)

If `npx` works, run Lighthouse (mobile, default) on the home page and one page of each main template, using Playwright's Chromium:

```bash
export CHROME_PATH="$(node -e "console.log(require('playwright').chromium.executablePath())" 2>/dev/null || NODE_PATH=~/.cache/seo-audit/node_modules node -e "console.log(require('playwright').chromium.executablePath())")"
npx -y lighthouse <url> --quiet --only-categories=performance,seo --chrome-flags="--headless=new" --output=json --output-path=$W/lh-home.json
python3 $SKILL/scripts/lighthouse_summary.py $W/lh-*.json --out $W/lighthouse.json
```

Use `metrics` for lab PERF-01 (single run; field data outranks it), `opportunities` for PERF-03 / CNT-02 / CNT-04 / PERF-02, `seo_audits_failed` as a cross-check of your own findings. Lab TBT on a throttled mobile profile is often high on JS-heavy sites: report it as a lab signal, not as a measured INP. Without Lighthouse, PERF-03 is `unchecked`.

If installing is impossible, mark the browser-only items (RND-03/04/05/10/12/17, I18N-09/11, lab PERF-01, PGE-02…11) `unchecked` and say so in the report.

Reading `browser.json`:
- `navigation.steps[].diffsVsDirectLoad` / `leftoversFromPreviousPage` — head after a click differs from a direct load or kept values from the previous page → RND-03. `back.diffs` → RND-04.
- `direct[].rawVsHydrated`, `hydrationWarnings`, `textRatioRawToHydrated` < 0.8 → RND-05; empty `rawJsonld` with non-empty `hydratedJsonld` → SCH-07.
- `direct[].hiddenContent.textNotInRawHtml` → RND-10 (make sure it is real content, not a widget or cart).
- `direct[].clickableWithoutLink` — RND-09 candidates. It is a heuristic: action buttons and sliders are fine; product cards, menu items, category tiles that navigate without `<a href>` are a fail.
- `mobile[]` → RND-12; `perf[]` → PERF-01 (lab, single run; if the LCP element has `loading="lazy"` → CNT-02).
- `i18n.switcher` / `switchClick` → I18N-11; `acceptLanguage[].redirected` → I18N-09.
- `direct[].uncaughtExceptions` → RND-17 (name the script; a third-party widget error that does not affect content is not a fail). `direct[].failedResources` → RND-16 (rendered view: includes files requested by JS, which the probe cannot see).

## 5. Analysis

Strict rules (they come from audits where the score came out too generous):

- **No Cyrillic or other non-ASCII characters in URLs.** Every such indexable URL fails URL-04 (P0). Don't call it acceptable, and don't call fixing it optional: recommend transliteration + 301.
- **H1:** several H1s on the home page or in a shared template = CNT-01 fail. Quote the count from the desktop HTML when it differs (that is what the user sees in DevTools).
- **Sitemap = what is really on the site.** A sitemap URL that no page links to, a leftover copy of a page or a hidden catalog is a MAP-02 / RND-13 problem, even with status 200 and a self-canonical.
- **Don't extrapolate from a sample.** If the full sitemap check shows a problem on most pages, it is a fail even if the pages you sampled were fine.
- **Sanity check the final number** (see "Sanity check" in `scoring.md`).

Go through every ID in `checklist.md` and decide its status: `pass`, `partial` (with `ratio`), `fail`, `na`, `unchecked`. For every non-`pass`, keep `evidence` (what exactly, on which pages, quoted value) and `fix`.

Items that need judgement:

- **CNT-05 SEO text.** From the page type and content decide whether it is a search landing page. For landing pages without meaningful unique text, recommend: what to write about for the page intent, rough length, placement, which internal links to add. Don't write the text itself unless asked — give a brief.
- **SCH-04 / SCH-05.** Recommend concrete Schema types per page type (table in the checklist) with a JSON-LD example built from the page's real data. Compare every value in existing markup with visible content: price, availability, rating, name, dates, breadcrumbs.
- **HEAD-03/04.** Length is a guideline; uniqueness and relevance matter most.
- **ROB-03 / HEAD-06.** Decide which sections are service pages from the real site structure, not only the typical list.
- **CNT-08 / CNT-09 (E-E-A-T).** Judge against the niche: a hair salon needs contacts and an about page; a gambling, health or finance site also needs a named author or team, an editorial/methodology page, sources, and the niche's policy page (responsible gambling, medical review). Missing About + Contact on a YMYL site is a P0 problem — say why in one line (Google's quality systems discount anonymous YMYL content).
- **HEAD-10.** A canonicalised parameter link (`/tool?game=x` → canonical `/tool`) is not an error by itself; it is a problem when such links are numerous, in the navigation, or the variant should have been its own landing page (then the fix is a real URL, not a different link).
- **I18N-12.** Small length differences between languages are natural (Russian/Ukrainian text is often 10–20 % shorter than German, longer than English in characters, not words). Report missing sections, missing FAQ/tables and untranslated fields, not a 10 % word gap.
- **I18N-08.** Compare `html lang`, hreflang, og:locale, `inLanguage` and the locale code in the i18n config. The config/URL code may be `ua`, but attributes must use ISO (`uk`). Flag each mismatch separately.

Severe problems carry `"severe"` in the result and cap the score (see `scoring.md`): `"no_title"` on HEAD-03 when indexable pages have no `<title>`, `"head_broken"` on HEAD-11 when canonical/robots/hreflang/description come after an element that ends `<head>`, `"empty_page"` on CNT-05 when landing pages have < 20 words. Set them only when that really happens on indexable pages.

Give every non-`pass` result a `confidence`: `confirmed` (seen in the raw HTML / response, reproducible), `likely` (strong signal, one step not verified, e.g. a pattern seen on a sample), `hypothesis` (inferred or judgement-based, e.g. possible cannibalization, an assumption about intent). A hypothesis lowers the score but never triggers a cap — so do not mark something a hypothesis just to soften the grade, and do not call a guess confirmed.

Build `results.json` in the format from `references/scoring.md` (every ID, including `na`) and compute:

```bash
python3 $SKILL/scripts/score.py $W/results.json --md
```

If `missing_ids` is not empty, go back and fill them in.

## 6. Report

Save `seo-audit-report.md` to the project root (project mode) or the current directory. Write it in the user's language, translating headings and grade names.

**Format rule: the overall score comes first, then every problem as its own short numbered point.** The reader must see the verdict in the first line and be able to scan the problems in a minute. No long prose, no repeating the same problem in several sections, no "see version N".

Report structure:

```markdown
# SEO audit: <site>

**Score: <N>/100 — <grade>**
<one line: why not higher — the cap reason or the 2–3 biggest losses>
<date> · mode: <…> · checked: <N sitemap URLs, N pages in detail>

## Problems

### 1. <short title in plain words> — P0 · <ID>[, <ID>] · <confirmed | likely | hypothesis>
- **Where:** <pages or count, e.g. "78 of 86 sitemap URLs", "/contact">
- **Problem:** <one sentence with the fact / quoted value>
- **SEO impact:** <one short clause: what happens in search — not indexed, doesn't rank for X, loses clicks, weak local pack>
- **Fix:** <one or two concrete actions: where to click / what code / what value>

### 2. …
(all problems numbered in one list, ordered by impact on organic search: P0 first, then P1, then P2; inside a priority — by how many important pages / queries it touches.
Conversion/UX-only problems go last in a short separate section "Beyond SEO", one line each.
One problem = one point; the same issue on many pages is one point with the page list/count.
Related IDs that have one fix go into one point. 3 bullet lines per point, max ~50 words.)

## Beyond SEO (conversion / UX)
- <problem> — <fix> (one line each; no SEO effect or only indirect)

## What is already fine
<one line, comma-separated>

## Score breakdown
<score.py --md output: category table, coverage, cap, partial→fail list>

## Page context
Business: <type, location, conversion>
| Page | Type | Intent | Target query | Missing elements |

## Appendix (only if useful)
- SEO text brief table · Recommended Schema JSON-LD · fix snippets longer than 2 lines

## Manual checks
- <one line each>

## Not checked
- <ID>: reason
```

Chat summary after saving — the same order, short:

```
**Score: <N>/100 — <grade>** (<why not higher>)

1. <problem> — <fix> (P0)
2. …
(top 7–10 problems by SEO impact, one line each; conversion/UX items only after them, marked "not SEO")

Report: <absolute path>
```

## 7. Fixes

Give a ready fix for every finding:
- with project code — a diff or snippet with path and line; for Nuxt see `references/fixes-nuxt.md` and match the API to the module version in the project;
- without code — exactly what to change (tag value, robots.txt line, server setting).

After the report, ask whether to apply the fixes (all, P0 only, or selected). Change code only after consent: it is the user's project, and some changes (redirects, robots, noindex) affect production indexing. After applying, rebuild, re-run the checks for the affected items and recompute the score — show "before → after".

## Limits

- Never commit, push or deploy; never change `.env` or secrets.
- Keep requests to a live site moderate: a sample, not a crawl; the scripts already wait between requests.
- Stop every process you started (preview server, static server) when done.
- What cannot be verified (field Core Web Vitals, GSC state, IP-based redirects) goes under "Manual checks" instead of being guessed.

## Manual checks to suggest (no external services in the skill)

Positions, backlinks and AI visibility need data the skill does not have. Suggest these in "Manual checks", picking the ones that fit the site:

- **Indexing:** GSC → Pages (why pages are not indexed), URL Inspection → Live test on P0 pages; `site:domain` only as a rough sanity check.
- **Positions and queries:** GSC → Performance → Queries/Pages for 3 months: queries with impressions but position 8–20 (quick wins), pages losing clicks, queries where two pages alternate (cannibalization, CNT-10). Bing Webmaster Tools for Bing/Copilot.
- **Backlinks:** GSC → Links (top linking sites, top linked pages), Bing Webmaster Tools → Backlinks (free, includes competitors). Look for links to 404 pages (restore or 301) and for spam spikes.
- **Local:** Google Business Profile — categories, NAP identical to the site (PGE-06), reviews; search the main local query from the city in a private window.
- **AI answers:** ask ChatGPT (search on), Perplexity, Gemini and Google AI Mode the 3–5 target queries from `context.json`: is the site cited, which competitors are, which page is used. Repeat after fixes; answers vary, so record date and wording.
- **Field Core Web Vitals:** PageSpeed Insights / CrUX for the origin and key templates.
