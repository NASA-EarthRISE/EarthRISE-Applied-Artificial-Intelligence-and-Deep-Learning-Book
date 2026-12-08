#!/usr/bin/env python3
"""Build the STRIVES/NTRS author material from the chapter files.

Writes:
  _includes/authors_frontmatter.tex   PDF page right after the title page (editors + every chapter author + affiliation)
  citing.qmd                          regenerates the "## Chapters" table at the end of the book
  scripts/strives_authors.csv         one row per person, for the STRIVES form (Bulk Add)

Affiliations come from scripts/affiliation_overrides.csv, then each chapter's YAML front matter
(same rules as scripts/orcid_affiliations.py). Run from the repo root:
    python scripts/build_author_tables.py
"""
import csv
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import orcid_affiliations as oa  # noqa: E402

FRONT = os.path.join("_includes", "authors_frontmatter.tex")
CITING = "citing.qmd"
STRIVES = os.path.join("scripts", "strives_authors.csv")

EDITORS = [("Tim Mayer", "0000-0001-9489-9392"),
           ("Biplov Bhandari", "0000-0001-6169-8236"),
           ("David Saah", "0000-0001-9999-1219")]
# Authorship box on the STRIVES form. Everyone not listed here contributed in-kind -> "Other Author".
AUTHORSHIP = {"0000-0001-9489-9392": "Grantees and/or Cooperative Agreement recipients"}
NOTES = {"Jet Propulsion Laboratory": "JPL is a NASA FFRDC (Caltech); confirm authorship type with the STI reviewer"}


def chapter_records():
    overrides = oa.load_overrides()
    recs = []
    for path in oa.chapters():
        if path in ("index.md", "citing.qmd", "references.qmd"):  # editors are listed separately
            continue
        is_nb = path.endswith(".ipynb")
        raw = open(path, encoding="utf-8", newline="").read()
        src = "\n".join("".join(c["source"]) for c in json.loads(raw)["cells"]) if is_nb else raw
        src = src.replace("\r\n", "\n")
        body = re.sub(r"^\s*---\n.*?\n---", "", src, count=1, flags=re.S)
        h = re.search(r"^#\s+(.+)$", body, re.M)
        if not h:
            continue
        heading = re.sub(r"\{[^}]*\}|\*\*|\\", "", h.group(1)).strip()
        m = re.match(r"^(\d+(?:\.\d+)?)\.?\s+(.*)$", heading)
        num, title = (m.group(1), m.group(2)) if m else ("", heading)
        title = title.replace("—", "-").strip()
        am = re.search(r"^\*\*Authors?:\*\*[^\n]*", src, re.M)
        if am:
            people = oa.parse_people(am.group(0))
        else:  # editor-written chapters: **Name** <a href="https://orcid.org/ID">
            people = re.findall(r'^\*\*([^*]+)\*\*\s*<a href="https://orcid\.org/([0-9X-]{19})"', body, re.M)
        if not people:
            continue
        fm_name, fm_orcid = oa.front_matter(raw, is_nb)
        authors = []
        for name, oid in people:
            orgs = (overrides.get(oid) if oid else None) or overrides.get(name) \
                or (fm_orcid.get(oid) if oid else None) or fm_name.get(name) or []
            authors.append({"name": name, "orcid": oid or "", "orgs": orgs})
        doi = re.search(r'^\s*doi:\s*"?(10\.5281/zenodo\.\d+)', src, re.M)
        cite = re.search(r"\*\*How to cite this chapter:\*\*\s*\n*\s*(.+?)\s*\(\d{4}\)", src)
        recs.append({"path": path, "num": num, "title": title, "authors": authors,
                     "doi": doi.group(1) if doi else "",
                     "cite_authors": cite.group(1).strip() if cite else ""})
    return recs, overrides


CITE_NAMES = {"Àlex Ramírez Atrio": "Ramírez Atrio, À."}  # multi-part surnames


def short(name):
    if name in CITE_NAMES:
        return CITE_NAMES[name]
    parts = name.split()
    if len(parts) == 1:
        return name
    return parts[-1] + ", " + " ".join(p[0] + "." for p in parts[:-1] if p[0].isalpha())


def cite_list(names):
    s = [short(n) for n in names]
    return s[0] if len(s) == 1 else ", ".join(s[:-1]) + ", & " + s[-1]


TEX_ESC = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
           "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
           "Φ": r"\ensuremath{\Phi}"}


def tex(s):
    return "".join(TEX_ESC.get(ch, ch) for ch in s)


def write_front(recs, overrides):
    L = [r"\chapter*{Authors and Affiliations}",
         r"\markboth{Authors and Affiliations}{Authors and Affiliations}",
         "",
         r"\subsection*{Editors}",
         r"\begin{itemize}"]
    for name, oid in EDITORS:
        L.append(r"\item \textbf{" + tex(name) + r"} \orcidlink{" + oid + "} --- " +
                 tex("; ".join(overrides.get(oid, []))))
    L += [r"\end{itemize}", "", r"\subsection*{Chapter Authors}", "",
          r"{\small",
          r"\begin{longtable}{@{}>{\raggedright\arraybackslash}p{0.06\textwidth}>{\raggedright\arraybackslash}p{0.32\textwidth}"
          r">{\raggedright\arraybackslash}p{0.22\textwidth}>{\raggedright\arraybackslash}p{0.30\textwidth}@{}}",
          r"\toprule \textbf{Ch.} & \textbf{Chapter} & \textbf{Author} & \textbf{Affiliation(s)} \\ \midrule \endhead",
          r"\bottomrule \endfoot"]
    for r in recs:
        for i, a in enumerate(r["authors"]):
            if i == 0:
                ch = tex(r["title"])
                if r["doi"]:
                    ch += r" \newline \href{https://doi.org/" + r["doi"] + "}{" + tex(r["doi"]) + "}"
                left = tex(r["num"]) + " & " + ch
            else:
                left = " & "
            orc = r" \orcidlink{" + a["orcid"] + "}" if a["orcid"] else ""
            L.append(left + " & " + tex(a["name"]) + orc + " & " + tex("; ".join(a["orgs"]) or "—") + r" \\")
        L.append(r"\midrule")
    if L[-1] == r"\midrule":
        L.pop()
    L += [r"\end{longtable}", "}", r"\clearpage", ""]
    os.makedirs(os.path.dirname(FRONT), exist_ok=True)
    with open(FRONT, "w", encoding="utf-8", newline="\n") as f:
        f.write("% GENERATED by scripts/build_author_tables.py - do not edit by hand\n" + "\n".join(L))


def write_citing(recs):
    raw = open(CITING, encoding="utf-8", newline="").read()
    eol = "\r\n" if "\r\n" in raw else "\n"
    text = raw.replace("\r\n", "\n")
    i = text.index("## Chapters")
    rows = ["## Chapters", "",
            "| # | Chapter | Authors | Affiliations | DOI |",
            "|---|---------|---------|--------------|-----|"]
    for r in recs:
        authors = r["cite_authors"] or cite_list([a["name"] for a in r["authors"]])
        groups = {}
        for a in r["authors"]:
            groups.setdefault(tuple(a["orgs"]), []).append(a["name"])
        if len(groups) == 1:
            aff = "; ".join(next(iter(groups)))
        else:
            aff = " · ".join(", ".join(n) + " (" + "; ".join(o) + ")" for o, n in groups.items() if o)
        doi = f"[{r['doi']}](https://doi.org/{r['doi']})" if r["doi"] else "DOI pending"
        rows.append(f"| {r['num']} | {r['title']} | {authors} | {aff.replace('|', '/')} | {doi} |")
    new = text[:i] + "\n".join(rows) + "\n"
    with open(CITING, "w", encoding="utf-8", newline="") as f:
        f.write(new.replace("\n", eol))


def write_strives(recs, overrides):
    people = {}
    order = [(n, o, "Editor") for n, o in EDITORS]
    for r in recs:
        order += [(a["name"], a["orcid"], r["num"]) for a in r["authors"]]
    for name, oid, where in order:
        key = oid or name
        p = people.setdefault(key, {"name": name, "orcid": oid, "roles": [], "orgs": []})
        if where not in p["roles"]:
            p["roles"].append(where)
        orgs = overrides.get(oid) if oid else None
        if not orgs:
            for r in recs:
                for a in r["authors"]:
                    if (oid and a["orcid"] == oid) or a["name"] == name:
                        orgs = a["orgs"]
                        break
                if orgs:
                    break
        if orgs and not p["orgs"]:
            p["orgs"] = orgs
    with open(STRIVES, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Author Full Name", "Employer", "Secondary affiliation(s)", "Authorship", "ORCID",
                    "Role / chapters", "Note"])
        for p in people.values():
            note = "; ".join(v for k, v in NOTES.items() if any(k in o for o in p["orgs"]))
            if not p["orgs"]:
                note = "MISSING affiliation"
            w.writerow([p["name"], p["orgs"][0] if p["orgs"] else "", "; ".join(p["orgs"][1:]),
                        AUTHORSHIP.get(p["orcid"], "Other Author"), p["orcid"], ", ".join(p["roles"]), note])
    return people


def main():
    recs, overrides = chapter_records()
    write_front(recs, overrides)
    write_citing(recs)
    people = write_strives(recs, overrides)
    missing = [p["name"] for p in people.values() if not p["orgs"]]
    print(f"{len(recs)} chapters, {len(people)} unique people -> {FRONT}, {CITING}, {STRIVES}")
    for n in missing:
        print("  MISSING affiliation:", n)
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
