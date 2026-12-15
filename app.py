"""OpenDesk: one search across German and EU job sources, ranked against your profile.

Run with:  streamlit run app.py
"""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

import ai
import locations
import scoring
import sources

APP_NAME = "OpenDesk"
HERE = Path(__file__).parent
COMPANIES_FILE = HERE / "companies.json"
TRACKER_FILE = HERE / "tracker.csv"
PROFILE_FILE = HERE / "profile.json"
KEYS_FILE = HERE / "api_keys.json"
CV_FILE = HERE / "cv.pdf"
DOCS_DIR = HERE / "documents"

st.set_page_config(page_title=APP_NAME, page_icon="🔎", layout="wide")


# ---------------------------------------------------------------- settings files
def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def save_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


SYSTEMS = list(sources.CAREER_SYSTEMS)
companies = load_json(COMPANIES_FILE, {})
companies = {s: companies.get(s, []) for s in SYSTEMS}
profile_saved = load_json(PROFILE_FILE, {})
api_keys = load_json(KEYS_FILE, {})

DEFAULT_KEYWORDS = [
    "Werkstudent Nachhaltigkeit", "Werkstudent ESG", "Werkstudent Sustainability",
    "Praktikum Nachhaltigkeit", "Carbon Accounting", "THG Bilanz", "CSRD",
    "Nachhaltigkeitsmanagement",
]
DEFAULT_AVOID = ["bauingenieur", "civil engineering", "steuerfachangestellte", "pflege"]
KEY_NAMES = {
    "ADZUNA_APP_ID": "Adzuna app ID",
    "ADZUNA_APP_KEY": "Adzuna app key",
    "JSEARCH_API_KEY": "JSearch key (RapidAPI)",
    "JOOBLE_API_KEY": "Jooble key",
    "ANTHROPIC_API_KEY": "Anthropic API key (for OpenDesk AI)",
}
SOURCE_KEYS = ["ADZUNA_APP_ID", "ADZUNA_APP_KEY", "JSEARCH_API_KEY", "JOOBLE_API_KEY"]
# Sources that search by place themselves (their results are already near your cities)
PLACE_SEARCHED = ("Arbeitsagentur", "Adzuna", "JSearch", "Jooble")


def secret(name: str) -> str:
    """API key from the Settings tab, .streamlit/secrets.toml or an environment variable."""
    if api_keys.get(name):
        return api_keys[name]
    try:
        return st.secrets.get(name, "") or os.environ.get(name, "")
    except Exception:  # noqa: BLE001
        return os.environ.get(name, "")


def ai_client():
    return ai.make_client(secret("ANTHROPIC_API_KEY"))


def require_password() -> None:
    """When an APP_PASSWORD secret is set (as on the online version), ask for it first."""
    password = secret("APP_PASSWORD")
    if not password or st.session_state.get("signed_in"):
        return
    st.title(f"🔒 {APP_NAME}")
    with st.form("sign_in"):
        entered = st.text_input("Password", type="password")
        if st.form_submit_button("Sign in", type="primary"):
            if hmac.compare_digest(entered.encode(), password.encode()):
                st.session_state["signed_in"] = True
                st.rerun()
            st.error("Wrong password.")
    st.stop()


require_password()


has_adzuna = bool(secret("ADZUNA_APP_ID") and secret("ADZUNA_APP_KEY"))
has_jsearch = bool(secret("JSEARCH_API_KEY"))
has_jooble = bool(secret("JOOBLE_API_KEY"))


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.header("📍 Location")
    country_names = list(locations.COUNTRIES)
    saved_countries = [c for c in profile_saved.get("countries", ["Germany"])
                       if c in country_names]
    sel_countries = st.multiselect("Countries", country_names, default=saved_countries,
                                   placeholder="Choose one or more countries")
    city_options = [f"{c}/{city}" for c in sel_countries for city in locations.COUNTRIES[c][1]]
    saved_cities = profile_saved.get("cities")
    if saved_cities is None:  # settings saved by the old version: one typed location
        found = locations.find_city(profile_saved.get("location", ""))
        saved_cities = [f"{found[0]}/{found[1]}"] if found else []
    sel_cities = st.multiselect(
        "Cities", city_options, default=[c for c in saved_cities if c in city_options],
        format_func=lambda k: (k.split("/", 1)[1] + (f" ({k.split('/', 1)[0]})"
                                                    if len(sel_countries) > 1 else "")),
        placeholder="Type to search cities",
        help="Leave empty to search the whole country. You can pick several cities.",
    )
    city_pairs = [tuple(k.split("/", 1)) for k in sel_cities]
    whole_countries = [c for c in sel_countries if not any(cc == c for cc, _ in city_pairs)]
    if whole_countries:
        st.caption("Whole country: " + ", ".join(whole_countries))
    radius = st.slider("Radius around each city (km)", 10, 200,
                       profile_saved.get("radius", 50), step=10)
    include_remote = st.checkbox("Include remote jobs", profile_saved.get("remote", True))

    st.header("🧰 Filters")
    days = st.slider("Posted in the last (days)", 1, 60, profile_saved.get("days", 30))
    student_only = st.checkbox("Student jobs only (Werkstudent / Praktikum / Intern)",
                               profile_saved.get("student_only", True))
    hide_german = st.checkbox("Hide jobs that require fluent German",
                              profile_saved.get("hide_german", True))
    min_score = st.slider("Minimum fit score", 0, 100, profile_saved.get("min_score", 10))
    avoid = st.text_input(
        "Words that mean 'not for me' (comma separated)",
        ", ".join(profile_saved.get("avoid", DEFAULT_AVOID)),
    )
    avoid = [a.strip().lower() for a in avoid.split(",") if a.strip()]
    saved_kw_text = st.text_area(
        "Saved keywords (used when the search bar is empty, one per line)",
        "\n".join(profile_saved.get("keywords", DEFAULT_KEYWORDS)), height=150,
    )
    saved_keywords = [k.strip() for k in saved_kw_text.splitlines() if k.strip()]

    st.header("🌐 Sources")
    use_ba = st.checkbox("Arbeitsagentur Jobbörse (Germany)", True)
    use_arbeitnow = st.checkbox("Arbeitnow (Germany / EU)", True)
    use_companies = st.checkbox(
        f"Company career pages ({sum(len(v) for v in companies.values())} companies)", True)
    use_adzuna = st.checkbox("Adzuna (many job boards)", has_adzuna, disabled=not has_adzuna)
    use_jsearch = st.checkbox("JSearch (Google Jobs: LinkedIn, Indeed, StepStone...)",
                              has_jsearch, disabled=not has_jsearch)
    use_jooble = st.checkbox("Jooble (many job boards)", has_jooble, disabled=not has_jooble)
    if not (has_adzuna and has_jsearch and has_jooble):
        st.caption("Greyed-out sources need a free key: add it in the **Settings** tab.")
    load_details = st.checkbox("Load full Arbeitsagentur descriptions for top 40 "
                               "(better German check, slower)", True)

    if st.button("Save these settings as default"):
        save_json(PROFILE_FILE, {
            **profile_saved,
            "countries": sel_countries, "cities": sel_cities, "radius": radius,
            "remote": include_remote, "days": days, "student_only": student_only,
            "hide_german": hide_german, "min_score": min_score,
            "keywords": saved_keywords, "avoid": avoid,
            "profile_terms": profile_saved.get("profile_terms", scoring.DEFAULT_PROFILE),
        })
        st.success("Saved to profile.json")

profile_terms = profile_saved.get("profile_terms", scoring.DEFAULT_PROFILE)


# ---------------------------------------------------------------- header and search bar
st.title(f"🔎 {APP_NAME}")
st.caption("One search across the Arbeitsagentur, Google Jobs, Adzuna, Jooble, Arbeitnow and "
           "company career pages, ranked by how well each job fits your profile.")

with st.form("search_bar", border=False):
    c_query, c_button = st.columns([6, 1], vertical_alignment="bottom")
    query = c_query.text_input(
        "Search jobs", key="query",
        placeholder="Job title or keywords, separated by commas: "
                    "Werkstudent ESG, Carbon Accounting, CSRD",
        help="Leave empty to use your saved keywords from the sidebar.")
    search_clicked = c_button.form_submit_button("Search", type="primary", width="stretch")

query_keywords = [k.strip() for k in re.split(r"[,;\n]", query) if k.strip()]
keywords = query_keywords or saved_keywords
place_text = ", ".join([city for _, city in city_pairs] + whole_countries) or "no location"
st.caption(f"Searching for **{', '.join(keywords[:6])}"
           f"{' …' if len(keywords) > 6 else ''}** in **{place_text}**"
           f"{f' (+{radius} km)' if city_pairs else ''}")


# ---------------------------------------------------------------- fetching
@st.cache_data(ttl=3600, show_spinner=False)
def run_search(city_pairs, whole_countries, radius, days, keywords, use_ba, use_arbeitnow,
               use_companies, use_adzuna, use_jsearch, use_jooble, companies_json, keys_json):
    """city_pairs: ((country, city), ...); whole_countries: countries with no city picked."""
    comps, keys = json.loads(companies_json), json.loads(keys_json)
    # One search per picked city, plus one for each whole country
    targets = list(city_pairs) + [(c, "") for c in whole_countries]
    tasks = {}
    with ThreadPoolExecutor(max_workers=10) as pool:
        for country, city in targets:
            label = city or f"all of {country}"
            code = sources.ADZUNA_COUNTRIES.get(country)
            iso = locations.ISO_CODES.get(country, "de")
            if use_ba and country == "Germany":
                tasks[f"Arbeitsagentur: {label}"] = pool.submit(
                    sources.fetch_arbeitsagentur, keywords, city, radius, days)
            if use_adzuna and code:
                tasks[f"Adzuna: {label}"] = pool.submit(
                    sources.fetch_adzuna, keys["ADZUNA_APP_ID"], keys["ADZUNA_APP_KEY"],
                    keywords[:4], code, city, radius, days)
            if use_jsearch:
                # Free plan: about 200 requests a month, so only the first 3 keywords
                tasks[f"JSearch: {label}"] = pool.submit(
                    sources.fetch_jsearch, keys["JSEARCH_API_KEY"], keywords[:3],
                    city or country, iso, days, radius)
            if use_jooble:
                tasks[f"Jooble: {label}"] = pool.submit(
                    sources.fetch_jooble, keys["JOOBLE_API_KEY"], keywords[:6],
                    city or country, radius, iso)
        if use_arbeitnow:
            tasks["Arbeitnow"] = pool.submit(sources.fetch_arbeitnow)
        if use_companies:
            for system, names in comps.items():
                fetcher = sources.CAREER_SYSTEMS[system][0]
                for name in names:
                    tasks[f"Company ({system}): {name}"] = pool.submit(fetcher, name)
        results, status = [], {}
        for name, fut in tasks.items():
            try:
                jobs, err = fut.result()
            except Exception as exc:  # noqa: BLE001
                jobs, err = [], str(exc)
            results.extend(jobs)
            status[name] = (len(jobs), err)
    return results, status


def search_context(city_pairs, whole_countries, sel_countries, radius, days, keywords,
                   query_mode) -> dict:
    """Everything that decides which jobs a search keeps."""
    return {"city_pairs": list(city_pairs), "whole_countries": list(whole_countries),
            "sel_countries": list(sel_countries), "radius": radius, "days": days,
            "keywords": list(keywords), "query_mode": query_mode,
            "include_remote": include_remote}


def place_ok(job, ctx) -> bool:
    """Keep a job if it is within the radius of a picked city, in a whole picked country,
    or remote (when remote jobs are included). Also fills in the distance when known."""
    loc = job.get("location") or ""
    ok, dist = locations.match(loc, ctx["city_pairs"], ctx["whole_countries"], ctx["radius"])
    if job.get("distance_km") is None and dist is not None:
        job["distance_km"] = dist
    if ok:
        return True
    if ctx["include_remote"] and (job.get("remote") or locations.is_remote(loc)):
        # Remote is fine when no other place is named, or the place is one of your
        # countries or Europe as a whole; "Remote, Mexico City" is not.
        rest = locations.fold(loc)
        for w in locations.REMOTE_WORDS:
            rest = rest.replace(w, " ")
        rest = re.sub(r"[^a-z]+", " ", rest).strip()
        if not rest or re.search(r"\b(europe|eu|emea|dach|worldwide|global)\b", rest):
            return True
        found = locations.find_city(loc)
        country = found[0] if found else locations.find_country(loc)
        if country in ctx["sel_countries"]:
            return True
    if job["source"].startswith(PLACE_SEARCHED):
        # The site already searched around your cities. Drop the job only if its place
        # is clearly somewhere else; a small town we don't know is kept.
        if locations.find_city(loc):
            return False
        country = locations.find_country(loc)
        return country is None or country in ctx["sel_countries"]
    return False


def keyword_ok(job, ctx) -> bool:
    if job["source"].startswith("Company:") and not ctx["query_mode"]:
        return True  # you chose these companies: show all their jobs, ranked by fit
    text = (job["title"] + " " + job["description"]).lower()
    generic = {"werkstudent", "praktikum", "working", "student", "intern", "internship",
               "job", "jobs", "m/w/d"}
    words = {w.lower() for k in ctx["keywords"] for w in k.split() if w.lower() not in generic}
    strong = [] if ctx["query_mode"] else [t for t, w in profile_terms.items() if w >= 3]
    return any(re.search(r"(?<![a-zäöü])" + re.escape(w) + r"(?![a-zäöü])", text)
               for w in list(words) + strong)


def recent_ok(job, ctx) -> bool:
    try:
        return (date.fromisoformat(job.get("posted", "")[:10])
                >= date.today() - timedelta(ctx["days"]))
    except ValueError:
        return True  # no date given: keep


def find_jobs(ctx, with_details: bool) -> tuple[list[dict], dict]:
    """Run a search and return (unique, scored jobs; source status)."""
    keys = {k: secret(k) for k in SOURCE_KEYS}
    raw, status = run_search(tuple(map(tuple, ctx["city_pairs"])), tuple(ctx["whole_countries"]),
                             ctx["radius"], ctx["days"], tuple(ctx["keywords"]), use_ba,
                             use_arbeitnow, use_companies, use_adzuna, use_jsearch, use_jooble,
                             json.dumps(companies), json.dumps(keys))
    rows, seen = [], set()
    for job in raw:
        job = dict(job)
        if not place_ok(job, ctx) or not keyword_ok(job, ctx) or not recent_ok(job, ctx):
            continue
        key = scoring.normalize_key(job)
        if key in seen:
            continue
        seen.add(key)
        job["id"] = "J" + hashlib.md5((job.get("url") or key).encode()).hexdigest()[:6]
        rows.append(job)
    for r in rows:
        r["score"], r["why"] = scoring.score_job(r, profile_terms, avoid)
    if with_details:
        top_ba = sorted([r for r in rows if r["source"] == "Arbeitsagentur"],
                        key=lambda r: -r["score"])[:40]
        with ThreadPoolExecutor(max_workers=6) as pool:
            descs = list(pool.map(sources.fetch_ba_description,
                                  [r.get("_ba_ref", "") for r in top_ba]))
        for r, d in zip(top_ba, descs):
            if d:
                r["description"] = d
                r["_details_loaded"] = True
                r["score"], r["why"] = scoring.score_job(r, profile_terms, avoid)
    for r in rows:
        r["german"] = scoring.german_flag(r["title"] + " " + r["description"])
        r["student"] = scoring.is_student_job(r)
        r["site"] = "Company page" if r["source"].startswith("Company:") else r["source"]
    return rows, status


def job_details(job: dict) -> dict:
    """Load the full Arbeitsagentur description when only the short one is known."""
    if job["source"] == "Arbeitsagentur" and not job.get("_details_loaded"):
        d = sources.fetch_ba_description(job.get("_ba_ref", ""))
        if d:
            job["description"], job["_details_loaded"] = d, True
            job["german"] = scoring.german_flag(job["title"] + " " + d)
    return job


if search_clicked:
    st.session_state.pop("table", None)
    if not sel_countries:
        st.warning("Choose at least one country in the sidebar.")
        st.stop()
    if not keywords:
        st.warning("Type keywords in the search bar or add saved keywords in the sidebar.")
        st.stop()
    with st.spinner("Searching all sources..."):
        ctx = search_context(city_pairs, whole_countries, sel_countries, radius, days,
                             keywords, bool(query_keywords))
        rows, status = find_jobs(ctx, load_details)
    st.session_state["table"] = rows
    st.session_state["status"] = status
    st.session_state["searched_at"] = pd.Timestamp.now().strftime("%H:%M")
    st.session_state.setdefault("job_store", {}).update({r["id"]: r for r in rows})
    st.session_state.pop("ai_verdicts", None)


# ---------------------------------------------------------------- tracker helpers
TRACKER_COLS = ["added", "title", "company", "location", "score", "german", "url",
                "status", "notes"]


def read_tracker() -> pd.DataFrame:
    if not TRACKER_FILE.exists():
        return pd.DataFrame(columns=TRACKER_COLS)
    tr = pd.read_csv(TRACKER_FILE)
    for col in ["title", "company", "location", "german", "url", "status", "notes"]:
        tr[col] = tr[col].fillna("").astype(str)
    return tr


def add_to_tracker(rows: list[dict]) -> int:
    old = read_tracker()
    new = pd.DataFrame([{
        "added": date.today().isoformat(), "title": r.get("title"),
        "company": r.get("company"), "location": r.get("location"),
        "score": r.get("score"), "german": r.get("german"), "url": r.get("url"),
        "status": "To apply", "notes": r.get("notes") or "",
    } for r in rows], columns=TRACKER_COLS)
    new = new[~new["url"].isin(old["url"])] if not old.empty else new
    pd.concat([old, new], ignore_index=True)[TRACKER_COLS].to_csv(TRACKER_FILE, index=False)
    return len(new)


def update_tracker(url: str, status: str, notes: str) -> bool:
    tr = read_tracker()
    hit = tr["url"] == url
    if not hit.any():
        return False
    tr.loc[hit, "status"] = status
    if notes:
        tr.loc[hit, "notes"] = notes
    tr.to_csv(TRACKER_FILE, index=False)
    return True


# ---------------------------------------------------------------- UI
tab_results, tab_agent, tab_paste, tab_links, tab_tracker, tab_companies, tab_profile, \
    tab_settings = st.tabs(["Search results", "✨ AI Agent", "Paste a job (LinkedIn etc.)",
                            "Other job sites", "My tracker", "Companies", "Profile",
                            "Settings"])


with tab_results:
    status = st.session_state.get("status")
    if status:
        n_ok = sum(1 for n, e in status.values() if n)
        with st.expander(f"Source status: {n_ok} of {len(status)} sources returned jobs "
                         f"(searched at {st.session_state.get('searched_at', '')})"):
            st.dataframe(pd.DataFrame([
                {"Source": name,
                 "Jobs": n,
                 "Status": "✅ OK" if n else ("⚠️ " + err[:150] if err else "No matches")}
                for name, (n, err) in status.items()]),
                hide_index=True, width="stretch")

    rows = st.session_state.get("table")
    if rows is None:
        st.info("Type what you are looking for in the search bar (or leave it empty to use "
                "your saved keywords), pick countries and cities in the sidebar, then click "
                "**Search**.")
    else:
        df = pd.DataFrame(rows)
        if df.empty:
            st.warning("No jobs found. Try other keywords, more cities, a bigger radius or "
                       "turn on more sources.")
        else:
            if student_only:
                df = df[df["student"]]
            if hide_german:
                df = df[df["german"] != "Fluent German required"]
            df = df[df["score"] >= min_score]

            f1, f2, f3 = st.columns([3, 2, 2])
            refine = f1.text_input("Filter these results", placeholder="e.g. Köln, audit, PwC")
            sites = sorted(df["site"].unique()) if not df.empty else []
            pick_sites = f2.multiselect("Sources", sites, default=sites)
            sort_by = f3.selectbox("Sort by", ["Best fit", "Newest", "Nearest"])
            if refine:
                t = refine.lower()
                df = df[(df["title"] + " " + df["company"] + " " + df["location"] + " " +
                         df["description"]).str.lower().str.contains(t, regex=False)]
            df = df[df["site"].isin(pick_sites)]
            if sort_by == "Newest":
                df = df.sort_values("posted", ascending=False)
            elif sort_by == "Nearest":
                df = df.sort_values("distance_km", na_position="last")
            else:
                df = df.sort_values("score", ascending=False)

            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Jobs shown", len(df))
            m2.metric("Unique jobs found", len(rows))
            m3.metric("Good fit (score 50+)", int((df["score"] >= 50).sum()))
            m4.metric("English OK", int((df["german"] == "English OK").sum()))

            # AI shortlist: Claude reads the best-ranked jobs against the CV
            verdicts = st.session_state.setdefault("ai_verdicts", {})
            a1, a2 = st.columns([1, 3], vertical_alignment="center")
            if a1.button("✨ AI shortlist (top 20)", disabled=df.empty):
                top = df.sort_values("score", ascending=False).head(20).to_dict("records")
                with st.spinner("Claude is reading the top 20 jobs against your CV..."):
                    try:
                        with ThreadPoolExecutor(max_workers=6) as pool:
                            top = list(pool.map(job_details, top))
                        result = ai.ai_shortlist(ai_client(), ai.cv_block(CV_FILE),
                                                 profile_terms, top)
                        verdicts.update({v.job_id: v.model_dump() for v in result.jobs})
                    except Exception as exc:  # noqa: BLE001
                        st.error(ai.explain_error(exc))
            a2.caption("Claude judges each of the 20 best-ranked jobs against your CV "
                       "and says which to apply for, why, and what's missing."
                       + ("" if CV_FILE.exists() else
                          " **Upload your CV in the Profile tab** for better judgments."))
            if verdicts:
                df = df.copy()
                df["ai_fit"] = df["id"].map(lambda i: verdicts.get(i, {}).get("fit"))
                df["ai_verdict"] = df["id"].map(lambda i: verdicts.get(i, {}).get("verdict", ""))
                df["ai_note"] = df["id"].map(
                    lambda i: (f"{verdicts[i]['why']} Gaps: {verdicts[i]['gaps']}"
                               if i in verdicts else ""))
                df = df.sort_values(["ai_fit", "score"], ascending=False, na_position="last") \
                    if sort_by == "Best fit" else df

            ai_cols = ["ai_verdict", "ai_fit"] if verdicts else []
            view = df[ai_cols + ["score", "title", "company", "location", "distance_km",
                                 "german", "site", "posted", "why"]
                      + (["ai_note"] if verdicts else []) + ["url"]].copy()
            view.insert(0, "save", False)
            edited = st.data_editor(
                view, hide_index=True, width="stretch", height=560,
                column_config={
                    "save": st.column_config.CheckboxColumn("Save", width="small"),
                    "score": st.column_config.ProgressColumn("Fit", min_value=0,
                                                             max_value=100, format="%d"),
                    "url": st.column_config.LinkColumn("Link", display_text="Open"),
                    "distance_km": st.column_config.NumberColumn("km", format="%.0f"),
                    "site": st.column_config.TextColumn("Source"),
                    "why": st.column_config.TextColumn("Why it matches", width="large"),
                    "ai_verdict": st.column_config.TextColumn("AI verdict"),
                    "ai_fit": st.column_config.NumberColumn("AI fit", format="%d"),
                    "ai_note": st.column_config.TextColumn("AI notes", width="large"),
                },
                disabled=[c for c in view.columns if c != "save"],
            )
            c1, c2 = st.columns(2)
            if c1.button("Add ticked jobs to my tracker"):
                picked = edited[edited["save"]].to_dict("records")
                n = add_to_tracker(picked)
                st.success(f"Added {n} job(s) to the tracker.")
            buf = io.BytesIO()
            df.drop(columns=[c for c in df.columns if c.startswith("_")]).to_excel(
                buf, index=False)
            c2.download_button("Download results as Excel", buf.getvalue(),
                               file_name=f"opendesk_jobs_{date.today()}.xlsx")


def agent_search(kw, cities, countries, radius_km, days_n):
    """search_jobs tool: search with the agent's choices, falling back to the sidebar."""
    pairs, unknown = [], []
    for name in cities:
        found = locations.find_city(name)
        if found and found not in pairs:
            pairs.append(found)
        elif not found:
            unknown.append(name)
    picked_countries = {locations.find_country(c) for c in countries} - {None}
    if not pairs and not picked_countries:
        pairs, picked_countries = list(city_pairs), set(sel_countries)
    sel = sorted({c for c, _ in pairs} | picked_countries)
    whole = [c for c in sel if not any(pc == c for pc, _ in pairs)]
    ctx = search_context(pairs, whole, sel, radius_km or radius, days_n or days,
                         kw or keywords, True)
    rows, status = find_jobs(ctx, with_details=False)
    summary = {
        "keywords": ctx["keywords"], "cities": [c for _, c in pairs],
        "whole_countries": whole, "radius_km": ctx["radius"], "posted_within_days": ctx["days"],
        "remote_included": include_remote,
        "sources_failed": {n: e[:120] for n, (cnt, e) in status.items() if e and not cnt},
    }
    if unknown:
        summary["cities_not_recognised"] = unknown
    return rows, summary


def preferences_text() -> str:
    where = ", ".join([c for _, c in city_pairs] + [f"all of {c}" for c in whole_countries])
    return (f"- Location: {where or 'not set'} (radius {radius} km), remote jobs "
            f"{'welcome' if include_remote else 'not wanted'}\n"
            f"- Student jobs only (Werkstudent / internship): {'yes' if student_only else 'no'}\n"
            f"- Avoid jobs requiring fluent German: {'yes' if hide_german else 'no'}\n"
            f"- Usual search keywords: {', '.join(saved_keywords)}\n"
            f"- Not interested in: {', '.join(avoid)}\n"
            f"- Today's date: {date.today().isoformat()}")


QUICK_TASKS = {
    "🎯 Find my best matches":
        "Find the best current jobs for me based on my CV and preferences. Search with several "
        "keyword variants, read the most promising postings, and give me a ranked shortlist of "
        "up to 8 with a one-line reason, the German requirement and the link.",
    "📋 Review my tracker":
        "Go through my tracker. Tell me what to do next for each job and which ones to "
        "prioritise this week.",
    "✍️ Cover letter for my top job":
        "Pick the best-fitting job from my tracker (or search if the tracker is empty), read "
        "the posting, research the company briefly, and draft a tailored cover letter. "
        "Save it as a document.",
    "🎤 Interview prep":
        "Pick the job in my tracker with status 'Interview' (or the best-fitting one), research "
        "the company and prepare me: likely questions, strong answers based on my CV, and "
        "questions I should ask.",
}

with tab_agent:
    st.subheader("✨ Your AI career agent")
    st.caption("Ask in English or German. The agent searches live jobs with your sources, reads "
               "postings, checks them against your CV, researches employers on the web, keeps "
               "your tracker up to date and drafts cover letters. It never applies or sends "
               "anything for you.")
    if not CV_FILE.exists():
        st.info("Upload your CV in the **Profile** tab so the agent can judge your fit and "
                "write cover letters.")
    history = st.session_state.setdefault("agent_history", [])  # messages sent to Claude
    chat = st.session_state.setdefault("agent_chat", [])  # what the chat shows
    docs = st.session_state.setdefault("agent_docs", [])

    quick_cols = st.columns(len(QUICK_TASKS) + 1)
    quick_prompt = None
    for col, (label, prompt) in zip(quick_cols, QUICK_TASKS.items()):
        if col.button(label, width="stretch"):
            quick_prompt = prompt
    if quick_cols[-1].button("🗑️ New chat", width="stretch"):
        for k in ("agent_history", "agent_chat", "agent_docs"):
            st.session_state.pop(k, None)
        st.rerun()

    for role, text, steps in chat:
        with st.chat_message(role):
            if steps:
                with st.expander(f"{len(steps)} step(s)"):
                    st.markdown("\n".join(f"- {s}" for s in steps))
            st.markdown(text)

    user_text = st.chat_input("Ask your career agent, e.g. 'Find ESG working student jobs in "
                              "Köln that don't need fluent German'") or quick_prompt
    if user_text:
        chat.append(("user", user_text, []))
        with st.chat_message("user"):
            st.markdown(user_text)
        with st.chat_message("assistant"):
            steps = []
            box = st.status("Working on it...", expanded=True)

            def on_step(text):
                steps.append(text)
                box.write(text)

            toolbox = ai.Toolbox(
                search_fn=agent_search, job_store=st.session_state.setdefault("job_store", {}),
                tracker_list=lambda: read_tracker().to_dict("records"),
                tracker_add=add_to_tracker, tracker_update=update_tracker,
                docs_dir=DOCS_DIR, detail_fn=job_details)
            message = (ai.start_conversation(ai.cv_block(CV_FILE), preferences_text(), user_text)
                       if not history else {"role": "user", "content": user_text})
            try:
                new_history, answer = ai.agent_turn(ai_client(), history + [message], toolbox,
                                                    on_step)
                st.session_state["agent_history"] = new_history
                box.update(label=f"Done: {len(steps)} step(s)", state="complete",
                           expanded=False)
            except Exception as exc:  # noqa: BLE001
                answer = "⚠️ " + ai.explain_error(exc)
                box.update(label="Stopped", state="error", expanded=False)
            st.markdown(answer or "_No answer._")
            chat.append(("assistant", answer or "_No answer._", steps))
            docs.extend(p for p in toolbox.saved_docs if p not in docs)

    if docs:
        st.markdown("**Documents from this chat**")
        for p in docs:
            if p.exists():
                st.download_button(f"⬇️ {p.name}", p.read_bytes(), file_name=p.name,
                                   key=f"doc_{p.name}")


with tab_paste:
    st.write("Copy a whole job posting from LinkedIn, Indeed, StepStone or any site "
             "and paste it here.")
    p_title = st.text_input("Job title")
    p_company = st.text_input("Company")
    p_url = st.text_input("Link (optional)")
    p_text = st.text_area("Job description", height=260)
    if st.button("Check this job") and p_text:
        job = {"title": p_title, "company": p_company, "description": p_text,
               "location": "", "url": p_url}
        score, why = scoring.score_job(job, profile_terms, avoid)
        flag = scoring.german_flag(p_title + " " + p_text)
        st.metric("Fit score", f"{score}/100")
        st.write(f"**German:** {flag}  \n**Student job:** "
                 f"{'yes' if scoring.is_student_job(job) else 'not clear'}  \n"
                 f"**Matching terms:** {why}")
        st.session_state["pasted"] = {**job, "score": score, "german": flag}
    if "pasted" in st.session_state and st.button("Add this job to my tracker"):
        add_to_tracker([st.session_state["pasted"]])
        st.success("Added.")


with tab_links:
    st.write("These sites don't allow automatic access, so here are ready-made searches "
             "with your keywords, location and radius.")
    link_places = [city for _, city in city_pairs] + whole_countries
    link_place = st.selectbox("Location for these links", link_places or ["Germany"])
    for kw in keywords[:6]:
        links = sources.search_links(kw, link_place, radius)
        st.markdown(f"**{kw}:** " + " · ".join(f"[{n}]({u})" for n, u in links.items()))
    st.subheader("Sustainability and EU job boards")
    st.markdown("\n".join(f"- [{n}]({u})" for n, u in sources.GREEN_BOARDS.items()))


with tab_tracker:
    if TRACKER_FILE.exists():
        tr = pd.read_csv(TRACKER_FILE)
        for col in ["title", "company", "location", "german", "url", "status", "notes"]:
            tr[col] = tr[col].fillna("").astype(str)
        counts = tr["status"].value_counts()
        cols = st.columns(5)
        for col, s in zip(cols, ["To apply", "Applied", "Interview", "Offer", "Rejected"]):
            col.metric(s, int(counts.get(s, 0)))
        edited_tr = st.data_editor(
            tr, hide_index=True, width="stretch", num_rows="dynamic",
            column_config={
                "status": st.column_config.SelectboxColumn(
                    "Status", options=["To apply", "Applied", "Interview", "Offer",
                                       "Rejected", "Not interested"]),
                "url": st.column_config.LinkColumn("Link", display_text="Open"),
            })
        b1, b2 = st.columns(2)
        if b1.button("Save tracker"):
            edited_tr.to_csv(TRACKER_FILE, index=False)
            st.success("Saved.")
        b2.download_button("Download a backup (CSV)", TRACKER_FILE.read_bytes(),
                           file_name=f"opendesk_tracker_{date.today()}.csv")
    else:
        st.info("Tick jobs in the results and click 'Add ticked jobs to my tracker'.")
    with st.expander("Restore the tracker from a backup"):
        st.caption("The online version forgets files when it restarts. Download a backup "
                   "after changes and restore it here when the tracker is empty.")
        backup = st.file_uploader("Tracker backup (CSV)", type=["csv"], key="tracker_backup")
        if backup is not None and st.button("Restore this backup"):
            restored = pd.read_csv(backup)
            missing = [c for c in TRACKER_COLS if c not in restored.columns]
            if missing:
                st.error("This file isn't an OpenDesk tracker backup "
                         f"(missing columns: {', '.join(missing)}).")
            else:
                restored[TRACKER_COLS].to_csv(TRACKER_FILE, index=False)
                st.success(f"Restored {len(restored)} jobs.")
                st.rerun()


with tab_companies:
    st.subheader("Company career pages")
    st.write("OpenDesk reads every job straight from these companies' career pages. "
             "Paste a careers or job link from a company you like and OpenDesk works out the "
             "rest. Supported: Personio, Greenhouse, Lever, SmartRecruiters, Workable, "
             "Recruitee and Ashby.")
    with st.form("add_company", clear_on_submit=True):
        link = st.text_input("Careers or job link",
                             placeholder="https://iscc-system-gmbh.jobs.personio.de/job/2184079")
        add_clicked = st.form_submit_button("Check and add")
    if add_clicked and link:
        found = sources.detect_career_page(link)
        if not found:
            st.error("OpenDesk can't read this careers page. It works with Personio, "
                     "Greenhouse, Lever, SmartRecruiters, Workable, Recruitee and Ashby links. "
                     "For other companies, use the 'Paste a job' tab.")
        else:
            system, name = found
            with st.spinner(f"Checking {name} on {system}..."):
                jobs, err = sources.CAREER_SYSTEMS[system][0](name)
            if err and not jobs:
                st.error(f"Couldn't read {name} on {system}: {err[:200]}")
            else:
                if name not in companies[system]:
                    companies[system].append(name)
                    save_json(COMPANIES_FILE, companies)
                    st.cache_data.clear()
                st.success(f"Added **{name}** ({system}): {len(jobs)} open jobs right now.")

    comp_df = pd.DataFrame([{"system": s, "company": n} for s in SYSTEMS
                            for n in companies[s]])
    if comp_df.empty:
        comp_df = pd.DataFrame(columns=["system", "company"])
    st.caption("Edit or delete rows below, then click Save. "
               "Company = the name in the careers link.")
    comp_edit = st.data_editor(
        comp_df, num_rows="dynamic", hide_index=True, width="stretch",
        column_config={"system": st.column_config.SelectboxColumn("System", options=SYSTEMS,
                                                                  required=True)})
    if st.button("Save company list"):
        new = {s: [] for s in SYSTEMS}
        for _, r in comp_edit.iterrows():
            if isinstance(r["system"], str) and isinstance(r["company"], str) \
                    and r["company"].strip() and r["system"] in new:
                new[r["system"]].append(r["company"].strip())
        save_json(COMPANIES_FILE, new)
        st.cache_data.clear()
        st.success("Saved. Run the search again.")
        st.rerun()


with tab_profile:
    st.subheader("Your CV")
    up = st.file_uploader("Upload your CV (PDF)", type=["pdf"],
                          help="Stored only on this Mac as cv.pdf in the OpenDesk folder. "
                               "The AI agent and the AI shortlist read it.")
    if up is not None and (not CV_FILE.exists() or CV_FILE.read_bytes() != up.getvalue()):
        CV_FILE.write_bytes(up.getvalue())
        st.session_state.pop("cv_profile", None)
        st.success("CV saved. Start a new chat in the AI Agent tab so the agent sees it.")
    if CV_FILE.exists():
        st.caption(f"CV on file: {CV_FILE.stat().st_size // 1024} KB.")
        if st.button("✨ Build my profile from my CV"):
            with st.spinner("Claude is reading your CV..."):
                try:
                    st.session_state["cv_profile"] = ai.profile_from_cv(
                        ai_client(), ai.cv_block(CV_FILE)).model_dump()
                except Exception as exc:  # noqa: BLE001
                    st.error(ai.explain_error(exc))
        cvp = st.session_state.get("cv_profile")
        if cvp:
            st.info(cvp["summary"])
            st.write(f"**{len(cvp['terms'])} profile terms** found and **search keywords:** "
                     + ", ".join(cvp["search_keywords"]))
            st.dataframe(pd.DataFrame(cvp["terms"]), hide_index=True, height=220)
            if st.button("Use these terms and keywords"):
                merged = dict(profile_terms)
                for t in cvp["terms"]:
                    term = t["term"].strip().lower()
                    merged[term] = max(merged.get(term, 0), min(max(t["weight"], 1), 5))
                save_json(PROFILE_FILE, {**profile_saved, "profile_terms": merged,
                                         "keywords": cvp["search_keywords"]})
                st.session_state.pop("cv_profile", None)
                st.success("Saved. Your fit scores and saved keywords now use your CV.")
                st.rerun()

    st.subheader("Profile terms and weights")
    st.caption("Higher weight = more important for your fit score. Add terms from your resume.")
    terms_df = pd.DataFrame([{"term": k, "weight": v} for k, v in profile_terms.items()])
    terms_edit = st.data_editor(terms_df, num_rows="dynamic", hide_index=True)
    if st.button("Save profile"):
        new_terms = {str(r["term"]).strip().lower():
                     (0 if pd.isna(r["weight"]) else int(r["weight"]))
                     for _, r in terms_edit.iterrows()
                     if not pd.isna(r["term"]) and str(r["term"]).strip()}
        save_json(PROFILE_FILE, {**profile_saved, "profile_terms": new_terms})
        st.success("Saved. Run the search again.")


with tab_settings:
    st.subheader("API keys for more job sources")
    st.write("These sources are free to start with. Each needs a key that you get by "
             "signing up on their website. Keys are stored only on this Mac, in "
             "`api_keys.json` in the OpenDesk folder.")
    st.markdown(
        "- **Adzuna** (collects jobs from many German and EU job boards): sign up at "
        "[developer.adzuna.com](https://developer.adzuna.com/) and copy the *Application ID* "
        "and *Application Key*.\n"
        "- **JSearch** (Google for Jobs, which includes jobs from LinkedIn, Indeed, StepStone, "
        "XING, Glassdoor and company sites): sign up at "
        "[rapidapi.com/letscrape-6bRBa3QguO5/api/jsearch]"
        "(https://rapidapi.com/letscrape-6bRBa3QguO5/api/jsearch), subscribe to the free "
        "*Basic* plan and copy your *X-RapidAPI-Key*. The free plan allows about 200 requests "
        "a month; OpenDesk uses 3 per city per search.\n"
        "- **Jooble** (collects jobs from many job boards): request a key at "
        "[jooble.org/api/about](https://jooble.org/api/about). The key arrives by email.")
    st.subheader("OpenDesk AI (Claude)")
    st.markdown(
        "The AI agent, AI shortlist and CV profile use Claude from Anthropic, billed to your "
        "own Anthropic account (separate from a claude.ai subscription). Set it up once:\n"
        "- **Recommended:** install the Anthropic CLI with `brew install anthropics/tap/ant`, "
        "run `ant auth login` in a terminal, sign in in the browser, then restart OpenDesk.\n"
        "- **Or:** create an API key at [platform.claude.com](https://platform.claude.com/keys/"
        "api-keys) and paste it below as *Anthropic API key*.\n\n"
        "Your CV, search results and tracker entries are sent to Claude when you use the AI "
        "features.")
    with st.form("keys"):
        new_keys = {k: st.text_input(label, value=api_keys.get(k, ""), type="password")
                    for k, label in KEY_NAMES.items()}
        if st.form_submit_button("Save keys"):
            save_json(KEYS_FILE, {k: v.strip() for k, v in new_keys.items() if v.strip()})
            st.cache_data.clear()
            st.success("Saved. The new sources are now switched on in the sidebar.")
            st.rerun()
    st.subheader("Cache")
    st.caption("Searches are remembered for an hour so repeat searches are instant and save "
               "your API quota.")
    if st.button("Clear cached searches"):
        st.cache_data.clear()
        st.success("Cleared. The next search fetches fresh jobs.")
