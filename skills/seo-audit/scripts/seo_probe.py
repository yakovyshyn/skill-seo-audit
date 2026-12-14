#!/usr/bin/env python3
"""SEO probe — raw-HTML (no JS) extraction and site-level checks. Python 3.8+, stdlib only.

Usage:
  seo_probe.py page <url-or-file> [<url-or-file> ...] [--ua both|googlebot|browser] [--out file.json]
  seo_probe.py site <base-url> [--full-limit 500] [--sample 30] [--crawl-limit 400] [--resource-limit 120] [--delay 0.3] [--out file.json]

`page` fetches each URL exactly as a crawler gets it (no JavaScript), follows redirects
manually to record the chain, and extracts head/meta/links/images/JSON-LD plus quick flags.
Local .html files (e.g. from `nuxt generate`) are accepted too.

`page` fetches every URL twice by default (--ua both): as Googlebot Smartphone and as a desktop
browser. Builders such as Wix, Tilda and some CDNs serve different HTML per user agent; the
result keeps the Googlebot version and adds `ua_variants` with the differences, and the flags
use the worse of the two (e.g. the larger H1 count).

`site` checks robots.txt, sitemap(s) — every sitemap URL when there are at most --full-limit
of them (default 500), otherwise a sample — host/slash/case variants, a 404 probe, llms.txt,
favicon.ico, the security/caching headers of the home page, and a link-graph crawl from the
home page over real <a href> links to find sitemap URLs that the site never links to (orphans).
"""
import argparse
import gzip
import json
from html import unescape as html_unescape
import random
import re
import string
import sys
import time
import zlib
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urljoin, urlparse, urlunparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

UAS = {
    "googlebot": "Mozilla/5.0 (Linux; Android 6.0.1; Nexus 5X Build/MMB29P) AppleWebKit/537.36 "
                 "(KHTML, like Gecko) Chrome/125.0.0.0 Mobile Safari/537.36 (compatible; Googlebot/2.1; "
                 "+http://www.google.com/bot.html)",
    "browser": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
               "Chrome/125.0.0.0 Safari/537.36",
}
ISO639_1 = set(
    "aa ab ae af ak am an ar as av ay az ba be bg bh bi bm bn bo br bs ca ce ch co cr cs cu cv cy da de dv dz "
    "ee el en eo es et eu fa ff fi fj fo fr fy ga gd gl gn gu gv ha he hi ho hr ht hu hy hz ia id ie ig ii ik io "
    "is it iu ja jv ka kg ki kj kk kl km kn ko kr ks ku kv kw ky la lb lg li ln lo lt lu lv mg mh mi mk ml mn mr "
    "ms mt my na nb nd ne ng nl nn no nr nv ny oc oj om or os pa pi pl ps pt qu rm rn ro ru rw sa sc sd se sg si "
    "sk sl sm sn so sq sr ss st su sv sw ta te tg th ti tk tl tn to tr ts tt tw ty ug uk ur uz ve vi vo wa wo xh "
    "yi yo za zh zu".split()
)
COMMON_WRONG = {"ua": "uk", "en-uk": "en-GB", "gr": "el", "cz": "cs", "dk": "da", "se": "sv", "jp": "ja",
                "kr": "ko", "cn": "zh", "by": "be", "kz": "kk", "ge": "ka", "rs": "sr", "si": "sl (if Slovenia)"}
REDIRECT_CODES = (301, 302, 303, 307, 308)
# purpose: training = collects data for model training; search = indexes pages to cite them in AI search answers;
# user = fetches a page when a user asks (often ignores robots.txt); token = not a crawler, only a robots.txt control token
AI_BOT_PURPOSE = {
    "GPTBot": "training", "OAI-SearchBot": "search", "ChatGPT-User": "user",
    "ClaudeBot": "training", "Claude-SearchBot": "search", "Claude-User": "user", "anthropic-ai": "training",
    "Google-Extended": "token", "Applebot-Extended": "token",
    "PerplexityBot": "search", "Perplexity-User": "user",
    "CCBot": "training", "Bytespider": "training", "meta-externalagent": "training",
}
AI_BOTS = list(AI_BOT_PURPOSE)
HEAD_ALLOWED = {"meta", "link", "title", "style", "script", "noscript", "base", "template"}
SEO_HEAD_TAGS = ("title", "description", "robots", "canonical", "hreflang", "og:")
LANDMARKS = ("main", "article", "nav", "header", "footer", "aside", "section")
GOOGLEBOT_HTML_LIMIT = 2 * 1024 * 1024  # Googlebot processes only the first 2 MB of an HTML file
TRUST_PATTERNS = {
    "about": r"about|o-nas|pro-nas|o-kompanii|team|komanda|о нас|про нас|о компании|про компанію|команда|über uns",
    "contact": r"contact|kontakt|контакт|зв.язок|связаться|обратная связь",
    "privacy": r"privacy|datenschutz|gdpr|конфиденц|конфіденц|приватн|персональн",
    "terms": r"terms|conditions|agb|impressum|imprint|legal|услови|умови|оферт|правила",
    "editorial": r"editorial|methodology|fact-check|методолог|редакц",
    "responsible": r"responsible|gambleaware|gamcare|gambling-help|ответственн|відповідальн",
}
# minimal property sets per type: "required" follows Google's rich-result docs where they exist, "recommended" what
# Google or common practice expects; a tuple means "any one of these"
SCHEMA_FIELDS = {
    "Organization": {"required": ["name", "url"], "recommended": ["logo", "sameAs", "contactPoint"]},
    "WebSite": {"required": ["name", "url"], "recommended": ["alternateName", "publisher"]},
    "BreadcrumbList": {"required": ["itemListElement"], "recommended": []},
    "ListItem": {"required": ["position"], "recommended": [("name", "item")]},
    "Article": {"required": ["headline"], "recommended": ["author", "datePublished", "dateModified", "image", "publisher"]},
    "NewsArticle": {"required": ["headline"], "recommended": ["author", "datePublished", "dateModified", "image", "publisher"]},
    "BlogPosting": {"required": ["headline"], "recommended": ["author", "datePublished", "dateModified", "image", "publisher"]},
    "Product": {"required": ["name", ("offers", "review", "aggregateRating")], "recommended": ["image", "description", "brand", "sku"]},
    "Offer": {"required": [("price", "priceSpecification"), "priceCurrency"], "recommended": ["availability", "url"]},
    "AggregateRating": {"required": ["ratingValue", ("ratingCount", "reviewCount")], "recommended": ["bestRating"]},
    "Review": {"required": ["author", "reviewRating"], "recommended": ["datePublished", "itemReviewed"]},
    "LocalBusiness": {"required": ["name", "address"], "recommended": ["telephone", "openingHoursSpecification", "geo", "url", "image", "priceRange"]},
    "Event": {"required": ["name", "startDate", "location"], "recommended": ["endDate", "eventStatus", "offers", "image", "description", "organizer"]},
    "JobPosting": {"required": ["title", "description", "datePosted", "hiringOrganization", ("jobLocation", "applicantLocationRequirements")],
                   "recommended": ["validThrough", "employmentType", "baseSalary"]},
    "VideoObject": {"required": ["name", "thumbnailUrl", "uploadDate"], "recommended": ["description", ("contentUrl", "embedUrl"), "duration"]},
    "FAQPage": {"required": ["mainEntity"], "recommended": []},
    "Question": {"required": ["name", "acceptedAnswer"], "recommended": []},
    "Dataset": {"required": ["name", "description"], "recommended": ["license", "creator", "distribution"]},
    "SoftwareApplication": {"required": ["name"], "recommended": ["offers", "applicationCategory", "operatingSystem", ("aggregateRating", "review")]},
    "WebApplication": {"required": ["name"], "recommended": ["offers", "applicationCategory", "operatingSystem", ("aggregateRating", "review")]},
    "MobileApplication": {"required": ["name"], "recommended": ["offers", "applicationCategory", "operatingSystem", ("aggregateRating", "review")]},
    "Person": {"required": ["name"], "recommended": ["url", "sameAs", "jobTitle"]},
    "ItemList": {"required": ["itemListElement"], "recommended": []},
    "Recipe": {"required": ["name", "image"], "recommended": ["author", "recipeIngredient", "recipeInstructions", "totalTime"]},
}
LOCAL_BUSINESS_TYPES = {"LocalBusiness", "HairSalon", "BeautySalon", "HealthAndBeautySalon", "DaySpa", "NailSalon",
                        "Restaurant", "CafeOrCoffeeShop", "Store", "ProfessionalService", "MedicalBusiness", "Dentist",
                        "MedicalClinic", "AutoRepair", "LegalService", "Attorney", "RealEstateAgent", "HomeAndConstructionBusiness",
                        "SportsActivityLocation", "ExerciseGym", "LodgingBusiness", "Hotel", "TravelAgency", "FinancialService"}
# types whose Google rich result is gone; the markup is still valid schema.org, so this is information, not an error
NO_RICH_RESULT_TYPES = {
    "HowTo": "Google removed HowTo rich results",
    "ClaimReview": "Google phased out the Fact check rich result",
    "SpecialAnnouncement": "Google phased out the Special announcement rich result",
    "FAQPage": "Google stopped showing FAQ rich results on 2026-05-07",
}
SECURITY_HEADERS = ["strict-transport-security", "content-security-policy", "x-content-type-options", "referrer-policy"]
DELAY = 0.3


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = build_opener(_NoRedirect)


def _decode_body(body, headers):
    enc = (headers.get("content-encoding") or "").lower()
    try:
        if enc == "gzip":
            body = gzip.decompress(body)
        elif enc == "deflate":
            body = zlib.decompress(body)
    except Exception:
        pass
    return body


def fetch(url, ua="googlebot", method="GET", max_redirects=10, extra_headers=None, follow=True):
    """Fetch, retrying once after a network error or timeout: one slow response should not become a "broken" page."""
    r = _fetch_once(url, ua, method, max_redirects, extra_headers, follow)
    if r.get("status") is None:
        time.sleep(2)
        r = _fetch_once(url, ua, method, max_redirects, extra_headers, follow)
        r["retried"] = True
    return r


def _fetch_once(url, ua="googlebot", method="GET", max_redirects=10, extra_headers=None, follow=True):
    """Fetch with manual redirects. Returns dict with status, chain, headers (lower-case), body bytes."""
    chain, current = [], url
    status, headers, body = None, {}, b""
    for _ in range(max_redirects + 1):
        hdrs = {"User-Agent": UAS.get(ua, ua), "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Encoding": "gzip, deflate"}
        hdrs.update(extra_headers or {})
        # non-ASCII (e.g. Cyrillic) paths from sitemaps/links must be percent-encoded for http.client
        req = Request(quote(current, safe=":/?#[]@!$&'()*+,;=%~"), method=method, headers=hdrs)
        try:
            resp = _OPENER.open(req, timeout=25)
            status, raw_headers = resp.status, resp.headers
            body = resp.read() if method != "HEAD" else b""
        except HTTPError as e:
            status, raw_headers = e.code, e.headers
            try:
                body = e.read() if method != "HEAD" else b""
            except Exception:
                body = b""
        except (URLError, TimeoutError, ConnectionError, OSError) as e:
            return {"url": url, "final_url": current, "status": None, "error": str(getattr(e, "reason", e)),
                    "chain": chain, "headers": {}, "body": b""}
        headers = {k.lower(): v for k, v in raw_headers.items()}
        body = _decode_body(body, headers)
        chain.append({"url": current, "status": status})
        if follow and status in REDIRECT_CODES and headers.get("location"):
            current = urljoin(current, headers["location"])
            time.sleep(DELAY)
            continue
        break
    return {"url": url, "final_url": current, "status": status, "chain": chain, "headers": headers, "body": body}


def body_text(res):
    ctype = res.get("headers", {}).get("content-type", "")
    m = re.search(r"charset=([\w-]+)", ctype, re.I)
    enc = m.group(1) if m else "utf-8"
    try:
        return res["body"].decode(enc, errors="replace")
    except LookupError:
        return res["body"].decode("utf-8", errors="replace")


class Extractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "template", "svg"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.html_lang = None
        self.titles, self._in_title, self._title_buf = [], False, []
        self.metas, self.links, self.base_href = [], [], None
        self.jsonld, self._jsonld_buf, self._in_jsonld = [], [], False
        self.headings, self._heading = [], None
        self.imgs, self.anchors, self.svgs = [], [], []
        self.text, self._skip = [], 0
        self.scripts, self.microdata_types = [], set()
        self.in_head = False
        self.head_seen_body = False
        self.onclick_elements = []
        self._anchor = None
        self.times, self.rdfa_types = [], set()
        # html validity that matters for SEO: an element that is not allowed in <head> makes Google end the head there
        self.doctype = False
        self.tag_counts = {"html": 0, "head": 0, "body": 0}
        self.head_break, self.seo_after_break = None, []
        self.ids = []
        # semantic landmarks and text inside <main>
        self.landmarks = {k: 0 for k in LANDMARKS}
        self._main_depth, self.main_text = 0, []
        # accessible names
        self._button, self.buttons = None, []
        self.iframes, self.inputs, self.label_for, self._label_depth = [], [], set(), 0

    def handle_decl(self, decl):
        if decl.lower().startswith("doctype"):
            self.doctype = True

    def _seo_tag_name(self, tag, a):
        if tag == "title":
            return "title"
        if tag == "meta":
            n = (a.get("name") or a.get("property") or "").lower()
            if n in ("description", "robots", "googlebot") or n.startswith("og:"):
                return n
        if tag == "link":
            rel = (a.get("rel") or "").lower().split()
            if "canonical" in rel:
                return "canonical"
            if "alternate" in rel and a.get("hreflang") is not None:
                return "hreflang"
        return None

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v if v is not None else "") for k, v in attrs}
        if tag in ("img", "script", "link", "source", "a") and "&" in (self.get_starttag_text() or ""):
            for k in ("src", "href"):
                if k in a:
                    raw = re.search(r"\s" + k + r"""\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", self.get_starttag_text(), re.I)
                    if raw:
                        v = next(g for g in raw.groups() if g is not None)
                        a[k] = re.sub(r"&(#\d+|#x[0-9a-f]+|[a-z]+\d*);", lambda m: html_unescape(m.group(0)), v, flags=re.I)
        if tag in self.tag_counts:
            self.tag_counts[tag] += 1
        if a.get("id"):
            self.ids.append(a["id"])
        if self.in_head and not self.head_seen_body:
            if self.head_break is None and tag not in HEAD_ALLOWED and tag != "head":
                self.head_break = f"<{tag}>"
            elif self.head_break is not None:
                n = self._seo_tag_name(tag, a)
                if n and n not in self.seo_after_break:
                    self.seo_after_break.append(n)
        if tag in self.landmarks:
            self.landmarks[tag] += 1
        if tag == "main" or a.get("role") == "main":
            self._main_depth += 1 if tag == "main" else 0
        if tag == "button":
            a["_text"] = []
            self.buttons.append(a)
            self._button = a
        elif tag == "iframe":
            self.iframes.append(a)
        elif tag == "label":
            self._label_depth += 1
            if a.get("for"):
                self.label_for.add(a["for"])
        elif tag in ("input", "select", "textarea"):
            t = (a.get("type") or "").lower()
            if t not in ("hidden", "submit", "button", "reset", "image"):
                a["_in_label"] = self._label_depth > 0
                self.inputs.append(a)
        if tag == "img" and self._anchor is not None:
            self._anchor.setdefault("_img_alt", []).append(a.get("alt", ""))
        if tag == "html":
            self.html_lang = a.get("lang")
        elif tag == "head":
            self.in_head = True
        elif tag == "body":
            self.in_head = False
            self.head_seen_body = True
        elif tag == "title" and not self._skip:
            self._in_title, self._title_buf = True, []
        elif tag == "meta":
            a["_in_head"] = self.in_head
            self.metas.append(a)
        elif tag == "link":
            a["_in_head"] = self.in_head
            self.links.append(a)
        elif tag == "base":
            self.base_href = a.get("href")
        elif tag == "script":
            t = (a.get("type") or "").lower()
            if t == "application/ld+json":
                self._in_jsonld, self._jsonld_buf = True, []
            else:
                self.scripts.append({"src": a.get("src"), "async": "async" in a, "defer": "defer" in a,
                                     "type": t, "in_head": self.in_head})
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._heading = {"level": int(tag[1]), "text": []}
        elif tag == "img":
            self.imgs.append(a)
        elif tag == "a":
            a["_text"] = []
            self.anchors.append(a)
            self._anchor = a
        elif tag == "time" and a.get("datetime"):
            self.times.append(a["datetime"])
        if tag == "svg":
            self.svgs.append(a)
        if "itemtype" in a:
            self.microdata_types.add(a["itemtype"])
        if "typeof" in a and a["typeof"].strip():
            self.rdfa_types.update(a["typeof"].split())
        if "onclick" in a and tag not in ("a", "button", "input", "label", "summary"):
            self.onclick_elements.append(f"<{tag}> onclick={a['onclick'][:60]}")
        if tag in self.SKIP:
            self._skip += 1

    def handle_endtag(self, tag):
        if tag == "title" and self._in_title:
            self._in_title = False
            self.titles.append("".join(self._title_buf).strip())
        elif tag == "script" and self._in_jsonld:
            self._in_jsonld = False
            self.jsonld.append("".join(self._jsonld_buf))
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6") and self._heading:
            self.headings.append({"level": self._heading["level"],
                                  "text": re.sub(r"\s+", " ", "".join(self._heading["text"])).strip()[:150]})
            self._heading = None
        elif tag == "head":
            self.in_head = False
        elif tag == "a" and self._anchor is not None:
            self._anchor["_text"] = re.sub(r"\s+", " ", "".join(self._anchor["_text"])).strip()[:120]
            self._anchor = None
        elif tag == "button" and self._button is not None:
            self._button["_text"] = re.sub(r"\s+", " ", "".join(self._button["_text"])).strip()[:80]
            self._button = None
        elif tag == "main" and self._main_depth:
            self._main_depth -= 1
        elif tag == "label" and self._label_depth:
            self._label_depth -= 1
        if tag in self.SKIP and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if self._in_title:
            self._title_buf.append(data)
        if self._in_jsonld:
            self._jsonld_buf.append(data)
        if self._heading is not None and not self._skip:
            self._heading["text"].append(data)
        if not self._skip and not self._in_title:
            self.text.append(data)
        if self._anchor is not None and not self._skip:
            self._anchor["_text"].append(data)
        if self._button is not None and not self._skip and isinstance(self._button.get("_text"), list):
            self._button["_text"].append(data)
        if self._main_depth and not self._skip and not self._in_title:
            self.main_text.append(data)


def norm_url(u):
    """Normalise for comparison: lower scheme/host, drop fragment, keep path/query as-is."""
    if not u:
        return u
    p = urlparse(u)
    path = unquote(p.path or "/")
    if len(path) > 1:
        path = path.rstrip("/")
    return urlunparse((p.scheme.lower(), p.netloc.lower(), path or "/", p.params, unquote(p.query), ""))


def lang_code_issue(code, allow_x_default=False):
    """Return a problem string or None for an hreflang / html lang value (BCP 47 subset used by Google)."""
    if code is None:
        return "missing"
    c = code.strip()
    if allow_x_default and c.lower() == "x-default":
        return None
    if "_" in c:
        return f"'{c}': underscore is the og:locale format; lang/hreflang need a hyphen ({c.replace('_', '-')})"
    low = c.lower()
    if low in COMMON_WRONG:
        return f"'{c}': probably meant '{COMMON_WRONG[low]}'"
    parts = c.split("-")
    if parts[0].lower() not in ISO639_1:
        return f"'{c}': '{parts[0]}' is not an ISO 639-1 language code"
    for sub in parts[1:]:
        if re.fullmatch(r"[A-Za-z]{4}", sub):  # script subtag, e.g. zh-Hant
            continue
        if sub.upper() == "UK":
            return f"'{c}': the UK region code is GB ({parts[0]}-GB)"
        if re.fullmatch(r"[A-Za-z]{2}|\d{3}", sub):
            continue
        return f"'{c}': subtag '{sub}' — region must be ISO 3166-1 alpha-2"
    return None


def og_locale_issue(v):
    if not v:
        return None
    if not re.fullmatch(r"[a-z]{2}_[A-Z]{2}", v):
        return f"og:locale '{v}' must be language_REGION (uk_UA)"
    if v.split("_")[0] not in ISO639_1:
        return f"og:locale '{v}': language is not ISO 639-1"
    return None


def jsonld_types(obj, acc):
    if isinstance(obj, dict):
        t = obj.get("@type")
        if isinstance(t, list):
            acc.extend(str(x) for x in t)
        elif t:
            acc.append(str(t))
        for v in obj.values():
            jsonld_types(v, acc)
    elif isinstance(obj, list):
        for v in obj:
            jsonld_types(v, acc)
    return acc


def jsonld_nodes(obj, acc=None):
    """Every dict with an @type inside a JSON-LD document (walks @graph and nested values)."""
    acc = [] if acc is None else acc
    if isinstance(obj, dict):
        if obj.get("@type"):
            acc.append(obj)
        for v in obj.values():
            jsonld_nodes(v, acc)
    elif isinstance(obj, list):
        for v in obj:
            jsonld_nodes(v, acc)
    return acc


def _node_types(n):
    t = n.get("@type")
    return [str(x) for x in t] if isinstance(t, list) else [str(t)]


def _has(n, field):
    if isinstance(field, tuple):
        return any(_has(n, f) for f in field)
    v = n.get(field)
    return v not in (None, "", [], {})


def schema_audit(docs):
    """Required/recommended property coverage per JSON-LD node, plus types without a Google rich result."""
    nodes, missing_req, missing_rec, no_rich = [], [], [], set()
    for d in docs:
        for n in jsonld_nodes(d):
            for t in _node_types(n):
                if t in NO_RICH_RESULT_TYPES:
                    no_rich.add(t)
                spec = SCHEMA_FIELDS.get("LocalBusiness" if t in LOCAL_BUSINESS_TYPES else t)
                if not spec:
                    continue
                req = ["|".join(f) if isinstance(f, tuple) else f for f in spec["required"] if not _has(n, f)]
                rec = ["|".join(f) if isinstance(f, tuple) else f for f in spec["recommended"] if not _has(n, f)]
                nodes.append(t)
                if req:
                    missing_req.append({"type": t, "missing": req})
                if rec:
                    missing_rec.append({"type": t, "missing": rec})
    total = len(nodes)
    return {"nodes_checked": total, "missing_required": missing_req[:20], "missing_recommended": missing_rec[:20],
            "no_rich_result_types": {t: NO_RICH_RESULT_TYPES[t] for t in sorted(no_rich)}}


def jsonld_ids(docs):
    """@id → {types, name, url} for entity-consistency checks across pages."""
    out = {}
    for d in docs:
        for n in jsonld_nodes(d):
            i = n.get("@id")
            if isinstance(i, str) and len(n) > 2:  # skip bare references {"@id": ...}
                out[i] = {"types": sorted(_node_types(n)), "name": n.get("name") if isinstance(n.get("name"), str) else None,
                          "url": n.get("url") if isinstance(n.get("url"), str) else None}
    return out


def eeat_signals(ex, docs, metas_by):
    """Authorship and freshness signals visible to a crawler in raw HTML."""
    nodes = [n for d in docs for n in jsonld_nodes(d)]
    authors = []
    for n in nodes:
        a = n.get("author")
        for x in (a if isinstance(a, list) else [a]):
            if isinstance(x, dict) and x.get("name"):
                authors.append(str(x["name"]))
            elif isinstance(x, str):
                authors.append(x)
    authors += metas_by("name", "author")
    rel_author = [an.get("href") for an in ex.anchors if "author" in (an.get("rel") or "").lower().split()]
    rel_author += [l.get("href") for l in ex.links if "author" in (l.get("rel") or "").lower().split()]
    published = [n.get("datePublished") for n in nodes if isinstance(n.get("datePublished"), str)]
    modified = [n.get("dateModified") for n in nodes if isinstance(n.get("dateModified"), str)]
    published += metas_by("property", "article:published_time")
    modified += metas_by("property", "article:modified_time")
    person = any("Person" in _node_types(n) for n in nodes)
    return {"authors": sorted(set(authors))[:5], "rel_author": [h for h in rel_author if h][:5],
            "person_schema": person, "date_published": published[:3], "date_modified": modified[:3],
            "time_tags": ex.times[:5]}


def trust_links(anchors, base):
    """Links to About / Contact / Privacy / Terms / editorial / responsible-gambling pages, by href or anchor text."""
    found = {k: [] for k in TRUST_PATTERNS}
    for an in anchors:
        href = (an.get("href") or "").strip()
        if not href or href.startswith(("#", "javascript:")):
            continue
        text = an.get("_text") if isinstance(an.get("_text"), str) else ""
        absu = urljoin(base, href)
        hay = (unquote(urlparse(absu).path) + " " + text).lower()
        for k, pat in TRUST_PATTERNS.items():
            if re.search(pat, hay, re.I) and absu not in [x["href"] for x in found[k]]:
                found[k].append({"href": absu, "text": text[:60]})
    return {k: v[:3] for k, v in found.items()}


def robots_allowed(groups, agent, path="/"):
    """Is `path` allowed for `agent` under parsed robots.txt groups (Google rules: most specific group,
    longest matching rule, Allow wins a tie)? Returns (allowed, group_agents)."""
    ag = agent.lower()
    specific = [g for g in groups if any(a.lower() == ag for a in g["agents"])]
    group = specific or [g for g in groups if "*" in g["agents"]]
    if not group:
        return True, None
    rules = []
    for g in group:
        rules += [("allow", r) for r in g["allow"]] + [("disallow", r) for r in g["disallow"]]

    def matches(rule):
        if rule == "":
            return False
        rx = re.escape(rule).replace(r"\*", ".*")
        if rx.endswith(r"\$"):
            rx = rx[:-2] + "$"
        return re.match(rx, path) is not None

    best = None
    for kind, r in rules:
        if matches(r) and (best is None or len(r) > len(best[1]) or (len(r) == len(best[1]) and kind == "allow")):
            best = (kind, r)
    return (best is None or best[0] == "allow"), group[0]["agents"]


_NUM_RE = re.compile(r"\d[\d\s\u00a0\u202f.,']*\d|\d")


def _numbers_in(text):
    """Every number the text can be read as: '2-3 7 800,00' gives 2, 3, 7, 800, 7800, ... (spaces are thousand separators or gaps)."""
    out = set()
    for m in _NUM_RE.findall(text):
        groups = re.split(r"[\s\u00a0\u202f]+", m.strip())[:8]
        for i in range(len(groups)):
            for j in range(i + 1, len(groups) + 1):
                t = re.sub(r"[.,]\d{1,2}$", "", "".join(groups[i:j]))   # drop decimals like ,00 / .50
                t = re.sub(r"[.,']", "", t)
                if t.isdigit():
                    out.add(t.lstrip("0") or "0")
    return out


def a11y_summary(ex):
    """Accessible names that also matter for search: link anchor text, buttons, iframes, form labels."""
    empty_links = []
    for an in ex.anchors:
        href = (an.get("href") or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        text = an.get("_text") if isinstance(an.get("_text"), str) else ""
        alts = [x for x in an.get("_img_alt", []) if x.strip()]
        if not text and not alts and not (an.get("aria-label") or an.get("title") or an.get("aria-labelledby")):
            empty_links.append(href[:120])
    btn = sum(1 for b in ex.buttons if not (b.get("_text") if isinstance(b.get("_text"), str) else "")
              and not (b.get("aria-label") or b.get("title") or b.get("aria-labelledby")))
    ifr = sum(1 for f in ex.iframes if not (f.get("title") or f.get("aria-label")))
    unlabeled = sum(1 for i in ex.inputs if not (i.get("_in_label") or (i.get("id") and i["id"] in ex.label_for)
                                                  or i.get("aria-label") or i.get("aria-labelledby") or i.get("title")))
    return {"links_without_name": len(empty_links), "links_without_name_samples": sorted(set(empty_links))[:8],
            "buttons_without_name": btn, "iframes_without_title": ifr, "form_fields_without_label": unlabeled}


def resource_urls(ex, base):
    """Images, scripts and stylesheets the page loads (for a status check)."""
    urls = []
    for im in ex.imgs:
        src = im.get("src") or im.get("data-src") or ""
        if src and not src.startswith("data:"):
            urls.append(("image", urljoin(base, src)))
    for sc in ex.scripts:
        if sc.get("src"):
            urls.append(("script", urljoin(base, sc["src"])))
    for l in ex.links:
        rel = (l.get("rel") or "").lower().split()
        if ("stylesheet" in rel or "preload" in rel or "icon" in rel) and l.get("href"):
            urls.append(("style" if "stylesheet" in rel else rel[0], urljoin(base, l["href"])))
    seen, out = set(), []
    for k, u in urls:
        if u not in seen and u.startswith(("http://", "https://")):
            seen.add(u)
            out.append({"type": k, "url": u})
    return out[:150]


def schema_text_drift(docs, text):
    """Values in JSON-LD that cannot be found in the visible text (SCH-05): names, phones, prices, ratings, street."""
    low = text.lower()
    digits = re.sub(r"\D", "", text)
    nums = _numbers_in(text)
    issues = []

    def num_ok(v):
        try:
            n = str(int(float(str(v).replace(",", "."))))
        except ValueError:
            return True
        return n == "0" or n in nums          # price 0 = free, often shown as a word

    for d in docs:
        for n in jsonld_nodes(d):
            types = set(_node_types(n))
            t = sorted(types)[0]
            if types & ({"Product", "Organization", "Person", "Event"} | LOCAL_BUSINESS_TYPES):
                name = n.get("name")
                if isinstance(name, str) and name.strip():
                    toks = [w for w in re.findall(r"[^\W_]{3,}", name.lower())]
                    if name.lower() not in low and (not toks or sum(w in low for w in toks) / len(toks) < 0.5):
                        issues.append({"type": t, "field": "name", "value": name[:80]})
            tel = n.get("telephone")
            if isinstance(tel, str) and len(re.sub(r"\D", "", tel)) >= 7 and re.sub(r"\D", "", tel)[-9:] not in digits:
                issues.append({"type": t, "field": "telephone", "value": tel})
            if "Offer" in types or "AggregateOffer" in types:
                for f in ("price", "lowPrice"):
                    if n.get(f) not in (None, "") and not num_ok(n[f]):
                        issues.append({"type": t, "field": f, "value": str(n[f])})
            if "AggregateRating" in types:
                for f in ("reviewCount", "ratingCount"):
                    if n.get(f) not in (None, "") and not num_ok(n[f]):
                        issues.append({"type": t, "field": f, "value": str(n[f])})
            addr = n.get("address")
            if isinstance(addr, dict) and isinstance(addr.get("streetAddress"), str):
                toks = [w for w in re.findall(r"[^\W\d_]{4,}", addr["streetAddress"].lower()) if w not in ("street", "вулиця", "улица")]
                if toks and sum(w in low for w in toks) / len(toks) < 0.5:
                    issues.append({"type": t, "field": "address.streetAddress", "value": addr["streetAddress"][:80]})
    return issues[:20]


def analyze_html(html, url):
    ex = Extractor()
    try:
        ex.feed(html)
        ex.close()
    except Exception as e:  # malformed html
        return {"parse_error": str(e)}
    base = urljoin(url, ex.base_href) if ex.base_href else url
    https_page = (urlparse(url).scheme == "https") if url else False

    def metas_by(attr, name):
        return [m.get("content", "") for m in ex.metas if (m.get(attr) or "").lower() == name]

    og, tw = {}, {}
    for m in ex.metas:
        p = (m.get("property") or m.get("name") or "").lower()
        if p.startswith("og:"):
            og.setdefault(p, []).append(m.get("content", ""))
        if p.startswith("twitter:"):
            tw.setdefault(p, []).append(m.get("content", ""))

    def link_rel(rel):
        return [l for l in ex.links if rel in (l.get("rel") or "").lower().split()]

    canon = [l.get("href", "") for l in link_rel("canonical")]
    hreflang = [{"lang": l.get("hreflang"), "href": urljoin(base, l.get("href", "")), "raw_href": l.get("href")}
                for l in link_rel("alternate") if l.get("hreflang") is not None]
    icons = [{"rel": l.get("rel"), "href": l.get("href"), "sizes": l.get("sizes"), "type": l.get("type")}
             for l in ex.links if "icon" in (l.get("rel") or "").lower()]

    # images
    imgs = ex.imgs
    img_info = {"total": len(imgs), "missing_alt": 0, "empty_alt": 0, "empty_alt_without_aria_hidden": 0,
                "without_dimensions": 0, "lazy": 0, "first_img_lazy": False, "formats": {}, "missing_alt_samples": []}
    for i, im in enumerate(imgs):
        src = im.get("src") or im.get("data-src") or ""
        ext = re.sub(r".*\.", "", urlparse(src).path.lower()) if "." in urlparse(src).path else "?"
        img_info["formats"][ext] = img_info["formats"].get(ext, 0) + 1
        if "alt" not in im:
            img_info["missing_alt"] += 1
            if len(img_info["missing_alt_samples"]) < 5:
                img_info["missing_alt_samples"].append(src[:150])
        elif im.get("alt", "").strip() == "":
            img_info["empty_alt"] += 1
            if (im.get("aria-hidden") or "").lower() != "true" and (im.get("role") or "") not in ("presentation", "none"):
                img_info["empty_alt_without_aria_hidden"] += 1
        if not (im.get("width") and im.get("height")):
            img_info["without_dimensions"] += 1
        if (im.get("loading") or "").lower() == "lazy":
            img_info["lazy"] += 1
            if i == 0:
                img_info["first_img_lazy"] = True
    svg_info = {"inline": len(ex.svgs), "aria_hidden": sum(1 for s in ex.svgs if (s.get("aria-hidden") or "").lower() == "true"),
                "with_title_or_label": sum(1 for s in ex.svgs if s.get("aria-label") or s.get("role") == "img")}

    # links
    host = urlparse(url).netloc.lower() if url else ""
    internal, external, no_href, js_href, nofollow = [], 0, 0, 0, 0
    for an in ex.anchors:
        href = an.get("href")
        if href is None or href.strip() == "":
            no_href += 1
            continue
        h = href.strip()
        if h.startswith("#"):
            no_href += 1 if h == "#" else 0
            continue
        if h.lower().startswith("javascript:"):
            js_href += 1
            continue
        if h.lower().startswith(("mailto:", "tel:")):
            continue
        absu = urljoin(base, h)
        if "nofollow" in (an.get("rel") or "").lower():
            nofollow += 1
        if urlparse(absu).netloc.lower() == host or not host:
            internal.append(absu)
        else:
            external += 1
    uniq_internal = sorted(set(norm_url(u) for u in internal))

    ext_domains = sorted({urlparse(urljoin(base, an.get("href") or "")).netloc.lower() for an in ex.anchors
                          if (an.get("href") or "").startswith(("http://", "https://", "//"))
                          and urlparse(urljoin(base, an.get("href"))).netloc.lower() not in ("", host)})

    # json-ld
    jsonld = []
    for raw in ex.jsonld:
        try:
            data = json.loads(raw)
            jsonld.append({"types": sorted(set(jsonld_types(data, []))), "data": data})
        except Exception as e:
            jsonld.append({"error": f"JSON does not parse: {e}", "raw": raw[:300]})

    text = re.sub(r"\s+", " ", " ".join(ex.text)).strip()
    words = len(re.findall(r"\w+", text))

    # mixed content
    mixed = []
    if https_page:
        for im in imgs:
            if (im.get("src") or "").startswith("http://"):
                mixed.append(im["src"])
        for s in ex.scripts:
            if (s.get("src") or "").startswith("http://"):
                mixed.append(s["src"])
        for l in ex.links:
            if "stylesheet" in (l.get("rel") or "") and (l.get("href") or "").startswith("http://"):
                mixed.append(l["href"])

    title = ex.titles[0] if ex.titles else None
    desc = metas_by("name", "description")
    robots = metas_by("name", "robots") + metas_by("name", "googlebot")
    viewport = metas_by("name", "viewport")
    charset = [m.get("charset") for m in ex.metas if m.get("charset")] or \
              [m.get("content") for m in ex.metas if (m.get("http-equiv") or "").lower() == "content-type"]
    verification = {k: bool(metas_by("name", k)) for k in ("google-site-verification", "msvalidate.01")}
    gtm = [s["src"] for s in ex.scripts if s.get("src") and ("googletagmanager" in s["src"] or "gtag" in s["src"])]

    out = {
        "html_lang": ex.html_lang,
        "title": title, "title_len": len(title) if title else 0, "title_count": len(ex.titles),
        "meta_description": desc[0] if desc else None, "description_len": len(desc[0]) if desc else 0,
        "description_count": len(desc),
        "meta_robots": robots,
        "canonical": canon, "canonical_count": len(canon),
        "hreflang": hreflang,
        "og": og, "twitter": tw,
        "charset": charset, "viewport": viewport,
        "icons": icons, "manifest": [l.get("href") for l in link_rel("manifest")],
        "theme_color": metas_by("name", "theme-color"),
        "headings": ex.headings, "h1_count": sum(1 for h in ex.headings if h["level"] == 1),
        "images": img_info, "svgs": svg_info,
        "links": {"anchors": len(ex.anchors), "without_href_or_hash": no_href, "javascript_href": js_href,
                  "internal_unique": len(uniq_internal), "external": external, "nofollow": nofollow,
                  "internal_sample": uniq_internal[:60],
                  "onclick_non_links": ex.onclick_elements[:10]},
        "jsonld": jsonld, "microdata_itemtypes": sorted(ex.microdata_types),
        "text_words": words,
        "html_bytes": len(html.encode("utf-8", errors="replace")),
        "html_validity": {
            "doctype": ex.doctype, "tag_counts": ex.tag_counts,
            "head_break": ex.head_break, "seo_tags_after_head_break": ex.seo_after_break,
            "duplicate_ids": sorted({i for i in ex.ids if ex.ids.count(i) > 1})[:15] if len(ex.ids) < 5000 else [],
        },
        "semantic": {"landmarks": ex.landmarks,
                     "main_words": len(re.findall(r"\w+", " ".join(ex.main_text))),
                     "main_share": round(len(re.findall(r"\w+", " ".join(ex.main_text))) / words, 2) if words else 0},
        "a11y": a11y_summary(ex),
        "resources": resource_urls(ex, base),
        "schema_text_drift": schema_text_drift([j["data"] for j in jsonld if "data" in j], text),
        "external_domains": ext_domains[:20],
        "rdfa_types": sorted(ex.rdfa_types),
        "schema_fields": schema_audit([j["data"] for j in jsonld if "data" in j]),
        "jsonld_ids": jsonld_ids([j["data"] for j in jsonld if "data" in j]),
        "eeat": eeat_signals(ex, [j["data"] for j in jsonld if "data" in j], metas_by),
        "trust_links": trust_links(ex.anchors, base),
        "mixed_content": mixed[:20],
        "verification_meta": verification,
        "analytics_scripts": [{"src": s["src"], "async": s["async"], "defer": s["defer"]} for s in ex.scripts
                              if s.get("src") and any(k in s["src"] for k in ("googletagmanager", "gtag", "analytics"))],
        "sync_head_scripts": sum(1 for s in ex.scripts if s["in_head"] and s.get("src") and not s["async"] and not s["defer"]
                                 and s["type"] not in ("module",)),
    }
    out["flags"] = quick_flags(out, url)
    return out


def non_ascii_url(u):
    """True if the URL path/query has non-ASCII characters, raw or percent-encoded (e.g. Cyrillic)."""
    if not u:
        return False
    pu = urlparse(u)
    tail = unquote(pu.path + ("?" + pu.query if pu.query else ""))
    return bool(re.search(r"[^\x00-\x7f]", tail))


def quick_flags(p, url):
    f = []
    if non_ascii_url(url) or non_ascii_url((p.get("canonical") or [None])[0]):
        f.append("URL-04 non-ASCII (e.g. Cyrillic) characters in URL — fail, transliterate + 301")
    li = lang_code_issue(p["html_lang"])
    if li:
        f.append(f"HEAD-01 html lang: {li}")
    if not p["charset"]:
        f.append("HEAD-02 no meta charset")
    if not p["viewport"]:
        f.append("HEAD-02 no meta viewport")
    if p["title_count"] == 0 or not p["title"]:
        f.append("HEAD-03 no title")
    elif not 30 <= p["title_len"] <= 65:
        f.append(f"HEAD-03 title length {p['title_len']} (guideline 50–60)")
    if p["title_count"] > 1:
        f.append(f"HEAD-09 duplicate title ({p['title_count']})")
    if not p["meta_description"]:
        f.append("HEAD-04 no meta description")
    elif not 70 <= p["description_len"] <= 170:
        f.append(f"HEAD-04 description length {p['description_len']} (guideline 140–160)")
    if p["description_count"] > 1:
        f.append(f"HEAD-09 duplicate description ({p['description_count']})")
    if p["canonical_count"] == 0:
        f.append("HEAD-05 no canonical")
    elif p["canonical_count"] > 1:
        f.append(f"HEAD-09 duplicate canonical ({p['canonical_count']})")
    if p["canonical"]:
        c = p["canonical"][0]
        if not c.startswith(("http://", "https://")):
            f.append(f"HEAD-05 relative canonical: {c}")
        elif url and norm_url(c) != norm_url(url):
            f.append(f"HEAD-05 canonical is not self: {c}")
        if urlparse(c).query:
            f.append(f"HEAD-05 canonical with query parameters: {c}")
    robots = " ".join(p["meta_robots"]).lower()
    if "noindex" in robots:
        f.append("HEAD-06 meta robots contains noindex")
        if p["canonical"] and url and norm_url(p["canonical"][0]) != norm_url(url):
            f.append("HEAD-06 noindex combined with canonical to another page")
    if not p["icons"]:
        f.append("HEAD-07 no link rel=icon")
    # OG / twitter
    for k in ("og:title", "og:description", "og:type", "og:url", "og:image", "og:site_name"):
        if k not in p["og"]:
            f.append(f"SOC missing {k}")
    for k, v in p["og"].items():
        if len(v) > 1 and k not in ("og:locale:alternate", "og:image", "og:image:width", "og:image:height", "og:image:alt"):
            f.append(f"SOC duplicate {k} ({len(v)})")
    if "og:url" in p["og"] and p["canonical"] and norm_url(p["og"]["og:url"][0]) != norm_url(p["canonical"][0]):
        f.append("SOC-01 og:url differs from canonical")
    for img in p["og"].get("og:image", []):
        if not img.startswith("https://"):
            f.append(f"SOC-02 og:image is not absolute https: {img[:120]}")
    if "og:image" in p["og"] and "og:image:alt" not in p["og"]:
        f.append("SOC-02 no og:image:alt")
    for loc in p["og"].get("og:locale", []) + p["og"].get("og:locale:alternate", []):
        iss = og_locale_issue(loc)
        if iss:
            f.append("SOC-03 " + iss)
    if "twitter:card" not in p["twitter"]:
        f.append("SOC-04 no twitter:card")
    # content
    if p["h1_count"] != 1:
        f.append(f"CNT-01 h1: {p['h1_count']}" + (" — fail (more than one H1)" if p["h1_count"] > 1 else " — fail (no H1)"))
    levels = [h["level"] for h in p["headings"]]
    for a, b in zip(levels, levels[1:]):
        if b > a + 1:
            f.append(f"CNT-01 skipped heading level h{a}→h{b}")
            break
    im = p["images"]
    if im["missing_alt"]:
        f.append(f"CNT-02 images without alt: {im['missing_alt']}")
    if im["without_dimensions"]:
        f.append(f"CNT-02 images without width/height: {im['without_dimensions']}")
    if im["first_img_lazy"]:
        f.append("CNT-02 first image has loading=lazy (possibly the LCP image)")
    if im["empty_alt_without_aria_hidden"]:
        f.append(f"CNT-03 alt=\"\" without aria-hidden: {im['empty_alt_without_aria_hidden']}")
    if p["svgs"]["inline"] and p["svgs"]["aria_hidden"] + p["svgs"]["with_title_or_label"] < p["svgs"]["inline"]:
        f.append(f"CNT-03 inline SVG without aria-hidden/label: {p['svgs']['inline'] - p['svgs']['aria_hidden'] - p['svgs']['with_title_or_label']}")
    legacy = sum(v for k, v in im["formats"].items() if k in ("jpg", "jpeg", "png", "gif"))
    if legacy:
        f.append(f"CNT-04 images in jpg/png/gif: {legacy}")
    if p["links"]["onclick_non_links"]:
        f.append(f"RND-09 elements with onclick instead of a link: {len(p['links']['onclick_non_links'])}")
    if p["links"]["without_href_or_hash"] or p["links"]["javascript_href"]:
        f.append(f"RND-09 <a> without href or with href='#'/javascript: {p['links']['without_href_or_hash'] + p['links']['javascript_href']}")
    # hreflang
    langs = [h["lang"] for h in p["hreflang"]]
    for h in p["hreflang"]:
        iss = lang_code_issue(h["lang"], allow_x_default=True)
        if iss:
            f.append("I18N-07 hreflang " + iss)
        if h["raw_href"] and not h["raw_href"].startswith(("http://", "https://")):
            f.append(f"I18N-04 relative hreflang href: {h['raw_href']}")
    if p["hreflang"]:
        if "x-default" not in [l.lower() for l in langs if l]:
            f.append("I18N-05 no hreflang x-default")
        if url and norm_url(url) not in [norm_url(h["href"]) for h in p["hreflang"]] and \
                not (p["canonical"] and norm_url(p["canonical"][0]) in [norm_url(h["href"]) for h in p["hreflang"]]):
            f.append("I18N-02 hreflang set has no self-reference")
        dup = {l for l in langs if langs.count(l) > 1}
        if dup:
            f.append(f"I18N-02 duplicate hreflang: {', '.join(sorted(dup))}")
    # json-ld
    for j in p["jsonld"]:
        if "error" in j:
            f.append("SCH-06 " + j["error"])
    sf = p.get("schema_fields") or {}
    for m in sf.get("missing_required", [])[:5]:
        f.append(f"SCH-06 {m['type']} without required: {', '.join(m['missing'])}")
    if sf.get("no_rich_result_types"):
        f.append("SCH-08 types without a Google rich result: " + ", ".join(sf["no_rich_result_types"]))
    if p.get("rdfa_types"):
        f.append("SCH-06 RDFa markup present: " + ", ".join(p["rdfa_types"][:5]) + " (check it does not conflict with JSON-LD)")
    hv = p.get("html_validity") or {}
    if hv.get("head_break"):
        after = hv.get("seo_tags_after_head_break") or []
        f.append(f"HEAD-11 {hv['head_break']} inside <head> ends the head for Google"
                 + (f"; ignored after it: {', '.join(after)}" if after else ""))
    for t, c in (hv.get("tag_counts") or {}).items():
        if c > 1:
            f.append(f"HEAD-11 {c} <{t}> tags")
    if hv and not hv.get("doctype"):
        f.append("HEAD-11 no <!DOCTYPE html> (quirks mode)")
    sem = p.get("semantic") or {}
    if sem and not sem["landmarks"].get("main"):
        f.append("CNT-11 no <main> landmark")
    a = p.get("a11y") or {}
    if a.get("links_without_name"):
        f.append(f"CNT-12 links without text/alt/aria-label: {a['links_without_name']}")
    if a.get("buttons_without_name") or a.get("iframes_without_title") or a.get("form_fields_without_label"):
        f.append(f"CNT-12 unnamed buttons {a.get('buttons_without_name', 0)}, iframes without title {a.get('iframes_without_title', 0)}, "
                 f"unlabelled form fields {a.get('form_fields_without_label', 0)}")
    for d in (p.get("schema_text_drift") or [])[:5]:
        f.append(f"SCH-05 {d['type']}.{d['field']} '{d['value']}' not found in the visible text")
    hb = p.get("html_bytes") or 0
    if hb > GOOGLEBOT_HTML_LIMIT:
        f.append(f"RND-15 HTML is {hb // 1024} KB — over Googlebot's 2 MB limit, the rest is not processed")
    elif hb > GOOGLEBOT_HTML_LIMIT * 0.6:
        f.append(f"RND-15 HTML is {hb // 1024} KB — close to Googlebot's 2 MB limit")
    if p["mixed_content"]:
        f.append(f"RND-11 mixed content: {len(p['mixed_content'])}")
    return f


def compare_variants(mob, desk):
    """Compare Googlebot-smartphone HTML with desktop-browser HTML of the same URL."""
    fields = {}
    for k in ("title", "meta_description", "canonical", "meta_robots", "html_lang", "h1_count", "viewport"):
        if mob.get(k) != desk.get(k):
            fields[k] = {"googlebot_mobile": mob.get(k), "desktop": desk.get(k)}
    h1m = [h["text"] for h in mob.get("headings", []) if h["level"] == 1]
    h1d = [h["text"] for h in desk.get("headings", []) if h["level"] == 1]
    if h1m != h1d:
        fields["h1_texts"] = {"only_mobile": [x for x in h1m if x not in h1d][:10],
                              "only_desktop": [x for x in h1d if x not in h1m][:10]}
    jm = sorted({t for j in mob.get("jsonld", []) for t in j.get("types", [])})
    jd = sorted({t for j in desk.get("jsonld", []) for t in j.get("types", [])})
    if jm != jd:
        fields["jsonld_types"] = {"googlebot_mobile": jm, "desktop": jd}
    wm, wd = mob.get("text_words") or 0, desk.get("text_words") or 0
    if max(wm, wd) and abs(wm - wd) / max(wm, wd) > 0.15:
        fields["text_words"] = {"googlebot_mobile": wm, "desktop": wd}
    return {"differs": bool(fields), "fields": sorted(fields), "details": fields}


def cmd_page(args):
    out = []
    for target in args.targets:
        path = Path(target)
        if path.exists() and path.is_file():
            html = path.read_text(encoding="utf-8", errors="replace")
            page_url = args.url_for_file or ""
            res = {"source": str(path), "url": page_url, "status": None, "chain": []}
            res.update(analyze_html(html, page_url))
            out.append(res)
            continue
        r = fetch(target, ua="googlebot" if args.ua == "both" else args.ua)
        entry = {"url": target, "final_url": r.get("final_url"), "status": r.get("status"), "chain": r.get("chain"),
                 "error": r.get("error"),
                 "x_robots_tag": r["headers"].get("x-robots-tag"), "content_type": r["headers"].get("content-type"),
                 "redirects": max(0, len(r.get("chain") or []) - 1)}
        if r.get("status") and r["body"]:
            entry.update(analyze_html(body_text(r), r["final_url"]))
            if entry.get("x_robots_tag") and "noindex" in entry["x_robots_tag"].lower():
                entry.setdefault("flags", []).append("HEAD-06 X-Robots-Tag: noindex")
            if entry["redirects"] > 1:
                entry.setdefault("flags", []).append(f"RND-06 redirect chain: {entry['redirects']}")
            if entry["status"] != 200:
                entry.setdefault("flags", []).append(f"RND-06 status {entry['status']}")
            if args.ua == "both":
                time.sleep(DELAY)
                rd = fetch(target, ua="browser")
                if rd.get("status") and rd["body"]:
                    desk = analyze_html(body_text(rd), rd["final_url"])
                    entry["ua_variants"] = compare_variants(entry, desk)
                    entry["h1_count_desktop"] = desk["h1_count"]
                    if entry["ua_variants"]["differs"]:
                        entry["flags"].append("RND-12 Googlebot-mobile and desktop HTML differ: "
                                              + ", ".join(entry["ua_variants"]["fields"]))
                    if desk["h1_count"] != entry["h1_count"] and desk["h1_count"] != 1:
                        entry["flags"].append(f"CNT-01 desktop HTML h1: {desk['h1_count']} (mobile: {entry['h1_count']})")
        out.append(entry)
        time.sleep(DELAY)
    # cross-page duplicates
    seen_t, seen_d = {}, {}
    for e in out:
        if e.get("title"):
            seen_t.setdefault(e["title"], []).append(e.get("final_url") or e.get("source"))
        if e.get("meta_description"):
            seen_d.setdefault(e["meta_description"], []).append(e.get("final_url") or e.get("source"))
    by_url = {norm_url(e.get("final_url") or e.get("url") or ""): e for e in out if e.get("hreflang") is not None}
    recip = []
    for u, e in by_url.items():
        for h in e.get("hreflang") or []:
            tgt = norm_url(h["href"])
            if tgt == u or tgt not in by_url:
                continue
            back = [norm_url(x["href"]) for x in by_url[tgt].get("hreflang") or []]
            if u not in back:
                recip.append(f"{u} → {tgt} ({h['lang']}), no return link")
    summary = {
        "pages": len(out),
        "hreflang_reciprocity_issues": recip,
        "duplicate_titles": {k: v for k, v in seen_t.items() if len(v) > 1},
        "duplicate_descriptions": {k[:80]: v for k, v in seen_d.items() if len(v) > 1},
    }
    emit({"summary": summary, "pages": out}, args.out)


# ---------------- site-level ----------------

def parse_robots(txt):
    groups, current, sitemaps, others = [], None, [], []
    last_was_agent = False
    for raw in txt.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        k, v = [s.strip() for s in line.split(":", 1)]
        k = k.lower()
        if k == "user-agent":
            if not last_was_agent or current is None:
                current = {"agents": [], "allow": [], "disallow": []}
                groups.append(current)
            current["agents"].append(v)
            last_was_agent = True
            continue
        last_was_agent = False
        if k == "sitemap":
            sitemaps.append(v)
        elif k in ("allow", "disallow") and current is not None:
            current[k].append(v)
        else:
            others.append(f"{k}: {v}")
    return {"groups": groups, "sitemaps": sitemaps, "other_directives": others}


SM_NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9", "xhtml": "http://www.w3.org/1999/xhtml"}


def load_sitemaps(start_urls, max_files=50, max_urls=50000):
    files, urls, errors = [], [], []
    queue, seen = list(start_urls), set()
    while queue and len(files) < max_files:
        u = queue.pop(0)
        if u in seen:
            continue
        seen.add(u)
        r = fetch(u, ua="googlebot")
        info = {"url": u, "status": r.get("status"), "final_url": r.get("final_url"),
                "content_type": r["headers"].get("content-type"), "bytes": len(r["body"])}
        files.append(info)
        if r.get("status") != 200:
            errors.append(f"{u}: status {r.get('status')} {r.get('error') or ''}".strip())
            continue
        body = r["body"]
        if u.endswith(".gz") and body[:2] == b"\x1f\x8b":
            body = gzip.decompress(body)
        try:
            root = ET.fromstring(body)
        except ET.ParseError as e:
            errors.append(f"{u}: invalid XML ({e})")
            info["valid_xml"] = False
            continue
        info["valid_xml"] = True
        tag = root.tag.split("}")[-1]
        info["type"] = tag
        if tag == "sitemapindex":
            for sm in root.findall("sm:sitemap", SM_NS):
                loc = sm.findtext("sm:loc", default="", namespaces=SM_NS).strip()
                if loc:
                    queue.append(loc)
        elif tag == "urlset":
            entries = root.findall("sm:url", SM_NS)
            info["urls"] = len(entries)
            for e in entries:
                if len(urls) >= max_urls:
                    break
                alts = [{"hreflang": x.get("hreflang"), "href": x.get("href")}
                        for x in e.findall("xhtml:link", SM_NS) if x.get("rel") == "alternate"]
                urls.append({
                    "loc": (e.findtext("sm:loc", default="", namespaces=SM_NS) or "").strip(),
                    "lastmod": e.findtext("sm:lastmod", default=None, namespaces=SM_NS),
                    "priority": e.findtext("sm:priority", default=None, namespaces=SM_NS),
                    "changefreq": e.findtext("sm:changefreq", default=None, namespaces=SM_NS),
                    "alternates": alts,
                })
        time.sleep(DELAY)
    return files, urls, errors


def url_rules(locs):
    issues = {"uppercase": [], "underscore": [], "non_ascii_or_percent": [], "too_long": [], "deep": [],
              "query": [], "relative": [], "http": []}
    for u in locs:
        p = urlparse(u)
        if not p.scheme:
            issues["relative"].append(u)
            continue
        if p.scheme == "http":
            issues["http"].append(u)
        path = p.path
        if re.search(r"[A-Z]", path):
            issues["uppercase"].append(u)
        if "_" in path:
            issues["underscore"].append(u)
        if "%" in path or re.search(r"[^\x00-\x7f]", path):
            issues["non_ascii_or_percent"].append(u)
        if len(u) > 115:
            issues["too_long"].append(u)
        if len([s for s in path.split("/") if s]) > 4:
            issues["deep"].append(u)
        if p.query:
            issues["query"].append(u)
    return {k: {"count": len(v), "samples": v[:8]} for k, v in issues.items()}


def variant_urls(base, sample_path):
    p = urlparse(base)
    host = p.netloc
    alt_host = host[4:] if host.startswith("www.") else "www." + host
    variants = {
        "http": urlunparse(("http", host, p.path or "/", "", "", "")),
        "alt_www": urlunparse((p.scheme, alt_host, p.path or "/", "", "", "")),
    }
    if sample_path and sample_path not in ("", "/"):
        sp = sample_path
        toggled = sp[:-1] if sp.endswith("/") else sp + "/"
        variants["trailing_slash_toggle"] = urlunparse((p.scheme, host, toggled, "", "", ""))
        upper = re.sub(r"[a-z]", lambda m: m.group(0).upper(), sp, count=3)
        variants["uppercase"] = urlunparse((p.scheme, host, upper, "", "", ""))
        variants["index_html"] = urlunparse((p.scheme, host, sp.rstrip("/") + "/index.html", "", "", ""))
    return variants


def crawl_links(origin, sitemap_locs, limit):
    """BFS from the home page over <a href> links in raw HTML (desktop UA, then Googlebot for the home page).
    Returns reachable pages, sitemap URLs never linked (orphans), linked pages missing from the sitemap, and link
    hygiene: links to 4xx/5xx (broken), links to redirects, links to URLs whose canonical points elsewhere."""
    host = urlparse(origin).netloc.lower()
    start = norm_url(origin + "/")
    depth = {start: 0}
    sources = {}  # target -> pages that link to it (first few)
    queue, fetched = [start], 0
    broken, redirects, non_canonical, big_html = [], [], [], []
    while queue and fetched < limit:
        u = queue.pop(0)
        uas = ("browser", "googlebot") if u == start else ("browser",)
        hrefs = set()
        for ua in uas:
            r = fetch(u, ua=ua)
            fetched += 1
            time.sleep(DELAY)
            if ua == uas[0]:
                chain = r.get("chain") or []
                st = r.get("status")
                if st is None or st >= 400:
                    broken.append({"url": u, "status": st, "error": r.get("error"), "linked_from": sources.get(u, [])})
                elif len(chain) > 1:
                    redirects.append({"url": u, "status": chain[0]["status"], "final_url": r.get("final_url"),
                                      "hops": len(chain) - 1, "linked_from": sources.get(u, [])})
            if r.get("status") != 200 or not r["body"]:
                continue
            ctype = r["headers"].get("content-type") or ""
            if "html" not in ctype:
                continue
            html = body_text(r)
            if ua == uas[0]:
                size = len(r["body"])
                if size > GOOGLEBOT_HTML_LIMIT * 0.6:
                    big_html.append({"url": u, "kb": size // 1024})
                m = re.search(r"<link\b[^>]*\brel=[\"']?canonical[^>]*>", html, re.I)
                hm = re.search(r"href=[\"']([^\"']+)", m.group(0)) if m else None
                noindex = bool(re.search(r"<meta\b[^>]*name=[\"']?(robots|googlebot)[^>]*noindex", html, re.I)) or \
                    "noindex" in (r["headers"].get("x-robots-tag") or "").lower()
                if hm and len(r.get("chain") or []) <= 1:
                    can = norm_url(urljoin(r["final_url"], hm.group(1).replace("&amp;", "&")))
                    if can != norm_url(r["final_url"]):
                        non_canonical.append({"url": u, "canonical": can, "noindex": noindex, "linked_from": sources.get(u, [])})
            # a real href attribute only (not data-*--href bindings), and not inside inert <template> blocks
            linkable = re.sub(r"<template\b.*?</template>", " ", html, flags=re.I | re.S)
            for h in re.findall(r"<a\b[^>]*?\shref\s*=\s*[\"']([^\"'#]+)", linkable, re.I):
                full = urljoin(r["final_url"], h.replace("&amp;", "&"))
                pu = urlparse(full)
                if pu.scheme not in ("http", "https") or pu.netloc.lower() != host:
                    continue
                if re.search(r"\.(png|jpe?g|gif|webp|avif|svg|pdf|zip|xml|txt|css|js|csv|json)$", pu.path, re.I):
                    continue
                hrefs.add(norm_url(full))
        for h in hrefs:
            src = sources.setdefault(h, [])
            if len(src) < 3 and u not in src:
                src.append(u)
            if h not in depth:
                depth[h] = depth[u] + 1
                queue.append(h)
    sm_norm = {norm_url(l): l for l in sitemap_locs}
    reachable = set(depth)
    orphans = [sm_norm[k] for k in sm_norm if k not in reachable]
    not_in_sitemap = sorted(k for k in reachable if k not in sm_norm and "?" not in k)
    return {
        "pages_fetched": fetched, "complete": not queue, "reachable": len(reachable),
        "max_depth": max(depth.values()) if depth else 0,
        "sitemap_urls": len(sm_norm), "orphans_count": len(orphans),
        "orphans_share": round(len(orphans) / len(sm_norm), 3) if sm_norm else 0,
        "orphans": orphans[:300], "linked_but_not_in_sitemap": not_in_sitemap[:100],
        "deep_pages": sorted((k for k, d in depth.items() if d > 3), key=lambda k: depth[k])[:50],
        "broken_links": broken[:100],
        "links_to_redirects": redirects[:100],
        "links_to_non_canonical": non_canonical[:100],
        "large_html": big_html[:50],
    }


STOP_TOKENS = set("the and for with from your you are how what why best top new free online vs или для как что это все "
                  "на по из от до при без та і й як що це про від".split())


def _tokens(text):
    return {w for w in re.findall(r"[^\W\d_]{3,}", (text or "").lower()) if w not in STOP_TOKENS}


def cannibalization(pages, threshold=0.6):
    """Pairs of indexable pages in the same language whose title + H1 share most distinctive words.
    Words used on more than 40 % of the pages of that language (brand, site-wide terms) are ignored."""
    by_lang = {}
    for p in pages:
        if p.get("status") == 200 and not p.get("noindex") and p.get("canonical_is_self") is not False:
            by_lang.setdefault((p.get("html_lang") or "?").split("-")[0].lower(), []).append(p)
    out = []
    for lang, group in by_lang.items():
        toks = {p["url"]: _tokens((p.get("title") or "") + " " + (p.get("h1") or "")) for p in group}
        df = {}
        for t in toks.values():
            for w in t:
                df[w] = df.get(w, 0) + 1
        common = {w for w, c in df.items() if len(group) >= 5 and c / len(group) > 0.4}
        urls = list(toks)
        for i in range(len(urls)):
            a = toks[urls[i]] - common
            for j in range(i + 1, len(urls)):
                b = toks[urls[j]] - common
                if len(a) < 2 or len(b) < 2:
                    continue
                sim = len(a & b) / len(a | b)
                if sim >= threshold:
                    pa = next(p for p in group if p["url"] == urls[i])
                    pb = next(p for p in group if p["url"] == urls[j])
                    only_a, only_b = sorted(a - b), sorted(b - a)
                    # same template filled with a different entity (Fibonacci vs D'Alembert): usually not cannibalization
                    sibling = bool(only_a) and bool(only_b) and len(only_a) <= 2 and len(only_b) <= 2
                    out.append({"lang": lang, "similarity": round(sim, 2), "a": urls[i], "b": urls[j],
                                "a_title": pa.get("title"), "b_title": pb.get("title"), "shared": sorted(a & b),
                                "only_a": only_a, "only_b": only_b, "likely_template_siblings": sibling})
    return sorted(out, key=lambda x: -x["similarity"])[:30]


def i18n_parity(pages, sitemap_urls):
    """Compare each page with its language alternates: text length, H2/H3 structure, JSON-LD types,
    untranslated title/description. Alternates come from the page's hreflang (or the sitemap)."""
    by_url = {norm_url(p["url"]): p for p in pages if p.get("status") == 200}
    alts_sm = {norm_url(u["loc"]): u["alternates"] for u in sitemap_urls}
    issues, pairs, seen = [], 0, set()
    for u, p in by_url.items():
        alts = p.get("hreflang") or [{"lang": a["hreflang"], "href": a["href"]} for a in alts_sm.get(u, [])]
        for a in alts:
            if not a.get("lang") or a["lang"].lower() == "x-default":
                continue
            t = norm_url(a["href"])
            if t == u or (t, u) in seen:
                continue
            seen.add((u, t))
            q = by_url.get(t)
            if not q:
                issues.append({"page": u, "alternate": t, "lang": a["lang"], "problem": "alternate not checked or not 200"})
                continue
            pairs += 1
            probs = []
            wa, wb = p.get("text_words") or 0, q.get("text_words") or 0
            if wa and wb and not 0.65 <= wb / wa <= 1.5:
                probs.append(f"text length {wa} vs {wb} words (ratio {wb / wa:.2f})")
            for lvl in ("h2_count", "h3_count"):
                if abs((p.get(lvl) or 0) - (q.get(lvl) or 0)) > 1:
                    probs.append(f"{lvl[:2].upper()} count {p.get(lvl)} vs {q.get(lvl)}")
            ja, jb = set(p.get("jsonld_types") or []), set(q.get("jsonld_types") or [])
            if ja != jb:
                probs.append(f"JSON-LD types differ: only {u}: {sorted(ja - jb)}, only {t}: {sorted(jb - ja)}")
            if p.get("title") and p.get("title") == q.get("title"):
                probs.append("same title in both languages (untranslated?)")
            if p.get("description") and p.get("description") == q.get("description"):
                probs.append("same meta description in both languages (untranslated?)")
            # same full code only: pt-PT vs pt-BR (or en-GB vs en-US) are different, correctly declared versions
            if p.get("html_lang") and q.get("html_lang") and p["html_lang"].lower() == q["html_lang"].lower():
                probs.append(f"both pages declare html lang '{p['html_lang']}'")
            if probs:
                issues.append({"page": u, "alternate": t, "lang": a["lang"], "problem": "; ".join(probs)})
    return {"pairs_compared": pairs, "issues": issues[:60]}


def id_conflicts(pages):
    """The same JSON-LD @id described differently (type or name) on different pages."""
    seen = {}
    for p in pages:
        for i, v in (p.get("jsonld_ids") or {}).items():
            seen.setdefault(i, {}).setdefault((tuple(v["types"]), v.get("name")), []).append(p["url"])
    return [{"id": i, "variants": [{"types": list(k[0]), "name": k[1], "pages": urls[:3]} for k, urls in vs.items()]}
            for i, vs in seen.items() if len(vs) > 1][:20]


def canonical_chains(checked):
    """Canonical targets that are not themselves the final word: redirect, 4xx, noindex, or point further (chain/loop)."""
    by = {norm_url(c["url"]): c for c in checked}
    out, fetched = [], 0
    for c in checked:
        can = c.get("canonical")
        if c.get("status") != 200 or not can or c.get("canonical_is_self"):
            continue
        t = by.get(norm_url(can))
        if t is None and fetched < 20:
            r = fetch(can, ua="googlebot", follow=False)
            fetched += 1
            t = {"url": can, "status": r.get("status")}
            if r.get("status") == 200 and r["body"]:
                pa = analyze_html(body_text(r), can)
                t["canonical"] = (pa.get("canonical") or [None])[0]
                t["canonical_is_self"] = bool(t["canonical"]) and norm_url(t["canonical"]) == norm_url(can)
                t["noindex"] = "noindex" in " ".join(pa.get("meta_robots") or []).lower()
            time.sleep(DELAY)
        if t is None:
            continue
        problem = None
        if t.get("status") != 200:
            problem = f"canonical target returns {t.get('status')}"
        elif t.get("noindex"):
            problem = "canonical target is noindex"
        elif t.get("canonical") and not t.get("canonical_is_self"):
            problem = "loop" if norm_url(t["canonical"]) == norm_url(c["url"]) else f"chain → {t['canonical']}"
        if problem:
            out.append({"url": c["url"], "canonical": can, "problem": problem})
    return out[:50]


def check_resources(page_resources, origin, limit):
    """Status of images, scripts and stylesheets used by the pages (HEAD, GET on 405/403)."""
    used_by = {}
    for page, res in page_resources.items():
        for r in res:
            used_by.setdefault((r["type"], r["url"]), []).append(page)
    items = sorted(used_by, key=lambda k: (not k[1].startswith(origin), -len(used_by[k])))
    broken, checked = [], 0
    for typ, u in items[:limit]:
        r = fetch(u, ua="googlebot", method="HEAD")
        if r.get("status") is None or r["status"] >= 400:
            r = fetch(u, ua="googlebot")
        checked += 1
        st = r.get("status")
        if st is None or st >= 400:
            broken.append({"type": typ, "url": u[:200], "status": st or r.get("error"), "same_origin": u.startswith(origin),
                           "used_on_pages": len(used_by[(typ, u)]), "used_on": used_by[(typ, u)][:3]})
        time.sleep(DELAY / 2)
    return {"unique": len(items), "checked": checked, "broken": broken}


def cmd_site(args):
    base = args.base.rstrip("/")
    if not re.match(r"https?://", base):
        base = "https://" + base
    origin = "{0.scheme}://{0.netloc}".format(urlparse(base))
    report = {"base": base}

    # home
    home = fetch(origin + "/", ua="googlebot")
    hh = home["headers"]
    report["home"] = {"status": home.get("status"), "final_url": home.get("final_url"), "chain": home.get("chain"),
                      "content_encoding": hh.get("content-encoding"), "cache_control": hh.get("cache-control"),
                      "x_robots_tag": hh.get("x-robots-tag"),
                      "security_headers": {h: hh.get(h) for h in SECURITY_HEADERS}}
    canonical_origin = "{0.scheme}://{0.netloc}".format(urlparse(home.get("final_url") or origin))
    report["home"]["server"] = hh.get("server")
    if home.get("status") == 200 and home["body"]:
        ha = analyze_html(body_text(home), home["final_url"])
        report["home"]["html_bytes"] = ha.get("html_bytes")
        report["trust"] = {"links_from_home": ha.get("trust_links"),
                           "external_domains_from_home": ha.get("external_domains")}
        org = [n for j in ha.get("jsonld", []) if "data" in j for n in jsonld_nodes(j["data"])
               if set(_node_types(n)) & ({"Organization"} | LOCAL_BUSINESS_TYPES)]
        report["trust"]["organization"] = [{"types": _node_types(n), "sameAs": n.get("sameAs"),
                                            "contactPoint": bool(n.get("contactPoint")), "address": bool(n.get("address")),
                                            "email_or_phone": bool(n.get("email") or n.get("telephone"))} for n in org][:3]

    # robots
    rb = fetch(canonical_origin + "/robots.txt", ua="googlebot")
    robots = {"status": rb.get("status"), "content_type": rb["headers"].get("content-type"), "final_url": rb.get("final_url")}
    flags = []
    if rb.get("status") == 200:
        txt = body_text(rb)
        parsed = parse_robots(txt)
        robots.update(parsed)
        robots["raw"] = txt[:4000]
        for g in parsed["groups"]:
            agents = [a.lower() for a in g["agents"]]
            if "*" in agents or "googlebot" in agents:
                if "/" in [d.strip() for d in g["disallow"]]:
                    flags.append(f"ROB-02 Disallow: / for {', '.join(g['agents'])} — the site is closed to crawling")
                for d in g["disallow"]:
                    if re.search(r"\.(css|js)|/_nuxt|/assets|/static|/_next|\.(png|jpe?g|webp|svg)", d, re.I):
                        flags.append(f"ROB-02 render resources blocked: Disallow: {d}")
        mentioned = [b for b in AI_BOTS if re.search(r"user-agent:\s*" + re.escape(b), txt, re.I)]
        robots["ai_bots_mentioned"] = mentioned
        robots["ai_bots"] = []
        for b, purpose in AI_BOT_PURPOSE.items():
            ok, grp = robots_allowed(parsed["groups"], b, "/")
            robots["ai_bots"].append({"bot": b, "purpose": purpose, "root_allowed": ok,
                                      "rule_from": "own group" if grp and b.lower() in [g.lower() for g in grp] else "* group"})
        blocked_search = [x["bot"] for x in robots["ai_bots"] if x["purpose"] == "search" and not x["root_allowed"]]
        if blocked_search:
            flags.append("ROB-06 AI search bots blocked (pages will not be cited in AI answers): " + ", ".join(blocked_search))
        if not parsed["sitemaps"]:
            flags.append("ROB-05 no Sitemap directive")
        for s in parsed["sitemaps"]:
            if not s.startswith(("http://", "https://")):
                flags.append(f"ROB-05 Sitemap URL is not absolute: {s}")
        if "text/plain" not in (robots["content_type"] or ""):
            flags.append(f"ROB-01 content-type {robots['content_type']}")
    else:
        flags.append(f"ROB-01 robots.txt status {rb.get('status')}")
        robots.update({"groups": [], "sitemaps": []})
    robots["flags"] = flags
    report["robots"] = robots
    time.sleep(DELAY)

    # sitemaps
    starts = robots.get("sitemaps") or []
    tried_defaults = []
    if not starts:
        for cand in ("/sitemap.xml", "/sitemap_index.xml"):
            r = fetch(canonical_origin + cand, ua="googlebot")
            tried_defaults.append({"url": canonical_origin + cand, "status": r.get("status")})
            if r.get("status") == 200:
                starts = [canonical_origin + cand]
                break
    files, urls, errors = load_sitemaps(starts) if starts else ([], [], ["sitemap not found"])
    locs = [u["loc"] for u in urls]
    lastmods = [u["lastmod"] for u in urls if u["lastmod"]]
    sm = {
        "start": starts, "tried_defaults": tried_defaults, "files": files, "errors": errors,
        "url_count": len(urls), "unique_urls": len(set(locs)),
        "with_lastmod": len(lastmods), "unique_lastmod_values": len(set(lastmods)),
        "with_priority": sum(1 for u in urls if u["priority"]), "with_changefreq": sum(1 for u in urls if u["changefreq"]),
        "with_alternates": sum(1 for u in urls if u["alternates"]),
        "hosts": sorted(set(urlparse(l).netloc for l in locs if l)),
        "alternate_langs": sorted(set(a["hreflang"] for u in urls for a in u["alternates"] if a["hreflang"])),
        "url_rules": url_rules(locs),
        "files_over_limit": [f["url"] for f in files if (f.get("urls") or 0) > 50000 or f.get("bytes", 0) > 50 * 1024 * 1024],
    }
    if lastmods and len(set(lastmods)) == 1 and len(lastmods) > 3:
        sm.setdefault("flags", []).append("MAP-04 identical lastmod on all URLs — looks like the generation date")
    # health check: every sitemap URL for small/medium sites, a sample for big ones
    rnd = random.Random(42)
    if len(locs) <= args.full_limit:
        sample = list(locs)
        sm["check_mode"] = "full"
    else:
        sample = rnd.sample(locs, min(args.sample, len(locs)))
        sm["check_mode"] = f"sample of {len(sample)}"
    checked = []
    for u in sample:
        r = fetch(u, ua="googlebot", follow=False)
        entry = {"url": u, "status": r.get("status"), "x_robots_tag": r["headers"].get("x-robots-tag")}
        if r.get("status") in REDIRECT_CODES:
            entry["location"] = r["headers"].get("location")
        if r.get("status") == 200 and r["body"]:
            pa = analyze_html(body_text(r), u)
            entry["canonical"] = (pa.get("canonical") or [None])[0]
            entry["canonical_is_self"] = bool(entry["canonical"]) and norm_url(entry["canonical"]) == norm_url(u)
            entry["noindex"] = "noindex" in " ".join(pa.get("meta_robots") or []).lower() or \
                               "noindex" in (entry["x_robots_tag"] or "").lower()
            entry["html_lang"] = pa.get("html_lang")
            entry["title"] = pa.get("title")
            entry["has_description"] = bool(pa.get("meta_description"))
            entry["h1_count"] = pa.get("h1_count")
            entry["text_words"] = pa.get("text_words")
            entry["h1"] = next((h["text"] for h in pa.get("headings", []) if h["level"] == 1), None)
            entry["h2_count"] = sum(1 for h in pa.get("headings", []) if h["level"] == 2)
            entry["h3_count"] = sum(1 for h in pa.get("headings", []) if h["level"] == 3)
            entry["description"] = pa.get("meta_description")
            entry["hreflang"] = [{"lang": h["lang"], "href": h["href"]} for h in pa.get("hreflang", [])]
            entry["jsonld_types"] = sorted({t for j in pa.get("jsonld", []) for t in j.get("types", [])})
            entry["jsonld_ids"] = pa.get("jsonld_ids")
            entry["html_bytes"] = pa.get("html_bytes")
            entry["schema_missing_required"] = pa.get("schema_fields", {}).get("missing_required")
            hv = pa.get("html_validity") or {}
            entry["head_break"] = hv.get("head_break")
            entry["seo_tags_after_head_break"] = hv.get("seo_tags_after_head_break")
            entry["has_main"] = bool((pa.get("semantic") or {}).get("landmarks", {}).get("main"))
            entry["a11y"] = pa.get("a11y")
            entry["schema_text_drift"] = pa.get("schema_text_drift")
            entry["_resources"] = pa.get("resources") or []
            ee = pa.get("eeat") or {}
            entry["eeat"] = {"author": bool(ee.get("authors") or ee.get("rel_author")),
                             "date_published": bool(ee.get("date_published")), "date_modified": bool(ee.get("date_modified")),
                             "visible_time": bool(ee.get("time_tags")), "external_domains": len(pa.get("external_domains") or [])}
        entry["non_ascii_url"] = non_ascii_url(u)
        checked.append(entry)
        time.sleep(DELAY)
    page_resources = {c["url"]: c.pop("_resources", []) for c in checked}
    sm["sample_checked"] = checked
    sm["sample_problems"] = [c for c in checked if c.get("status") != 200 or c.get("noindex") or c.get("canonical_is_self") is False]
    ok = [c for c in checked if c.get("status") == 200]
    if ok:
        sm["page_stats"] = {
            "checked_200": len(ok),
            "without_description": sum(1 for c in ok if not c.get("has_description")),
            "h1_not_one": sum(1 for c in ok if c.get("h1_count") != 1),
            "thin_under_150_words": sum(1 for c in ok if (c.get("text_words") or 0) < 150),
            "non_ascii_url": sum(1 for c in checked if c.get("non_ascii_url")),
            "with_author": sum(1 for c in ok if (c.get("eeat") or {}).get("author")),
            "with_date_modified": sum(1 for c in ok if (c.get("eeat") or {}).get("date_modified")),
            "with_external_links": sum(1 for c in ok if (c.get("eeat") or {}).get("external_domains")),
            "html_over_1_2mb": sum(1 for c in ok if (c.get("html_bytes") or 0) > GOOGLEBOT_HTML_LIMIT * 0.6),
            "schema_missing_required": sum(1 for c in ok if c.get("schema_missing_required")),
            "without_title": sum(1 for c in ok if not (c.get("title") or "").strip()),
            "under_20_words": sum(1 for c in ok if (c.get("text_words") or 0) < 20),
            "head_break": sum(1 for c in ok if c.get("head_break")),
            "seo_tags_after_head_break": sum(1 for c in ok if c.get("seo_tags_after_head_break")),
            "without_main": sum(1 for c in ok if not c.get("has_main")),
            "with_unnamed_links": sum(1 for c in ok if (c.get("a11y") or {}).get("links_without_name")),
            "schema_text_drift": sum(1 for c in ok if c.get("schema_text_drift")),
            "status_4xx_not_404": sum(1 for c in checked if c.get("status") and 400 <= c["status"] < 500 and c["status"] != 404),
        }
        sm["canonical_chains"] = canonical_chains(checked)
        sm["schema_text_drift"] = [{"url": c["url"], "issues": c["schema_text_drift"]} for c in ok if c.get("schema_text_drift")][:30]
        sm["cannibalization_candidates"] = cannibalization(checked)
        sm["i18n_parity"] = i18n_parity(checked, urls)
        sm["jsonld_id_conflicts"] = id_conflicts(ok)
        bad_alt = []
        status_by = {norm_url(c["url"]): c for c in checked}
        for u in urls:
            for a in u["alternates"]:
                c = status_by.get(norm_url(a["href"] or ""))
                if c is None:
                    bad_alt.append({"from": u["loc"], "hreflang": a["hreflang"], "href": a["href"], "problem": "not in sitemap"})
                elif c.get("status") != 200 or c.get("noindex") or c.get("canonical_is_self") is False:
                    bad_alt.append({"from": u["loc"], "hreflang": a["hreflang"], "href": a["href"],
                                    "problem": f"status {c.get('status')}, noindex {c.get('noindex')}, self-canonical {c.get('canonical_is_self')}"})
        sm["hreflang_target_problems"] = bad_alt[:50]
    report["sitemap"] = sm

    # resources (images, css, js) referenced by the home page and the checked sitemap pages
    if home.get("status") == 200 and home["body"]:
        page_resources = {home["final_url"]: ha.get("resources") or [], **page_resources}
    report["resources"] = check_resources(page_resources, canonical_origin, args.resource_limit)

    # link graph: what a crawler can reach from the home page through real <a href> links
    report["link_graph"] = crawl_links(canonical_origin, locs, args.crawl_limit)

    # host / url variants
    sample_path = urlparse(locs[0]).path if locs else urlparse(home.get("final_url") or "").path
    if sample_path in ("", "/") and len(locs) > 1:
        sample_path = next((urlparse(l).path for l in locs if urlparse(l).path not in ("", "/")), sample_path)
    variants = {}
    for name, vu in variant_urls(canonical_origin, sample_path).items():
        r = fetch(vu, ua="googlebot")
        variants[name] = {"requested": vu, "chain": r.get("chain"), "final_status": r.get("status"),
                          "final_url": r.get("final_url"), "error": r.get("error")}
        time.sleep(DELAY)
    report["host_variants"] = {"sample_path": sample_path, "variants": variants}

    # 404 probe
    rand = "seo-audit-404-" + "".join(random.choice(string.ascii_lowercase) for _ in range(8))
    nf = fetch(canonical_origin + "/" + rand, ua="googlebot")
    report["not_found_probe"] = {"url": canonical_origin + "/" + rand, "status": nf.get("status"), "chain": nf.get("chain"),
                                 "soft_404": nf.get("status") == 200}

    # misc files
    misc = {}
    for path in ("/llms.txt", "/favicon.ico"):
        r = fetch(canonical_origin + path, ua="browser")
        looks_html = r["body"][:200].lstrip().lower().startswith((b"<!doctype", b"<html"))
        misc[path] = {"status": r.get("status"), "content_type": r["headers"].get("content-type"), "bytes": len(r["body"]),
                      "present": r.get("status") == 200 and not looks_html and len(r["body"]) > 0,
                      "looks_like_html_fallback": looks_html}
        if path == "/llms.txt" and misc[path]["present"]:
            misc[path]["preview"] = body_text(r)[:1500]
        time.sleep(DELAY)
    report["files"] = misc
    report["indexnow"] = {
        "cloudflare": "cloudflare" in (report["home"].get("server") or "").lower(),
        "note": "IndexNow key files have arbitrary names, so the probe cannot detect them. Check the CMS/plugin, "
                "Cloudflare Crawler Hints, or the project code (grep -ri indexnow), or ask.",
    }

    flags = []
    if nf.get("status") == 200:
        flags.append("RND-06 a non-existent page returns 200 (soft-404)")
    for name, v in variants.items():
        if v.get("error"):
            continue
        if name == "http" and urlparse(canonical_origin).scheme == "https" and urlparse(v["final_url"] or "").scheme != "https":
            flags.append("RND-08 http version does not redirect to https")
        elif name == "alt_www" and v["final_status"] == 200 and urlparse(v["final_url"]).netloc != urlparse(canonical_origin).netloc:
            flags.append("RND-08 www/non-www variant returns 200 without a redirect")
        elif name in ("trailing_slash_toggle", "uppercase", "index_html") and v["final_status"] == 200 and \
                len(v.get("chain") or []) <= 1:
            flags.append(f"URL-01 variant '{name}' returns 200 without a redirect: {v['requested']} (check canonical)")
        if len(v.get("chain") or []) > 2:
            flags.append(f"RND-06 redirect chain for '{name}': {len(v['chain']) - 1}")
    if any(c.get("status") in REDIRECT_CODES for c in checked):
        flags.append("MAP-02 sitemap contains redirecting URLs")
    if any(c.get("status") and c["status"] >= 400 for c in checked):
        flags.append("MAP-02 sitemap contains URLs with 4xx/5xx status")
    if any(c.get("noindex") for c in checked):
        flags.append("MAP-02 sitemap contains noindex pages")
    if any(c.get("canonical_is_self") is False for c in checked):
        flags.append("MAP-02 sitemap contains non-canonical URLs (canonical missing or not self)")
    lg = report.get("link_graph") or {}
    if lg.get("orphans_count"):
        flags.append(f"RND-13 / MAP-02 {lg['orphans_count']} of {lg['sitemap_urls']} sitemap URLs "
                     f"({round(lg['orphans_share'] * 100)} %) are not linked from the site (orphans)"
                     + ("" if lg.get("complete") else " — crawl limit reached, verify"))
    if lg.get("broken_links"):
        flags.append(f"RND-14 {len(lg['broken_links'])} internal links lead to 4xx/5xx pages")
    if lg.get("links_to_redirects"):
        flags.append(f"RND-14 {len(lg['links_to_redirects'])} internal link targets redirect (link straight to the final URL)")
    nc = [x for x in lg.get("links_to_non_canonical", []) if not x["noindex"]]
    if nc:
        flags.append(f"HEAD-10 {len(nc)} linked URLs declare a canonical elsewhere (internal links should use the canonical URL)")
    if lg.get("large_html"):
        flags.append(f"RND-15 {len(lg['large_html'])} pages have HTML over 1.2 MB (Googlebot limit 2 MB)")
    if sm.get("canonical_chains"):
        flags.append(f"HEAD-05 {len(sm['canonical_chains'])} canonicals point to a URL that redirects, fails, is noindex or canonicalises elsewhere")
    rs = report.get("resources") or {}
    if rs.get("broken"):
        flags.append(f"RND-16 {len(rs['broken'])} of {rs['checked']} checked images/scripts/styles return 4xx/5xx or fail")
    ps = sm.get("page_stats") or {}
    if ps.get("status_4xx_not_404"):
        flags.append(f"MAP-02 {ps['status_4xx_not_404']} sitemap URLs return a 4xx other than 404 (403/401/410…)")
    if ps.get("seo_tags_after_head_break"):
        flags.append(f"HEAD-11 {ps['seo_tags_after_head_break']} sitemap pages have SEO tags after an element that ends <head> for Google")
    if ps.get("without_title"):
        flags.append(f"HEAD-03 {ps['without_title']} sitemap pages have no <title> (severe: no_title)")
    if ps.get("under_20_words"):
        flags.append(f"CNT-05 {ps['under_20_words']} sitemap pages have < 20 words (severe: empty_page if they are landing pages)")
    if ps.get("with_unnamed_links"):
        flags.append(f"CNT-12 {ps['with_unnamed_links']} sitemap pages have links without text, alt or aria-label (icon links)")
    if ps.get("schema_text_drift"):
        flags.append(f"SCH-05 {ps['schema_text_drift']} sitemap pages have JSON-LD values not found in the visible text")
    if sm.get("hreflang_target_problems"):
        flags.append(f"HEAD-10 / I18N-04 {len(sm['hreflang_target_problems'])} sitemap hreflang targets are not canonical 200 URLs")
    cc = [c for c in sm.get("cannibalization_candidates") or [] if not c["likely_template_siblings"]]
    if cc:
        flags.append(f"CNT-10 {len(cc)} page pairs with near-identical title+H1 — check for cannibalization")
    if (sm.get("i18n_parity") or {}).get("issues"):
        flags.append(f"I18N-12 {len(sm['i18n_parity']['issues'])} language pairs differ in content or structure")
    if sm.get("jsonld_id_conflicts"):
        flags.append(f"SCH-09 {len(sm['jsonld_id_conflicts'])} JSON-LD @id values describe different entities on different pages")
    tr = report.get("trust") or {}
    missing_trust = [k for k in ("about", "contact", "privacy") if not (tr.get("links_from_home") or {}).get(k)]
    if missing_trust:
        flags.append("CNT-08 no link from the home page to: " + ", ".join(missing_trust))
    for o in tr.get("organization") or []:
        if not o["sameAs"] or not (o["contactPoint"] or o["email_or_phone"]):
            flags.append("CNT-08 / SCH-01 Organization without sameAs or contact data")
    if lg.get("linked_but_not_in_sitemap"):
        flags.append(f"MAP-02 {len(lg['linked_but_not_in_sitemap'])} linked pages are missing from the sitemap")
    na = sm.get("url_rules", {}).get("non_ascii_or_percent", {}).get("count", 0)
    if na:
        flags.append(f"URL-04 {na} of {sm['url_count']} sitemap URLs contain non-ASCII/Cyrillic or %-encoded characters — fail")
    ps = sm.get("page_stats") or {}
    if ps:
        n = ps["checked_200"]
        if ps["without_description"] > n / 2:
            flags.append(f"HEAD-04 {ps['without_description']} of {n} sitemap pages have no meta description — fail")
        if ps["thin_under_150_words"] > n / 2:
            flags.append(f"CNT-05 {ps['thin_under_150_words']} of {n} sitemap pages have < 150 words of text")
        if ps["h1_not_one"]:
            flags.append(f"CNT-01 {ps['h1_not_one']} of {n} sitemap pages do not have exactly one H1 (Googlebot HTML)")
    if not misc["/llms.txt"]["present"]:
        flags.append("LLM-01 llms.txt missing")
    if not misc["/favicon.ico"]["present"]:
        flags.append("HEAD-07 /favicon.ico missing")
    missing_sec = [h for h, v in report["home"]["security_headers"].items() if not v]
    if missing_sec:
        flags.append("SEC-01 missing headers: " + ", ".join(missing_sec))
    if not report["home"]["content_encoding"]:
        flags.append("PERF-02 homepage served without compression (content-encoding)")
    report["flags"] = flags + robots.get("flags", []) + sm.get("flags", [])
    emit(report, args.out)


def emit(obj, out):
    data = json.dumps(obj, ensure_ascii=False, indent=2, default=str)
    if out:
        Path(out).write_text(data, encoding="utf-8")
        print(f"saved {out} ({len(data)} bytes)")
    else:
        print(data)


def main():
    global DELAY
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("page", help="analyse raw HTML of URLs or local files")
    p.add_argument("targets", nargs="+")
    p.add_argument("--ua", default="both", help="both (default: Googlebot mobile + desktop, compared) | googlebot | browser | custom UA string")
    p.add_argument("--url-for-file", help="URL to assume when analysing a local file (for canonical/self checks)")
    p.add_argument("--delay", type=float, default=0.3)
    p.add_argument("--out")
    s = sub.add_parser("site", help="robots, sitemap, host variants, 404, llms.txt, headers")
    s.add_argument("base")
    s.add_argument("--sample", type=int, default=30, help="sitemap URLs to health-check when the sitemap is larger than --full-limit")
    s.add_argument("--full-limit", type=int, default=500, help="check every sitemap URL when there are at most this many")
    s.add_argument("--crawl-limit", type=int, default=400, help="max requests for the link-graph crawl from the home page")
    s.add_argument("--resource-limit", type=int, default=120, help="max images/scripts/styles to status-check (same-origin first)")
    s.add_argument("--delay", type=float, default=0.3)
    s.add_argument("--out")
    args = ap.parse_args()
    DELAY = args.delay
    if args.cmd == "page":
        cmd_page(args)
    else:
        cmd_site(args)


if __name__ == "__main__":
    main()
