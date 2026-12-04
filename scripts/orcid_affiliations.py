#!/usr/bin/env python3
"""Add an **Affiliations:** line under each chapter's PDF-only **Authors:** line.

Affiliation source, per author, in priority order:
  1. scripts/affiliation_overrides.csv   (key = ORCID iD or exact author name)
  2. the chapter's YAML front matter     (author -> affiliations -> name)
  3. ORCID current employments           (only with --orcid; needs internet)

Usage (from repo root):
    python scripts/orcid_affiliations.py                  # dry run: print lines + flags
    python scripts/orcid_affiliations.py --orcid          # also check every ORCID record, flag gaps
    python scripts/orcid_affiliations.py --write          # insert/replace the lines in the chapters
    python scripts/orcid_affiliations.py --orcid --write

Overrides CSV format (separate several affiliations with ';'):
    key,affiliations
    0000-0003-1338-3525,Pacific Northwest National Laboratory
"""
import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.request

BOOK_YML = "_quarto-book.yml"
OVERRIDES = os.path.join("scripts", "affiliation_overrides.csv")
REPORT = os.path.join("scripts", "affiliation_report.csv")
API = "https://pub.orcid.org/v3.0/{}/employments"

AUTHORS_LINE = re.compile(r"\*\*Authors?:\*\*[^\n\"]*?(?=\\n|\n|\"|$)")
PERSON_RE = re.compile(r"\s*([^,`]+?)\s*(?:`\\{1,2}orcidlink\{([0-9X-]{19})\}`\{=latex\})?\s*(?:,|$)")


def chapters():
    txt = open(BOOK_YML, encoding="utf-8").read()
    return [p for p in re.findall(r"[\w./-]+\.(?:ipynb|md|qmd)", txt) if os.path.exists(p)]


def load_overrides():
    out = {}
    if os.path.exists(OVERRIDES):
        with open(OVERRIDES, encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                if row.get("key") and row.get("affiliations"):
                    out[row["key"].strip()] = [a.strip() for a in row["affiliations"].split(";") if a.strip()]
    return out


def front_matter(text, is_nb):
    """Return {name: [affiliations]} and {orcid: [affiliations]} from YAML front matter."""
    if is_nb:
        cells = json.loads(text)["cells"]
        text = "".join(cells[0]["source"]) if cells and cells[0]["cell_type"] == "raw" else ""
    text = text.replace("\r\n", "\n")
    m = re.match(r"\s*---\n(.*?)\n---", text, re.S)
    by_name, by_orcid = {}, {}
    if not m:
        return by_name, by_orcid
    cur, oid, in_aff = None, None, False
    for line in m.group(1).splitlines():
        if re.match(r"^\S", line):  # new top-level key ends the author list
            if not line.startswith("author"):
                cur = None
            continue
        a = re.match(r"^\s*-\s+name:\s*(.+)$", line)
        if a and not in_aff or (a and re.match(r"^\s{0,4}-\s", line)):
            cur, oid, in_aff = a.group(1).strip().strip("\"'"), None, False
            by_name.setdefault(cur, [])
            continue
        if cur is None:
            continue
        o = re.match(r"^\s*orcid:\s*([0-9X-]{19})", line)
        if o:
            oid = o.group(1)
            by_orcid[oid] = by_name[cur]
            continue
        if re.match(r"^\s*affiliations?:\s*$", line):
            in_aff = True
            continue
        n = re.match(r"^\s*-\s+name:\s*(.+)$", line)
        if in_aff and n:
            by_name[cur].append(n.group(1).strip().strip("\"'"))
    return by_name, by_orcid


_cache = {}


def orcid_current_orgs(oid):
    """Return (orgs, status). status: ok | no_current | none | error:<msg>."""
    if oid in _cache:
        return _cache[oid]
    req = urllib.request.Request(API.format(oid), headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.load(r)
    except Exception as e:
        _cache[oid] = ([], f"error:{e}")
        return _cache[oid]
    time.sleep(0.2)
    current, past = [], []
    for grp in data.get("affiliation-group", []) or []:
        for s in grp.get("summaries", []) or []:
            emp = s.get("employment-summary") or {}
            name = ((emp.get("organization") or {}).get("name") or "").strip()
            if name:
                (past if emp.get("end-date") else current).append(name)
    res = (list(dict.fromkeys(current)), "ok") if current else ([], "no_current" if past else "none")
    _cache[oid] = res
    return res


def parse_people(authors_line):
    body = authors_line.split(":**", 1)[1]
    return [(m.group(1).strip(), m.group(2)) for m in PERSON_RE.finditer(body) if m.group(1).strip()]


def build_line(people, fm_name, fm_orcid, overrides, use_orcid, report, chapter):
    groups = {}
    for name, oid in people:
        orcid_orgs, orcid_status = ([], "not_checked")
        if use_orcid:
            orcid_orgs, orcid_status = orcid_current_orgs(oid) if oid else ([], "no_orcid")
        if oid and oid in overrides:
            orgs, src = overrides[oid], "override"
        elif name in overrides:
            orgs, src = overrides[name], "override"
        elif (oid and fm_orcid.get(oid)) or fm_name.get(name):
            orgs, src = (fm_orcid.get(oid) if oid else None) or fm_name.get(name), "yaml"
        elif orcid_orgs:
            orgs, src = orcid_orgs, "orcid"
        else:
            orgs, src = [], "MISSING"
        report.append({"chapter": chapter, "author": name, "orcid": oid or "", "used": src,
                       "affiliations": "; ".join(orgs), "orcid_status": orcid_status,
                       "orcid_employments": "; ".join(orcid_orgs)})
        groups.setdefault(tuple(orgs), []).append(name)
    groups.pop((), None)
    if not groups:
        return None
    if len(groups) == 1 and len(next(iter(groups.values()))) == len(people):
        return "**Affiliations:** " + "; ".join(next(iter(groups)))   # everyone shares the same affiliation(s)
    parts = [", ".join(names) + " (" + "; ".join(orgs) + ")" for orgs, names in groups.items()]
    return "**Affiliations:** " + " \u00b7 ".join(parts)


def insert(raw, is_nb, line):
    """Surgical text edit: put the Affiliations line right after the Authors line (replace if present)."""
    if is_nb:
        # JSON source lines look like:   "**Authors:** ...\n",
        m = re.search(r'^(?P<ind>[ \t]*)"(?P<a>\*\*Authors?:\*\*.*?)(?P<nl>\\n)?"(?P<comma>,?)[ \t]*\r?\n', raw, re.M)
        if not m:
            return raw
        enc = json.dumps(line, ensure_ascii=False)[1:-1]
        ind, eol = m.group("ind"), "\r\n" if "\r\n" in m.group(0) else "\n"
        rest = raw[m.end():]
        old = re.match(rf'{re.escape(ind)}"\\n",[ \t]*\r?\n{re.escape(ind)}"\*\*Affiliations?:\*\*.*?(\\n)?",?[ \t]*\r?\n', rest)
        if old:
            had_nl = old.group(1) is not None
            rest = rest[old.end():]
            tail_nl = "\\n" if had_nl else ""
            tail_comma = "," if had_nl else ""
            new = (f'{ind}"{m.group("a")}\\n",{eol}{ind}"\\n",{eol}'
                   f'{ind}"{enc}{tail_nl}"{tail_comma}{eol}')
            return raw[: m.start()] + new + rest
        if m.group("nl"):
            new = f'{ind}"{m.group("a")}\\n",{eol}{ind}"\\n",{eol}{ind}"{enc}\\n"{m.group("comma")}{eol}'
        else:  # Authors line was the last element of the cell
            new = f'{ind}"{m.group("a")}\\n",{eol}{ind}"\\n",{eol}{ind}"{enc}"{eol}'
        return raw[: m.start()] + new + rest
    # markdown / qmd
    m = re.search(r"^\*\*Authors?:\*\*[^\r\n]*", raw, re.M)
    if not m:
        return raw
    rest = re.sub(r"^\r?\n\r?\n\*\*Affiliations?:\*\*[^\r\n]*", "", raw[m.end():], count=1)
    eol = "\r\n" if "\r\n" in raw else "\n"
    return raw[: m.end()] + eol + eol + line + rest


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="write changes into chapter files")
    ap.add_argument("--orcid", action="store_true", help="query ORCID for every author (internet needed)")
    args = ap.parse_args()
    overrides, report = load_overrides(), []

    for path in chapters():
        is_nb = path.endswith(".ipynb")
        raw = open(path, encoding="utf-8", newline="").read()
        src = "\n".join("".join(c["source"]) for c in json.loads(raw)["cells"]) if is_nb else raw
        am = re.search(r"^\*\*Authors?:\*\*[^\r\n]*", src, re.M)
        if not am:
            continue
        fm_name, fm_orcid = front_matter(raw, is_nb)
        line = build_line(parse_people(am.group(0)), fm_name, fm_orcid, overrides, args.orcid, report, path)
        print(f"\n== {path}\n   {line or '(nothing found - see flags)'}")
        if args.write and line:
            new = insert(raw, is_nb, line)
            if is_nb:
                json.loads(new)  # safety: must still be valid JSON
            if new != raw:
                with open(path, "w", encoding="utf-8", newline="") as f:
                    f.write(new)
                print("   -> written")

    with open(REPORT, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(report[0].keys()))
        w.writeheader()
        w.writerows(report)

    print(f"\nReport: {REPORT}  ({len(report)} author entries)")
    missing = [r for r in report if r["used"] == "MISSING"]
    for r in missing:
        print(f"  MISSING affiliation   {r['author']:<26} {r['orcid']:<20} {r['chapter']}")
    if args.orcid:
        for r in report:
            if r["orcid_status"] != "ok":
                print(f"  ORCID {r['orcid_status']:<14} {r['author']:<26} {r['orcid']:<20} {r['chapter']}")
    if missing:
        print(f"\nAdd rows to {OVERRIDES} (key,affiliations) for MISSING authors and re-run.")


if __name__ == "__main__":
    sys.exit(main())
