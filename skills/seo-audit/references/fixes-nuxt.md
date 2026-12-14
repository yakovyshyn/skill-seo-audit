# Where to fix: Nuxt 3/4 (+ other frameworks briefly)

Check versions in `package.json` / the lock file before advising: module APIs change between major versions. If unsure about the syntax for the installed version, open the module docs instead of guessing.

## Contents

- Rendering and statuses
- Head and meta
- i18n
- Sitemap, robots, Schema (Nuxt SEO)
- Links, images, headers
- Trust, consistency, discovery
- Other frameworks

## Rendering and statuses

| Problem | Where to look | Fix |
|---|---|---|
| SPA without SSR (RND-01) | `nuxt.config`: `ssr: false`, `routeRules: { '/**': { ssr: false } }` | Enable SSR or prerender (`nitro.prerender.routes`, `crawlLinks: true`). `ssr: false` is acceptable only for service sections |
| Data loaded only on the client | `onMounted` + `fetch`/axios, `<ClientOnly>` around content | `useAsyncData` / `useFetch` in `setup`; `ClientOnly` only for truly client-side widgets |
| Soft-404 (RND-06) | Product/article page renders with empty data | `throw createError({ statusCode: 404, statusMessage: 'Not Found', fatal: true })` when data is missing; style it in `error.vue` |
| Redirects (RND-06, URL-01) | `routeRules`, server middleware, nginx | `routeRules: { '/old': { redirect: { to: '/new', statusCode: 301 } } }`; lowercase and trailing slash — `server/middleware/*.ts` with `sendRedirect(event, url, 301)` or at nginx/CDN level |
| noindex in production (RND-07) | `routeRules` with `robots: false`, `X-Robots-Tag` in `headers`, env-dependent `site.indexable` / `robots` settings | Make it env-dependent: index only in production; staging — basic auth or `X-Robots-Tag: noindex` |
| Hydration mismatch (RND-05) | `Date.now()`, `Math.random()`, `window`/`localStorage` in templates, different data on server and client | Move client-only code to `onMounted`, stabilise data, `useState` for shared state |

## Head and meta

- Global defaults — `nuxt.config` → `app.head` (`htmlAttrs.lang`, `charset`, `viewport`, icon `link`s, manifest, `theme-color`).
- Page meta — `useSeoMeta({ title, description, ogTitle, ogDescription, ogImage, ogUrl, ogType, twitterCard })` in the page `<script setup>`. Values come from `useAsyncData` so they exist in SSR.
- Canonical, JSON-LD — `useHead({ link: [{ rel: 'canonical', href }], script: [{ type: 'application/ld+json', innerHTML: JSON.stringify(data) }] })`.
- `useHead`/`useSeoMeta` are reactive and update the head on navigation. Leftovers from the previous page (RND-03) usually mean tags were added manually via `document.head`, in `onMounted`, or in a layout that doesn't depend on the route.
- Duplicates (HEAD-09): the same tag from `app.head`, a layout and a page without a shared `key` → set `key` or drop the default.
- Absolute URLs (canonical, og:url, og:image) are built from the site base URL: `runtimeConfig.public.siteUrl` or `site.url` (nuxt-site-config). Check it is not `localhost` in production.

## i18n (`@nuxtjs/i18n`)

- `locales: [{ code: 'ua', language: 'uk-UA', file: ... }]` — `code` can be anything (it becomes the URL prefix), but the ISO code is set separately: `language` in v9+, `iso` in v8. A wrong ISO code → wrong `lang`, hreflang and og:locale (I18N-07, I18N-08).
- `baseUrl` is required for absolute hreflang and canonical.
- SEO attributes: v8 `useLocaleHead({ addSeoAttributes: true })`, v9 `useLocaleHead()` with the `seo` option (check the version's docs); pass the result to `useHead` or to `<Html :lang>` / `<Head>` in the layout.
- Automatic redirect by browser language (I18N-09): `detectBrowserLanguage`. For SEO — `false`, or at least never redirect bots and inner pages; use a banner instead.
- Language switcher (I18N-11): `const switchLocalePath = useSwitchLocalePath()` + `<NuxtLink :to="switchLocalePath('en')">` — leads to the same page in another language. For dynamic slugs — `definePageMeta({ i18n: { paths } })` or `setI18nParams` / `useSetI18nParams` depending on version.
- `strategy`: `prefix_except_default` or `prefix` — every language has its own URL (I18N-01). `no_prefix` fails I18N-01.

## Sitemap, robots, Schema (Nuxt SEO)

Modules: `@nuxtjs/sitemap`, `@nuxtjs/robots`, `nuxt-schema-org`, `nuxt-og-image`, or the `@nuxtjs/seo` bundle; shared config `site: { url, name }`.

- Sitemap: integrates with i18n automatically (alternates, all languages). Exclusions — `exclude`, dynamic URLs — `sources` or `urls`. `lastmod` comes from real content dates (a `lastmod` field in the source), not the build date.
- robots: `robots: { disallow: ['/cabinet', '/cart', '/checkout'] }` or `routeRules: { '/cabinet/**': { robots: false } }` (gives noindex). Without the module — `public/robots.txt`.
- Schema: `useSchemaOrg([defineOrganization(...), defineWebSite(...), defineWebPage(), defineBreadcrumb(...), defineProduct(...)])`. Without the module — `useHead` with an `application/ld+json` `script`.
- llms.txt without a module — `public/llms.txt`.

## Links, images, headers

- Navigation — `<NuxtLink to>` (renders `<a href>`). Anti-pattern (RND-09): `<div @click="router.push(...)">`, `<button @click="navigateTo(...)">` for moving between pages.
- Images — `@nuxt/image`: `<NuxtImg src width height format="webp" loading="lazy" alt>`; for the LCP image — no lazy, with `preload` / `fetchpriority="high"`. Decorative — `alt="" aria-hidden="true"`.
- Security and caching headers — `routeRules: { '/**': { headers: { ... } } }`, the `nuxt-security` module, or nginx/CDN.

## Trust, consistency, discovery

- Broken links / links to redirects (RND-14) — fix the `to` of `<NuxtLink>` in the component named by `linked_from`; for slugs from a CMS/API, resolve the final slug when building the link, not via a redirect. Keep old URLs as 301 in `routeRules: { '/old': { redirect: { to: '/new', statusCode: 301 } } }`, but do not link to them.
- HTML over 2 MB (RND-15) — usually the `__NUXT__` payload: fetch only the fields the page renders (`useFetch(url, { pick: [...] })` or `transform`), paginate big lists on the server, move large static datasets to a lazy client fetch for non-SEO widgets, avoid huge inline SVG; check `.output/public/**/_payload.json` / page size after `nuxi generate`.
- Links to non-canonical variants (HEAD-10) — link to the canonical path and pass state another way (`<NuxtLink :to="{ path: '/tool', hash: '#crash' }">` or a real route `/tool/crash` if the variant deserves its own landing page). Hreflang targets: with `@nuxtjs/i18n` use `useLocaleHead()` / `useSetI18nParams()` for dynamic slugs so every alternate is the translated canonical slug.
- Trust pages (CNT-08) — add `pages/about.vue`, `pages/contact.vue`, `pages/privacy.vue`, `pages/terms.vue` (+ niche policy) for every locale, link them from the footer component; Organization with `sameAs` and `contactPoint`: `useSchemaOrg([defineOrganization({ name, url, logo, sameAs: [...], contactPoint: { email, contactType: 'customer support' } })])` (nuxt-schema-org) or `nuxt.config` → `schemaOrg.identity`.
- Authorship and dates (CNT-09) — for `@nuxt/content` pages put `author`, `datePublished`, `dateModified` into front matter and render a byline + `<time datetime>`; `defineArticle({ author: { name, url }, datePublished, dateModified })`. Generate `dateModified` from the content source (git or CMS), not the build time.
- Cannibalization (CNT-10) — merge: keep the stronger page, move unique content into it, 301 the other via `routeRules`; or re-target: change title/H1/intro of one page and link the two with descriptive anchors.
- Entity consistency (SCH-09) — define Organization/WebSite once (nuxt-schema-org `identity` in `nuxt.config`, or one composable used in `app.vue`), so every page outputs the same `@id`, name and url; remove hand-written duplicates in page components.
- Language parity (I18N-12) — compare locale files/content collections: every key and section present in each locale (`@nuxtjs/i18n` warns on missing keys with `missingWarn`); translate JSON-LD values via `t()`.
- AI bots (ROB-06) — `@nuxtjs/robots`: `robots: { groups: [{ userAgent: ['GPTBot', 'CCBot', 'Google-Extended'], disallow: ['/'] }, { userAgent: ['OAI-SearchBot', 'Claude-SearchBot', 'PerplexityBot'], allow: ['/'] }] }` — only after the business decides.
- IndexNow (MAP-10) — put the key file in `public/<key>.txt` and ping `https://api.indexnow.org/indexnow` from the deploy pipeline with the changed URLs (Nitro task or CI step), or enable Cloudflare Crawler Hints.

## Page health and markup

- Broken images/CSS/JS (RND-16) — files in `public/` are served from the root (`/img/x.webp`, not `/public/img/x.webp`); for `assets/` import them so Vite hashes the path; with `app.baseURL` or a CDN check `app.cdnURL`. After a deploy, old hashed chunks 404 for open tabs — keep the previous build's `_nuxt/` files for a while or reload on `app:chunkError` (`experimental.emitRouteChunkError: 'automatic'`).
- Uncaught JS errors (RND-17) — reproduce with `npm run build && npm run preview`; errors only in production are often `window`/`document` used during SSR (move into `onMounted` or `<ClientOnly>`) or a plugin without `.client` suffix. Third-party widgets: load with `useScript` and handle `onError`.
- Canonical chains (HEAD-05) — the canonical must be the final URL: with `nuxt-seo-utils`/`@nuxtjs/seo` set `site.url` and `site.trailingSlash` to match the redirect rules, so the canonical never points to a URL that redirects; a page canonicalising to another page must point to one that is self-canonical.
- Head broken by an element (HEAD-11) — in Nuxt it is almost always injected HTML: a `<noscript><iframe>` from GTM placed in `app.head` instead of the body (`useHead({ noscript: [{ innerHTML: ..., tagPosition: 'bodyOpen' }] })`), or a `<div>`/`<img>` in `app.html`/`nitro` plugin. In site builders: custom code added to "Head" that contains an `<img>` pixel — move it to "Body end".
- Semantic HTML (CNT-11) — `layouts/default.vue`: `<header>…</header><main><slot /></main><footer>…</footer>`; articles in `<article>`, menus in `<nav>`. One `<main>` per page.
- Accessible names (CNT-12) — icon links: `<NuxtLink to="/cart" aria-label="Cart"><Icon name="cart" aria-hidden="true" /></NuxtLink>`; logo link: `alt` on the logo image; `<iframe title="Map: salon location">`; inputs inside `<label>` or with `aria-label`.
- Markup vs visible text (SCH-05) — build JSON-LD from the same data the template renders (`useSchemaOrg([defineProduct({ name: product.name, offers: { price: product.price } })])`), never from a separate hard-coded block; for a local business take NAP from one config used by both the footer and `defineLocalBusiness`.
- Lab performance (PERF-03) — render-blocking CSS: `features.inlineStyles` (default in Nuxt 3/4 for SSR) and no global heavy CSS frameworks; long tasks: lazy hydration (`<LazyX hydrate-on-visible />` in Nuxt 3.16+), `useScript` with `trigger: 'onNuxtReady'` for analytics and chat widgets, `@nuxt/image` with `format="webp"` and `sizes`.

## Other frameworks (briefly)

- **Next.js (App Router):** `export const metadata` / `generateMetadata` (title, description, `alternates.canonical`, `alternates.languages`, `openGraph`, `robots`); `app/robots.ts`, `app/sitemap.ts`; `notFound()` for 404; `next/link` for links.
- **Vue SPA / Vite without SSR:** RND-01 fails by definition. Options: migrate to Nuxt, SSG/prerender (`vite-ssg`, prerender plugins), at minimum prerender landing pages.
- **Astro, SvelteKit, others:** find where `<head>` is built (layout component, `+layout`, `svelte:head`), where routes and redirects are configured; apply the same fix logic.
