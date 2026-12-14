#!/usr/bin/env python3
"""Compute the 0-100 SEO score from results.json and references/checklist.md.

Usage:
  python3 score.py results.json [--checklist path/to/checklist.md] [--md]

See references/scoring.md for the method.
"""
import argparse
import json
import re
import sys
from pathlib import Path

PRIORITY_WEIGHT = {"P0": 5, "P1": 3, "P2": 1}
CATEGORY_WEIGHT = {
    # weights by impact on organic search (crawling, indexing, ranking); sum = 100
    "RND": 19, "CNT": 14, "HEAD": 12, "I18N": 10, "MAP": 8, "URL": 7, "SCH": 7,
    "ROB": 6, "PGE": 6, "PERF": 6, "SOC": 2, "SEC": 2, "LLM": 1,
}
BLOCKING_IDS = {"RND-01", "RND-07"}
GRADES = [(90, "Excellent"), (75, "Good"), (50, "Fair"), (30, "Poor"), (0, "Critical")]
STATUSES = {"pass", "partial", "fail", "na", "unchecked"}
# a "partial" below this ratio means the item is broken on most pages: it is scored and capped as "fail"
PARTIAL_FAIL_BELOW = 0.5
P1_FAIL_CAP = (4, 59)  # this many failed P1 items → score at most 59
# YMYL sites (health, finance, legal, gambling, safety): trust items weigh more ("ymyl": true in results.json)
YMYL_RAISE = {"CNT-08": "P0", "CNT-09": "P1", "PGE-05": "P1"}
CONFIDENCE = {"confirmed", "likely", "hypothesis"}
# hard caps for problems that break a page outright; set "severe": "<kind>" on the failing result
SEVERE_CAPS = {
    "no_title": ("HEAD-03", 69, "indexable pages without <title>"),
    "head_broken": ("HEAD-11", 59, "SEO tags ignored after an element that ends <head>"),
    "empty_page": ("CNT-05", 49, "landing pages with almost no text (< 20 words)"),
}

CAT_RE = re.compile(r"^##\s+\d+\.\s+(.+?)\s+\(([A-Z0-9]+)\)\s*$")
ITEM_RE = re.compile(r"^-\s+\*\*([A-Z0-9]+-\d+)\*\*\s+·\s+(P[012])\s+·\s+(.*)$")


def parse_checklist(path):
    checks, cat_names, current = {}, {}, None
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        m = CAT_RE.match(line)
        if m:
            current = m.group(2)
            cat_names[current] = m.group(1)
            continue
        m = ITEM_RE.match(line)
        if m and current:
            text = m.group(3)
            checks[m.group(1)] = {
                "id": m.group(1), "priority": m.group(2), "category": current,
                "title": (text[:90] + "…") if len(text) > 90 else text,
            }
    return checks, cat_names


def grade(score):
    for threshold, name in GRADES:
        if score >= threshold:
            return name
    return GRADES[-1][1]


def compute(results_doc, checks, cat_names):
    by_id, unknown, invalid, bad_conf = {}, [], [], []
    for r in results_doc.get("results", []):
        rid = r.get("id")
        if rid not in checks:
            unknown.append(rid)
            continue
        if r.get("status") not in STATUSES:
            invalid.append(rid)
            continue
        if r.get("confidence") is not None and r["confidence"] not in CONFIDENCE:
            bad_conf.append(rid)
        by_id[rid] = r

    # effective priority: YMYL raise, then an explicit per-result override (must give a reason)
    ymyl = bool(results_doc.get("ymyl"))
    overrides = []
    prio = {cid: chk["priority"] for cid, chk in checks.items()}
    if ymyl:
        for cid, pr in YMYL_RAISE.items():
            if cid in prio and pr < prio[cid]:
                overrides.append({"id": cid, "from": prio[cid], "to": pr, "reason": "YMYL site"})
                prio[cid] = pr
    for cid, r in by_id.items():
        pr = r.get("priority")
        if pr in PRIORITY_WEIGHT and pr != prio[cid]:
            if not r.get("priority_reason"):
                invalid.append(f"{cid} (priority override without priority_reason)")
                continue
            overrides.append({"id": cid, "from": prio[cid], "to": pr, "reason": r["priority_reason"]})
            prio[cid] = pr
    missing = [cid for cid in checks if cid not in by_id]

    cats = {}
    applicable_w = checked_w = 0
    p0_fail, p0_fail_or_partial, blockers, p1_fail, demoted, hypotheses = [], [], [], [], [], []
    severe = []
    for cid, chk in checks.items():
        r = by_id.get(cid, {"status": "unchecked"})
        st = r["status"]
        if st == "partial" and float(r.get("ratio", 0.5)) < PARTIAL_FAIL_BELOW:
            st = "fail"
            demoted.append(cid)
        pr = prio[cid]
        w = PRIORITY_WEIGHT[pr]
        c = cats.setdefault(chk["category"], {"num": 0.0, "den": 0, "app": 0, "pass": 0, "partial": 0, "fail": 0, "na": 0, "unchecked": 0})
        c[st] += 1
        if st == "na":
            continue
        applicable_w += w
        c["app"] += w
        if st == "unchecked":
            continue
        checked_w += w
        pts = {"pass": 1.0, "fail": 0.0}.get(st)
        if st == "partial":
            pts = float(r.get("ratio", 0.5))
            pts = max(0.0, min(1.0, pts))
        c["num"] += w * pts
        c["den"] += w
        # a finding marked as a hypothesis lowers the score but never triggers a cap
        if r.get("confidence") == "hypothesis" and st in ("fail", "partial"):
            hypotheses.append(cid)
            continue
        sv = r.get("severe")
        if sv:
            if sv in SEVERE_CAPS and SEVERE_CAPS[sv][0] == cid and st in ("fail", "partial"):
                severe.append(sv)
            elif sv not in SEVERE_CAPS or SEVERE_CAPS[sv][0] != cid:
                invalid.append(f"{cid} (severe '{sv}' does not belong to this item)")
        if pr == "P0" and st == "fail":
            p0_fail.append(cid)
        if pr == "P1" and st == "fail":
            p1_fail.append(cid)
        if pr == "P0" and st in ("fail", "partial"):
            p0_fail_or_partial.append(cid)
        if st == "fail" and (r.get("blocking") or cid in BLOCKING_IDS):
            blockers.append(cid)
        elif r.get("blocking") and st == "partial":
            blockers.append(cid)

    # effective category weight shrinks when only part of the category could be checked,
    # so a single checked P2 item cannot carry the whole category weight
    eff = {k: CATEGORY_WEIGHT.get(k, 0) * (c["den"] / c["app"]) for k, c in cats.items() if c["den"] > 0 and c["app"]}
    total_w = sum(eff.values())
    raw = 0.0
    cat_rows = []
    for key in CATEGORY_WEIGHT:
        c = cats.get(key)
        if not c:
            continue
        score = (c["num"] / c["den"] * 100) if c["den"] else None
        if score is not None and total_w:
            raw += eff[key] * (score / 100) / total_w * 100
        cat_rows.append({
            "key": key, "name": cat_names.get(key, key), "weight": CATEGORY_WEIGHT[key],
            "score": None if score is None else round(score, 1),
            "pass": c["pass"], "partial": c["partial"], "fail": c["fail"],
            "na": c["na"], "unchecked": c["unchecked"],
        })

    cap, cap_reason = 100, None
    if p0_fail_or_partial:
        cap, cap_reason = 74, f"P0 items with problems: {', '.join(p0_fail_or_partial)}"
    if len(p1_fail) >= P1_FAIL_CAP[0] and cap > P1_FAIL_CAP[1]:
        cap, cap_reason = P1_FAIL_CAP[1], f"{len(p1_fail)} P1 items failed: {', '.join(p1_fail)}"
    for sv in severe:
        _, c, why = SEVERE_CAPS[sv]
        if c < cap:
            cap, cap_reason = c, why
    if len(p0_fail) >= 3 and cap > 49:
        cap, cap_reason = 49, f"{len(p0_fail)} P0 items failed: {', '.join(p0_fail)}"
    if blockers:
        cap, cap_reason = 29, f"indexing blocker: {', '.join(blockers)}"
    final = round(min(raw, cap))
    coverage = round(checked_w / applicable_w * 100, 1) if applicable_w else 0.0

    return {
        "site": results_doc.get("site"),
        "mode": results_doc.get("mode"),
        "score": final,
        "raw_score": round(raw, 1),
        "grade": grade(final),
        "cap": cap if cap < 100 else None,
        "cap_reason": cap_reason,
        "coverage": coverage,
        "preliminary": coverage < 70,
        "categories": cat_rows,
        "p0_failed": p0_fail,
        "p1_failed": p1_fail,
        "partial_demoted_to_fail": demoted,
        "ymyl": ymyl,
        "priority_overrides": overrides,
        "hypotheses_not_capping": hypotheses,
        "invalid_confidence_ids": bad_conf,
        "missing_ids": missing,
        "unknown_ids": unknown,
        "invalid_status_ids": invalid,
    }


def to_markdown(s):
    lines = []
    pre = " (preliminary — coverage < 70 %)" if s["preliminary"] else ""
    lines.append(f"**Score: {s['score']}/100 — {s['grade']}**{pre}")
    lines.append("")
    lines.append(f"Check coverage: {s['coverage']} %. Raw score: {s['raw_score']}.")
    if s["cap"]:
        lines.append(f"Capped at {s['cap']}: {s['cap_reason']}.")
    if s.get("priority_overrides"):
        lines.append("Priority changed: " + ", ".join(f"{o['id']} {o['from']}→{o['to']} ({o['reason']})" for o in s["priority_overrides"]) + ".")
    if s.get("hypotheses_not_capping"):
        lines.append("Hypotheses (scored, but no cap): " + ", ".join(s["hypotheses_not_capping"]) + ".")
    if s.get("partial_demoted_to_fail"):
        lines.append(f"Partial below {PARTIAL_FAIL_BELOW} counted as fail: {', '.join(s['partial_demoted_to_fail'])}.")
    lines.append("")
    lines.append("| Category | Weight | Score | ✓ | ½ | ✗ | n/a | unchecked |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for c in s["categories"]:
        sc = "—" if c["score"] is None else f"{c['score']:.0f}"
        lines.append(f"| {c['name']} ({c['key']}) | {c['weight']} | {sc} | {c['pass']} | {c['partial']} | {c['fail']} | {c['na']} | {c['unchecked']} |")
    if s["missing_ids"]:
        lines.append("")
        lines.append("Missing from results (counted as unchecked): " + ", ".join(s["missing_ids"]))
    if s.get("invalid_status_ids") or s.get("invalid_confidence_ids"):
        lines.append("")
        lines.append("Invalid entries: " + ", ".join(map(str, s.get("invalid_status_ids", []) + s.get("invalid_confidence_ids", []))))
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("results")
    ap.add_argument("--checklist", default=str(Path(__file__).resolve().parent.parent / "references" / "checklist.md"))
    ap.add_argument("--md", action="store_true", help="print a markdown summary instead of JSON")
    a = ap.parse_args()
    checks, cat_names = parse_checklist(a.checklist)
    if not checks:
        sys.exit("No checks parsed from checklist — check the line format.")
    doc = json.loads(Path(a.results).read_text(encoding="utf-8"))
    summary = compute(doc, checks, cat_names)
    if a.md:
        print(to_markdown(summary))
    else:
        print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
