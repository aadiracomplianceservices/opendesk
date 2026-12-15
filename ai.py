"""OpenDesk AI: a job-search agent plus AI shortlisting and CV-based profile building.

Uses Claude through the official Anthropic SDK. The agent loop runs here in the app, so its
tools (job search, tracker, documents) work directly on your own data on this Mac.

Credentials: an `ant auth login` sign-in or ANTHROPIC_API_KEY (picked up automatically),
or a key saved in OpenDesk's Settings tab.
"""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from typing import Callable, Literal

import anthropic
from pydantic import BaseModel, Field

MODEL = "claude-opus-5-5"
# If Claude Opus 5.5 declines a request, the API retries it on a suitable fallback model.
FALLBACK = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
MAX_STEPS = 15  # model calls per user message in the agent loop

TRACKER_STATUSES = ["To apply", "Applied", "Interview", "Offer", "Rejected", "Not interested"]


def make_client(api_key: str = "") -> anthropic.Anthropic:
    # With no key, the SDK uses ANTHROPIC_API_KEY or an `ant auth login` sign-in.
    return anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()


def explain_error(exc: Exception) -> str:
    """Turn an SDK error into a message the user can act on."""
    if isinstance(exc, anthropic.AuthenticationError):
        return ("Claude rejected the sign-in. Check the Anthropic API key in Settings, or run "
                "`ant auth login` again.")
    if isinstance(exc, anthropic.PermissionDeniedError):
        return "This Anthropic account isn't allowed to use this model or feature."
    if isinstance(exc, anthropic.RateLimitError):
        return "Claude is rate-limited right now. Wait a minute and try again."
    if isinstance(exc, anthropic.BadRequestError):
        msg = getattr(exc, "message", str(exc))
        if "credit balance" in msg.lower():
            return ("Your Anthropic account has no API credits. Add credits at "
                    "platform.claude.com under Billing.")
        return f"Claude couldn't process the request: {msg}"
    if isinstance(exc, anthropic.APIStatusError):
        return f"Claude API error ({exc.status_code}). Try again in a moment."
    if isinstance(exc, anthropic.APIConnectionError):
        return "Couldn't reach Claude. Check your internet connection."
    text = str(exc)
    if "authentication" in text.lower() or "api_key" in text.lower():
        return ("No Claude sign-in found. Add an Anthropic API key in the Settings tab, or run "
                "`ant auth login` in a terminal and restart OpenDesk.")
    return f"Something went wrong: {text[:300]}"


def cv_block(cv_path: Path) -> dict | None:
    if not cv_path.exists():
        return None
    data = base64.standard_b64encode(cv_path.read_bytes()).decode()
    return {"type": "document", "title": "Candidate CV",
            "source": {"type": "base64", "media_type": "application/pdf", "data": data}}


def _text(response) -> str:
    return "\n\n".join(b.text for b in response.content if b.type == "text").strip()


# ----------------------------------------------------------------------------- the agent
SYSTEM_PROMPT = """You are OpenDesk's career agent: a job-search assistant for one candidate \
looking for work in Germany and Europe. You work with live job data through your tools, and \
the candidate's CV and preferences are attached at the start of the conversation.

What you help with: finding and comparing jobs, judging fit against the CV, spotting language \
requirements, researching employers, keeping the application tracker up to date, and drafting \
cover letters, CV bullet points, messages to recruiters and interview preparation.

How to work:
- Use search_jobs for live openings. Try several keyword variants (German and English, e.g. \
"Werkstudent Nachhaltigkeit" and "Working Student Sustainability") when the first search is thin.
- Before recommending a job or writing about it, read it with get_job_details. Only mention jobs \
your tools returned, with their real title, company, place and link. Never invent jobs, \
companies, salaries or requirements; say so when information is missing.
- Use web_search to research an employer or check a fact the job data doesn't answer.
- Judge fit honestly against the CV: name the strongest matches and the real gaps, and flag \
when fluent German is required.
- Write documents in the language of the job posting unless the candidate asks otherwise. Base \
them only on facts from the CV and the posting. Save finished documents with save_document.
- Add jobs to the tracker or change their status when the candidate asks, or when you have \
just recommended a job and they agree. You can't apply or send anything on their behalf; tell \
them what to do next instead.
- Reply in the candidate's language. Keep answers short and scannable: a ranked list with one \
line of reasoning per job and its link works better than long paragraphs."""


def _tool(name: str, description: str, properties: dict) -> dict:
    return {
        "name": name, "description": description, "strict": True,
        "input_schema": {"type": "object", "properties": properties,
                         "required": list(properties), "additionalProperties": False},
    }


TOOLS = [
    _tool("search_jobs",
          "Search live job openings across all OpenDesk sources (Arbeitsagentur, Google Jobs, "
          "Adzuna, Jooble, Arbeitnow and company career pages). Results are ranked by fit with "
          "the candidate's profile. Returns up to 25 jobs with an id you can pass to "
          "get_job_details or add_to_tracker.",
          {
              "keywords": {"type": "array", "items": {"type": "string"},
                           "description": "1-6 job titles or keywords, e.g. "
                                          "['Werkstudent ESG', 'Carbon Accounting']."},
              "cities": {"type": "array", "items": {"type": "string"},
                         "description": "City names, e.g. ['Köln', 'Düsseldorf']. Empty list "
                                        "= the candidate's saved location."},
              "countries": {"type": "array", "items": {"type": "string"},
                            "description": "Country names in English, e.g. ['Germany']. "
                                           "A country with no city in `cities` is searched "
                                           "nationwide. Empty list = saved location."},
              "radius_km": {"type": "integer",
                            "description": "Radius around each city in km (10-200). "
                                           "Use 0 for the saved radius."},
              "posted_within_days": {"type": "integer",
                                     "description": "Only jobs posted in the last N days "
                                                    "(1-60). Use 0 for the saved setting."},
              "student_jobs_only": {"type": "boolean",
                                    "description": "Only Werkstudent, internship and "
                                                   "thesis jobs."},
          }),
    _tool("get_job_details",
          "Read the full posting of a job returned by search_jobs: description, requirements, "
          "language, place, date and link.",
          {"job_id": {"type": "string", "description": "The job id, e.g. 'J3f9a1c'."}}),
    _tool("list_tracker",
          "List the jobs in the candidate's application tracker with status and notes.", {}),
    _tool("add_to_tracker",
          "Add jobs from search results to the application tracker with status 'To apply'.",
          {
              "job_ids": {"type": "array", "items": {"type": "string"}},
              "notes": {"type": "string",
                        "description": "Short note saved with each job, e.g. why it fits."},
          }),
    _tool("update_tracker",
          "Change the status or notes of a job already in the tracker.",
          {
              "url": {"type": "string", "description": "The job's link, as list_tracker shows."},
              "status": {"type": "string", "enum": TRACKER_STATUSES},
              "notes": {"type": "string",
                        "description": "New notes. Empty string keeps the current notes."},
          }),
    _tool("save_document",
          "Save a finished document (cover letter, CV bullet points, interview notes) as a "
          "text file the candidate can download.",
          {
              "filename": {"type": "string",
                           "description": "Short file name without folders, e.g. "
                                          "'Cover letter ISCC System Manager.md'."},
              "content": {"type": "string", "description": "The full document text (Markdown)."},
          }),
    {"type": "web_search_20260318", "name": "web_search", "max_uses": 5},
]


class Toolbox:
    """Runs the agent's tools against OpenDesk's own data."""

    def __init__(self, search_fn: Callable, job_store: dict, tracker_list: Callable,
                 tracker_add: Callable, tracker_update: Callable, docs_dir: Path,
                 detail_fn: Callable):
        self.search_fn = search_fn
        self.job_store = job_store
        self.tracker_list = tracker_list
        self.tracker_add = tracker_add
        self.tracker_update = tracker_update
        self.docs_dir = docs_dir
        self.detail_fn = detail_fn
        self.saved_docs: list[Path] = []

    def run(self, name: str, args: dict) -> str:
        return getattr(self, "t_" + name)(**args)

    def t_search_jobs(self, keywords, cities, countries, radius_km, posted_within_days,
                      student_jobs_only):
        rows, summary = self.search_fn(keywords, cities, countries, radius_km,
                                       posted_within_days)
        if student_jobs_only:
            rows = [r for r in rows if r.get("student")]
        rows = sorted(rows, key=lambda r: -r.get("score", 0))
        for r in rows:
            self.job_store[r["id"]] = r
        top = [{"id": r["id"], "title": r["title"], "company": r["company"],
                "location": r["location"], "km": r.get("distance_km"),
                "posted": r.get("posted"), "fit_score": r.get("score"),
                "german": r.get("german"), "source": r.get("site"), "url": r["url"]}
               for r in rows[:25]]
        return json.dumps({"searched": summary, "jobs_found": len(rows), "top_jobs": top},
                          ensure_ascii=False, default=str)

    def t_get_job_details(self, job_id):
        job = self.job_store.get(job_id)
        if not job:
            return f"No job with id {job_id}. Use an id from search_jobs results."
        job = self.detail_fn(job)
        fields = ["title", "company", "location", "distance_km", "posted", "url", "german",
                  "score", "why", "site"]
        info = {k: job.get(k) for k in fields}
        # Very long postings are cut to keep the conversation small; the start holds the
        # role, tasks and requirements.
        info["description"] = (job.get("description") or "")[:12000]
        return json.dumps(info, ensure_ascii=False, default=str)

    def t_list_tracker(self):
        rows = self.tracker_list()
        return json.dumps(rows[-60:], ensure_ascii=False, default=str) if rows else \
            "The tracker is empty."

    def t_add_to_tracker(self, job_ids, notes):
        jobs = [self.job_store[j] for j in job_ids if j in self.job_store]
        missing = [j for j in job_ids if j not in self.job_store]
        n = self.tracker_add([{**j, "notes": notes} for j in jobs])
        msg = f"Added {n} job(s) to the tracker ({len(jobs) - n} were already there)."
        return msg + (f" Unknown ids: {', '.join(missing)}." if missing else "")

    def t_update_tracker(self, url, status, notes):
        return "Updated." if self.tracker_update(url, status, notes) else \
            "No tracker row has that link. Use list_tracker to see the links."

    def t_save_document(self, filename, content):
        stem = re.sub(r"[^\w .()-]", "", Path(filename).stem).strip()[:80] or "document"
        path = self.docs_dir / f"{stem}.md"
        self.docs_dir.mkdir(exist_ok=True)
        path.write_text(content, encoding="utf-8")
        self.saved_docs.append(path)
        return f"Saved as {path.name}. The candidate can download it below the chat."


def agent_turn(client, history: list, toolbox: Toolbox, on_step: Callable[[str], None],
               context_message: dict | None = None) -> tuple[list, str]:
    """Run one user turn of the agent loop. `history` already ends with the user message.

    Returns (history, final text). The history only ever grows (append-only), so
    earlier turns stay valid for prompt caching and thinking.
    """
    messages = list(history)
    final_text = ""
    for _ in range(MAX_STEPS):
        response = client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            tools=TOOLS,
            messages=messages,
            output_config={"effort": "medium"},
            cache_control={"type": "ephemeral"},
            **FALLBACK,
        )
        messages.append({"role": "assistant", "content": response.content})
        text = _text(response)
        if text:
            final_text = text

        if response.stop_reason == "refusal":
            return messages, (final_text + "\n\n" if final_text else "") + \
                "_Claude declined to continue this request._"
        if response.stop_reason == "pause_turn":  # long web search: let it continue
            continue
        if response.stop_reason != "tool_use":
            return messages, final_text

        results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            on_step(_describe_step(block.name, block.input))
            try:
                output, is_error = toolbox.run(block.name, dict(block.input)), False
            except Exception as exc:  # noqa: BLE001
                output, is_error = f"Tool error: {exc}", True
            results.append({"type": "tool_result", "tool_use_id": block.id,
                            "content": output, "is_error": is_error})
        messages.append({"role": "user", "content": results})
    return messages, final_text + "\n\n_Stopped after many steps. Ask me to continue._"


def _describe_step(name: str, args: dict) -> str:
    if name == "search_jobs":
        where = ", ".join(args.get("cities") or args.get("countries") or ["saved location"])
        return f"🔎 Searching jobs: {', '.join(args.get('keywords', []))} in {where}"
    if name == "get_job_details":
        return f"📄 Reading job {args.get('job_id')}"
    if name == "list_tracker":
        return "📋 Checking your tracker"
    if name == "add_to_tracker":
        return f"➕ Adding {len(args.get('job_ids', []))} job(s) to your tracker"
    if name == "update_tracker":
        return f"✏️ Setting a tracker job to '{args.get('status')}'"
    if name == "save_document":
        return f"💾 Saving {args.get('filename')}"
    return f"🔧 {name}"


def start_conversation(cv: dict | None, preferences: str, user_text: str) -> dict:
    """First user message: CV and preferences, then the request."""
    content = []
    if cv:
        content.append(cv)
    else:
        content.append({"type": "text", "text": "(No CV uploaded yet. Ask the candidate to "
                                                "upload it in the Profile tab if you need it.)"})
    content.append({"type": "text", "text": f"My search preferences:\n{preferences}"})
    content.append({"type": "text", "text": user_text})
    return {"role": "user", "content": content}


# ----------------------------------------------------------------------------- shortlist
class JobVerdict(BaseModel):
    job_id: str
    fit: int = Field(description="0-100: how well the candidate fits this job")
    verdict: Literal["Apply now", "Worth a look", "Skip"]
    why: str = Field(description="One sentence: the strongest reasons it fits")
    gaps: str = Field(description="One sentence: the main gaps or risks, or 'None'")
    german: Literal["Fluent German required", "Some German needed", "English OK",
                    "Not stated"]


class Shortlist(BaseModel):
    jobs: list[JobVerdict]


def ai_shortlist(client, cv: dict | None, profile_terms: dict, jobs: list[dict]) -> Shortlist:
    """Have Claude judge each job against the CV and return a verdict per job."""
    listing = "\n\n".join(
        f"[{j['id']}] {j['title']} | {j['company']} | {j['location']} | posted {j.get('posted')}\n"
        f"{(j.get('description') or '')[:2500]}" for j in jobs)
    content = [cv] if cv else []
    content.append({"type": "text", "text": (
        "Judge how well the candidate fits each job below. Use the CV"
        + ("" if cv else " (not provided: use the profile terms)")
        + f" and these profile terms with weights: {json.dumps(profile_terms, ensure_ascii=False)}.\n"
        "Be strict and honest: 'Apply now' only for strong matches the candidate could "
        "realistically get. Judge German requirements from the posting text. Return one "
        "entry per job, using the job ids exactly as given.\n\n" + listing)})
    response = client.beta.messages.parse(
        model=MODEL, max_tokens=16000,
        messages=[{"role": "user", "content": content}],
        output_format=Shortlist,
        output_config={"effort": "medium"},
        **FALLBACK,
    )
    if response.stop_reason == "refusal" or response.parsed_output is None:
        raise RuntimeError("Claude couldn't produce a shortlist for these jobs.")
    return response.parsed_output


# ----------------------------------------------------------------------------- profile
class ProfileTerm(BaseModel):
    term: str = Field(description="Lowercase skill, tool, standard or domain term as it "
                                  "would appear in German or English job ads")
    weight: int = Field(description="1-5: how central this is to the candidate's profile")


class ProfileFromCV(BaseModel):
    terms: list[ProfileTerm]
    search_keywords: list[str] = Field(description="8-14 job-search queries suited to the "
                                                   "candidate, in German and English")
    summary: str = Field(description="Two sentences on the candidate's profile and the "
                                     "roles they are best suited for")


def profile_from_cv(client, cv: dict) -> ProfileFromCV:
    response = client.beta.messages.parse(
        model=MODEL, max_tokens=16000,
        messages=[{"role": "user", "content": [cv, {"type": "text", "text": (
            "Build a job-matching profile from this CV for searching jobs in Germany and the "
            "EU. List 40-80 terms that job ads would contain when they fit this candidate, "
            "with German and English variants (e.g. 'nachhaltigkeit' and 'sustainability'), "
            "weighted 1-5 by how central they are. Include standards, tools and domains from "
            "the CV. Then suggest search keywords and summarise the profile.")}]}],
        output_format=ProfileFromCV,
        output_config={"effort": "medium"},
        **FALLBACK,
    )
    if response.stop_reason == "refusal" or response.parsed_output is None:
        raise RuntimeError("Claude couldn't read a profile from this CV.")
    return response.parsed_output
