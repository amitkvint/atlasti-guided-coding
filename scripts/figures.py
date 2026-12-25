#!/usr/bin/env python3
"""The fixed session figures, from the session log.

Usage:
  figures.py LOG.jsonl                       figures for one document
  figures.py --pool LOG1.jsonl LOG2.jsonl …  one row per document plus a total,
                                             as a Markdown table (for a methods note)

The figures are the same every time so sessions can be compared and reported:
items presented, quotations written, code applications, codes used, NEW codes
proposed / created / declined, uncoded anchors, skip recommendations and the skip
ratio, confidence labels of items presented and accepted, how often the
researcher changed or overruled a recommendation, contrary-reading results, and
process lapses.

What is counted (changed in 1.4.0, after two sessions in which the totals had to
be worked out by hand):
- An item is a decision put to the researcher. Context lines (session_log.py
  context) and amend lines are not items.
- A quotation is counted once, however many log lines mention it, and its code
  applications are those of its latest line.
- Logs written before 1.4.0 marked context as a skip row whose note starts with
  CONTEXT; those rows are recognised and left out of the item counts.
"""
import argparse
import json
import os
from collections import Counter

LABELS = ("strong", "arguable", "stretch")


def read_log(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


# is_context and state are the same as in session_log.py; each script runs on its own.
def is_context(r):
    """A context stretch: its own kind, or (logs written before 1.4.0) a skip row
    whose note starts with CONTEXT."""
    if r["kind"] == "context":
        return True
    return (r["kind"] == "item" and r.get("rec") == "skip" and r.get("decision") == "skip"
            and not r.get("qid") and (r.get("note") or "").lstrip().upper().startswith("CONTEXT"))


def state(rows):
    """Replay the log in order. Returns (items, context, quotes): the decisions put
    to the researcher, the context stretches, and the present state of every
    quotation the log knows, keyed by quotation ID. A quotation that appears on
    several lines (a code added by a later item, an amend line, a note) is one
    quotation, with the codes of its latest line."""
    items, context, quotes = [], [], {}
    for r in rows:
        if is_context(r):
            context.append(r)
        elif r["kind"] == "item":
            items.append(r)
            qid = r.get("qid")
            if not qid:
                continue
            if r["rec"] == "annotate":
                if qid in quotes:
                    quotes[qid]["comment"] = quotes[qid]["comment"] or bool(r.get("comment"))
                else:  # a note on a quotation that existed before this log: not ours
                    quotes[qid] = {"foreign": True, "codes": [], "start": None, "end": None,
                                   "comment": bool(r.get("comment")), "item": r.get("item")}
            elif qid in quotes and not quotes[qid]["foreign"]:
                q = quotes[qid]  # a later item on the same quotation, e.g. a code added
                q["codes"] = list(r.get("final_codes", []))
                q["comment"] = q["comment"] or bool(r.get("comment"))
            else:
                quotes[qid] = {"foreign": False, "codes": list(r.get("final_codes", [])),
                               "start": r.get("start"), "end": r.get("end"),
                               "comment": bool(r.get("comment")), "item": r.get("item")}
        elif r["kind"] == "amend":
            old = r.get("replaces_qid")
            q = dict(quotes.pop(old)) if old and old in quotes else dict(quotes.get(r["qid"], {
                "foreign": False, "codes": [], "start": None, "end": None,
                "comment": False, "item": None}))
            if r.get("final_codes") is not None:
                q["codes"] = list(r["final_codes"])
            if r.get("start") is not None:
                q["start"], q["end"] = r["start"], r["end"]
            q["comment"] = q["comment"] or bool(r.get("comment"))
            quotes[r["qid"]] = q
    return items, context, quotes


def figures(rows):
    items, context, quotes = state(rows)
    main = [r for r in items if r.get("pass") == "main"]
    contrary = [r for r in items if r.get("pass") == "contrary"]
    ours = [q for q in quotes.values() if not q["foreign"]]
    foreign = [q for q in quotes.values() if q["foreign"]]
    accepted = [r for r in items if r["decision"] in ("use", "modify")]
    suggested = [r for r in items if r["rec"] == "suggest"]
    applications = [c for q in ours for c in q["codes"]]
    proposed_new = {c for r in items for c in r.get("new_codes", [])}
    created_new = ({c for c in proposed_new if c in applications} |
                   {r["code"] for r in rows if r["kind"] == "codebook" and r["action"] == "create"})
    proposed_new |= created_new  # a code created was necessarily proposed
    # overruled: the researcher's decision went against the recommendation
    overruled = [r for r in items if
                 (r["rec"] in ("suggest", "anchor") and r["decision"] in ("skip", "decline")) or
                 (r["rec"] == "skip" and r["decision"] in ("use", "modify"))]
    modified = [r for r in items if r["decision"] == "modify"]
    skips = sum(1 for r in items if r["rec"] == "skip")
    return {
        "items presented": len(items),
        "items presented, main pass": len(main),
        "context stretches logged (not items)": len(context),
        "quotations written": len(ours),
        "code applications": len(applications),
        "codes used": len(set(applications)),
        "NEW codes proposed": len(proposed_new),
        "NEW codes created": len(created_new),
        "NEW codes declined": len(proposed_new - created_new),
        "NEW codes created, not yet applied": len(created_new - set(applications)),
        "uncoded anchors": sum(1 for q in ours if not q["codes"]) + len(foreign),
        "items that ended with no quotation": sum(1 for r in items if not r.get("qid")),
        "skip recommendations": skips,
        "skip ratio": round(skips / max(1, len(items)), 2),
        "anchor recommendations": sum(1 for r in items if r["rec"] == "anchor"),
        "presented strong/arguable/stretch": "/".join(
            str(sum(1 for r in suggested if r.get("label") == l)) for l in LABELS),
        "accepted strong/arguable/stretch": "/".join(
            str(sum(1 for r in accepted if r["rec"] == "suggest" and r.get("label") == l))
            for l in LABELS),
        "modified by researcher": len(modified),
        "overruled": len(overruled),
        "overrule rate": round(len(overruled) / max(1, len(items)), 2),
        "contrary-reading items": len(contrary),
        "contrary-reading items accepted": sum(1 for r in contrary if r["decision"] in ("use", "modify")),
        "later changes to written quotations (amend lines)": sum(1 for r in rows if r["kind"] == "amend"),
        "codebook changes (definitions, groups, renames, deletions)": sum(
            1 for r in rows if r["kind"] == "codebook" and r["action"] != "create"),
        "process lapses": sum(1 for r in rows if r["kind"] == "lapse"),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("logs", nargs="+")
    ap.add_argument("--pool", action="store_true")
    a = ap.parse_args()
    if not a.pool:
        f = figures(read_log(a.logs[0]))
        print(json.dumps(f, ensure_ascii=False, indent=1))
        return
    all_rows, table = [], []
    for path in a.logs:
        rows = read_log(path)
        all_rows += rows
        table.append((os.path.basename(os.path.dirname(os.path.abspath(path))) or path, figures(rows)))
    table.append(("TOTAL", figures(all_rows)))
    keys = list(table[0][1])
    print("| document | " + " | ".join(keys) + " |")
    print("|---" * (len(keys) + 1) + "|")
    for name, f in table:
        print(f"| {name} | " + " | ".join(str(f[k]) for k in keys) + " |")


if __name__ == "__main__":
    main()
