#!/usr/bin/env python3
"""Short SEO-relevant summary of Lighthouse JSON reports (PERF-01 lab, PERF-03).

Run Lighthouse first (optional dependency, mobile by default):
  CHROME_PATH="<chromium from Playwright>" npx -y lighthouse <url> --quiet --only-categories=performance,seo \
      --chrome-flags="--headless=new" --output=json --output-path=$W/lh-home.json

Then:
  python3 lighthouse_summary.py $W/lh-*.json [--out $W/lighthouse.json]
"""
import argparse
import json
import sys
from pathlib import Path

METRICS = {
    "largest-contentful-paint": "lcp_ms",
    "cumulative-layout-shift": "cls",
    "total-blocking-time": "tbt_ms",
    "first-contentful-paint": "fcp_ms",
    "speed-index": "speed_index_ms",
    "server-response-time": "ttfb_ms",
}
# opportunities worth reporting, with the item they feed
OPPORTUNITIES = {
    "render-blocking-resources": "PERF-03", "render-blocking-insight": "PERF-03",
    "unused-javascript": "PERF-03", "legacy-javascript": "PERF-03", "legacy-javascript-insight": "PERF-03",
    "uses-optimized-images": "CNT-04", "modern-image-formats": "CNT-04", "uses-responsive-images": "CNT-04",
    "image-delivery-insight": "CNT-04", "offscreen-images": "CNT-02", "lcp-lazy-loaded": "CNT-02",
    "uses-text-compression": "PERF-02", "uses-long-cache-ttl": "PERF-02", "cache-insight": "PERF-02",
    "document-latency-insight": "PERF-02", "bootup-time": "PERF-03", "mainthread-work-breakdown": "PERF-03",
    "third-parties-insight": "PERF-03", "third-party-summary": "PERF-03",
}
SEO_AUDITS = ["document-title", "meta-description", "http-status-code", "link-text", "crawlable-anchors",
              "is-crawlable", "robots-txt", "image-alt", "hreflang", "canonical", "structured-data"]


def summarize(path):
    lh = json.loads(Path(path).read_text(encoding="utf-8"))
    audits = lh.get("audits", {})
    out = {"file": str(path), "url": lh.get("finalDisplayedUrl") or lh.get("finalUrl") or lh.get("requestedUrl"),
           "form_factor": (lh.get("configSettings") or {}).get("formFactor"),
           "lighthouse": lh.get("lighthouseVersion"),
           "scores": {k: (round(v["score"] * 100) if v.get("score") is not None else None)
                      for k, v in (lh.get("categories") or {}).items()},
           "metrics": {}, "opportunities": [], "seo_audits_failed": [], "runtime_error": lh.get("runtimeError")}
    for aid, key in METRICS.items():
        a = audits.get(aid) or {}
        v = a.get("numericValue")
        if v is not None:
            out["metrics"][key] = round(v, 3) if key == "cls" else round(v)
    for aid, item in OPPORTUNITIES.items():
        a = audits.get(aid)
        if not a or a.get("score") is None or a["score"] >= 0.9:
            continue
        det = a.get("details") or {}
        raw = det.get("items")
        if det.get("type") == "list" and isinstance(raw, list):      # insights: a list of tables
            raw = next((x.get("items") for x in raw if isinstance(x, dict) and isinstance(x.get("items"), list)), [])
        if not isinstance(raw, list):
            raw = []
        items = [{k: (str(v)[:160] if isinstance(v, str) else v) for k, v in i.items()
                  if k in ("url", "wastedMs", "wastedBytes", "totalBytes", "entity", "blockingTime")}
                 for i in raw[:5] if isinstance(i, dict)]
        out["opportunities"].append({"audit": aid, "item": item, "title": a.get("title"),
                                     "display": a.get("displayValue"), "savings_ms": det.get("overallSavingsMs"),
                                     "savings_bytes": det.get("overallSavingsBytes"), "top": items})
    for aid in SEO_AUDITS:
        a = audits.get(aid)
        if a and a.get("score") == 0:
            out["seo_audits_failed"].append({"audit": aid, "title": a.get("title")})
    m = out["metrics"]
    flags = []
    if m.get("lcp_ms", 0) > 2500:
        flags.append(f"PERF-01 lab LCP {m['lcp_ms']} ms (> 2500)")
    if m.get("cls", 0) > 0.1:
        flags.append(f"PERF-01 lab CLS {m['cls']} (> 0.1)")
    if m.get("tbt_ms", 0) > 200:
        flags.append(f"PERF-03 TBT {m['tbt_ms']} ms (> 200, lab proxy for INP)")
    if any(o["audit"].startswith("render-blocking") for o in out["opportunities"]):
        flags.append("PERF-03 render-blocking resources in the critical path")
    out["flags"] = flags
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("reports", nargs="+")
    ap.add_argument("--out")
    a = ap.parse_args()
    res = []
    for p in a.reports:
        try:
            res.append(summarize(p))
        except Exception as e:  # a broken or partial report should not stop the rest
            res.append({"file": p, "error": str(e)})
    js = json.dumps({"pages": res}, ensure_ascii=False, indent=2)
    if a.out:
        Path(a.out).write_text(js, encoding="utf-8")
        print(f"saved {a.out} ({len(js)} bytes)")
    else:
        sys.stdout.write(js + "\n")


if __name__ == "__main__":
    main()
