#!/usr/bin/env python3
"""Generate data.json for the job-application dashboard from the pipeline
ledger + park registry. Strips personal details (emails, phones, street
addresses, ZIPs, local file paths, secure-entry links) before anything is
published. Run: python3 generate.py  (writes data.json next to this file)
"""
import json
import os
import re
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

HOME = os.path.expanduser("~")
LEDGER = os.path.join(HOME, "workspace/job_applications/ledger.md")
REGISTRY = os.path.join(HOME, "workspace/goals/job-application-pipeline/hidden_files/park_registry.md")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.json")
ET = ZoneInfo("America/New_York")

MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE_RE = re.compile(r"(?<!\d)(\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)")
# Digit-boundary guards (2026-11-05 R&D intraday): without them the pattern
# matched the first 10 digits of 12-19 digit req/URL IDs (ByteDance,
# Meta, Google) and published them mangled as "[phone]094984986". The
# guards only stop matches INSIDE a longer digit run; every real phone
# format still masks (see hidden_files/rnd_20261105_sanitize_test.py).
ADDR_RE = re.compile(r"\d{1,5}\s+[A-Z][\w ]*?\b(?:Rd|Road|St|Street|Ave|Avenue|Blvd|Ln|Dr|Drive)\b[^,;|]*", re.I)
APT_RE = re.compile(r"\bApt\.?\s*\w+", re.I)
ZIP_RE = re.compile(r"\b\d{5}(?:-\d{4})?\b")
URL_RE = re.compile(r"https?://[^\s)>\]]+")


def sanitize(text):
    text = EMAIL_RE.sub("[email]", text)
    text = PHONE_RE.sub("[phone]", text)
    text = ADDR_RE.sub("[address]", text)
    text = APT_RE.sub("[apt]", text)
    text = ZIP_RE.sub("[zip]", text)
    text = re.sub(r"~?/[\w./-]+", "", text)  # local paths
    return re.sub(r"\s+", " ", text).strip()


def _resume_filename(span):
    # (2026-12-08 R&D intraday S201): a stashed "Tailored resume:" span
    # restores as the FILENAME only — the absolute /home/hatch/... path
    # must never reach data.json. Before: sanitize_today restored the
    # full path verbatim, so the published data.json carried 10 absolute
    # local paths (16:30 sweep: publish aborted; data.json's own notes
    # promise no resume file paths). The filename is the display value;
    # the directory is pipeline-internal.
    m = re.match(r"(Tailored resume:\s*)(.+)$", span)
    if not m:
        return span
    return m.group(1) + os.path.basename(m.group(2).strip())


def sanitize_today(text):
    # Today-row redaction (2026-12-06 incident): the role field carries the
    # full pipe-delimited v3 ledger body, which can embed a real phone
    # number in a note — the OU Security Analyst note ("Gopi phone
    # corrected to +1 706 207 2992") reached data.json unmasked because
    # this path was email-only. Stash the exempt spans first (URLs, req /
    # job_id IDs, 13+ digit runs, LinkedIn IDs, Tailored-resume filenames),
    # run the full sanitize, then restore them — so req IDs and resume
    # filenames stay intact while a real phone in free text is masked.
    # Tailored-resume spans restore as basename only (S201, see above).
    spans = []

    def stash(m):
        spans.append(m.group(0))
        return "\x00%d\x00" % (len(spans) - 1)

    text = URL_RE.sub(stash, text)
    text = re.sub(r"\b(?:req|job_id)\s+\d{10,12}\b", stash, text, flags=re.I)
    text = re.sub(r"\d{13,}", stash, text)
    text = re.sub(r"LinkedIn\s+\d{10}\b", stash, text)
    text = re.sub(r"Tailored resume:\s*(?:~|/home/[\w.-]+|/Users/[\w.-]+)/[\w./-]*"
                  r"|Tailored resume:\s*workspace/[\w./-]+", stash, text)
    text = sanitize(text)
    for i, s in enumerate(spans):
        restored = _resume_filename(s) if s.startswith("Tailored resume:") else s
        text = text.replace("\x00%d\x00" % i, restored)
    return text


def first_url(row):
    for u in URL_RE.findall(row):
        if "agent.meta.ai" in u or "credential" in u:
            continue
        return u.rstrip(".,")
    return ""


def parse_date(text):
    m = re.search(r"20\d{2}-\d{2}-\d{2}", text or "")
    return m.group(0) if m else ""


def extract_deadline(row):
    # Only dates that FOLLOW a deadline keyword (never posted/reset/expiry dates).
    # Prefer operative close words (closes/deadline) over "end date" when both appear.
    pat = (r"(deadline|closes?|closing|end date|apply before|last date)[^|\n]{0,40}?"
           r"((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2}(?:,?\s+20\d{2})?|\d{1,2}/\d{1,2}/(?:20\d{2}|\d{2}))")
    matches = list(re.finditer(pat, row, re.I))
    if not matches:
        return ""
    def rank(m):
        return 0 if m.group(1).lower().startswith(("clos", "deadline", "apply", "last")) else 1
    m = sorted(matches, key=rank)[0]
    raw = m.group(2)
    mm = re.match(r"([A-Za-z]+)\.?\s+(\d{1,2})(?:,?\s+(20\d{2}))?", raw)
    if mm:
        mon = MONTHS[mm.group(1).lower()[:3]]
        year = int(mm.group(3)) if mm.group(3) else (2026 if mon >= 10 else 2027)
        return f"{year:04d}-{mon:02d}-{int(mm.group(2)):02d}"
    mm = re.match(r"(\d{1,2})/(\d{1,2})/(20\d{2}|\d{2})", raw)
    if mm:
        year = int(mm.group(3)) if len(mm.group(3)) == 4 else 2000 + int(mm.group(3))
        return f"{year:04d}-{int(mm.group(1)):02d}-{int(mm.group(2)):02d}"
    return ""


def classify(status):
    s = status.strip()
    if s.startswith("OPEN — with Varun") or s.startswith("OPEN — WITH") or \
            "WITH-VARUN" in s[:60] or s.startswith("OPEN — Tier 3") or \
            s.startswith("OPEN — needs") or s.startswith("OPEN — NEEDS"):
        return "human_gate"
    if s.startswith("OPEN — Tier 1") or s.startswith("OPEN — Tier 2") or \
            s.startswith("OPEN — re-dispatch") or s.startswith("OPEN — credential-pending") or \
            s.startswith("OPEN — reset-exhausted"):
        return "pipeline_owned"
    if s.startswith("OPEN — quota"):
        return "quota"
    if s.startswith("OPEN — portal"):
        return "portal_limit"
    if s.startswith("OPEN — reset-pending"):
        return "watch_reset"
    if s.startswith("OPEN"):
        return "human_gate"
    if s.startswith("RESOLVED"):
        return "resolved"
    if s.startswith("CLOSED") or s.startswith("KILLED"):
        return "closed"
    if s.startswith("HOLD"):
        return "hold"
    if s.startswith("SUPERSEDED"):
        return "superseded"
    return "other"


# ---- exact per-source breakdown (2026-12-22, Section 2) ----
# Partition, not mention-counting: every strict SUBMITTED record and every
# ledger STAGED line lands in exactly ONE row, so rows sum to the ledger
# totals. Precedence: (1) explicit `source <token>` / feed_* tag in the
# record, (2) staffing-firm company field when no lane tag exists,
# (3) Other (non-lane source tag), (4) Unattributed (no source tag).
# Platform mentions (e.g. "via Workday") never attribute a record, and a
# Dice URL under source feed_j_w2 counts as Feed J, not Dice. Zero is an
# honest count for a lane with no tagged ledger records yet.
SOURCE_DEFS = [
    ("applynxt", "ApplyNxt (Feed A)"), ("freehire", "freehire (Feed B)"),
    ("linkedin", "LinkedIn (Feed C)"), ("ats", "ATS-direct (Feed D)"),
    ("workday", "Workday (Feed E)"), ("eightfold", "Eightfold (Feed F)"),
    ("himalayas", "Himalayas (Feed G)"),
    ("datacenterjobhub", "DataCenterJobHub (Feed H)"),
    ("remoteok", "RemoteOK"), ("feed_j", "Feed J (W2)"),
    ("dice", "Dice"), ("jobclaw", "JobClaw"),
    ("indeed", "Indeed"), ("ziprecruiter", "ZipRecruiter"),
    ("monster", "Monster"), ("careerbuilder", "CareerBuilder"),
    ("glassdoor", "Glassdoor"), ("simplyhired", "SimplyHired"),
    ("builtin", "Built In"), ("wellfound", "Wellfound"),
    ("yc", "YC (Y Combinator)"), ("governmentjobs", "GovernmentJobs"),
    ("teksystems", "TEKsystems"), ("insight_global", "Insight Global"),
    ("kforce", "Kforce"), ("randstad", "Randstad"),
    ("manpower", "Manpower"), ("robert_half", "Robert Half"),
    ("experis", "Experis (parked)"), ("feed_k", "Feed K"),
    ("feed_l", "Feed L"),
    ("other_tagged", "Other (non-lane source tag)"),
    ("unattributed", "Unattributed (no source tag in ledger)"),
]
_FEED_MAP = {"a": "applynxt", "b": "freehire", "c": "linkedin", "d": "ats",
             "e": "workday", "f": "eightfold", "g": "himalayas",
             "h": "datacenterjobhub", "i": "remoteok", "j": "feed_j",
             "k": "feed_k", "l": "feed_l"}
_TOKEN_ALIASES = [
    ("applynxt", ("applynxt", "anxt")), ("freehire", ("freehire",)),
    ("linkedin", ("linkedin",)), ("ats", ("ats",)),
    ("workday", ("workday",)), ("eightfold", ("eightfold",)),
    ("himalayas", ("himalayas",)),
    ("datacenterjobhub", ("datacenterjobhub", "dcjobhub")),
    ("remoteok", ("remoteok", "remote_ok")),
    ("feed_j", ("feed_j", "w2staffing", "wstaffing")),
    ("dice", ("dice",)), ("jobclaw", ("jobclaw",)),
    ("indeed", ("indeed",)), ("ziprecruiter", ("ziprecruiter",)),
    ("monster", ("monster",)), ("careerbuilder", ("careerbuilder",)),
    ("glassdoor", ("glassdoor",)), ("simplyhired", ("simplyhired",)),
    ("builtin", ("builtin", "built_in", "built-in")),
    ("wellfound", ("wellfound",)),
    ("yc", ("ycombinator", "yc_jobs", "workatastartup")),
    ("governmentjobs", ("governmentjobs", "neogov")),
    ("teksystems", ("teksystems", "tek_systems")),
    ("insight_global", ("insight_global", "insightglobal")),
    ("kforce", ("kforce",)), ("randstad", ("randstad",)),
    ("manpower", ("manpower",)),
    ("robert_half", ("robert_half", "roberthalf")),
    ("experis", ("experis",)),
    ("feed_k", ("feed_k",)), ("feed_l", ("feed_l",)),
]
_STAFFING_COMPANY = [
    ("teksystems", r"\bTEKsystems\b"), ("insight_global", r"\bInsight Global\b"),
    ("kforce", r"\bKforce\b"), ("randstad", r"\bRandstad\b"),
    ("manpower", r"\bManpower(?:Group)?\b"),
    ("robert_half", r"\bRobert Half\b"), ("experis", r"\bExperis\b"),
]


def classify_source(body, company=""):
    m = re.search(r"\bsource[:= ]+([A-Za-z0-9_.\-/]+)", body or "", re.I)
    if m:
        tok = m.group(1).lower().strip(".,")
        fm = re.match(r"feed_([a-l])(?:_|$)", tok)
        if fm:
            return _FEED_MAP[fm.group(1)]
        for key, aliases in _TOKEN_ALIASES:
            if any(a in tok for a in aliases):
                return key
        if tok not in ("unknown", "none", "posted", "dedupe"):
            return "other_tagged"
    for key, pat in _STAFFING_COMPANY:
        if re.search(pat, company or "", re.I):
            return key
    return "unattributed"


def source_breakdown(subs, staged_rows, today):
    sub_c = Counter(classify_source(s["_body"], s["company"]) for s in subs)
    today_c = Counter(classify_source(s["_body"], s["company"])
                      for s in subs if s["date"] == today)
    staged_c = Counter(classify_source(b, c) for b, c in staged_rows)
    rows = [{"key": k, "label": label, "submitted": sub_c.get(k, 0),
             "today_submitted": today_c.get(k, 0),
             "staged": staged_c.get(k, 0)} for k, label in SOURCE_DEFS]
    assert sum(r["submitted"] for r in rows) == len(subs)
    assert sum(r["staged"] for r in rows) == len(staged_rows)
    return {
        "basis": "Ledger only: strict SUBMITTED records + STAGED lines, "
                 "each partitioned into exactly one source row.",
        "precedence": "Explicit source/feed tag first; staffing-firm "
                      "company field only when no lane tag exists; "
                      "platform mentions never attribute.",
        "total_submitted": len(subs), "total_staged_lines": len(staged_rows),
        "rows": rows,
    }


def _selftest():
    cases = [
        ("x | source feed_a_applynxt | date 2026-12-01", "Acme", "applynxt"),
        ("x | source feed_j_w2 | url https://www.dice.com/job-detail/1",
         "Kforce", "feed_j"),
        ("x | source indeed | date 2026-12-01", "Acme", "indeed"),
        ("x | source feed_k_new | date 2026-12-01", "Acme", "feed_k"),
        ("x | source feed_l_new | date 2026-12-01", "Acme", "feed_l"),
        ("x via Workday portal, no tag", "Acme", "unattributed"),
        ("x, no tag", "Randstad USA", "randstad"),
        ("x | source browser-task", "Acme", "other_tagged"),
        ("x | source experis", "Acme", "experis"),
    ]
    for body, company, want in cases:
        got = classify_source(body, company)
        assert got == want, (body, company, got, want)
    subs = [{"_body": b, "company": c, "date": "2026-12-22"}
            for b, c, _ in cases]
    bd = source_breakdown(subs, [("y | source monster", "Acme")],
                          "2026-12-22")
    assert bd["total_submitted"] == len(cases)
    assert len(bd["rows"]) == len(SOURCE_DEFS) == 33
    print("SELFTEST generate source_breakdown: %d/%d PASS"
          % (len(cases) + 2, len(cases) + 2))
    return 0


def main():
    # ---- ledger: submissions ----
    with open(LEDGER, encoding="utf-8", errors="replace") as f:
        ledger_lines = f.readlines()
    # Strict live shapes (count_submitted.py LIVE_PATTERNS, the R&D-blessed
    # counter): bold bullet "- **SUBMITTED: ...", bare "SUBMITTED: ...", and
    # "SUBMITTED (backfill): ...". The dash-prefixed "(external...)"
    # backfill variants are the same dated record shape, so they count
    # too. Pointer notes ("(carried from ...)") are NOT records — the real
    # line sits directly above them. Run-summary lines ("SUBMITTED this
    # run: 0 ...") never match: no colon right after SUBMITTED.
    # Legacy "- BACKFILL **SUBMITTED:" lines (144) carry a confirmation
    # date, not a log date, so they are counted separately, never folded
    # into daily counts.
    backfill_old_re = re.compile(
        r"^- BACKFILL(?:\s*\([^)]*\))?:?\s*(?:- )?\*\*SUBMITTED: ")
    backfill_old = sum(1 for line in ledger_lines
                       if backfill_old_re.search(line))
    subs = []
    sub_by_lineno = {}
    for lineno, line in enumerate(ledger_lines, start=1):
        s = line.strip()
        # Stale line-number artifact (2026-11-16): some lanes write
        # "17605:- SUBMITTED: ..." — the number is the line number at
        # write time and goes stale as the ledger shifts. Strip it before
        # the bullet parse so those records count (CarMax + HPE Aruba +
        # IREN + Oracle 350574 on 2026-11-16 were invisible to the
        # dashboard until this fix).
        s = re.sub(r"^\d+:- ", "- ", s, count=1)
        if s.startswith("- "):
            s = s[2:].strip()
        if s.startswith("**"):
            s = s[2:].strip()
        if s.startswith("SUBMITTED**"):
            s = "SUBMITTED" + s[len("SUBMITTED**"):]
        m = re.match(r"SUBMITTED(?: \(([^)]*)\))?: (.*)$", s)
        if not m:
            continue
        qualifier = m.group(1) or ""
        if "carried from" in qualifier:
            continue
        body = m.group(2).strip()
        if "—" not in body:
            continue
        # Date the strict way: inside the first parens when present
        # (bare/backfill forms), else the first date in the body.
        mdate = re.search(r"\((?:[^)]*?,\s*)?(\d{4}-\d{2}-\d{2})\)", body)
        date = mdate.group(1) if mdate else parse_date(body)
        if not date:
            continue
        company = body.split("—")[0].strip()
        mreq = re.search(r"req ([A-Za-z0-9_.\-]+)", body)
        if not mreq:
            # closeout format: "(10540973, 2026-11-11) phase-N" — also
            # Breezy ids ("e45daf9a48ba") and "JR 2026-8336" forms, which
            # the old digit-first fallback missed until 2026-11-11
            mreq = re.search(r"\(([^,)]+?),\s*20\d{2}-", body)
        # email confirmation only when the line cites an actual Gmail
        # confirmation message (ID + thank-you/received wording), not a
        # mere Gmail duplicate check or a portal confirmation note.
        email_conf = bool(re.search(r"Gmail 1a[0-9a-f]{6,}", body)) and \
            ("Thank you" in body or "received your" in body or "we have received" in body)
        rec = {
            "company": company,
            "role": body.split("—")[1].split("(")[0].strip() if "—" in body else "",
            "req": mreq.group(1).strip() if mreq else "",
            "date": date,
            "email_confirmed": email_conf,
            "lineno": lineno,
            "_body": body,
        }
        subs.append(rec)
        sub_by_lineno[lineno] = rec
    # Email-confirmation evidence that lands on a LATER ledger line than the
    # SUBMITTED line itself — both are ledger-internal evidence, no inbox
    # access at generate time:
    # (a) a NOTE line "confirmation email ARRIVED ... (ledger L<n>)" names
    #     the submitted line by number (DigitalOcean, Microsoft, Amazon);
    # (b) an inbox-triage line "corroborat* SUBMITTED" names the company
    #     and cites a Gmail confirmation ID, dated the same day as the
    #     submission (Ashburn, Lambda, Jane Street, dentsu).
    for line in ledger_lines:
        m = re.search(r"confirmation email ARRIVED.*\(ledger L(\d+)\)", line)
        if m and int(m.group(1)) in sub_by_lineno:
            sub_by_lineno[int(m.group(1))]["email_confirmed"] = True
        if "corroborat" in line and "SUBMITTED" in line and \
                re.search(r"Gmail 1a[0-9a-f]{6,}", line):
            ldate = parse_date(line)
            if not ldate:
                continue
            for sub in subs:
                if sub["date"] == ldate and sub["company"] and sub["company"] in line:
                    sub["email_confirmed"] = True

    # ---- ledger: LinkedIn (Feed C) staged roles ----
    # Live as a second apply channel since 2026-11-11 (dry run passed that
    # morning). Only the latest verify batch is shown, minus any pair
    # already submitted — older STAGED lines are history, not the queue.
    submitted_pairs = {(s["company"].lower(), s["role"].lower()) for s in subs}
    li_rows = []
    for line in ledger_lines:
        s = line.strip()
        if s.startswith("- "):
            s = s[2:].strip()
        if not s.startswith("STAGED:"):
            continue
        body = s[len("STAGED:"):].strip()
        if "Feed C" not in body and "source: linkedin" not in body.lower():
            continue
        company = body.split("—")[0].strip()
        role = body.split("—")[1].split("(")[0].strip() if "—" in body else ""
        if (company.lower(), role.lower()) in submitted_pairs:
            continue
        mjob = re.search(r"\(LinkedIn (\d+)\)", body) or \
            re.search(r"linkedin\.com/jobs/view/(\d+)", body)
        mats = re.search(r"ats:\s*([^|]+)", body)
        ats = mats.group(1).strip() if mats else ""
        apply_type = "Easy Apply" if "easy-apply" in ats else ("General Apply" if ats else "—")
        li_rows.append({
            # Email + phone redaction (2026-12-01 R&D email; 2026-12-06 phone
            # via sanitize_today — same v3-body risk as the today rows).
            "company": sanitize_today(company),
            "role": sanitize_today(role),
            "job_id": mjob.group(1) if mjob else "",
            "apply_type": apply_type,
            "date": parse_date(body),
        })
    li_batch = max((r["date"] for r in li_rows if r["date"]), default="")
    li_staged = [r for r in li_rows if r["date"] == li_batch] if li_batch else []

    # All ledger STAGED lines (cumulative) for the source breakdown.
    staged_all = []
    for line in ledger_lines:
        s = line.strip()
        if s.startswith("- "):
            s = s[2:].strip()
        if s.startswith("STAGED:"):
            body = s[len("STAGED:"):].strip()
            staged_all.append((body, body.split("—")[0].strip()))

    daily = Counter(s["date"] for s in subs if s["date"])
    daily_list = [{"date": d, "count": daily[d]} for d in sorted(daily)]

    # today's verified email confirmations (checked in the work inbox)
    today = datetime.now(ET).strftime("%Y-%m-%d")
    email_yes_today = {"Mozilla", "Tesla", "Boingo", "iSeatz", "Ingram Content Group",
                       "Legacy Community Health", "Insight Enterprises"}
    today_rows = []
    for s in subs:
        if s["date"] == today:
            row = {k: v for k, v in s.items() if k not in ("lineno", "_body")}
            # Email redaction (2026-12-01 R&D): the role field carries the
            # full pipe-delimited ledger body, which can embed a real email
            # address verbatim (12:00 sweep: the Adapture note, "Email on
            # this application is korlapativarun05@gmail.com"). Replace any
            # email-shaped string with the neutral [email] token so no real
            # address ever reaches data.json; the ledger keeps the verbatim
            # note. Deliberately email-only: req IDs and the "Tailored
            # resume:" filename stay intact — the sanitiser exempts those
            # classes, and the dashboard shows the resume filename only
            # (S201 — absolute paths are stripped in sanitize_today).
            # Phone redaction added 2026-12-06 (sanitize_today): the same
            # v3 body can embed a real phone in a note (OU Security Analyst
            # note carried Gopi's number into data.json unmasked).
            row["company"] = sanitize_today(row["company"])
            row["role"] = sanitize_today(row["role"])
            row["email_confirmed"] = s["company"] in email_yes_today or s["email_confirmed"]
            today_rows.append(row)

    # ---- registry: parks ----
    buckets = Counter()
    queue = {"human_gate": [], "pipeline_owned": [], "quota": [], "portal_limit": [],
             "watch_reset": [], "hold": [], "resolved": [], "closed": [], "superseded": [], "other": []}
    with open(REGISTRY, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.rstrip("\n")
            if line.startswith("- Palantir"):
                queue["human_gate"].append({
                    "role": "Palantir — Incident Management Engineer", "req": "b72abc17",
                    "parked": "2026-10-24", "deadline": "", "deadline_passed": False,
                    "blocker": "AI notetaker consent question needs your own Yes/No word.",
                    "link": ""})
                buckets["human_gate"] += 1
                continue
            if not line.startswith("|"):
                continue
            parts = line.split("|")
            if len(parts) < 8:
                continue
            role = parts[1].strip()
            if role in ("Role", "") or set(role) <= set("- "):
                continue
            # status = last field that STARTS with a status keyword (robust
            # to rows with shifted columns); parked/blocker derive from it.
            STATUS_START = ("OPEN", "RESOLVED", "CLOSED", "KILLED", "HOLD", "SUPERSEDED")
            sidx = None
            for i in range(len(parts) - 1, 0, -1):
                if parts[i].strip().startswith(STATUS_START):
                    sidx = i
                    break
            if sidx is None:
                continue
            status = parts[sidx].strip()
            req = parts[2].strip()
            if sidx >= 6:
                parked, blocker = parts[3].strip(), parts[4].strip()
            else:
                parked, blocker = "", parts[3].strip()
            cat = classify(status)
            buckets[cat] += 1
            blocker_short = sanitize(blocker)
            if len(blocker_short) > 170:
                blocker_short = blocker_short[:170].rsplit(" ", 1)[0] + "…"
            dl = extract_deadline(line)
            queue[cat].append({
                "role": sanitize(role)[:110],
                "req": req[:60],
                "parked": parse_date(parked) or parse_date(line),
                "deadline": dl,
                "deadline_passed": bool(dl and dl < today),
                "blocker": blocker_short,
                "link": first_url(line),
            })

    def qsort(rows):
        future = sorted([r for r in rows if r["deadline"] and not r["deadline_passed"]],
                        key=lambda r: r["deadline"])
        none = sorted([r for r in rows if not r["deadline"]],
                      key=lambda r: r["parked"], reverse=True)
        past = sorted([r for r in rows if r["deadline_passed"]],
                      key=lambda r: r["deadline"])
        return future + none + past
    for k in queue:
        queue[k] = qsort(queue[k])

    notes = [
        "Source breakdown is ledger-only and partitioned: each submitted/staged record counts in exactly one source row (explicit source/feed tag first), so rows sum to the ledger totals; zero means no tagged ledger records for that lane yet.",
        "Counts come from the pipeline ledger (submissions) and the park registry (parked roles).",
        "Ledger submission counts are the verified floor: some run reports claimed more on certain days than ever got ledger lines.",
        "The human-gate queue is ordered deadline-first, then newest parked first. A row's deadline is read from its registry text and may be approximate.",
        "No personal details are published here: no email addresses, phone numbers, street addresses, or resume file paths.",
    ]
    if li_staged:
        notes.append(
            f"LinkedIn (Feed C) is live as a second apply channel since {li_batch} — "
            f"Easy Apply and general Apply under the same gates. "
            f"{len(li_staged)} roles staged from the latest batch, applies start one at a time.")
    notes.append(
        "Total counts live pipeline submissions under the strict counter "
        "(bold, bare, and backfill record lines with an explicit date). "
        f"Another {backfill_old} older external confirmations are logged "
        "in the ledger under '- BACKFILL **SUBMITTED:' with their own "
        "confirmation dates and are counted separately, not in the total.")
    data = {
        "generated_at_et": datetime.now(ET).strftime("%Y-%m-%d %H:%M ET"),
        "summary": {
            "total_submitted_ledger": len(subs),
            "today_submitted": len(today_rows),
            "backfill_count": backfill_old,
            "human_gate": buckets["human_gate"],
            "watch_reset": buckets["watch_reset"],
            "pipeline_owned": buckets["pipeline_owned"],
            "quota": buckets["quota"],
            "portal_limit": buckets["portal_limit"],
            "hold": buckets["hold"],
            "resolved": buckets["resolved"],
            "closed": buckets["closed"],
            "registry_rows": sum(buckets.values()),
        },
        "daily": daily_list,
        "source_breakdown": source_breakdown(subs, staged_all, today),
        "today": today_rows,
        "linkedin": {
            "batch_date": li_batch,
            "staged_count": len(li_staged),
            "staged": li_staged,
        },
        "queue": queue,
        "notes": notes,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    print("wrote", OUT)
    print(json.dumps(data["summary"], indent=1))


if __name__ == "__main__":
    import sys
    if "--selftest" in sys.argv:
        sys.exit(_selftest())
    main()
