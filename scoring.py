"""Scores a job against the user's profile and flags language requirements."""

from __future__ import annotations

import re

# Terms from the profile, with weights. Edit freely in the app's sidebar.
DEFAULT_PROFILE = {
    # core expertise
    "ghg": 5, "treibhausgas": 5, "thg": 5, "carbon accounting": 5, "carbon footprint": 5,
    "co2-bilanz": 5, "scope 1": 4, "scope 2": 4, "scope 3": 4, "ghg protocol": 5,
    "iso 14064": 5, "iso 14067": 5, "pcf": 4, "product carbon footprint": 5,
    "klimabilanz": 5, "klimaschutz": 3, "decarbon": 4, "dekarbon": 4, "emission": 3,
    # reporting / ESG
    "esg": 4, "csrd": 4, "esrs": 4, "nachhaltigkeitsbericht": 4, "sustainability report": 4,
    "nachhaltigkeit": 3, "sustainability": 3, "lca": 3, "ökobilanz": 3,
    # supply chain / certification / compliance
    "supply chain": 3, "lieferkette": 3, "lksg": 3, "traceability": 4,
    "rückverfolgbarkeit": 4, "certification": 3, "zertifizierung": 3, "audit": 2,
    "compliance": 3, "textile exchange": 5, "iscc": 4, "textil": 3, "recycling": 3,
    # from the CV: audits, standards and management systems
    "gots": 5, "grs": 5, "global recycled standard": 5, "ocs": 4, "rcs": 4, "rws": 4,
    "zdhc": 5, "bci": 3, "better cotton": 4, "iso 14001": 5, "iso 45001": 5,
    "lead auditor": 5, "auditor": 4, "auditierung": 4, "social audit": 4,
    "sozialaudit": 4, "management system": 3, "managementsystem": 3,
    "umweltmanagement": 4, "environmental management": 4, "arbeitsschutz": 2,
    "occupational health": 2, "ehs": 3, "hse": 3, "mass balance": 5,
    "massenbilanz": 5, "transaction certificate": 5, "supplier": 2, "lieferant": 2,
    "sourcing": 2, "chemical management": 4, "chemikalienmanagement": 4,
    "wastewater": 3, "abwasser": 2, "circular economy": 4, "kreislaufwirtschaft": 4,
    "recycled": 3, "apparel": 3, "fashion": 2, "textile": 4, "due diligence": 3,
    "life cycle assessment": 4,
    # skills
    "excel": 1, "data": 1, "reporting": 1, "powerpoint": 1,
}

STUDENT_TERMS = ["werkstudent", "werkstudierend", "working student", "student assistant",
                 "studentische", "praktikum", "praktikant", "intern", "internship",
                 "abschlussarbeit", "masterarbeit", "thesis", "hiwi", "trainee"]
STUDENT_RE = re.compile(r"(?<![a-zäöü])(?:werkstudent|werkstudierend|working student|"
                        r"student assistant|studentische|praktikum|praktikant|"
                        r"intern\b|internship|abschlussarbeit|masterarbeit|thesis|"
                        r"hiwi|trainee)")

# Phrases that usually mean fluent German is required
GERMAN_REQUIRED = [
    r"\bc1\b", r"\bc2\b", r"verhandlungssicher", r"fließend\w* deutsch",
    r"deutsch\w*\s*\(?(?:fließend|verhandlungssicher|muttersprach)",
    r"sehr gute\w* deutschkenntnisse", r"exzellente\w* deutschkenntnisse",
    r"hervorragende\w* deutsch", r"deutsch auf muttersprach",
    r"fluent (?:in )?german", r"native german", r"german\s*\(?(?:c1|c2|fluent|native)",
    r"excellent german", r"business fluent german",
]
GERMAN_NICE = [r"deutschkenntnisse von vorteil", r"german is a plus", r"german (?:is )?nice to have",
               r"basic german", r"grundkenntnisse in deutsch"]
ENGLISH_OK = [r"working language is english", r"english[- ]speaking", r"no german required",
              r"german not required", r"unternehmenssprache (?:ist )?englisch"]

GERMAN_WORDS = {"und", "der", "die", "das", "mit", "für", "wir", "sie", "ihre", "deine",
                "unser", "bei", "zur", "von", "auf"}
ENGLISH_WORDS = {"and", "the", "with", "for", "we", "you", "your", "our", "of", "to", "in"}


def posting_language(text: str) -> str:
    words = re.findall(r"[a-zäöüß]+", text.lower())[:400]
    de = sum(w in GERMAN_WORDS for w in words)
    en = sum(w in ENGLISH_WORDS for w in words)
    if de == en == 0:
        return "?"
    return "German" if de > en else "English"


def german_flag(text: str) -> str:
    t = text.lower()
    if any(re.search(p, t) for p in ENGLISH_OK):
        return "English OK"
    if any(re.search(p, t) for p in GERMAN_REQUIRED):
        return "Fluent German required"
    if any(re.search(p, t) for p in GERMAN_NICE):
        return "German a plus"
    if posting_language(t) == "German":
        return "Probably German needed"
    return "Not stated"


def score_job(job: dict, profile: dict, avoid_terms: list[str]) -> tuple[int, str]:
    title = job.get("title", "").lower()
    body = (job.get("description", "") + " " + job.get("company", "")).lower()
    points, hits = 0, []
    for term, weight in profile.items():
        t = term.lower()
        if not t:
            continue
        pattern = r"(?<![a-zäöü])" + re.escape(t)
        if len(t) <= 4:
            pattern += r"(?![a-zäöü])"
        if re.search(pattern, title):
            points += weight * 2
            hits.append(term)
        elif re.search(pattern, body):
            points += weight
            hits.append(term)
    is_student = bool(STUDENT_RE.search(title + " " + body[:600]))
    if is_student:
        points += 4
    bad = [a for a in avoid_terms if a and a.lower() in (title + " " + body)]
    points -= 6 * len(bad)
    flag = job.get("german") or german_flag(title + " " + body)
    if flag == "Fluent German required":
        points -= 6
    elif flag == "English OK":
        points += 3
    score = max(0, min(100, int(points * 2.5)))
    reason = ", ".join(hits[:6]) or "few matching terms"
    if bad:
        reason += " | mismatch: " + ", ".join(bad)
    return score, reason


def is_student_job(job: dict) -> bool:
    text = (job.get("title", "") + " " + job.get("description", "")[:600]).lower()
    return bool(STUDENT_RE.search(text))


def normalize_key(job: dict) -> str:
    """Key used to remove the same job found on several sites."""
    t = re.sub(r"\(.*?\)|[^a-z0-9äöüß ]", " ", job.get("title", "").lower())
    t = re.sub(r"\s+", " ", t).strip()
    c = re.sub(r"\b(gmbh|ag|se|kg|e\.v\.|ev|ltd|inc|co)\b|[^a-z0-9äöüß]", "",
               job.get("company", "").lower())
    return f"{t}|{c}"
