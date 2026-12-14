# seo-audit — SEO audit skill for Claude Code

[Українська версія](README.uk.md)

A Claude Code skill that audits a website the way a search bot sees it and returns:

1. a **0–100 score** focused on one question — how well the site will be crawled, indexed and found in organic search;
2. a **prioritized list of problems** (P0 / P1 / P2) with evidence and a confidence level;
3. **ready-to-apply fixes** — with file and line when the project code is available (Nuxt is covered in detail), or exact settings for site builders.

It works from a live URL, from a project directory (it builds the production output and checks it), or both, plus Playwright browser checks.

## What it checks

106 items in 13 categories ([full checklist](skills/seo-audit/references/checklist.md)):

| Category | Examples |
|---|---|
| Rendering & indexability | SSR content in raw HTML, statuses, redirects, orphan pages, broken internal links, links to redirects, HTML over Googlebot's 2 MB limit, broken images/CSS/JS, JavaScript errors, client-side navigation and hydration |
| Head | `html lang`, title, description, canonical, robots, favicon, duplicates, canonical chains and loops, canonical consistency across links / sitemap / hreflang, a `<head>` broken by a stray element |
| Content | one H1, images and alt, thin pages, duplicates, trust pages (About, Contact, Privacy), authorship and freshness, keyword cannibalization, semantic HTML (`<main>`, `<article>`), links and buttons without a name |
| URL | one URL per page, lowercase, hyphens, **no Cyrillic / non-ASCII** |
| Schema.org | Organization, WebSite, types per page, values match visible content (checked automatically: name, phone, price, address), required/recommended fields, entity consistency across pages |
| robots.txt / sitemap / llms.txt | availability, blocking, sitemap = real linked pages, lastmod, AI bots split into search / training / user-triggered, IndexNow |
| Multilingual | hreflang set and reciprocity, ISO codes, x-default, no auto-redirects, language switcher, content parity between language versions |
| Performance, social, security | lab LCP/CLS, optional Lighthouse diagnostics (render-blocking, TBT, image and JS savings), compression, Open Graph, Twitter cards, security headers |
| Page elements | intent, breadcrumbs, FAQ, reviews, E-E-A-T, NAP for local businesses, CTA, contextual links, first screen |

The score is computed by a script, not guessed: item weights (P0 = 5, P1 = 3, P2 = 1), category weights, and caps so a critical problem cannot be offset by small wins. YMYL sites (health, finance, legal, gambling) get stricter trust requirements. See [scoring.md](skills/seo-audit/references/scoring.md).

## Requirements

- [Claude Code](https://claude.com/claude-code)
- Python 3.8+ (standard library only)
- Optional, for browser checks: Node.js 18+ and Playwright with Chromium (Lighthouse runs through `npx` on the same Chromium). If it is missing, Claude installs it into `~/.cache/seo-audit` on first use; without it, browser-only items are marked "unchecked".

## Installation

### Option 1 — as a plugin (recommended)

In Claude Code:

```
/plugin marketplace add yakovyshynVitalii/skill-seo-audit
/plugin install seo-audit@skill-seo-audit
```

Restart Claude Code if the skill does not appear. Update later with `/plugin marketplace update skill-seo-audit`.

### Option 2 — copy the skill

```bash
git clone https://github.com/yakovyshynVitalii/skill-seo-audit.git
mkdir -p ~/.claude/skills
cp -R skill-seo-audit/skills/seo-audit ~/.claude/skills/
```

For a single project instead of all projects, copy it into `<project>/.claude/skills/`.

### Optional: install Playwright in advance

```bash
npm i --prefix ~/.cache/seo-audit playwright
npx --prefix ~/.cache/seo-audit playwright install chromium
```

## Usage

Call it with a slash command (`/seo-audit` when copied, `/seo-audit:seo-audit` when installed as a plugin) or just ask in any language:

```
/seo-audit https://example.com
```

```
Audit the SEO of this project before release
```

```
Перевір SEO сайту https://example.com і дай рекомендації
```

```
/seo-audit ./my-nuxt-app — production is https://example.com
```

What happens:

1. Claude works out the business and the purpose of each page (home, category, service, article, contacts…) so every page is judged against what it should contain.
2. `seo_probe.py` fetches robots.txt, the sitemap (every URL up to 500), host variants, a 404 probe and llms.txt, crawls internal links from the home page, and analyses raw HTML as Googlebot-mobile and as a desktop browser.
3. Playwright checks client-side navigation, hydration, JavaScript errors, failed resources, mobile vs desktop, the language switcher, lab LCP/CLS and page elements; Lighthouse adds lab diagnostics if available.
4. Every checklist item gets a status, evidence and a fix; `score.py` computes the score.
5. The report `seo-audit-report.md` is saved to the project root (or the current directory), and a short summary appears in the chat.
6. In project mode Claude asks before applying any fix, then rebuilds and shows the score before → after.

## Example output

A shortened report for a fictional hair salon site. The real report also has a score breakdown by category, a page context table, manual checks and appendices (content briefs, JSON-LD).

```markdown
# SEO audit: example-salon.com

**Score: 74/100 — Fair**
Raw score 92, capped at 74 because two P0 items have problems: Cyrillic URLs and thin service pages.
2026-12-14 · mode: url+browser · checked: 52 sitemap URLs, 12 pages in detail

## Problems

### 1. Cyrillic URLs — P0 · URL-04 · confirmed
- **Where:** 41 of 52 sitemap URLs, e.g. `/services/стрижка`.
- **Problem:** slugs are Cyrillic, shared links turn into `%D1%81%D1%82…`.
- **SEO impact:** unreadable URLs in results and broken links when shared.
- **Fix:** transliterate (`/services/strizhka`) and 301 every old URL.

### 2. Thin service pages — P0 · CNT-05 · confirmed
- **Where:** 20 of 52 landing pages under 150 words.
- **Problem:** a name, a price and a button; no city, duration, what is included, FAQ.
- **SEO impact:** pages stay "Crawled – currently not indexed" and do not rank for "<service> Kyiv".
- **Fix:** 300–500 words per key service (brief in the appendix).

### 3. Six H1 on the home page — P1 · CNT-01 · confirmed
- **Fix:** one H1 with the main query, section titles as H2.
```

## Running the scripts on their own

The scripts are plain CLI tools and can be used without Claude:

```bash
SKILL=~/.claude/skills/seo-audit   # or skills/seo-audit in this repo

# site level: robots, sitemap, host variants, 404, link graph, trust pages, AI bots
python3 $SKILL/scripts/seo_probe.py site https://example.com --out site.json

# raw HTML of pages (Googlebot-mobile + desktop)
python3 $SKILL/scripts/seo_probe.py page https://example.com/ https://example.com/about --out pages.json

# browser checks (needs Playwright)
NODE_PATH=~/.cache/seo-audit/node_modules node $SKILL/scripts/browser_checks.cjs \
  --base https://example.com --urls /,/about --out browser.json

# score from a results file (format: references/scoring.md)
python3 $SKILL/scripts/score.py results.json --md
```

## Repository layout

```
.claude-plugin/
  plugin.json          plugin manifest
  marketplace.json     lets `/plugin marketplace add` install it from this repo
skills/seo-audit/
  SKILL.md             instructions Claude follows
  references/
    checklist.md       all 106 items with IDs and priorities (the scoring criteria)
    scoring.md         status rules, weights, caps, YMYL, confidence
    fixes-nuxt.md      where to fix each item in Nuxt (+ other frameworks briefly)
  scripts/
    seo_probe.py       raw HTML and site-level checks (Python stdlib)
    browser_checks.cjs Playwright: navigation, hydration, mobile, i18n, lab performance
    page_elements.cjs  Playwright: breadcrumbs, FAQ, reviews, NAP, CTA, links, media
    lighthouse_summary.py  optional: short summary of Lighthouse reports
    score.py           0–100 score from results.json
```

## Limits

- It samples, it does not crawl the whole site: up to 500 sitemap URLs and about 400 requests for the link graph, with a delay between requests.
- Field Core Web Vitals, Search Console data, positions, backlinks, AI-answer visibility and IP-based redirects cannot be seen from outside; the report lists them as manual checks with what to look at.
- It never commits, pushes, deploys or edits `.env`, and changes project code only after you agree.
