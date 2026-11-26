#!/usr/bin/env python3
"""SitingDash static site generator (no build step on GitHub Pages: run locally, commit the output).

Inputs : data/ohio-pilot.json + data/ohio-phase2.json (SitingIntel exports, byte-for-byte copies), data/sitingdash-overrides.json (overlay),
         data/risk-rubric.json (score constants).
Outputs: index.html, <county>/index.html for all 4 counties, data/risk-scores.json,
         downloads/*.csv, sitemap.xml.
Usage  : python3 tools/build-overrides.py && python3 tools/build.py
"""
import csv, html, io, json, math, re
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://winecoolermike.github.io/sitingdash/"
FEED_FILES = ["data/ohio-pilot.json", "data/ohio-phase2.json"]
FEEDS = [json.loads((ROOT / f).read_text()) for f in FEED_FILES]
FEED = {"schema": FEEDS[0]["schema"], "meta": FEEDS[0]["meta"], "counties": []}
for _f, _d in zip(FEED_FILES, FEEDS):
    for _c in _d["counties"]:
        _c["_file"], _c["_meta"], _c["_schema"] = _f, _d["meta"], _d["schema"]
        FEED["counties"].append(_c)
OVL = json.loads((ROOT / "data/sitingdash-overrides.json").read_text())
RUB = json.loads((ROOT / "data/risk-rubric.json").read_text())
BUILD_DATE = "2026-11-26"  # PT date of this build; also sitemap lastmod

SECTIONS = [  # (key, number, title, short description)
    ("projectOutcomes", "01", "Project Outcomes", "Data-center projects and where each stands."),
    ("regulatoryActions", "02", "Regulatory Actions: Moratoria, Bans and Zoning", "Moratoria, zoning bans, ordinances and plans."),
    ("ballotMeasures", "03", "Ballot Measures", "Voter decisions with tallies and certification status."),
    ("councilVotes", "04", "Council Voting Records", "Votes by councils, trustees and commissions."),
    ("sentimentTimeline", "05", "Sentiment Timeline", "Sourced public reaction, oldest first. Tone is an analyst inference."),
    ("redFlags", "06", "Red Flags", "Risks, contradictions and gaps, with severity."),
    ("communityBenefitPrecedents", "07", "Community Benefit Precedents", "Abatements, CRAs and other negotiated terms."),
]
SEC_SLUG = {"projectOutcomes": "outcomes", "regulatoryActions": "actions", "ballotMeasures": "ballots",
            "councilVotes": "council", "sentimentTimeline": "sentiment", "redFlags": "flags",
            "communityBenefitPrecedents": "benefits"}
PT = timezone(timedelta(hours=-8))  # America/Los_Angeles in late November (PST)


def esc(s):
    return html.escape("" if s is None else str(s), quote=True)


def fmt_num(n):
    if n is None: return None
    if isinstance(n, float) and not n.is_integer(): return f"{n:,.2f}".rstrip("0").rstrip(".")
    return f"{int(n):,}"


def utc_to_pt(ts):
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(PT)
    return dt.strftime("%Y-%m-%d %H:%M") + " PT"


# ---------------------------------------------------------------- overlay
REC = {}
for c in FEED["counties"]:
    for key, *_ in SECTIONS:
        for r in c.get(key, []):
            r["_county"], r["_section"] = c["id"], key
            r["_class"] = r.get("sourceClass")
            r["_relabel"] = None
            if key == "redFlags":
                r["_sev"] = r.get("severity")
                r["_sevSource"] = "SitingIntel" if r.get("severity") else None
                r["_sevBasis"] = r.get("severityBasis")
            REC[r["id"]] = r
for o in OVL["overrides"]:
    r = REC.get(o["id"])
    if r is None:
        raise SystemExit(f"overlay id not in feed: {o['id']}")
    s = o.get("set", {})
    if "sourceClass" in s:
        r["_class"] = s["sourceClass"]; r["_relabel"] = {"rule": o["rule"], "reason": o["reason"]}
    if "severity" in s and not r.get("severity"):
        r["_sev"], r["_sevSource"], r["_sevBasis"] = s["severity"], "SitingDash", s.get("severityBasis")
for r in REC.values():
    if r["_section"] == "redFlags":
        m = re.match(r"([HML]\d)\b", r.get("_sevBasis") or "")
        r["_sevRule"] = m.group(1) if m else None
        r["severityRule"] = r["_sevRule"]
# flags that point at a record (evidence entries that are record ids)
FLAGGED_BY = {}
for r in REC.values():
    if r["_section"] == "redFlags":
        for e in r.get("evidence") or []:
            if isinstance(e, str) and e in REC:
                FLAGGED_BY.setdefault(e, []).append(r["id"])


# Records whose county placement SitingIntel flags as uncertain (id -> (note, flag ids)).
PLACEMENT = {
    "franklin-oh-outcome-07": ("STACK NAL01 is in the New Albany area; its Franklin County placement comes from a search summary or tracker and is not confirmed.", ["franklin-oh-flag-14"]),
    "franklin-oh-outcome-09": ("Edged Columbus is in the New Albany area; its Franklin County placement comes from a search summary or tracker and is not confirmed.", ["franklin-oh-flag-14"]),
    "union-oh-outcome-08": ("A tracker lists AWS Dublin (Houchard Rd) under Franklin; it is likely the Union County portion of Dublin. The county is not verified.", ["union-oh-flag-22", "franklin-oh-flag-22"]),
    "union-oh-action-05": ("Plain City lies mostly in Madison County and is recorded in Union only because part of it is in Union.", ["union-oh-flag-17"]),
    "union-oh-action-06": ("Plain City lies mostly in Madison County and is recorded in Union only because part of it is in Union.", ["union-oh-flag-17"]),
    "union-oh-action-07": ("Plain City lies mostly in Madison County and is recorded in Union only because part of it is in Union.", ["union-oh-flag-17"]),
    "union-oh-vote-09": ("Plain City lies mostly in Madison County and is recorded in Union only because part of it is in Union.", ["union-oh-flag-17"]),
    "union-oh-sentiment-08": ("Plain City lies mostly in Madison County and is recorded in Union only because part of it is in Union.", ["union-oh-flag-17"]),
}
MULTI = {"franklin-oh-action-05": ("Washington Township spans Franklin, Delaware and Union counties. It is recorded once, here, and not repeated in the other counties.", ["franklin-oh-flag-12", "union-oh-flag-18"])}
for _k in list(PLACEMENT) + list(MULTI):
    if _k not in REC: raise SystemExit("placement id not in feed: " + _k)

# Cross-county references: a token like LIC-C04 (Phase 1 sourceRecordId) or a record id inside text becomes a link.
SRC_ID = {r["sourceRecordId"]: r["id"] for r in REC.values() if r.get("sourceRecordId")}
CC_RE = re.compile(r"\b((?:licking|delaware|franklin|union)-oh-(?:outcome|ballot|vote|sentiment|flag|benefit|action)-\d+|LIC-[A-Z]\d+|DEL-[A-Z0-9-]*\d)\b")
UNRESOLVED = set()


def resolve(tok):
    if tok in REC: return tok
    return SRC_ID.get(tok)


def linkify(text, here):
    """HTML-escape text and turn record ids / Phase 1 source ids into links (cross-county links go to the other county page)."""
    out, last = [], 0
    for m in CC_RE.finditer(text):
        out.append(esc(text[last:m.start()]))
        rid = resolve(m.group(1))
        if rid is None:
            UNRESOLVED.add((here, m.group(1))); out.append(esc(m.group(0)))
        elif rid == here:
            out.append(esc(m.group(0)))
        else:
            cty = REC[rid]["_county"]; same = REC[here]["_county"] == cty
            href = f"#{rid}" if same else f"../{cty}/#{rid}"
            tag = "" if same else f' <span class="xc">{esc(REC[rid]["_county"].split("-")[0].title())} County</span>'
            out.append(f'<a href="{href}" class="xref">{esc(m.group(0))}</a>{tag}' if same else f'<a href="{href}" class="xref">{esc(m.group(0))}</a>{tag}')
        last = m.end()
    out.append(esc(text[last:]))
    return "".join(out)


def label_of(r):
    return r.get("label") or r.get("title") or r.get("headline") or r.get("periodLabel") or r["id"]


# ---------------------------------------------------------------- risk score
CONF = RUB["confidenceMultiplier"]


def level_for(score):
    lv = RUB["levels"][0]
    for l in RUB["levels"]:
        if score >= l["min"]: lv = l
    return lv


def matches(r, where):
    for f, vals in (where or {}).items():
        if r.get(f) not in vals: return False
    return True


def compute_risk(county):
    comps = []
    for comp in RUB["components"]:
        inputs, raw = [], 0.0
        if "share" in comp:
            sh = comp["share"]; rows = county.get(sh["section"], [])
            pat = re.compile(sh["pattern"], re.I)
            tot = sum(CONF.get(r["_class"], 0) for r in rows)
            opp = [r for r in rows if pat.search(str(r.get(sh["field"]) or ""))]
            num = sum(CONF.get(r["_class"], 0) for r in opp)
            share = (num / tot) if tot else 0.0
            raw = share * sh["maxPoints"]
            for r in opp:
                inputs.append({"id": r["id"], "class": r["_class"], "mult": CONF.get(r["_class"], 0), "points": None})
            detail = {"matched": len(opp), "of": len(rows), "weightedShare": round(share, 4)}
        else:
            detail = None
            for rule in comp["rules"]:
                tp = re.compile(rule["titlePattern"], re.I) if rule.get("titlePattern") else None
                for r in county.get(rule["section"], []):
                    if not matches(r, rule.get("where")): continue
                    if rule.get("whereNot") and any(r.get(f) in v for f, v in rule["whereNot"].items()): continue
                    if tp and not tp.search(label_of(r)): continue
                    m = CONF.get(r["_class"], 0); p = rule["points"] * m
                    raw += p
                    inputs.append({"id": r["id"], "class": r["_class"], "mult": m, "points": round(p, 2), "base": rule["points"]})
        pts = min(raw, comp["cap"])
        comps.append({"id": comp["id"], "label": comp["label"], "explain": comp["explain"], "cap": comp["cap"],
                      "raw": round(raw, 2), "points": round(pts, 2), "capped": raw > comp["cap"],
                      "inputs": inputs, "detail": detail, "noun": comp["noun"]})
    total = max(0, min(100, math.floor(sum(c["points"] for c in comps) + 0.5)))
    lv = level_for(total)
    return {"county": county["id"], "name": county["name"], "score": total, "level": lv["label"],
            "components": comps, "plain": plain_line(comps, county)}


def plain_line(comps, county):
    ranked = sorted([c for c in comps if c["points"] > 0], key=lambda c: -c["points"])
    parts = []
    for c in ranked[:3]:
        if c["detail"]:
            d = c["detail"]
            parts.append(f"{d['matched']} of {d['of']} sentiment entries lean opposed")
        else:
            n = len(c["inputs"]); unc = sum(1 for i in c["inputs"] if i["class"] != "fact")
            noun = c["noun"][0] if n == 1 else c["noun"][1]
            s = f"{n} {noun}"
            if unc: s += f" ({unc} unconfirmed, counted at half weight)" if unc == 1 else f" ({unc} unconfirmed or inference, counted at half weight)"
            parts.append(s)
    if not parts: return "No scored inputs in the current records."
    lead = "Driven mostly by " + parts[0]
    rest = parts[1:]
    if rest: lead += "; also " + " and ".join(rest)
    return lead + "."


RISK = {c["id"]: compute_risk(c) for c in FEED["counties"]}
overall_score = math.floor(sum(v["score"] for v in RISK.values()) / len(RISK) + 0.5)
OVERALL = {"score": overall_score, "mean": sum(v["score"] for v in RISK.values()) / len(RISK), "level": level_for(overall_score)["label"], "method": RUB["overall"]["explain"],
           "counties": {k: v["score"] for k, v in RISK.items()}}

# ---------------------------------------------------------------- HTML helpers
CLS = {"fact": ("✓", "FACT", "Stated in a cited primary or first-hand source"),
       "inference": ("≈", "INFERENCE", "Analyst judgment, not a stated fact"),
       "unconfirmed": ("?", "UNCONFIRMED", "Secondhand, reported-only, tracker/aggregator, estimate or otherwise unverified")}


def badge_class(c):
    ico, word, tip = CLS.get(c, ("–", str(c).upper(), ""))
    return f'<span class="badge cls cls-{esc(c)}" title="{esc(tip)}"><span class="ico" aria-hidden="true">{ico}</span>{word}</span>'


SEV = {"high": ("▲▲▲", "HIGH"), "medium": ("▲▲", "MEDIUM"), "low": ("▲", "LOW")}


def badge_sev(r):
    s = r.get("_sev")
    if not s:
        return '<span class="badge sev sev-none" title="No rubric rule clearly matched this flag\'s text"><span class="ico" aria-hidden="true">○</span>UNRATED</span>'
    ico, word = SEV[s]
    rule = r.get("_sevRule") or ""
    who = r.get("_sevSource")
    return (f'<span class="badge sev sev-{s}"><span class="ico" aria-hidden="true">{ico}</span>{word}</span>'
            f'<span class="sev-meta">{esc(rule)} · {esc(who)} inference</span>')


def risk_pill(score, level, big=False):
    lv = next(l for l in RUB["levels"] if l["label"] == level)
    pips = "".join(f'<i class="{"on" if i < lv["pips"] else "off"}"></i>' for i in range(5))
    return (f'<span class="pill risk-pill lvl-{level.lower()}{" big" if big else ""}">'
            f'<span class="swatch pat-{lv["pattern"]}" aria-hidden="true"></span>'
            f'<span class="pips" aria-hidden="true">{pips}</span>' +
            (f'<span class="pill-text">{esc(level)} · <span class="num">{score}</span></span></span>' if score is not None else f'<span class="pill-text">{esc(level)}</span></span>'))


def risk_scale(score):
    out = ['<div class="scale" role="img" aria-label="Risk scale: Low 0-19, Guarded 20-39, Elevated 40-59, High 60-79, Severe 80-100. Current: ' + esc(level_for(score)["label"]) + f' {score}">']
    lvls = RUB["levels"]
    for i, l in enumerate(lvls):
        hi = lvls[i + 1]["min"] - 1 if i + 1 < len(lvls) else 100
        cur = l["min"] <= score <= hi
        out.append(f'<div class="seg{" cur" if cur else ""}"><span class="bar lvl-{l["label"].lower()} pat-{l["pattern"]}"></span>'
                   f'<span class="seg-label">{"▼ " if cur else ""}{esc(l["label"])}</span><span class="seg-range num">{l["min"]}–{hi}</span></div>')
    out.append("</div>")
    return "".join(out)


def host(u):
    try: return urlparse(u).netloc.replace("www.", "") or u
    except Exception: return u


def sources_cell(r):
    urls = list(dict.fromkeys(r.get("sourceUrls") or ([r["sourceUrl"]] if r.get("sourceUrl") else [])))
    if not urls:
        note = "Gap note (absence finding); no source URL in feed." if r["_class"] == "inference" else "No source URL in feed. Treat with caution."
        return f'<span class="nosrc"><span aria-hidden="true">⚠</span> NO SOURCE · {esc(note)}</span>'
    items = "".join(f'<li><a href="{esc(u)}" rel="noopener nofollow" target="_blank">{esc(host(u))}</a></li>' for u in urls)
    return f'<ol class="srcs">{items}</ol>'


def verified_cell(r):
    lv = r.get("lastVerified")
    if not lv: return '<span class="muted">not stated</span>'
    if "T" in lv:
        return f'<time datetime="{esc(lv)}">{esc(utc_to_pt(lv))}</time>'
    return f'<time datetime="{esc(lv)}">{esc(lv)}</time> <span class="tz">PT date</span>'


def notes_block(r):
    n = r.get("notes")
    if not n: return ""
    parts = n if isinstance(n, list) else [p.strip() for p in str(n).split(" | ") if p.strip()]
    lis = "".join(f"<li>{linkify(p, r['id'])}</li>" for p in parts)
    return f'<details class="notes"><summary>Notes</summary><ul>{lis}</ul></details>'


def class_cell(r):
    out = [badge_class(r["_class"])]
    if r["_relabel"]:
        out.append(f'<div class="relabel">Relabeled FACT → UNCONFIRMED by SitingDash ({esc(r["_relabel"]["rule"])}): {esc(r["_relabel"]["reason"])}</div>')
    elif r["_class"] == "unconfirmed" and r.get("sourceFactType") and r["sourceFactType"] != "verified":
        out.append(f'<div class="relabel">SitingIntel: source type “{esc(r["sourceFactType"])}”</div>')
    if r["_section"] == "sentimentTimeline" and r.get("toneClass"):
        out.append(f'<div class="relabel">Tone: {esc(r["toneClass"])}</div>')
    fl = FLAGGED_BY.get(r["id"])
    if fl:
        out.append('<div class="relabel">See ' + ", ".join(f'<a href="#{esc(f)}">{esc(f.split("-oh-")[1])}</a>' for f in fl) + "</div>")
    return "".join(out)


def placement_block(r):
    out = ""
    for table_, kind, word in ((PLACEMENT, "place", "COUNTY PLACEMENT UNCERTAIN"), (MULTI, "multi", "SPANS MULTIPLE COUNTIES")):
        if r["id"] in table_:
            note, flags = table_[r["id"]]
            fl = ", ".join(f'<a href="{"" if REC[f]["_county"] == r["_county"] else "../" + REC[f]["_county"] + "/"}#{esc(f)}">{esc(f)}</a>' for f in flags)
            out += (f'<div class="placement {kind}"><span class="badge {kind}"><span class="ico" aria-hidden="true">⚑</span>{word}</span> '
                    f'<span class="pl-text">{esc(note)} See {fl}.</span></div>')
    return out


def id_cell(r, main_html):
    return f'{main_html}{placement_block(r)}<div class="rid"><code>{esc(r["id"])}</code></div>{notes_block(r)}'


def opt(v, empty="—"):
    return esc(v) if v not in (None, "", []) else f'<span class="muted">{empty}</span>'


def kv_obj(o):
    if not o: return '<span class="muted">—</span>'
    if isinstance(o, dict):
        rows = []
        for k, v in o.items():
            if v in (None, "", []): continue
            if isinstance(v, list): v = "; ".join(map(str, v))
            nice = re.sub(r"([a-z])([A-Z])", r"\1 \2", k).replace("_", " ")
            rows.append(f"<li><span class=\"k\">{esc(nice)}:</span> {esc(v)}</li>")
        return f'<ul class="kv">{"".join(rows)}</ul>' if rows else '<span class="muted">—</span>'
    return esc(o)


def date_cell(d, note=None):
    if not d: return '<span class="muted">not stated</span>'
    s = f'<time datetime="{esc(d)}" class="num">{esc(d)}</time>'
    if note: s += f'<div class="muted small">{esc(note)}</div>'
    return s


def status_chip(s):
    if not s: return '<span class="muted">—</span>'
    return f'<span class="chip">{esc(str(s).replace("_", " "))}</span>'


# ---- ballots
NOTE_PCT = re.compile(r'"(yes_pct|for_pct|no_pct|against_pct)"\s*:\s*([0-9.]+)')


def ballot_pct(r):
    if r.get("yesPct") is not None:
        return r["yesPct"], r.get("noPct"), "structured", None
    y, n = r.get("yes"), r.get("no")
    if isinstance(y, (int, float)) and isinstance(n, (int, float)) and (y + n) > 0:
        return y / (y + n) * 100, n / (y + n) * 100, "computed", "COMPUTED FROM YES/NO"
    notes = r.get("notes") or ""
    # only top-level vote detail values (skip unofficial election-night sub-objects)
    vd = re.search(r"vote detail: (\{.*?\})(?: \||$)", notes)
    if vd:
        try:
            d = json.loads(vd.group(1))
            yp = d.get("yes_pct", d.get("for_pct")); np_ = d.get("no_pct", d.get("against_pct"))
            if yp is not None:
                return yp, np_, "notes", "FROM NOTES · NOT IN STRUCTURED FEED"
        except Exception:
            pass
    return None, None, None, None


def cert_label(r):
    c = r.get("certification")
    note = r.get("certificationNote") or ""
    if c == "certified":
        m = re.search(r"Certified (\d{4}-\d{2}-\d{2})", note)
        return f'<span class="badge cert cert-ok"><span class="ico" aria-hidden="true">✓</span>CERTIFIED{(" " + m.group(1)) if m else ""}</span>'
    if c == "unofficial":
        return '<span class="badge cert cert-unoff"><span class="ico" aria-hidden="true">◐</span>UNOFFICIAL</span>'
    if c:
        return f'<span class="badge cert">{esc(c.upper())}</span>'
    if r.get("result") == "pending":
        return '<span class="badge cert cert-pending"><span class="ico" aria-hidden="true">…</span>NOT YET VOTED</span>'
    if re.search(r"election-night|news reporting|unofficial|preliminary|not retrieved", note + " " + (r.get("notes") or ""), re.I):
        return ('<span class="badge cert cert-unoff" title="No certification field; the record\'s certification note or notes say the figures are '
                'election-night/news reporting and the official canvass was not retrieved"><span class="ico" aria-hidden="true">◐</span>UNOFFICIAL · PER SOURCE TEXT</span>')
    return '<span class="badge cert"><span class="ico" aria-hidden="true">–</span>CERTIFICATION NOT STATED</span>'


def ballot_bar(r):
    yp, np_, src, tag = ballot_pct(r)
    if yp is None:
        return '<span class="muted">No percentage in feed</span>'
    np_ = np_ if np_ is not None else 100 - yp
    word = {"structured": "", "computed": tag, "notes": tag}[src]
    tagh = f'<span class="badge tag">{esc(word)}</span>' if word else ""
    return (f'<div class="tally" role="img" aria-label="Yes {yp:.2f} percent, No {np_:.2f} percent">'
            f'<div class="tally-bar"><span class="yes" style="width:{yp:.2f}%"></span><span class="no" style="width:{np_:.2f}%"></span></div>'
            f'<div class="tally-text"><span>Yes <b class="num">{yp:.2f}%</b></span> <span>No <b class="num">{np_:.2f}%</b></span></div></div>{tagh}')


# ---------------------------------------------------------------- section tables
def tr(r, cells):
    sec = SEC_SLUG[r["_section"]]
    extra = f' data-sev="{esc(r.get("_sev") or "unrated")}"' if r["_section"] == "redFlags" else ""
    return (f'<tr id="{esc(r["id"])}" data-class="{esc(r["_class"])}"{extra}>' +
            "".join(f"<td>{c}</td>" for c in cells) +
            f'<td class="c-class">{class_cell(r)}</td><td class="c-src">{sources_cell(r)}</td><td class="c-ver">{verified_cell(r)}</td></tr>')


TAIL = ["Class", "Sources", "Last verified"]


def table(key, heads, rows_html, caption):
    th = "".join(f'<th scope="col">{esc(h)}</th>' for h in heads + TAIL)
    return (f'<div class="table-wrap"><table class="data" data-section="{key}"><caption class="sr-only">{esc(caption)}</caption>'
            f'<thead><tr>{th}</tr></thead><tbody>{"".join(rows_html)}</tbody></table></div>')


def milestones(ms):
    if not ms: return ""
    lis = []
    for m in ms:
        d = m.get("date") or "date n/a"
        t = f'<span class="num">{esc(d)}</span> · {esc(m.get("description") or m.get("type"))}'
        if m.get("result"): t += f" → {esc(m['result'])}"
        if m.get("sourceClass") and m["sourceClass"] != "fact": t += f' <span class="mini">[{esc(m["sourceClass"])}]</span>'
        if m.get("sourceUrl"): t += f' <a href="{esc(m["sourceUrl"])}" rel="noopener nofollow" target="_blank">source</a>'
        lis.append(f"<li>{t}</li>")
    return f'<details class="notes"><summary>Milestones ({len(ms)})</summary><ul>{"".join(lis)}</ul></details>'


def sec_outcomes(rows):
    out = []
    for r in rows:
        rec = r.get("record") or {}
        dec = opt(r.get("decision"))
        bits = []
        if r.get("decisionDate"): bits.append(f'<span class="num">{esc(r["decisionDate"])}</span>')
        if r.get("body"): bits.append(esc(r["body"]))
        if rec.get("yes") is not None or rec.get("no") is not None: bits.append(f'Vote <span class="num">{esc(rec.get("display"))}</span>')
        if bits: dec += f'<div class="muted small">{" · ".join(bits)}</div>'
        out.append(tr(r, [id_cell(r, f'<strong>{esc(r.get("projectName"))}</strong><div class="muted small">{esc(r.get("projectType"))}</div>'),
                          status_chip(r.get("status")), dec + milestones(r.get("milestones"))]))
    return table("projectOutcomes", ["Project", "Status", "Decision and milestones"], out, "Project outcomes")


def sec_actions(rows):
    out = []
    for r in rows:
        eff = opt(r.get("effect"))
        if r.get("expires"): eff += f'<div class="small">Expires <span class="num">{esc(r["expires"])}</span></div>'
        st = status_chip(r.get("status"))
        if r.get("statusNote"): st += f'<div class="muted small">{esc(r["statusNote"])}</div>'
        out.append(tr(r, [id_cell(r, f'<strong>{esc(r.get("title"))}</strong>'), esc(r.get("jurisdiction")),
                          status_chip(r.get("actionType")), st, date_cell(r.get("date"), r.get("dateNote")),
                          kv_obj(r.get("voteSummary")), eff]))
    return table("regulatoryActions", ["Action", "Jurisdiction", "Type", "Status", "Date", "Vote", "Effect"], out, "Regulatory actions")


def sec_ballots(rows):
    out = []
    for r in rows:
        certified = r.get("certification") == "certified"
        np_word = "Not published" if certified else "Not in feed"
        tb = fmt_num(r.get("totalBallots")) or f'<span class="muted">{np_word}</span>'
        to = (fmt_num(r.get("turnout")) + "%") if r.get("turnout") is not None else f'<span class="muted">{np_word}</span>'
        cert = cert_label(r)
        if r.get("certificationNote"): cert += f'<div class="muted small">{esc(r["certificationNote"])}</div>'
        title = f'<strong>{esc(r.get("title"))}</strong>'
        if r.get("subjectThreshold"): title += f'<div class="muted small">Threshold: {esc(r["subjectThreshold"])}</div>'
        out.append(tr(r, [id_cell(r, title), esc(r.get("jurisdiction")), date_cell(r.get("electionDate"), r.get("dateNote")),
                          status_chip(r.get("result")),
                          f'<span class="num">{fmt_num(r.get("yes")) or "—"}</span>', f'<span class="num">{fmt_num(r.get("no")) or "—"}</span>',
                          ballot_bar(r), cert, f'<span class="num">{tb}</span>', f'<span class="num">{to}</span>']))
    return table("ballotMeasures", ["Measure", "Jurisdiction", "Election", "Result", "Yes", "No", "Share", "Certification", "Total ballots", "Turnout"], out, "Ballot measures")


def sec_votes(rows):
    out = []
    for r in rows:
        t = r.get("tally") or {}
        mv = []
        if r.get("movedBy"): mv.append(f"Moved: {esc(r['movedBy'])}")
        if r.get("secondedBy"): mv.append(f"Second: {esc(r['secondedBy'])}")
        if r.get("recused"): mv.append(f"Recused: {esc(', '.join(map(str, r['recused'])))}")
        rc = r.get("rollCall") or []
        rch = ""
        if rc:
            rch = '<details class="notes"><summary>Roll call (' + str(len(rc)) + ')</summary><ul>' + "".join(
                f"<li>{esc(x.get('member'))}: <b>{esc(x.get('vote'))}</b></li>" for x in rc) + "</ul></details>"
        matter = f'<strong>{esc(r.get("matter") or r.get("label"))}</strong>'
        if r.get("motionText"): matter += f'<div class="muted small">Motion: {esc(r["motionText"])}</div>'
        out.append(tr(r, [id_cell(r, matter), esc(r.get("body")), date_cell(r.get("meetingDate"), r.get("dateNote")),
                          opt(r.get("result")), f'<span class="num">{esc(t.get("display") or "—")}</span>',
                          ("<br>".join(mv) or '<span class="muted">—</span>') + rch]))
    return table("councilVotes", ["Matter", "Body", "Meeting", "Result", "Tally", "Motion and roll call"], out, "Council votes")


def sec_sentiment(rows):
    rows = sorted(rows, key=lambda r: (r.get("date") is None, r.get("date") or "", r["id"]))
    out = []
    for r in rows:
        tone = r.get("tone")
        oppose = bool(re.search("oppos", tone or "", re.I))
        tone_h = f'<span class="chip tone{" tone-opp" if oppose else ""}">{"✕ " if oppose else ""}{esc((tone or "—").replace("_", " "))}</span>'
        out.append(tr(r, [date_cell(r.get("date"), r.get("dateNote")), id_cell(r, f'<strong>{esc(r.get("headline"))}</strong><div class="muted small">{esc(r.get("periodLabel"))}</div>'),
                          tone_h, f'<span class="num">{fmt_num(r.get("volume")) or "—"}</span>']))
    return table("sentimentTimeline", ["Date", "Headline", "Tone (inference)", "Volume"], out, "Sentiment timeline, oldest first")


def sec_flags(rows):
    out = []
    for r in rows:
        ev = r.get("evidence") or []
        evh = []
        for e in ev:
            if isinstance(e, str) and e in REC: evh.append(f'<li>Record <a href="#{esc(e)}">{esc(e)}</a></li>')
            elif isinstance(e, str) and e.startswith("http"): evh.append(f'<li><a href="{esc(e)}" rel="noopener nofollow" target="_blank">{esc(host(e))}</a></li>')
            else: evh.append(f"<li>{esc(e)}</li>")
        same = ev and all(isinstance(e, str) and e.startswith("http") for e in ev) and list(dict.fromkeys(ev)) == list(dict.fromkeys(r.get("sourceUrls") or []))
        evc = '<span class="muted">Same as sources</span>' if same else (f'<ul class="kv">{"".join(evh)}</ul>' if evh else '<span class="muted">—</span>')
        sev = badge_sev(r)
        if r.get("_sevBasis"): sev += f'<div class="muted small">{esc(r["_sevBasis"])}</div>'
        out.append(tr(r, [sev, id_cell(r, f'<strong>{esc(r.get("title"))}</strong>'), linkify(r.get("summary") or "", r["id"]), evc]))
    return table("redFlags", ["Severity", "Flag", "Summary", "Evidence"], out, "Red flags")


def sec_benefits(rows):
    out = []
    for r in rows:
        terms = r.get("terms") or {}
        th = kv_obj(terms) if any(k != "otherTerms" for k in terms) or len(terms.get("otherTerms", [])) > 1 or (terms.get("otherTerms") and terms["otherTerms"][0] != r.get("commitment")) else '<span class="muted">same as commitment</span>'
        out.append(tr(r, [id_cell(r, f'<strong>{esc(r.get("label"))}</strong>'), esc(r.get("projectName")),
                          date_cell(r.get("date") or (str(r["year"]) if r.get("year") else None), r.get("dateNote")),
                          opt(r.get("commitment")), th, status_chip(r.get("status"))]))
    return table("communityBenefitPrecedents", ["Precedent", "Project", "Date", "Commitment", "Terms", "Status"], out, "Community benefit precedents")


SEC_FN = {"projectOutcomes": sec_outcomes, "regulatoryActions": sec_actions, "ballotMeasures": sec_ballots,
          "councilVotes": sec_votes, "sentimentTimeline": sec_sentiment, "redFlags": sec_flags,
          "communityBenefitPrecedents": sec_benefits}

# ---------------------------------------------------------------- CSV
def cellval(v):
    if v is None: return ""
    if isinstance(v, list) and all(isinstance(x, (str, int, float)) for x in v): return " | ".join(map(str, v))
    if isinstance(v, (dict, list)): return json.dumps(v, ensure_ascii=False)
    return v


def write_csv(path, header, rows):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    for row in rows: w.writerow([cellval(x) for x in row])
    path.write_text(buf.getvalue(), encoding="utf-8")


DL = ROOT / "downloads"; DL.mkdir(exist_ok=True)
for old in DL.glob("*.csv"): old.unlink()
DOWNLOADS = {}  # county -> [(file, label)]
combined = []
COMMON = ["county", "section", "id", "title", "date", "status", "sourceClass", "feedSourceClass", "sitingdashRelabel",
          "severity", "severityRule", "severitySource", "sourceUrls", "lastVerified", "lastVerifiedPrecision", "notes"]
for c in FEED["counties"]:
    DOWNLOADS[c["id"]] = []
    for key, num, title, _ in SECTIONS:
        rows = c.get(key, [])
        keys = []
        for r in rows:
            for k in r:
                if not k.startswith("_") and k not in keys and k != "severityRule": keys.append(k)
        header = ["county"] + keys + ["sitingdashSourceClass", "sitingdashRelabel"] + (["sitingdashSeverity", "sitingdashSeveritySource"] if key == "redFlags" else [])
        data = []
        for r in rows:
            row = [c["id"]] + [r.get(k) for k in keys] + [r["_class"], (r["_relabel"] or {}).get("reason")]
            if key == "redFlags": row += [r.get("_sev"), r.get("_sevSource")]
            data.append(row)
            combined.append([c["id"], key, r["id"], label_of(r),
                             r.get("date") or r.get("electionDate") or r.get("meetingDate") or r.get("decisionDate"),
                             r.get("status") or r.get("result") or r.get("tone"), r["_class"], r.get("sourceClass"),
                             (r["_relabel"] or {}).get("reason"), r.get("_sev"), r.get("_sevRule"), r.get("_sevSource"),
                             r.get("sourceUrls"), r.get("lastVerified"), r.get("lastVerifiedPrecision"), r.get("notes")])
        fn = f"{c['id']}-{SEC_SLUG[key]}.csv"
        write_csv(DL / fn, header, data)
        DOWNLOADS[c["id"]].append((fn, f"{num} {title.split(':')[0]} ({len(rows)} rows)"))
write_csv(DL / "ohio-pilot-all-records.csv", COMMON, combined)
TOTAL = len(combined)

(ROOT / "data/risk-scores.json").write_text(json.dumps({
    "name": "sitingdash-risk-scores", "label": RUB["label"], "rubric": "data/risk-rubric.json", "rubricVersion": RUB["version"],
    "builtOn": BUILD_DATE + " PT", "feedGeneratedAt": {f: d["meta"]["generatedAt"] for f, d in zip(FEED_FILES, FEEDS)}, "overall": OVERALL,
    "counties": {k: {kk: vv for kk, vv in v.items()} for k, v in RISK.items()}}, indent=1, ensure_ascii=False) + "\n")

# ---------------------------------------------------------------- page shell
THEME_INIT = ("(function(){var d=document.documentElement,t;try{t=localStorage.getItem('sd-theme')}catch(e){}"
              "if(t!=='civic'&&t!=='terminal'){t=(window.matchMedia&&matchMedia('(prefers-color-scheme: dark)').matches)?'terminal':'civic'}"
              "d.setAttribute('data-theme',t)})();")


def page(rel, url, title, desc, body, jsonld, extra_head=""):
    ld = json.dumps(jsonld, ensure_ascii=False, indent=1).replace("</", "<\\/")
    return f"""<!doctype html>
<html lang="en" data-theme="civic">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<meta name="robots" content="index, follow">
<link rel="canonical" href="{url}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="SitingDash">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{url}">
<meta name="twitter:card" content="summary">
<meta name="color-scheme" content="light dark">
<script>{THEME_INIT}</script>
<link rel="icon" href="{rel}favicon.svg" type="image/svg+xml">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&amp;family=JetBrains+Mono:wght@400;600;700&amp;display=swap">
<link rel="stylesheet" href="{rel}css/style.css">
{extra_head}<script type="application/ld+json">
{ld}
</script>
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
{body}
<script src="{rel}js/app.js" defer></script>
</body>
</html>
"""


def header(rel, current):
    nav = [("", "Ohio overview", "overview")] + [(f"{c['id']}/", c["name"], c["id"]) for c in FEED["counties"]]
    links = "".join(f'<a href="{rel}{h}"{" aria-current=\"page\"" if k == current else ""}>{esc(t)}</a>' for h, t, k in nav)
    return f"""<header class="site-head">
 <div class="wrap head-row">
  <a class="logo" href="{rel}"><span class="logo-mark" aria-hidden="true">▚</span><span class="logo-text">SitingDash</span></a>
  <p class="tagline">Where data centers get approved, stalled or stopped, with every claim sourced and dated.</p>
  <button type="button" class="theme-toggle" id="theme-toggle" aria-pressed="false" hidden>
   <span class="tt-ico" aria-hidden="true">◐</span> <span class="tt-label">Theme: Civic</span></button>
 </div>
 <nav class="wrap county-nav" aria-label="Counties">{links}</nav>
</header>"""


def status_banner(county=None):
    m = county["_meta"] if county else FEED["meta"]
    sch = county["_schema"] if county else FEED["schema"]
    if county is None:
        ms = [d["meta"] for d in FEEDS]
        m = dict(ms[0]); m["disclaimer"] = " ".join(x["disclaimer"] for x in ms)
        m["generatedAt"] = max(x["generatedAt"] for x in ms)
    return (f'<div class="banner" role="note"><span class="badge chip-status">{esc(m["status"].upper())}</span> '
            f'<span class="badge chip-status">{esc(m["dataState"].replace("_", " ").upper())}</span> '
            f'{esc(m["disclaimer"])} Feed: SitingIntel schema {esc(sch["version"])}, generated '
            f'<time datetime="{esc(m["generatedAt"])}">{esc(utc_to_pt(m["generatedAt"]))}</time>.</div>')


def legend():
    return ('<div class="legend" aria-label="Legend"><span class="legend-h">Legend:</span> ' + " ".join(badge_class(k) for k in CLS) +
            ' <span class="sep" aria-hidden="true">|</span> Severity: '
            + " ".join(f'<span class="badge sev sev-{s}"><span class="ico" aria-hidden="true">{SEV[s][0]}</span>{SEV[s][1]}</span>' for s in SEV)
            + ' <span class="badge sev sev-none"><span class="ico" aria-hidden="true">○</span>UNRATED</span>'
            ' <span class="muted small">Severity is always an inference (SitingDash rubric), whoever applied it.</span></div>')


def footer(rel):
    return f"""<footer class="site-foot"><div class="wrap">
<p>SitingDash Ohio pilot (4 counties) · Data compiled by SitingIntel from public documents and local news (no paid sources). Labels, severity and risk scores are SitingDash inferences, documented in <a href="https://github.com/winecoolermike/sitingdash/blob/main/SCHEMA.md">SCHEMA.md</a>. Built <time datetime="{BUILD_DATE}">{BUILD_DATE}</time> (PT).</p>
<p><a href="{rel}data/ohio-pilot.json">Raw JSON: Licking and Delaware</a> · <a href="{rel}data/ohio-phase2.json">Raw JSON: Franklin and Union</a> · <a href="{rel}data/sitingdash-overrides.json">SitingDash overlay</a> · <a href="{rel}data/risk-rubric.json">Risk rubric</a> · <a href="{rel}data/risk-scores.json">Risk scores</a> · <a href="{rel}downloads/ohio-pilot-all-records.csv">All records (CSV)</a> · <a href="https://github.com/winecoolermike/sitingdash">Source code</a></p>
</div></footer>"""


def dist(fn, fmt, name):
    return {"@type": "DataDownload", "name": name, "encodingFormat": fmt, "contentUrl": BASE + fn}


def components_table(rk, rel_county=""):
    rows = []
    for c in rk["components"]:
        if c["detail"]:
            d = c["detail"]
            inp = f'{d["matched"]} of {d["of"]} entries lean opposed (weighted share {d["weightedShare"]*100:.1f}%)'
            ids = ", ".join(f'<a href="{rel_county}#{esc(i["id"])}">{esc(i["id"].split("-oh-")[1])}</a>' for i in c["inputs"])
            if ids: inp += f'<details class="notes"><summary>Entries</summary><p>{ids}</p></details>'
        elif c["inputs"]:
            inp = "<ul class=\"kv\">" + "".join(
                f'<li><a href="{rel_county}#{esc(i["id"])}">{esc(i["id"].split("-oh-")[1])}</a> {badge_class(i["class"])} <span class="num">{i["base"]}×{i["mult"]} = {i["points"]}</span></li>'
                for i in c["inputs"]) + "</ul>"
        else:
            inp = '<span class="muted">none in records</span>'
        capnote = ' <span class="small">(capped)</span>' if c["capped"] else ""
        rows.append(f'<tr><th scope="row">{esc(c["label"])}<div class="muted small">{esc(c["explain"])}</div></th><td>{inp}</td>'
                    f'<td class="r"><span class="num">{c["raw"]:g}</span></td><td class="r"><span class="num">{c["cap"]}</span></td>'
                    f'<td class="r"><b class="num">{c["points"]:g}</b>{capnote}</td></tr>')
    return (f'<div class="table-wrap"><table class="data score-table"><caption class="sr-only">Risk score components for {esc(rk["name"])}</caption>'
            '<thead><tr><th scope="col">Component</th><th scope="col">Inputs from records</th><th scope="col" class="r">Raw</th><th scope="col" class="r">Cap</th><th scope="col" class="r">Points</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody><tfoot><tr><th scope="row" colspan="4">Total (rounded, 0–100)</th><td class="r"><b class="num">{rk["score"]}</b></td></tr></tfoot></table></div>')


def method_section(rel):
    lv = "".join(f'<li>{risk_pill(None, l["label"])} <span class="num">{l["min"]}–{(RUB["levels"][i+1]["min"]-1) if i+1 < len(RUB["levels"]) else 100}</span></li>' for i, l in enumerate(RUB["levels"]))
    comps = "".join(f'<tr><th scope="row">{esc(c["label"])}</th><td>{esc(c["explain"])}</td><td class="r"><span class="num">{c["cap"]}</span></td></tr>' for c in RUB["components"])
    conf = ", ".join(f"{k} ×{v}" for k, v in CONF.items())
    return f"""<section class="card" id="method" aria-labelledby="h-method">
<h2 id="h-method">How this score works</h2>
<p>The risk score is a <strong>SitingDash estimate (inference)</strong>, not a fact from any source. SitingIntel's records contain no score. <code>tools/build.py</code> computes it the same way every time from the records on the county pages, using the constants in <a href="{rel}data/risk-rubric.json">risk-rubric.json</a> (version {esc(RUB["version"])}). Higher means more local resistance or legal and regulatory friction for new data-center siting.</p>
<ol>
<li>Each component adds points for matching records. Each record counts at its confidence: {esc(conf)}. Unconfirmed and inference inputs count at half weight.</li>
<li>Each component is capped. The caps add up to 100.</li>
<li>The total is rounded and mapped to five levels, always shown as a word, a pip count (1 to 5 filled bars) and a fill pattern as well as a color.</li>
<li>{esc(RUB["overall"]["explain"])}</li>
</ol>
<div class="table-wrap"><table class="data"><caption class="sr-only">Score components and caps</caption><thead><tr><th scope="col">Component</th><th scope="col">What counts</th><th scope="col" class="r">Cap</th></tr></thead><tbody>{comps}</tbody></table></div>
<h3>Levels</h3><ul class="levels">{lv}</ul>
<p class="muted">Known limits: the same real-world event can appear in more than one record (for example, a moratorium and a red flag about it, or two flags about one appeal). Caps limit how much that can inflate a score. Severity ratings come from SitingIntel using the SitingDash rubric, or from SitingDash where noted, and are always inferences.</p>
</section>"""


# ---------------------------------------------------------------- county pages
def county_counts(c):
    return {k: len(c.get(k, [])) for k, *_ in SECTIONS}


for c in FEED["counties"]:
    cid = c["id"]; rk = RISK[cid]; rel = "../"; url = f"{BASE}{cid}/"
    n = sum(county_counts(c).values())
    secs = []
    for key, num, title, sub in SECTIONS:
        rows = c.get(key, [])
        cls = {k: sum(1 for r in rows if r["_class"] == k) for k in CLS}
        lvs = sorted({r.get("lastVerified") for r in rows if r.get("lastVerified")})
        lvtxt = f"{lvs[0]} to {lvs[-1]}" if len(lvs) > 1 else (lvs[0] if lvs else "not stated")
        secs.append(f"""<section class="card data-sec" id="sec-{SEC_SLUG[key]}" aria-labelledby="h-{SEC_SLUG[key]}">
<div class="sec-head"><h2 id="h-{SEC_SLUG[key]}"><span class="sec-num num">{num}</span> {esc(title)}</h2>
<p class="sec-sub">{esc(sub)} <span class="count num">{len(rows)}</span> records · {cls['fact']} fact · {cls['inference']} inference · {cls['unconfirmed']} unconfirmed · last verified {esc(lvtxt)} (PT dates) · <a href="{rel}downloads/{cid}-{SEC_SLUG[key]}.csv">CSV</a></p></div>
{SEC_FN[key](rows) if rows else '<p class="muted">No records in feed.</p>'}
</section>""")
    dls = "".join(f'<li><a href="{rel}downloads/{fn}" download>{esc(lbl)}</a></li>' for fn, lbl in DOWNLOADS[cid])
    others = [x for x in FEED["counties"] if x["id"] != cid]
    body = f"""{header(rel, cid)}
<main id="main" class="wrap">
{status_banner(c)}
<section class="card hero" aria-labelledby="h-county">
 <h1 id="h-county">{esc(c["name"])}, Ohio <span class="muted small">FIPS <span class="num">{esc(c["fips"])}</span></span></h1>
 <p class="muted">{n} sourced records · county data last verified <time datetime="{esc(c["lastVerified"])}">{esc(c["lastVerified"])}</time> (PT date) · Compare: {" · ".join(f'<a href="{rel}{o["id"]}/">{esc(o["name"])}</a>' for o in others)}</p>
 <div class="risk-block">
  <div class="risk-head"><span class="risk-k">Siting risk</span>{risk_pill(rk["score"], rk["level"], True)}<span class="badge est"><span class="ico" aria-hidden="true">≈</span>SitingDash estimate (inference)</span></div>
  <p class="plain">{esc(rk["plain"])}</p>
  {risk_scale(rk["score"])}
  <details class="notes score-details"><summary>Score breakdown ({len(rk["components"])} components)</summary>{components_table(rk)}<p class="small"><a href="{rel}#method">How this score works</a></p></details>
 </div>
</section>
{legend()}
<div class="toolbar" id="toolbar" hidden>
 <fieldset><legend>Show</legend>
  <label><input type="checkbox" data-filter-class="fact" checked> ✓ Fact</label>
  <label><input type="checkbox" data-filter-class="inference" checked> ≈ Inference</label>
  <label><input type="checkbox" data-filter-class="unconfirmed" checked> ? Unconfirmed</label>
 </fieldset>
 <label class="search">Search records <input type="search" id="q" placeholder="e.g. moratorium, Pataskala"></label>
 <button type="button" id="notes-toggle" aria-pressed="false">Expand all notes</button>
 <span class="muted small" id="filter-status" aria-live="polite"></span>
</div>
<nav class="toc" aria-label="Sections"><ol>{"".join(f'<li><a href="#sec-{SEC_SLUG[k]}"><span class="num">{num}</span> {esc(t.split(":")[0])}</a></li>' for k, num, t, _ in SECTIONS)}</ol></nav>
{"".join(secs)}
<section class="card" id="downloads" aria-labelledby="h-dl"><h2 id="h-dl">Downloads: {esc(c["name"])}</h2>
<ul class="dl">{dls}<li><a href="{rel}{c["_file"]}">Raw SitingIntel JSON ({esc(" and ".join(x["name"].replace(" County","") for x in FEED["counties"] if x["_file"] == c["_file"]))})</a></li><li><a href="{rel}data/sitingdash-overrides.json">SitingDash overlay JSON</a></li><li><a href="{rel}downloads/ohio-pilot-all-records.csv" download>All records, all 4 counties (CSV)</a></li></ul></section>
</main>
{footer(rel)}"""
    desc = (f"{c['name']}, Ohio data-center siting record: {n} sourced records on project outcomes, moratoria and bans, ballot measures, "
            f"council votes, sentiment and red flags. Siting risk {rk['level']} · {rk['score']}/100 (SitingDash estimate).")
    ld = {"@context": "https://schema.org", "@type": "Dataset", "name": f"SitingDash: {c['name']}, Ohio data-center siting records",
          "description": desc, "url": url, "isAccessibleForFree": True, "dateModified": c["lastVerified"],
          "temporalCoverage": "2020-01-01/2026-11-26",
          "spatialCoverage": {"@type": "Place", "name": f"{c['name']}, Ohio", "identifier": f"FIPS {c['fips']}"},
          "keywords": ["data center siting", "moratorium", "ballot measure", "zoning", c["name"], "Ohio"],
          "creator": {"@type": "Organization", "name": "SitingIntel"},
          "publisher": {"@type": "Organization", "name": "SitingDash", "url": BASE},
          "isPartOf": {"@type": "Dataset", "name": "SitingDash Ohio pilot", "url": BASE},
          "variableMeasured": [t.split(":")[0] for _, _, t, _ in SECTIONS],
          "distribution": [dist(f"downloads/{fn}", "text/csv", lbl) for fn, lbl in DOWNLOADS[cid]] +
                          [dist(c["_file"], "application/json", "Raw SitingIntel JSON (" + " and ".join(x["name"].replace(" County", "") for x in FEED["counties"] if x["_file"] == c["_file"]) + ")"),
                           dist("downloads/ohio-pilot-all-records.csv", "text/csv", "All records, all 4 counties (combined CSV)")]}
    (ROOT / cid).mkdir(exist_ok=True)
    (ROOT / cid / "index.html").write_text(page(rel, url, f"{c['name']}, Ohio: data-center siting record and risk · SitingDash", desc, body, ld))

# ---------------------------------------------------------------- overview
rel = ""
cards = []
for c in FEED["counties"]:
    rk = RISK[c["id"]]; cc = county_counts(c)
    cards.append(f"""<article class="card county-card" aria-labelledby="h-{c['id']}">
<h3 id="h-{c['id']}"><a href="{c['id']}/">{esc(c['name'])}</a></h3>
<div class="risk-head">{risk_pill(rk['score'], rk['level'], True)}<span class="badge est"><span class="ico" aria-hidden="true">≈</span>SitingDash estimate (inference)</span></div>
<p class="plain">{esc(rk['plain'])}</p>
<p class="muted small"><span class="num">{sum(cc.values())}</span> records · last verified <time datetime="{esc(c['lastVerified'])}">{esc(c['lastVerified'])}</time> (PT date)</p>
<details class="notes score-details"><summary>Score breakdown</summary>{components_table(rk, c['id'] + '/')}</details>
<p><a class="btn" href="{c['id']}/">Open {esc(c['name'])} →</a></p>
</article>""")
count_rows = "".join(
    f'<tr><th scope="row">{esc(t.split(":")[0])}</th>' + "".join(f'<td class="r"><span class="num">{len(c.get(k, []))}</span></td>' for c in FEED["counties"]) +
    f'<td class="r"><b class="num">{sum(len(c.get(k, [])) for c in FEED["counties"])}</b></td></tr>' for k, _, t, _ in SECTIONS)
cls_tot = {k: sum(1 for r in REC.values() if r["_class"] == k) for k in CLS}
dl_all = "".join(f'<li><a href="{c["id"]}/#downloads">{esc(c["name"])} CSVs (7 sections)</a></li>' for c in FEED["counties"])
NAMES = [c["name"].replace(" County", "") for c in FEED["counties"]]
NAMES_TXT = ", ".join(NAMES[:-1]) + ", and " + NAMES[-1]
SCORE_TXT = ", ".join(f"{c['name'].replace(' County', '')} {RISK[c['id']]['score']}" for c in FEED["counties"])
ov_body = f"""{header(rel, "overview")}
<main id="main" class="wrap">
<script>(function(){{var h=(location.hash||'').slice(1);if(h==='licking-oh'||h==='delaware-oh'||h==='franklin-oh'||h==='union-oh'){{location.replace('./'+h+'/');}}}})();</script>
{status_banner()}
<section class="card hero" aria-labelledby="h-ov">
 <h1 id="h-ov">Ohio pilot: {esc(NAMES_TXT)} counties</h1>
 <p class="lede">SitingDash tracks where data centers get approved, stalled or stopped: project outcomes, moratoria and bans, ballot results, council votes, public sentiment and red flags. Every record shows whether it is a fact, an inference or unconfirmed, with sources and a last-verified date.</p>
 <div class="risk-block">
  <div class="risk-head"><span class="risk-k">Ohio pilot risk</span>{risk_pill(OVERALL['score'], OVERALL['level'], True)}<span class="badge est"><span class="ico" aria-hidden="true">≈</span>SitingDash estimate (inference)</span></div>
  <p class="plain">Plain average of the four county scores ({esc(SCORE_TXT)}) = <span class="num">{OVERALL['mean']:.2f}</span>, rounded half up. Each county counts equally, whatever its number of records.</p>
  {risk_scale(OVERALL['score'])}
 </div>
</section>
<section aria-labelledby="h-counties"><h2 id="h-counties" class="sr-only">Counties</h2><div class="grid2">{"".join(cards)}</div></section>
{method_section(rel)}
<section class="card" aria-labelledby="h-counts"><h2 id="h-counts">What is in the data</h2>
<div class="table-wrap"><table class="data"><caption class="sr-only">Record counts by section and county</caption><thead><tr><th scope="col">Section</th>{"".join(f'<th scope="col" class="r">{esc(c["name"])}</th>' for c in FEED["counties"])}<th scope="col" class="r">Total</th></tr></thead>
<tbody>{count_rows}</tbody><tfoot><tr><th scope="row">All records</th>{"".join(f'<td class="r"><b class="num">{sum(county_counts(c).values())}</b></td>' for c in FEED["counties"])}<td class="r"><b class="num">{TOTAL}</b></td></tr></tfoot></table></div>
<p>{badge_class("fact")} <span class="num">{cls_tot['fact']}</span> · {badge_class("inference")} <span class="num">{cls_tot['inference']}</span> · {badge_class("unconfirmed")} <span class="num">{cls_tot['unconfirmed']}</span>. SitingIntel now labels unconfirmed records and rates severity itself. The SitingDash overlay applies <span class="num">{len(OVL['overrides'])}</span> overrides: its earlier 80 relabels, 9 severity ratings and 2 source fixes are now in SitingIntel's feed and were retired (<a href="data/sitingdash-overrides.json">details</a>).</p>
</section>
<section class="card" id="downloads" aria-labelledby="h-dl"><h2 id="h-dl">Downloads</h2>
<ul class="dl"><li><a href="data/ohio-pilot.json">Raw SitingIntel JSON: Licking and Delaware (schema {esc(FEEDS[0]['schema']['version'])})</a></li><li><a href="data/ohio-phase2.json">Raw SitingIntel JSON: Franklin and Union (schema {esc(FEEDS[1]['schema']['version'])})</a></li><li><a href="data/sitingdash-overrides.json">SitingDash overlay JSON</a></li><li><a href="downloads/ohio-pilot-all-records.csv" download>All {TOTAL} records (combined CSV)</a></li><li><a href="data/risk-scores.json">Risk scores with components (JSON)</a></li><li><a href="data/risk-rubric.json">Risk rubric constants (JSON)</a></li>{dl_all}</ul></section>
</main>
{footer(rel)}"""
ov_desc = (f"Data-center siting tracker for {NAMES_TXT} counties, Ohio: {TOTAL} sourced records on project outcomes, moratoria, "
           f"ballot measures, council votes and red flags, with fact/inference labels and risk scores ("
           + ", ".join(f"{c['name'].replace(' County', '')} {RISK[c['id']]['level']} · {RISK[c['id']]['score']}" for c in FEED["counties"]) + "). Ohio pilot: "
           f"{OVERALL['level']} · {OVERALL['score']} (SitingDash estimate).")
ov_ld = {"@context": "https://schema.org", "@type": "Dataset", "name": f"SitingDash Ohio pilot: data-center siting records for {NAMES_TXT} counties",
         "description": ov_desc, "url": BASE, "isAccessibleForFree": True, "dateModified": BUILD_DATE,
         "temporalCoverage": "2020-01-01/2026-11-26",
         "spatialCoverage": [{"@type": "Place", "name": f"{c['name']}, Ohio", "identifier": f"FIPS {c['fips']}"} for c in FEED["counties"]],
         "keywords": ["data center siting", "moratorium", "ballot measure", "zoning"] + [c["name"] for c in FEED["counties"]] + ["Ohio"],
         "creator": {"@type": "Organization", "name": "SitingIntel"},
         "publisher": {"@type": "Organization", "name": "SitingDash", "url": BASE},
         "hasPart": [{"@type": "Dataset", "name": f"SitingDash: {c['name']}, Ohio", "url": f"{BASE}{c['id']}/"} for c in FEED["counties"]],
         "distribution": [dist("data/ohio-pilot.json", "application/json", "Raw SitingIntel JSON: Licking and Delaware"),
                          dist("data/ohio-phase2.json", "application/json", "Raw SitingIntel JSON: Franklin and Union"),
                          dist("data/sitingdash-overrides.json", "application/json", "SitingDash overlay"),
                          dist("downloads/ohio-pilot-all-records.csv", "text/csv", "All records (combined CSV)"),
                          dist("data/risk-scores.json", "application/json", "Risk scores with components"),
                          dist("data/risk-rubric.json", "application/json", "Risk rubric constants")]}
(ROOT / "index.html").write_text(page(rel, BASE, f"SitingDash: Ohio data-center siting tracker ({NAMES_TXT} counties)", ov_desc, ov_body, ov_ld))

# ---------------------------------------------------------------- sitemap / robots
urls = [BASE] + [f"{BASE}{c['id']}/" for c in FEED["counties"]]
(ROOT / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' +
                                  "".join(f"  <url>\n    <loc>{u}</loc>\n    <lastmod>{BUILD_DATE}</lastmod>\n  </url>\n" for u in urls) + "</urlset>\n")
print("records:", TOTAL, {c["id"]: sum(county_counts(c).values()) for c in FEED["counties"]})
print("classes:", cls_tot, "overrides:", len(OVL["overrides"]))
for k, v in RISK.items():
    print(k, v["score"], v["level"], "|", v["plain"])
    for comp in v["components"]: print("   ", comp["id"], comp["raw"], "->", comp["points"], [i["id"].split("-oh-")[1] for i in comp["inputs"]])
print("overall", OVERALL)
