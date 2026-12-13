# Talent Market Scout Agent

A human-in-the-loop AI agent, built with LangGraph and LangChain, that turns a hiring request
into an evidence-backed talent market brief: how many jobs are open, what they pay, which skills
employers want, and how hard the role will be to hire.

Give it a request like **"Data Analyst, Bangalore"** and it searches real job postings, then
returns a hiring outlook and a recommended title, salary band and lead skills. Every number in
the brief is computed in Python from postings you can open, and every insight says how
confident it is and how many postings back it.

If the request is ambiguous ("Engineer, Texas"), the agent pauses and asks one to three
questions, then resumes from the same point. It can also pause for you to approve the search
plan. It runs as a web app (Streamlit) or from the command line.

**Try it live:** [open the app](https://talent-market-scout-3gd6ep9fqcr3zhvotn2ntw.streamlit.app/)
(free hosting: if nobody has used it for a while, it takes a minute to wake up)

![The request screen: a hiring request field with the Scout the market button, dropdowns for seniority, work mode and currency, and two example requests](docs/request-screen.png)

Two real runs are committed under [`samples/`](samples/):

| Request | Questions | Result |
|---------|-----------|--------|
| [Data Analyst, Bangalore](samples/data-analyst-bangalore/brief.md) | none (clear) | 50 relevant postings, all Adzuna had (about 12 a week); only 3 state pay, so the brief gives no salary band and says why; skills only a starting point (Low); outlook **Favourable** |
| [Engineer, Texas](samples/engineer-texas/brief.md) | 2 ([asked and answered](samples/engineer-texas/questions.md)) | an estimated 1,509 relevant Software Engineer postings in 30 days (about 352 a week) from 1,750 matches, 163 relevant among the newest 200; USD 135,000–169,050; outlook **Competitive** |

---

## How it works

```mermaid
flowchart TD
    START([START]) --> load_prefs
    load_prefs --> intake
    intake --> R1{route_after_intake}
    R1 -- "clear" --> plan
    R1 -- "ambiguous, rounds < 2" --> clarify
    R1 -- "ambiguous, rounds = 2" --> plan
    R1 -- "unsupported country, rounds = 2" --> render
    clarify[[clarify<br/>interrupt]] --> intake
    plan --> R2{route_after_plan}
    R2 -- "approval on" --> approve_plan
    R2 -- "approval off" --> fetch_agent
    approve_plan[[approve_plan<br/>interrupt]] --> R3{route_after_approval}
    R3 -- "valid" --> fetch_agent
    R3 -- "invalid edit" --> approve_plan
    fetch_agent --> R4{route_after_fetch_agent}
    R4 -- "has tool calls" --> tools
    R4 -- "no tool calls / error" --> direct_fetch
    tools --> clean
    direct_fetch --> clean
    clean --> R5{route_after_clean}
    R5 -- "candidates < 30, retries < 2" --> broaden
    R5 -- "candidates ≥ 1, Send × N" --> analyse_batch
    R5 -- "zero candidates, retries used" --> aggregate
    broaden --> fetch_agent
    analyse_batch --> aggregate
    aggregate --> write_brief
    write_brief --> render
    render --> END([END])
```

1. **Understand.** `load_prefs` reads the user's saved currency and country from the LangGraph
   Store. `intake` (LLM) turns the request into a typed `ParsedRequest`; Python then checks the
   country against the list Adzuna covers.
2. **Ask if needed.** If anything important is unclear, `clarify` calls `interrupt()` with the
   questions. The UI or CLI resumes the same thread with `Command(resume=answers)`; the
   `MemorySaver` checkpointer keeps the paused run. At most two rounds.
3. **Plan and fetch.** `plan` (LLM) proposes title variants, area and date range; an optional
   `approve_plan` pause lets you edit it. `fetch_agent` is a model with the `search_jobs` tool
   bound: it chooses the searches, and the tool calls Adzuna (cached, rate-limited, retried).
   Each search keeps the newest postings it needs and Adzuna's count of every match in the date
   range. If the model makes no tool call, `direct_fetch` runs the plan instead.
4. **Clean and broaden.** `clean` removes duplicates and reposts and keeps titles close to what
   was searched. Fewer than 30 candidates sends the run to `broaden` (wider titles, area and
   date range), at most twice, after which it continues and says so.
5. **Analyse in parallel.** The freshest 400 candidates go out in batches of 40 with `Send`.
   Each `analyse_batch` (LLM) judges relevance and extracts seniority and skills per posting.
6. **Count in Python.** `aggregate` computes every number: demand, salary, skills, employers,
   confidence levels and the outlook label. The weekly rate covers the whole date range: each
   search's Adzuna match count, scaled by the share of its own downloads that were unique and
   relevant. `write_brief` lets the model word the brief, but
   accepts a sentence only if every number in it matches Python's figures exactly.
   `render` writes `brief.json`, `brief.md` and `questions.md` and saves your preferences.

Design rules that hold throughout: the LLM is used for judgement and Python for numbers and
labels; routers are pure functions; postings never enter the model conversation except in
analysis batches; every node writes a run note saying what it did and where the run goes
next, which is the **decision trail** shown in the UI and the CLI.

---

## Setup

Python 3.12. Everything installs into a project virtual environment.

```bash
git clone https://github.com/anamikayadav9334/talent-market-scout.git && cd talent-market-scout
uv venv --python 3.12            # or: python3.12 -m venv .venv
source .venv/bin/activate
uv pip install -r requirements.txt -e ".[dev]"   # or: pip install -r requirements.txt -e ".[dev]"
cp .env.example .env             # then fill in the keys below
```

| Key | Needed for | Where to get it (free) |
|-----|------------|------------------------|
| `GOOGLE_API_KEY` | the primary model (Gemini) | Google AI Studio |
| `GROQ_API_KEY` | the fallback model (Llama on Groq); optional, without it there is no fallback | Groq console |
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | live job postings; not needed with `--offline` | developer.adzuna.com |

Keys are read from Streamlit secrets first, then environment variables, then `.env`.
Model names and rate limits are in `src/scout/config.py`.

### Quick start without an Adzuna key

The two sample searches are saved in `tests/fixtures/`, so the CLI can replay them. The models
still need `GOOGLE_API_KEY`.

```bash
python cli.py "Data Analyst, Bangalore" --offline
python cli.py "Engineer, Texas" --offline        # asks two questions on the terminal
```

---

## Run

### Web app

```bash
streamlit run app.py
```

Type a role and a place and press **Scout the market**, or click one of the two examples.
Optional dropdowns set seniority, work mode and salary currency. While the run streams, a step
tracker shows each stage with a count (for example "200 of 4,048 matches fetched", duplicates
removed, "batch 3 / 5"). If the agent has questions, the run pauses on a numbered question
card and **Continue** resumes the same run. The finished brief shows the outlook with the
summary, four key numbers, a skills chart, top employers, insights with confidence chips,
recommendations, run notes, the decision trail, an evidence table you can filter by insight,
and JSON and Markdown downloads; **New brief** goes back to the request card.

- **Your name (optional)** keys your saved preferences. Run once with a currency chosen, then
  type the same name in a new session: the currency is pre-filled. Without a name the shared
  `demo` user is used.
- **Plan approval** is off by default. Set `REQUIRE_PLAN_APPROVAL=true` (environment variable
  or Streamlit secret) to get the plan card before every search.
- Each browser session can start 5 runs (`RUNS_PER_SESSION`), so a public link cannot drain
  the free API quota. Answering a question does not count as a run.

### Command line

```bash
python cli.py "Data Analyst, Bangalore"                 # live Adzuna
python cli.py "Engineer, Texas" --user luck --approve-plan --verbose
```

| Flag | Effect |
|------|--------|
| `--offline` | replay the saved Adzuna responses (no Adzuna key) |
| `--user NAME` | whose saved preferences to read and write (default `demo`) |
| `--approve-plan` | pause to approve or edit the search plan (press Enter, or type JSON edits) |
| `--out FOLDER` | where to write the brief files (default `output/<role>-<place>-<run id>/`) |
| `--verbose` | show progress logs |

The CLI prints the decision trail and then the brief as Markdown, and writes the same three
files as the web app.

---

## Confidence thresholds

Each insight gets High, Medium or Low from how much evidence it rests on. The cut-offs are in
`src/scout/config.py`.

| Insight | High | Medium | Low |
|---------|------|--------|-----|
| Demand (count, recency) | ≥ 50 relevant postings | 15–49 | < 15 |
| Employers | ≥ 50 relevant postings | 15–49 | < 15 |
| Salary | ≥ 30 stated salaries and (P75 − P25) / median ≤ 0.6 | 10–29 salaries, or a wider spread | < 10 |
| Skill share | ≥ 25% of ≥ 50 relevant postings | ≥ 15% of ≥ 15 relevant postings | otherwise |

Global cap: if less than 80% of the postings sent for analysis were analysed (a batch failed),
no insight is above Medium.

Why these numbers:

- **50 and 15 postings.** A share measured on 50 postings is within about ±14 percentage points
  (95% interval, worst case); on 15 it is about ±25 points, which is a rough read at best.
  Below 15 the figure is reported but marked Low.
- **30 salaries and a spread of 0.6.** Quartiles from 30 or more values are reasonably stable;
  from fewer than 10, one or two postings move them. A middle half wider than 60% of the median
  usually means mixed seniorities in one band, so it is never High. Below 5 stated salaries the
  brief says "insufficient salary data" and shows no median at all.
- **Skill shares** need both a large base and a meaningful share, so one keyword in a handful of
  ads is never presented as a market requirement. The same rule picks the lead skills: the brief
  says "Lead with" only for skills at Medium or High. When none qualifies, it lists the most
  mentioned under "Skills to consider", marked low confidence, as a starting point.
- **Coverage.** Missing batches may not be random (for example, the freshest postings), so a
  partly analysed run is capped rather than trusted.

## Hiring outlook

The label is computed in Python; the model only writes the one-line reason. Five signals are
each scored 0, 1 or 2 (at or above the first cut-off scores 1, the second scores 2):

| Signal | Cut-offs |
|--------|----------|
| Volume: relevant postings per week, over the whole date range | 10, 30 |
| Employers: distinct employers hiring | 10, 30 |
| Seniority: share of senior or lead postings | 25%, 50% |
| Specialisation: share of the most requested skill (scored the other way round) | below 50% scores 1, below 30% scores 2 |
| Pay spread: (P75 − P25) / median | 0.3, 0.6 |

- **Hard to fill**: volume + pay spread scores ≥ 3, and seniority or specialisation scores 2.
- **Competitive**: volume and employers both score 2.
- **Favourable**: otherwise, including when there is no data (the reason then says so).

---

## Known limitations

- **Short ad text.** Adzuna returns a short extract of each ad (about 500 characters), so skills
  mentioned only deep in an ad are missed. Skills come from the title and that extract, shares
  are "share of postings that mention it in the visible text", and the run notes say so.
- **Volume in busy markets is an estimate.** Each search downloads only the newest postings it
  needs (200 by default), which in a busy market span a few days. Adzuna also reports how many
  ads match over the whole date range, and the weekly rate scales each search's count by the
  share of its own downloads that were unique and relevant (a broad "Engineer" search matches
  mostly other kinds of engineer). That assumes older ads look like the newest ones. Skills,
  salaries and employers still come from the downloaded postings, and the brief says when the
  rate is an estimate.
- **Salary period** detection is heuristic for ambiguous values (for example, a bare 45 could be
  hourly). Adzuna's own salary estimates are always left out.
- **The outlook is demand-side only.** Postings show how much employers are hiring, not how
  many candidates exist.
- **Model judgement varies a little.** Relevance is decided by the model per posting, so the
  relevant count can differ by a posting or two between runs of the same search.
- **Free-tier speed.** The model rate limit is set to 5 requests a minute, so a run takes one to
  three minutes. Caching, batching and the per-session limit protect the shared quota; raise
  `LLM_REQUESTS_PER_MINUTE` if your quota allows.
- **In-memory persistence.** `MemorySaver` and `InMemoryStore` live in the server process: a
  paused run and saved preferences are lost when the app restarts or a free host sleeps.

---

## Hosting

The app is host-agnostic: secrets come from one loader (Streamlit secrets, then environment,
then `.env`), and the checkpointer and store are passed into `build_graph`, so nothing in
`src/` depends on the host.

| Option | Cost | Notes |
|--------|------|-------|
| Streamlit Community Cloud | Free | Simplest for a Streamlit app; deploys straight from the GitHub repo. |
| Hugging Face Spaces (Streamlit or Docker) | Free | Good backup; same secrets. The Docker image runs as uid 1000, as Spaces expects. |
| Render / Railway | Free tier, limits vary | Use the `Dockerfile`; the app listens on `$PORT`. |

Streamlit Community Cloud:

1. Push the repo to GitHub (never `.env`).
2. On share.streamlit.io choose **New app**, pick the repo, branch `main` and `app.py`, and
   Python 3.12 under advanced settings.
3. Add the secrets (`GOOGLE_API_KEY`, `GROQ_API_KEY`, `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, and
   optionally `REQUIRE_PLAN_APPROVAL = "true"`).
4. Deploy, then run both sample requests on the live URL.

Free apps sleep when idle: open the URL a few minutes before a demo. Each browser session has
its own run (`thread_id`), so visitors never see each other's runs. To keep paused runs and
preferences across restarts, the planned upgrade is LangGraph's Postgres checkpointer and
store on a free Postgres, chosen by `PERSISTENCE=postgres` and `DATABASE_URL`; it is not
built yet, and the app refuses that setting with a clear message.

Container hosts:

```bash
docker build -t talent-scout .
docker run -p 8501:8501 --env-file .env talent-scout     # or -e PORT=... on the host
```

---

## Tests

```bash
pytest                          # offline: fake models, fake or saved Adzuna data
SCOUT_LIVE_TESTS=1 pytest tests/test_prompts.py   # 8 labelled requests, real intake model
ruff format --check . && ruff check .
```

The suite covers every router, the interrupt and resume path, the tool returning a `Command`,
the salary, skills and stats maths, failure paths (Adzuna 401 and 429, no tool calls, malformed
model output, both models down, zero postings, unsupported country), the brief's number
checks, and the web app itself through Streamlit's `AppTest` (both samples, both pauses, the
run limit, remembered currency, the evidence filter, the error card, the empty request, the
unsupported-country brief, and **New brief** returning to the request card with its typing and
choices kept). No test calls a real API unless it is marked `live`.

---

## How the code is organised

Read in this order: state → schemas → graph → routing → nodes → stats → render.

| Path | What it is |
|------|------------|
| `src/scout/state.py` | `AgentState`: every field, which node writes it, and the reducers |
| `src/scout/schemas.py` | Pydantic models: request, plan, posting, extraction, stats, brief |
| `src/scout/graph.py` | `build_graph(checkpointer, store)`: nodes, edges, the five conditional edges |
| `src/scout/routing.py` | the five pure routers and the `Send` fan-out |
| `src/scout/nodes/` | one file per node, in graph order: `load_prefs`, `intake`, `clarify`, `plan`, `approve_plan`, `fetch_agent`, `direct_fetch`, `clean`, `broaden`, `analyse_batch`, `aggregate`, `write_brief`, `render` |
| `src/scout/tools.py` | the `search_jobs` tool the model calls |
| `src/scout/adzuna.py` | async Adzuna client: paging, retry with backoff, rate limit, disk cache, offline replay |
| `src/scout/llm.py` | the one model factory: structured output, retry, fallback, shared rate limiter |
| `src/scout/prompts.py` | every prompt, with few-shot examples and data delimiters |
| `src/scout/salary.py` | salary pipeline: period, annualise, outliers, currency, quartiles |
| `src/scout/skills.py` | skill aliases, fuzzy merging, shares |
| `src/scout/stats.py` | demand, employers, titles, confidence rules, evidence ids |
| `src/scout/outlook.py` | the deterministic outlook score |
| `src/scout/render.py` | number formats, `brief.json` and `brief.md` |
| `src/scout/config.py` | every threshold and setting, and the secrets loader |
| `app.py` | Streamlit entry point: session state, streaming, phases |
| `ui/` | `run.py` (streaming and final state), `tracker.py` (step tracker), `inputs.py` (request form, clarify and plan cards), `brief_view.py` (brief and error card), `styles.css` |
| `cli.py` | command-line runner |
| `scripts/save_fixture.py` | saves the Adzuna responses used by `--offline` and the tests |
| `tests/` | pytest suite, fakes and saved fixtures |
| `samples/` | the two committed sample runs |
| `docs/` | the screenshot in this README |
| `Dockerfile`, `.streamlit/config.toml` | container image and the monochrome theme |

Supported countries (Adzuna): Austria, Australia, Belgium, Brazil, Canada, Switzerland,
Germany, Spain, France, United Kingdom, India, Italy, Mexico, Netherlands, New Zealand,
Poland, Singapore, United States and South Africa. Any other country gets a clear "no data
for this country" brief that lists these, never a crash.
