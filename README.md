# OpenDesk

A personal job search website that runs on your Mac. Type what you're looking for in the search bar and OpenDesk searches German and EU job sources and company career pages at once. It removes duplicates, ranks every job by how well it fits your profile, and flags jobs that need fluent German.

## What it searches

| Source | Coverage | Setup |
|---|---|---|
| Arbeitsagentur Jobbörse | Germany's largest job database, with radius search | none |
| Arbeitnow | Germany and EU, many English-language jobs | none |
| Company career pages | Any company on Personio, Greenhouse, Lever, SmartRecruiters, Workable, Recruitee or Ashby. 10 sustainability companies are already added (ISCC, carbmee, Tanso, Hohenstein, EcoVadis, Textile Exchange, Plan A, Climeworks, Control Union, Watershed) | paste a careers link in the **Companies** tab |
| JSearch (Google for Jobs) | Jobs that Google collects from LinkedIn, Indeed, StepStone, XING, Glassdoor and company sites | free key, about 200 requests a month |
| Adzuna | Many job boards in Germany, the Netherlands, Belgium, France, Austria and more | free key |
| Jooble | Many job boards | free key |
| LinkedIn, Indeed, StepStone, XING directly | No open access | one-click searches plus the "Paste a job" tab |

## OpenDesk AI (Claude)

OpenDesk has three AI features, powered by Claude Opus 5.5:

- **✨ AI Agent tab:** a career agent you can chat with in English or German. It searches live jobs with all your sources, reads the postings, checks them against your CV, researches employers on the web, adds jobs to your tracker and updates their status, and drafts cover letters and interview preparation, which you can download. One-click tasks: *Find my best matches*, *Review my tracker*, *Cover letter for my top job*, *Interview prep*. It never applies or sends anything for you.
- **✨ AI shortlist (Search results tab):** Claude reads the 20 best-ranked jobs against your CV and gives each a verdict (*Apply now*, *Worth a look*, *Skip*), a fit score, the reasons and the gaps.
- **✨ Build my profile from my CV (Profile tab):** upload your CV as a PDF and Claude turns it into weighted profile terms and search keywords for the fit score.

**Set up Claude once.** The AI features use your own Anthropic account, which is separate from a claude.ai subscription and billed per use:

```bash
brew install anthropics/tap/ant
ant auth login
```

Sign in in the browser that opens, then restart OpenDesk. Or create an API key at platform.claude.com and paste it in the **Settings** tab. When you use the AI features, your CV, search results and tracker entries are sent to Claude.

## Setup on your Mac (once)

1. Open the `job_portal` folder in VS Code, then open a terminal (Terminal > New Terminal).
2. Run these commands one by one:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

3. For the AI features, set up Claude as described above.
4. Optional but recommended: start OpenDesk, open the **Settings** tab and add your free Adzuna, JSearch and Jooble keys. The tab has the sign-up links. Keys are saved only on your Mac, in `api_keys.json`.

## Start OpenDesk (every time)

```bash
source .venv/bin/activate
streamlit run app.py
```

Your browser opens at http://localhost:8501. To stop OpenDesk, press Ctrl+C in the terminal. If Streamlit asks for an email address the first time, just press Enter.

## How to use it

1. **Search bar (top):** Type job titles or keywords, separated by commas, for example `Werkstudent ESG, Carbon Accounting`, and press Enter or click **Search**. Leave it empty to use your saved keywords from the sidebar.
2. **Sidebar, Location:** Pick one or more countries, then one or more cities (type to search). Leave cities empty to search a whole country. The radius applies around each city. Tick "Include remote jobs" to add remote jobs.
3. **Sidebar, Filters and Sources:** Set how recent jobs must be, student jobs only, the German filter, the minimum fit score and which sources to search. Click **Save these settings as default** to keep them.
4. **Search results:** Filter the results by any word, pick sources and sort by best fit, newest or nearest. "Why it matches" shows which of your skills appear in the posting. Tick **Save** and click **Add ticked jobs to my tracker**, or download the results as Excel. "Source status" shows how many jobs each source returned and any errors.
5. **Paste a job:** Paste a LinkedIn or other posting to get the same score and German check.
6. **Other job sites:** Ready-made LinkedIn, Indeed, StepStone, XING and Google Jobs searches, plus sustainability job boards.
7. **My tracker:** Set each job's status (Applied, Interview and so on) and add notes, then click **Save tracker**.
8. **Companies:** Paste a careers or job link to add a company, or edit the list.
9. **Profile:** Add terms from your resume and change their weights. These drive the fit score.

To add a city that is missing from the drop-down, add it with its coordinates in `locations.py`.

## Put OpenDesk online (Streamlit Community Cloud)

OpenDesk online is your personal portal behind a password. Your CV, tracker and keys are never in the code repository.

1. On github.com, create a **private** repository named `opendesk` (no README). Then, in the `job_portal` folder:

   ```bash
   git remote add origin https://github.com/<your-user>/opendesk.git
   git push -u origin main
   ```

2. Go to [share.streamlit.io](https://share.streamlit.io), sign in with GitHub, click **Create app**, then **Deploy a public app from GitHub**. Pick the `opendesk` repository, branch `main`, main file `app.py`.
3. Open **Advanced settings**, choose Python 3.12 and paste your secrets (only the keys you have):

   ```toml
   APP_PASSWORD = "choose-a-long-password"
   ANTHROPIC_API_KEY = "sk-ant-..."
   ADZUNA_APP_ID = "..."
   ADZUNA_APP_KEY = "..."
   JSEARCH_API_KEY = "..."
   JOOBLE_API_KEY = "..."
   ```

   `APP_PASSWORD` turns on the sign-in page. Online, Claude needs `ANTHROPIC_API_KEY`: the `ant auth login` sign-in only works on your Mac.
4. Click **Deploy**. Your address will look like `https://<name>.streamlit.app`.

**Good to know online:**
- The online app forgets files when it restarts, for example after a code update or a few days without visits. After a restart, upload your CV again in the Profile tab and restore your tracker from a backup in the My tracker tab. Download a tracker backup after changes.
- Settings you save in the sidebar or Settings tab also reset on restart. Put keys in the Streamlit secrets instead, and change defaults in the code.
- To update the online version, commit your changes and `git push`. Streamlit redeploys automatically.
