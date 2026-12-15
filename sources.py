"""Job sources for the job portal.

Every fetcher returns a list of dicts with the same keys:
    source, title, company, location, url, description, posted, distance_km, remote
A fetcher never raises: on failure it returns ([], "error text").
"""

from __future__ import annotations

import base64
import html
import re
import time
import xml.etree.ElementTree as ET
from urllib.parse import quote_plus

import requests

HEADERS = {"User-Agent": "Mozilla/5.0 (personal job search tool)"}
TIMEOUT = 20


def _clean(text) -> str:
    """Strip HTML tags and collapse whitespace."""
    if not text:
        return ""
    text = html.unescape(str(text))
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _job(source, title, company, location, url, description="", posted="",
         distance_km=None, remote=False) -> dict:
    return {
        "source": source,
        "title": _clean(title),
        "company": _clean(company),
        "location": _clean(location),
        "url": url or "",
        "description": _clean(description),
        "posted": str(posted or "")[:10],
        "distance_km": distance_km,
        "remote": bool(remote),
    }


# ---------------------------------------------------------------------------
# 1. Bundesagentur für Arbeit (Jobbörse) - Germany's largest job database
# ---------------------------------------------------------------------------
BA_BASE = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service"
BA_HEADERS = {**HEADERS, "X-API-Key": "jobboerse-jobsuche"}
BA_OFFER_TYPES = {"Job (Arbeit)": "1", "Internship / Trainee": "34"}


def fetch_arbeitsagentur(keywords, location, radius_km, days=30,
                         offer_types=("1", "34"), max_pages=2):
    jobs, errors = [], []
    for kw in keywords:
        for offer in offer_types:
            for page in range(1, max_pages + 1):
                params = {
                    "was": kw, "angebotsart": offer, "veroeffentlichtseit": days,
                    "page": page, "size": 50,
                }
                if location:  # no location = all of Germany
                    params.update({"wo": location, "umkreis": radius_km})
                data = None
                for version in ("v4", "v6"):
                    try:
                        r = requests.get(f"{BA_BASE}/pc/{version}/jobs", params=params,
                                         headers=BA_HEADERS, timeout=TIMEOUT)
                        if r.status_code == 200:
                            data = r.json()
                            break
                        errors.append(f"Arbeitsagentur API answered HTTP {r.status_code} "
                                      f"({version})")
                    except Exception as exc:  # noqa: BLE001
                        errors.append(str(exc))
                if not data:
                    break
                offers = data.get("stellenangebote") or []
                for o in offers:
                    ref = o.get("refnr") or o.get("referenznummer") or ""
                    place = o.get("arbeitsort") or {}
                    loc = ", ".join(x for x in [place.get("ort"), place.get("region")] if x)
                    dist = place.get("entfernung")
                    try:
                        dist = float(dist) if dist not in (None, "") else None
                    except ValueError:
                        dist = None
                    url = (f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{ref}"
                           if ref else o.get("externeUrl", ""))
                    job = _job("Arbeitsagentur", o.get("titel") or o.get("beruf"),
                               o.get("arbeitgeber"), loc, url,
                               description=o.get("beruf", ""),
                               posted=o.get("aktuelleVeroeffentlichungsdatum")
                               or o.get("eintrittsdatum"),
                               distance_km=dist)
                    job["_ba_ref"] = ref
                    jobs.append(job)
                if len(offers) < 50:
                    break
                time.sleep(0.3)
    err = "" if jobs or not errors else errors[-1]
    return jobs, err


def fetch_ba_description(ref: str) -> str:
    """Full description for one Arbeitsagentur job (used for the top results)."""
    if not ref:
        return ""
    code = base64.b64encode(ref.encode()).decode()
    for version in ("v4", "v3"):
        try:
            r = requests.get(f"{BA_BASE}/pc/{version}/jobdetails/{code}",
                             headers=BA_HEADERS, timeout=TIMEOUT)
            if r.status_code == 200:
                d = r.json()
                return _clean(d.get("stellenangebotsBeschreibung")
                              or d.get("stellenbeschreibung") or "")
        except Exception:  # noqa: BLE001
            pass
    return ""


# ---------------------------------------------------------------------------
# 2. Arbeitnow - free API, many English-language jobs in Germany / Europe
# ---------------------------------------------------------------------------
def fetch_arbeitnow(max_pages=5):
    jobs, err = [], ""
    for page in range(1, max_pages + 1):
        try:
            r = requests.get("https://www.arbeitnow.com/api/job-board-api",
                             params={"page": page}, headers=HEADERS, timeout=TIMEOUT)
            r.raise_for_status()
            data = r.json().get("data") or []
        except Exception as exc:  # noqa: BLE001
            err = str(exc)
            break
        for o in data:
            created = o.get("created_at")
            if isinstance(created, (int, float)):
                created = time.strftime("%Y-%m-%d", time.gmtime(created))
            jobs.append(_job("Arbeitnow", o.get("title"), o.get("company_name"),
                             o.get("location"), o.get("url"),
                             description=o.get("description", "") + " " +
                             " ".join(o.get("tags") or []) + " " +
                             " ".join(o.get("job_types") or []),
                             posted=created, remote=o.get("remote")))
        if not data:
            break
        time.sleep(0.3)
    return jobs, ("" if jobs else err)


# ---------------------------------------------------------------------------
# 3. Adzuna - covers Germany and many EU countries (free API key needed)
# ---------------------------------------------------------------------------
ADZUNA_COUNTRIES = {
    "Germany": "de", "Austria": "at", "Netherlands": "nl", "Belgium": "be",
    "France": "fr", "Italy": "it", "Spain": "es", "Poland": "pl",
    "Switzerland": "ch", "United Kingdom": "gb",
}


def fetch_adzuna(app_id, app_key, keywords, country="de", where="", radius_km=50,
                 days=30, max_pages=1):
    """Search one Adzuna country, around one city when `where` is given."""
    if not (app_id and app_key):
        return [], "No Adzuna key set (optional)"
    jobs, err = [], ""
    for kw in keywords:
        for page in range(1, max_pages + 1):
            params = {
                "app_id": app_id, "app_key": app_key, "what": kw,
                "results_per_page": 50, "content-type": "application/json",
                "max_days_old": days,
            }
            if where:
                params.update({"where": where, "distance": radius_km})
            try:
                r = requests.get(
                    f"https://api.adzuna.com/v1/api/jobs/{country}/search/{page}",
                    params=params, headers=HEADERS, timeout=TIMEOUT)
                r.raise_for_status()
                results = r.json().get("results") or []
            except Exception as exc:  # noqa: BLE001
                err = str(exc)
                break
            for o in results:
                jobs.append(_job(f"Adzuna ({country.upper()})", o.get("title"),
                                 (o.get("company") or {}).get("display_name"),
                                 (o.get("location") or {}).get("display_name"),
                                 o.get("redirect_url"),
                                 description=o.get("description"),
                                 posted=o.get("created")))
            if len(results) < 50:
                break
    return jobs, ("" if jobs else err)


# ---------------------------------------------------------------------------
# 4. Company career pages: Personio, Greenhouse, Lever (public feeds)
# ---------------------------------------------------------------------------
def fetch_personio(slug):
    url = f"https://{slug}.jobs.personio.de/xml?language=en"
    try:
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        r.raise_for_status()
        root = ET.fromstring(r.content)
    except Exception as exc:  # noqa: BLE001
        return [], f"{slug}: {exc}"
    jobs = []
    for pos in root.iter("position"):
        get = lambda tag: (pos.findtext(tag) or "").strip()  # noqa: E731
        desc = " ".join((d.findtext("value") or "") for d in pos.iter("jobDescription"))
        desc += " " + get("employmentType") + " " + get("keywords") + " " + get("schedule")
        company = get("subcompany") or slug
        jobs.append(_job(f"Company: {slug}", get("name"), company, get("office"),
                         f"https://{slug}.jobs.personio.de/job/{get('id')}",
                         description=desc, posted=get("createdAt")))
    return jobs, ""


def fetch_greenhouse(token):
    url = f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"
    try:
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        r.raise_for_status()
        data = r.json().get("jobs") or []
    except Exception as exc:  # noqa: BLE001
        return [], f"{token}: {exc}"
    return [_job(f"Company: {token}", o.get("title"), token,
                 (o.get("location") or {}).get("name"), o.get("absolute_url"),
                 description=o.get("content"), posted=o.get("updated_at"))
            for o in data], ""


def fetch_lever(company):
    url = f"https://api.lever.co/v0/postings/{company}?mode=json"
    try:
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        r.raise_for_status()
        data = r.json() or []
    except Exception as exc:  # noqa: BLE001
        return [], f"{company}: {exc}"
    jobs = []
    for o in data:
        cats = o.get("categories") or {}
        created = o.get("createdAt")
        if isinstance(created, (int, float)):
            created = time.strftime("%Y-%m-%d", time.gmtime(created / 1000))
        jobs.append(_job(f"Company: {company}", o.get("text"), company,
                         cats.get("location"), o.get("hostedUrl"),
                         description=(o.get("descriptionPlain") or "") + " " +
                         (cats.get("commitment") or ""),
                         posted=created))
    return jobs, ""


def fetch_smartrecruiters(company):
    jobs, offset = [], 0
    try:
        while True:
            r = requests.get(f"https://api.smartrecruiters.com/v1/companies/{company}/postings",
                             params={"limit": 100, "offset": offset},
                             headers=HEADERS, timeout=TIMEOUT)
            r.raise_for_status()
            data = r.json()
            for o in data.get("content") or []:
                loc = o.get("location") or {}
                jobs.append(_job(f"Company: {company}", o.get("name"),
                                 (o.get("company") or {}).get("name") or company,
                                 ", ".join(x for x in [loc.get("city"), loc.get("country")] if x),
                                 f"https://jobs.smartrecruiters.com/{company}/{o.get('id')}",
                                 description=" ".join(str(v.get("label", "")) for v in
                                                      [o.get("function") or {},
                                                       o.get("typeOfEmployment") or {},
                                                       o.get("experienceLevel") or {}]),
                                 posted=o.get("releasedDate"), remote=loc.get("remote")))
            offset += 100
            if offset >= (data.get("totalFound") or 0) or offset >= 500:
                break
    except Exception as exc:  # noqa: BLE001
        return jobs, f"{company}: {exc}"
    return jobs, ""


def fetch_workable(account):
    try:
        r = requests.get(f"https://apply.workable.com/api/v1/widget/accounts/{account}",
                         params={"details": "true"}, headers=HEADERS, timeout=TIMEOUT)
        r.raise_for_status()
        data = r.json()
    except Exception as exc:  # noqa: BLE001
        return [], f"{account}: {exc}"
    name = data.get("name") or account
    jobs = []
    for o in data.get("jobs") or []:
        loc = ", ".join(x for x in [o.get("city"), o.get("country")] if x)
        jobs.append(_job(f"Company: {account}", o.get("title"), name, loc,
                         o.get("url") or o.get("shortlink"),
                         description=(o.get("description") or "") + " " +
                         (o.get("employment_type") or ""),
                         posted=o.get("published_on") or o.get("created_at"),
                         remote=o.get("telecommuting")))
    return jobs, ""


def fetch_recruitee(company):
    try:
        r = requests.get(f"https://{company}.recruitee.com/api/offers/",
                         headers=HEADERS, timeout=TIMEOUT)
        r.raise_for_status()
        data = r.json().get("offers") or []
    except Exception as exc:  # noqa: BLE001
        return [], f"{company}: {exc}"
    return [_job(f"Company: {company}", o.get("title"), o.get("company_name") or company,
                 o.get("location") or ", ".join(x for x in [o.get("city"), o.get("country")] if x),
                 o.get("careers_url"),
                 description=(o.get("description") or "") + " " + (o.get("requirements") or "")
                 + " " + (o.get("employment_type_code") or ""),
                 posted=o.get("published_at") or o.get("created_at"), remote=o.get("remote"))
            for o in data], ""


def fetch_ashby(org):
    try:
        r = requests.get(f"https://api.ashbyhq.com/posting-api/job-board/{org}",
                         headers=HEADERS, timeout=TIMEOUT)
        r.raise_for_status()
        data = r.json().get("jobs") or []
    except Exception as exc:  # noqa: BLE001
        return [], f"{org}: {exc}"
    return [_job(f"Company: {org}", o.get("title"), org, o.get("location"),
                 o.get("jobUrl"),
                 description=(o.get("descriptionPlain") or o.get("descriptionHtml") or "")
                 + " " + (o.get("employmentType") or ""),
                 posted=o.get("publishedAt"), remote=o.get("isRemote"))
            for o in data if o.get("isListed", True)], ""


# Company career page systems: name -> (fetcher, how to find the company name in a URL)
CAREER_SYSTEMS = {
    "personio": (fetch_personio, r"([a-z0-9-]+)\.jobs\.personio\.(?:de|com)"),
    "greenhouse": (fetch_greenhouse, r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/([a-z0-9_-]+)"),
    "lever": (fetch_lever, r"jobs\.(?:eu\.)?lever\.co/([a-z0-9_-]+)"),
    "smartrecruiters": (fetch_smartrecruiters, r"(?:jobs|careers)\.smartrecruiters\.com/([A-Za-z0-9_-]+)"),
    "workable": (fetch_workable, r"apply\.workable\.com/([a-z0-9_-]+)"),
    "recruitee": (fetch_recruitee, r"([a-z0-9-]+)\.recruitee\.com"),
    "ashby": (fetch_ashby, r"jobs\.ashbyhq\.com/([A-Za-z0-9_.-]+)"),
}


def detect_career_page(url: str):
    """Turn a careers link into (system, company name), or None if the system is unknown."""
    for system, (_, pattern) in CAREER_SYSTEMS.items():
        m = re.search(pattern, url.strip(), re.IGNORECASE)
        if m:
            name = m.group(1)
            return system, (name if system in ("smartrecruiters", "ashby") else name.lower())
    return None


# ---------------------------------------------------------------------------
# 4b. Job search engines that need a free key: JSearch (Google for Jobs) and Jooble
# ---------------------------------------------------------------------------
JSEARCH_DATES = {1: "today", 3: "3days", 7: "week", 31: "month"}


def fetch_jsearch(api_key, keywords, place, country_code="de", days=30, radius_km=50):
    """Google for Jobs results (includes jobs from LinkedIn, Indeed, StepStone, XING and
    company sites) through the JSearch API on RapidAPI. One request per keyword."""
    if not api_key:
        return [], "No JSearch key set (optional)"
    date_posted = next((v for d, v in JSEARCH_DATES.items() if days <= d), "all")
    jobs, err = [], ""
    for kw in keywords:
        params = {"query": f"{kw} in {place}" if place else kw, "page": 1, "num_pages": 1,
                  "country": country_code, "date_posted": date_posted}
        if place:
            params["radius"] = radius_km
        try:
            r = requests.get("https://jsearch.p.rapidapi.com/search", params=params,
                             headers={**HEADERS, "X-RapidAPI-Key": api_key,
                                      "X-RapidAPI-Host": "jsearch.p.rapidapi.com"},
                             timeout=30)
            r.raise_for_status()
            data = r.json().get("data") or []
        except Exception as exc:  # noqa: BLE001
            err = str(exc)
            if "429" in err or "403" in err:
                break  # quota used up or key not subscribed: stop spending requests
            continue
        for o in data:
            loc = ", ".join(x for x in [o.get("job_city"), o.get("job_state"),
                                        o.get("job_country")] if x)
            via = o.get("job_publisher") or "Google Jobs"
            jobs.append(_job(f"JSearch ({via})", o.get("job_title"), o.get("employer_name"),
                             loc, o.get("job_apply_link") or o.get("job_google_link"),
                             description=(o.get("job_description") or "") + " " +
                             (o.get("job_employment_type") or ""),
                             posted=o.get("job_posted_at_datetime_utc"),
                             remote=o.get("job_is_remote")))
    return jobs, ("" if jobs else err)


JOOBLE_RADII = [0, 4, 8, 16, 26, 40, 80]


def fetch_jooble(api_key, keywords, place, radius_km=50, country_code="de"):
    """Jooble job search engine (collects jobs from many job boards and company sites)."""
    if not api_key:
        return [], "No Jooble key set (optional)"
    radius = max([r for r in JOOBLE_RADII if r <= radius_km] or [0])
    host = "de.jooble.org" if country_code == "de" else "jooble.org"
    jobs, err = [], ""
    for kw in keywords:
        body = {"keywords": kw, "location": place or "", "radius": str(radius), "page": "1"}
        try:
            r = requests.post(f"https://{host}/api/{api_key}", json=body,
                              headers=HEADERS, timeout=TIMEOUT)
            r.raise_for_status()
            data = r.json().get("jobs") or []
        except Exception as exc:  # noqa: BLE001
            err = str(exc)
            continue
        for o in data:
            jobs.append(_job(f"Jooble ({o.get('source') or 'web'})", o.get("title"),
                             o.get("company"), o.get("location"), o.get("link"),
                             description=(o.get("snippet") or "") + " " + (o.get("type") or ""),
                             posted=o.get("updated")))
    return jobs, ("" if jobs else err)


# ---------------------------------------------------------------------------
# 5. Sites with no open access: one-click search links
# ---------------------------------------------------------------------------
def search_links(keyword, location, radius_km):
    k, loc = quote_plus(keyword), quote_plus(location)
    miles = max(5, int(radius_km * 0.62))
    return {
        "LinkedIn": f"https://www.linkedin.com/jobs/search/?keywords={k}&location={loc}&distance={miles}",
        "Indeed": f"https://de.indeed.com/jobs?q={k}&l={loc}&radius={radius_km}",
        "StepStone": f"https://www.stepstone.de/jobs/{quote_plus(keyword.replace(' ', '-'))}/in-{quote_plus(location)}?radius={radius_km}",
        "XING": f"https://www.xing.com/jobs/search?keywords={k}&location={loc}&radius={radius_km}",
        "Arbeitsagentur (website)": f"https://www.arbeitsagentur.de/jobsuche/suche?was={k}&wo={loc}&umkreis={radius_km}",
        "Google Jobs": f"https://www.google.com/search?q={k}+jobs+{loc}&ibp=htl;jobs",
    }


GREEN_BOARDS = {
    "GreenJobs.de": "https://www.greenjobs.de/",
    "Jobverde": "https://www.jobverde.de/",
    "nachhaltigejobs.de": "https://www.nachhaltigejobs.de/",
    "goodjobs.eu": "https://goodjobs.eu/",
    "EURES (EU job mobility portal)": "https://eures.europa.eu/",
    "EU Careers (EPSO)": "https://eu-careers.europa.eu/",
}
