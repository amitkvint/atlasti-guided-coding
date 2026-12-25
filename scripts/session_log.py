#!/usr/bin/env python3
"""Keep the session log on disk and compare it with the live project.

One JSON line per item presented to the researcher, written once the item is
decided. The log is the source for figures.py and for the close-out check.

Three kinds of line keep the figures honest:
  item     a decision put to the researcher (a suggestion, a recommended skip,
           an anchor). These are what "items presented" counts.
  context  a stretch shown only as context for an item (an interviewer's
           question, a joining sentence). Logged for coverage, never counted
           as an item.
  amend    a later change to a quotation already in the log that was not put
           to the researcher as an item of its own (a code added in passing, a
           boundary fix that produced a new quotation ID). It updates the
           quotation's state and is never counted as an item or as a second
           quotation.

Add an item:
  session_log.py add LOG.jsonl --rec suggest|skip|anchor|annotate --decision use|modify|skip|decline
      [--label strong|arguable|stretch] [--codes "A;B"] [--new-codes "C"]
      [--final-codes "A"] [--start N --end N] [--qid ID] [--comment]
      [--pass main|contrary] [--note "..."]
  (--rec annotate: a note added to a quotation that already existed, the
  researcher's or a colleague's, with its codes left as they were; give --qid.)
Log a stretch shown only as context (not an item):
  session_log.py context LOG.jsonl --start N --end N [--with-item N] --note "what it is"
Record a later change to a quotation already in the log (not an item of its own):
  session_log.py amend LOG.jsonl --qid ID [--final-codes "A;B"] [--start N --end N]
      [--comment] [--replaces-qid OLD_ID] --note "what changed and on whose word"
  (--final-codes is the quotation's whole code list after the change.
  --replaces-qid: the quotation was recreated with a corrected boundary; OLD_ID is gone.)
Record a process lapse (an error in how the work was done, even a harmless one):
  session_log.py lapse LOG.jsonl --note "what happened"
Record a codebook change made in the project (on the researcher's decision):
  session_log.py codebook LOG.jsonl --action create|define|group|rename|delete
      --code "Code name" [--id ID] [--note "..."]
Compare the log with the live quotation list (saved as JSON, see quotes format below):
  session_log.py compare LOG.jsonl QUOTES.json [--end-inclusive]
  (--end-inclusive: QUOTES.json holds the end offsets as the connector returns them,
  the index of the last character; the log holds them exclusive, as find_span prints them.)

Quotes format: a JSON list of {"id", "start", "end", "codes": [...], "comment"}.
Build it from list_quotations for the document before comparing.
"""
import argparse
import datetime
import json
import sys


def split(s):
    return [c.strip() for c in s.split(";") if c.strip()] if s else []


def read_log(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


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


def add(a, kind):
    rec = {"time": datetime.datetime.now().isoformat(timespec="seconds"), "kind": kind}
    try:
        rows = read_log(a.log)
    except FileNotFoundError:
        rows = []
    if kind == "item":
        n = len(state(rows)[0])  # context and amend lines do not take an item number
        rec.update({
            "item": n + 1, "pass": a.pass_, "rec": a.rec, "label": a.label,
            "codes": split(a.codes), "new_codes": split(a.new_codes),
            "decision": a.decision, "final_codes": split(a.final_codes),
            "start": a.start, "end": a.end, "qid": a.qid, "comment": a.comment,
        })
    if kind == "context":
        rec.update({"start": a.start, "end": a.end, "with_item": a.with_item})
    if kind == "amend":
        if a.qid not in state(rows)[2] and not a.replaces_qid:
            sys.exit(f"amend: quotation {a.qid} is not in this log; log it as an item first")
        rec.update({"qid": a.qid, "replaces_qid": a.replaces_qid,
                    "final_codes": split(a.final_codes) if a.final_codes is not None else None,
                    "start": a.start, "end": a.end, "comment": a.comment})
    if kind == "codebook":
        rec.update({"action": a.action, "code": a.code, "id": a.id})
    rec["note"] = a.note
    with open(a.log, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(json.dumps(rec, ensure_ascii=False))


def compare(a):
    items, _, quotes = state(read_log(a.log))
    with open(a.quotes, encoding="utf-8") as f:
        live = {str(q["id"]): q for q in json.load(f)}
    bump = 1 if a.end_inclusive else 0
    problems, notes = [], []
    for qid, r in quotes.items():
        q = live.get(str(qid))
        if not q:
            problems.append(f"item {r['item']}: quotation {qid} is in the log but not in the project")
            continue
        if r["foreign"]:
            # a note on a quotation that already existed: its span and codes are not ours
            if r["comment"] and not q.get("comment"):
                problems.append(f"item {r['item']}: note agreed but missing in project")
            continue
        if (q["start"], q["end"] + bump) != (r["start"], r["end"]):
            problems.append(f"item {r['item']}: span in project {q['start']}-{q['end'] + bump}, "
                            f"log {r['start']}-{r['end']} (ends exclusive)")
        if sorted(q.get("codes", [])) != sorted(r["codes"]):
            problems.append(f"item {r['item']}: codes in project {q.get('codes')}, log {r['codes']}")
        if r["comment"] and not q.get("comment"):
            problems.append(f"item {r['item']}: comment agreed but missing in project")
    known = {str(k) for k in quotes}
    for qid, q in live.items():
        if qid not in known:
            notes.append(f"quotation {qid} ({q['start']}-{q['end'] + bump}) is in the project but not "
                         "in this log: earlier coding or the researcher's own")
        elif not q.get("comment") and not quotes[next(k for k in quotes if str(k) == qid)]["comment"]:
            notes.append(f"quotation {qid} has no comment (none was agreed)")
    print(json.dumps({"written_in_log": sum(1 for r in quotes.values() if not r["foreign"]),
                      "in_project": len(live),
                      "problems": problems, "notes": notes}, ensure_ascii=False, indent=1))
    sys.exit(1 if problems else 0)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add")
    p.add_argument("log")
    p.add_argument("--rec", required=True, choices=["suggest", "skip", "anchor", "annotate"])
    p.add_argument("--decision", required=True, choices=["use", "modify", "skip", "decline"])
    p.add_argument("--label", choices=["strong", "arguable", "stretch"])
    p.add_argument("--codes", default="")
    p.add_argument("--new-codes", default="")
    p.add_argument("--final-codes", default="")
    p.add_argument("--start", type=int)
    p.add_argument("--end", type=int)
    p.add_argument("--qid")
    p.add_argument("--comment", action="store_true")
    p.add_argument("--pass", dest="pass_", default="main", choices=["main", "contrary"])
    p.add_argument("--note", default="")
    p = sub.add_parser("context")
    p.add_argument("log")
    p.add_argument("--start", type=int, required=True)
    p.add_argument("--end", type=int, required=True)
    p.add_argument("--with-item", type=int)
    p.add_argument("--note", default="")
    p = sub.add_parser("amend")
    p.add_argument("log")
    p.add_argument("--qid", required=True)
    p.add_argument("--replaces-qid")
    p.add_argument("--final-codes")
    p.add_argument("--start", type=int)
    p.add_argument("--end", type=int)
    p.add_argument("--comment", action="store_true")
    p.add_argument("--note", required=True)
    p = sub.add_parser("lapse")
    p.add_argument("log")
    p.add_argument("--note", required=True)
    p = sub.add_parser("codebook")
    p.add_argument("log")
    p.add_argument("--action", required=True, choices=["create", "define", "group", "rename", "delete"])
    p.add_argument("--code", required=True)
    p.add_argument("--id")
    p.add_argument("--note", default="")
    p = sub.add_parser("compare")
    p.add_argument("log")
    p.add_argument("quotes")
    p.add_argument("--end-inclusive", action="store_true")
    a = ap.parse_args()
    if a.cmd == "add":
        add(a, "item")
    elif a.cmd in ("lapse", "codebook", "context", "amend"):
        add(a, a.cmd)
    else:
        compare(a)


if __name__ == "__main__":
    main()
