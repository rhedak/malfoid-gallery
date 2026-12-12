#!/usr/bin/env python3
"""Work through the Malfoid Archive candidates in small batches, and remember every decision.

Every archive work that has been looked at gets a decision in data/review-state.json (git-ignored),
so it does not come back in the next batch:

  add     added to works.yaml
  grey    added to greylist.yaml
  reject  not Malfoid, not SFW, reupload, commentary or otherwise out of scope
  ignore  skipped for now (not a decision about the work itself)
  check   needs a closer check by hand; kept out of batches until someone changes it

Commands:
  python3 scripts/archive_sync/batch.py next [--size N] [--malfoid-only] [--source archive|mlists]
      Write the next batch of unreviewed candidates to data/batch-YYYY-MM-DD-NNN.md and print it.
  python3 scripts/archive_sync/batch.py record FILE
      Record decisions from FILE (or - for stdin), one per line: key|decision|note
  python3 scripts/archive_sync/batch.py status
      Count recorded decisions by type.

The candidates are the same as the sync report: English, not mature, not listed or greylisted,
creator not blocked. The archive dump used is scripts/archive_sync/data/works.json, so run sync.py first.
"""
import argparse
import datetime
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sync  # noqa: E402

STATE = os.path.join(sync.DATA, "review-state.json")
DECISIONS = {"add", "grey", "reject", "ignore", "check"}
# Wider than "malfoid|malfoy": Draco-named characters (Draconia, Dracaena, Dracilla, female Draco...)
# are Malfoid content that often leaves the word out of the title. Male Draco and Drarry still
# need rejecting by hand.
MALFOID = re.compile(r"malfoid|malfoy|draco|draconi|dracaena|dracilla|dracia|drakonia|lady malfoy|female draco|gender ?bend", re.I)


def load_state():
    if not os.path.exists(STATE):
        return {}
    with open(STATE, encoding="utf-8") as f:
        return json.load(f)


def save_state(state):
    os.makedirs(sync.DATA, exist_ok=True)
    with open(STATE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(STATE + ".tmp", STATE)


def key_for(work):
    return sync.key_of(work.get("source")) or ("archive:" + str(work.get("id")))


MLISTS = os.path.join(sync.DATA, "malfoidlists-videos.json")


def mlists_candidates():
    """MalfoidLists videos on YouTube that are not in the index by video ID and not yet decided.

    Creators with no index entry by name come first, then creators already listed.
    """
    import yaml
    with open(MLISTS, encoding="utf-8") as f:
        videos = json.load(f)
    idx = sync.index_keys()
    names = set()
    for path in sync.SOURCES:
        with open(path, encoding="utf-8") as f:
            for w in (yaml.safe_load(f) or {}).get("works") or []:
                names.add(str(w.get("creator") or "").lower())
                names.add(str(w.get("title") or "").lower())
    state = load_state()
    out = []
    for v in videos:
        if v.get("platform") != "youtube" or not v.get("external_id"):
            continue
        k = "yt:" + v["external_id"]
        if k in idx or k in state:
            continue
        author = v.get("author")
        cname = (author.get("name") if isinstance(author, dict) else str(author or "")) or ""
        listed = cname.lower() in names
        w = {"title": v.get("title"), "date": (v.get("created_at") or "")[:10], "platform": "youtube",
             "creator": cname, "source": v.get("url")}
        out.append((listed, k, w))
    out.sort(key=lambda x: (x[0], x[2].get("date") or ""), reverse=False)
    return [(k, w) for _, k, w in out]


def candidates(malfoid_only):
    works = sync.load("works")["works"]
    creators_by_id = {c["id"]: c for c in sync.load("creators")["creators"]}
    idx = sync.index_keys()
    state = load_state()
    out = []
    for w in works:
        if w.get("language") != "English" or w.get("mature"):
            continue
        k = key_for(w)
        if k in state:
            continue
        if sync.key_of(w.get("source")) in idx:
            continue
        if sync.blocked(w.get("creator"), w, creators_by_id):
            continue
        if malfoid_only and not MALFOID.search(w.get("title") or ""):
            continue
        out.append((k, w))
    out.sort(key=lambda kw: kw[1].get("date") or "", reverse=True)
    return out, creators_by_id


def cmd_next(args):
    if args.source == "mlists":
        skip = set(args.exclude_creator or [])
        rows, creators_by_id = [(k, w) for k, w in mlists_candidates() if w.get("creator") not in skip], {}
    else:
        rows, creators_by_id = candidates(args.malfoid_only)
    batch = rows[: args.size]
    today = datetime.date.today().isoformat()
    tag = "mlists" if args.source == "mlists" else "batch"
    n = 1
    while os.path.exists(os.path.join(sync.DATA, "%s-%s-%03d.md" % (tag, today, n))):
        n += 1
    path = os.path.join(sync.DATA, "%s-%s-%03d.md" % (tag, today, n))
    lines = [
        "# %s batch %d, %s" % ("MalfoidLists" if tag == "mlists" else "Archive", n, today),
        "",
        "%d shown of %d unreviewed candidates%s. Record each row with key|decision|note "
        "(add, grey, reject, ignore, check)." % (len(batch), len(rows),
                                                    " (Malfoid-titled only)" if args.malfoid_only else ""),
        "",
        "| key | date | platform | title | creator | source |",
        "|---|---|---|---|---|---|",
    ]
    for k, w in batch:
        c = creators_by_id.get(w.get("creator")) or {}
        cname = c.get("name") or w.get("creator") or ""
        title = (w.get("title") or "").replace("|", "/")[:120]
        lines.append("| `%s` | %s | %s | %s | %s | %s |" % (
            k, w.get("date") or "", w.get("platform") or "", title,
            cname.replace("|", "/"), w.get("source") or ""))
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print("\nwrote %s" % os.path.relpath(path, sync.ROOT))


def cmd_record(args):
    text = sys.stdin.read() if args.file == "-" else open(args.file, encoding="utf-8").read()
    state = load_state()
    today = datetime.date.today().isoformat()
    n = bad = 0
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|", 2)]
        if len(parts) < 2 or parts[1].lower() not in DECISIONS:
            bad += 1
            print("skipped (need key|decision|note): %s" % line[:120])
            continue
        key = parts[0].strip("`")
        state[key] = {"decision": parts[1].lower(), "date": today,
                      "note": parts[2] if len(parts) > 2 else ""}
        n += 1
    save_state(state)
    print("recorded %d decisions%s" % (n, ", %d skipped" % bad if bad else ""))


def cmd_status(_args):
    counts = {}
    for v in load_state().values():
        counts[v["decision"]] = counts.get(v["decision"], 0) + 1
    print("review state: %d decisions" % sum(counts.values()))
    for d in sorted(DECISIONS):
        if d in counts:
            print("  %s: %d" % (d, counts[d]))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("next")
    p.add_argument("--size", type=int, default=25)
    p.add_argument("--malfoid-only", action="store_true")
    p.add_argument("--exclude-creator", action="append",
                   help="MalfoidLists only: skip this creator name (repeatable)")
    p.add_argument("--source", choices=["archive", "mlists"], default="archive",
                   help="archive (default) or mlists: MalfoidLists videos, creators not in the index first")
    p.set_defaults(fn=cmd_next)
    p = sub.add_parser("record")
    p.add_argument("file")
    p.set_defaults(fn=cmd_record)
    p = sub.add_parser("status")
    p.set_defaults(fn=cmd_status)
    args = ap.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
