#!/usr/bin/env python3
"""Builds data/sitingdash-overrides.json (overlay v2.0.0): SitingDash's own changes on top of SitingIntel's feed.

Never edits data/ohio-pilot.json. Since SitingIntel's schema v0.2.0 export (2026-11-26) the feed emits
fact / inference / unconfirmed natively and carries severity ratings that follow the SitingDash rubric, so the
overlay now only does what the feed does not already do:
  * U4 relabel: a record the feed still calls "fact" whose own text says it is unverified (reviewed by hand; see
    U4_EXCLUDE for hits that are side details, not the record's main claim).
  * Severity: only for red flags the feed leaves unrated (null) where a rubric rule clearly matches the flag text.
Everything the feed now covers is listed under "retired" for traceability and is NOT applied.
Re-run after every SitingIntel export:  python3 tools/build-overrides.py && python3 tools/build.py
"""
import json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FEED_FILES = ["data/ohio-pilot.json", "data/ohio-phase2.json"]
FEEDS = [json.loads((ROOT / f).read_text()) for f in FEED_FILES]
FEED = {"schema": FEEDS[0]["schema"], "meta": FEEDS[0]["meta"], "counties": [c for f in FEEDS for c in f["counties"]]}
REVIEWED_ON = "2026-11-26"  # PT date of the SitingDash review

RULES = {
    "U4": "Record text (notes, decision, label, summary, date) itself says the content is unverified / not verified / secondhand / as quoted / est. / estimate / snippet / search summary / aggregator / tracker-only / unconfirmed / reportedly / (reported), while the feed still says 'fact'.",
    "H1": "HIGH — flag text states an enacted (adopted/passed/in-effect) moratorium or ban.",
    "H2": "HIGH — flag text states a denial of the project.",
    "H3": "HIGH — flag text states a ballot or referendum defeat for the project.",
    "H4": "HIGH — flag text states litigation or an appeal affecting the project.",
    "M1": "MEDIUM — flag text states a pending or proposed moratorium or ban (including one placed on, or being certified to, a ballot).",
    "M2": "MEDIUM — flag text states organized opposition with an official action scheduled.",
    "M3": "MEDIUM — flag text states a utility or water constraint documented in an official record.",
    "L1": "LOW — flag concerns commentary or social sentiment with no official action.",
}

MARKER = re.compile(r"\bunverified\b|not (?:independently )?verified|not independently|secondhand|second-hand|as quoted|\best\.|\bestimate[ds]?\b|unconfirmed|search (?:summary|snippet|synthesis)|\bsnippet\b|aggregator|trackers? only|tracker only|reported only|paywalled|\breportedly\b|\(reported\b", re.I)

# Marker hits on "fact" records reviewed by hand on 2026-11-26: side details, not the record's main claim.
U4_EXCLUDE = {
    "licking-oh-flag-16": "describes which sources were paywalled/unposted (research access), not a siting claim",
    "licking-oh-flag-18": "lists aggregator-only items that were excluded from the dataset (method note)",
    "delaware-oh-flag-14": "describes paywalled/blocked outlets (research access), not a siting claim",
    "delaware-oh-action-03": "notes mention a search-engine claim only to reject it",
    "licking-oh-ballot-02": "result is from the certified Licking BOE canvass; '(reported)' applies only to the council-placement side detail in notes",
    "licking-oh-ballot-03": "result is from the certified Licking BOE canvass; 'search snippet; paywalled' applies only to the council-placement side detail in notes",
    "delaware-oh-ballot-01": "result is from the certified Delaware BOE canvass; 'reported as Article XI' refers only to the article/section number, which flag delaware-oh-flag-22 already marks unconfirmed",
    "licking-oh-flag-30": "a resolved flag: its title says the secondhand source was replaced by a primary one",
    # Phase 2 (Franklin/Union), reviewed 2026-11-26. Both are on SitingIntel's phase2_marker_exempt.json; SitingDash reviewed them and agrees.
    "union-oh-flag-08": "method note: describes a search-summary error that was rejected (Jerome referenda were 2021, residential); the flag's own claim rests on the Union BOE official PDF. UNI-F08 in SitingIntel's exemption list.",
    "union-oh-flag-13": "gap note (UNI-F12 in SitingIntel's exemption list): says which Paris Twp details (resolution number, vote, Sep 2026 permanent zoning) could not be verified behind a paywall; it makes no siting claim of its own, and the related records carry their own labels (union-oh-action-04 is already unconfirmed).",
}

# Severity for flags the feed leaves null. Reviewed 2026-11-26 against the rubric; new flags with no clear match stay UNRATED.
SEVERITY = {}
SEVERITY_REVIEW = {
    "licking-oh-flag-38": "UNRATED: gap note about missing roll calls; no rubric rule matches.",
    "licking-oh-flag-39": "UNRATED: next steps for the Meta Mink St plan (preliminary approval); no denial, ban, appeal or documented opposition stated.",
    "licking-oh-flag-40": "UNRATED: schedule digest (Johnstown/Heath special elections, EdgeConneX air-permit hearing). Its text does not itself state a ban; the ballot items are rated on their own records.",
    "delaware-oh-flag-36": "UNRATED: case-number/district discrepancy (data-quality note).",
    "delaware-oh-flag-37": "UNRATED: schedule digest. It mentions the pending Amazon appeal, which is already rated HIGH (H4) on delaware-oh-flag-35; rating the digest too would double count it.",
    "phase2": "Franklin and Union: all severity ratings (franklin 3 high + 1 medium; union 1 high + 2 medium) come from the feed (basis text 'Phase 2 analyst rating'). SitingDash adds none: the remaining unrated flags are data-quality, overlap, copy-error or placement notes that match no rubric rule.",
}

RETIRED = {
    "relabels": {
        "count": 80,
        "coveredBySitingIntel": "75 records that the v1 overlay relabeled FACT → UNCONFIRMED are now emitted as 'unconfirmed' by SitingIntel (schema 0.2.0).",
        "primarySourcedNow": {
            "delaware-oh-ballot-01": "certified Delaware BOE canvass (2026-11-23)",
            "licking-oh-ballot-02": "certified Licking BOE canvass (2026-11-23)",
            "licking-oh-ballot-03": "certified Licking BOE canvass (2026-11-23)",
            "licking-oh-vote-15": "New Albany council minutes 2024-10-01 (R-44-2024, 7 yes)",
            "licking-oh-flag-30": "now a 'Resolved 2026-11-26' flag",
        },
    },
    "severity": "9 v1 ratings (licking-oh-flag-09/-27/-28/-32, delaware-oh-flag-04/-18/-25/-28/-32) are now carried in the feed with the same values and rubric rule.",
    "sourceAdds": "licking-oh-flag-20: the feed now cites the same two URLs and recasts the flag as a sourced gap note (inference).",
    "relatedRecords": "licking-oh-flag-15: the feed now cites three New Albany council-minutes PDFs.",
}

SECTIONS = ["projectOutcomes", "ballotMeasures", "councilVotes", "sentimentTimeline", "redFlags",
            "communityBenefitPrecedents", "regulatoryActions"]
SKIP = ("id", "sourceUrl", "sourceUrls", "lastVerified", "lastVerifiedPrecision", "placeholder", "sourceClass",
        "sourceRecordId", "sourceFactType", "severityClass", "toneClass")

overrides, markerHits = [], []
for county in FEED["counties"]:
    for sec in SECTIONS:
        for r in county.get(sec, []):
            rid = r["id"]
            if r.get("sourceClass") == "fact":
                for k, v in r.items():
                    if k in SKIP or v is None: continue
                    t = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
                    m = MARKER.search(t)
                    if not m: continue
                    s = max(0, m.start() - 60); e = min(len(t), m.end() + 30)
                    quote = f"{k} says: “…{t[s:e].strip()}…”"
                    markerHits.append(rid)
                    if rid not in U4_EXCLUDE:
                        overrides.append({"id": rid, "rule": "U4", "set": {"sourceClass": "unconfirmed"},
                                          "was": {"sourceClass": "fact"}, "reason": quote})
                    break
            if sec == "redFlags" and r.get("severity") is None and rid in SEVERITY:
                lvl, rule, basis = SEVERITY[rid]
                overrides.append({"id": rid, "rule": rule, "set": {"severity": lvl, "severityClass": "inference",
                                  "severityBasis": f"{rule}: {basis}", "severitySource": "SitingDash"},
                                  "was": {"severity": None}, "reason": RULES[rule]})

doc = {
    "name": "sitingdash-overrides",
    "version": "2.0.0",
    "appliesTo": [{"file": f, "schema": d["schema"]["version"], "generatedAt": d["meta"]["generatedAt"]} for f, d in zip(FEED_FILES, FEEDS)],
    "createdBy": "SitingDash", "reviewedOn": f"{REVIEWED_ON} PT",
    "notes": ("Applied at build time by tools/build.py. SitingIntel's ohio-pilot.json is not modified. "
              "Only overrides that the feed does not already cover are applied; 'retired' is documentation only."),
    "rules": RULES,
    "u4Excluded": U4_EXCLUDE,
    "severityReview": SEVERITY_REVIEW,
    "retired": RETIRED,
    "overrides": overrides,
}
(ROOT / "data/sitingdash-overrides.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
print("marker hits on fact records:", markerHits)
print("active overrides:", len(overrides), [o["id"] + ":" + o["rule"] for o in overrides])
