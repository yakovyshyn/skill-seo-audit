# Score 0–100

**What the score measures:** how well the site will be crawled, indexed and found in organic search for the queries it targets. Nothing else. Conversion, design and UX count only where they affect SEO, and with low weight. When you decide a status, ratio or the order of problems, the question is always: *how much does this change the site's visibility in search?*

Computed by `scripts/score.py`. This file explains the logic so you can describe it to the user and fill in results correctly.

## Input: results.json

```json
{
  "site": "https://example.com",
  "mode": "url+project+browser",
  "results": [
    {"id": "HEAD-03", "status": "fail", "pages": ["/", "/catalog"], "evidence": "same title on 12 pages", "fix": "useSeoMeta in pages/catalog.vue"},
    {"id": "CNT-02", "status": "partial", "ratio": 0.7, "evidence": "7 of 10 pages OK"},
    {"id": "I18N-01", "status": "na", "evidence": "single-language site"},
    {"id": "PERF-01", "status": "unchecked", "evidence": "no field data, Playwright unavailable"},
    {"id": "CNT-10", "status": "partial", "ratio": 0.8, "confidence": "hypothesis", "evidence": "/aviator and /aviator/predictor may target the same query"},
    {"id": "SCH-01", "status": "fail", "priority": "P0", "priority_reason": "knowledge-panel brand site: entity data is the main SEO asset", "evidence": "..."}
  ],
  "ymyl": false
}
```

Statuses:

| Status | When | Points |
|---|---|---|
| `pass` | Met on every checked page | 1 |
| `partial` | Partly met; `ratio` = share of pages or completeness (0–1), default 0.5. **Below 0.5 it is scored and capped as `fail`** | ratio |
| `fail` | Not met | 0 |
| `na` | Does not apply to this site (single-language → I18N) | not counted |
| `unchecked` | Could not be verified | not counted, lowers coverage |

Every ID from `checklist.md` must be in results. Missing IDs are counted as `unchecked` and listed — a sign something was forgotten.

A P0 item that fails on some pages is `partial`, not `pass`: one noindexed page in production is already a problem.

Optional fields:

| Field | Where | Effect |
|---|---|---|
| `"ymyl": true` | top level | YMYL site (health, finance, legal, gambling, safety): CNT-08 → P0, CNT-09 → P1, PGE-05 → P1 |
| `"priority"` + `"priority_reason"` | a result | changes that item's priority for this site; without a reason the override is rejected and listed as invalid. Use rarely and say why in the report |
| `"severe"` | a result | hard cap for a page-breaking problem: `"no_title"` on HEAD-03 → max 69, `"head_broken"` on HEAD-11 → max 59, `"empty_page"` on CNT-05 → max 49. Only on fail/partial, not on hypotheses; on any other item it is rejected as invalid |
| `"confidence"` | a result | `confirmed` / `likely` / `hypothesis`. A `hypothesis` fail/partial lowers the score but triggers no cap |

### How to set `ratio` honestly

- Compute it over **all** pages the problem can touch, not over the hand-picked sample: `site.json → sitemap.page_stats` and `link_graph` cover every sitemap URL. 79 of 86 pages without description is ratio 0.08 → fail, even if the 6 pages you opened by hand looked fine.
- A template problem (all product pages, all category pages) counts once per page that uses the template.
- The home page weighs more than any other page: a P0/P1 problem on the home page alone caps that item at `partial` 0.5.
- Don't give `pass` for something you did not verify on the real HTML a bot gets; use `unchecked`.

### Sanity check before reporting

A site whose platform renders well (Wix, Tilda, Shopify) scores 100 % on RND almost automatically. That is not a sign of good SEO. Before reporting, ask: would an experienced SEO specialist, looking at this site, agree with the grade? Thin service pages, orphaned catalog, missing descriptions, broken heading structure and Cyrillic URLs together are a **Poor** site, whatever RND says. If the number feels too high, look for an item scored too generously — don't hand-tune the number.

## Formula

1. Item weight: P0 = 5, P1 = 3, P2 = 1.
2. Category score = Σ(weight × points) / Σ(weight) over items with status pass/partial/fail.
3. Category weights (sum 100), by impact on organic search: RND 19, CNT 14, HEAD 12, I18N 10, MAP 8, URL 7, SCH 7, ROB 6, PGE 6, PERF 6, SOC 2, SEC 2, LLM 1. If only part of a category was checked, its weight shrinks proportionally (weight × checked item weight / applicable item weight), so one checked P2 item cannot drive the whole category. Categories with nothing checked are dropped; weights are renormalized.
4. Raw score = Σ(category weight × category score) / Σ(weights of counted categories) × 100.
5. Caps, so a critical problem cannot be offset by small wins:
   - blocker (RND-01 or RND-07 failed, or `"blocking": true` on a result — set it when the site is effectively closed to indexing: `Disallow: /` for all in production, noindex on every page, etc.) → max 29;
   - 4+ P1 items with `fail` (including partial < 0.5) → max 59;
   - 3+ P0 items with `fail` → max 49;
   - at least one P0 with `fail` or `partial` → max 74.
   - `"severe"` on a result → its cap (69 / 59 / 49, see the optional fields table).
   Priorities here are the effective ones (after `ymyl` and overrides); results with `confidence: "hypothesis"` do not count towards any cap.
6. Coverage = weight of checked items / weight of applicable items × 100. Below 70 % the score is marked preliminary.

## Scale

| Score | Grade |
|---|---|
| 90–100 | Excellent |
| 75–89 | Good |
| 50–74 | Fair |
| 30–49 | Poor |
| 0–29 | Critical |

Translate grade names into the report language.

## Run

```bash
python3 scripts/score.py results.json            # JSON summary
python3 scripts/score.py results.json --md       # markdown table for the report
```
