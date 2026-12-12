# Talent Market Scout Agent: write-up

## Architecture

A LangGraph `StateGraph` with one typed state (`AgentState`). Each field has exactly one
writer node, except where parallel batches or repeated fetch rounds append, which use
reducers. Thirteen nodes of our own plus LangGraph's `ToolNode`, joined by five conditional
edges at the real decisions: ask or proceed, pause for plan approval or not, accept or re-show
a plan edit, did the model call the tool, and broaden or analyse. Routers are pure functions, so each one is
unit-tested without a model.

The split that matters most: **the LLM judges, Python counts.** The model reads the request,
plans searches, chooses tool calls, and decides per posting whether it is the right role and
which skills it names. Python does everything else: deduplication, salary normalisation,
quartiles, skill shares, confidence levels and the outlook label. `write_brief` lets the model
word the brief, but a sentence is accepted only if every number in it already appears in
Python's own draft; otherwise the template sentence is kept. So every figure traces to postings,
and the evidence table shows which ones.

Scale is handled on a single path: the freshest 400 candidates go out with `Send` in
parallel batches of 40, and the results merge by exact counting. Fetching uses a real
tool-calling model (`search_jobs` bound to Gemini, run by `ToolNode`, returning a `Command`
that appends postings). A deterministic `direct_fetch` takes over if the model makes no
tool call. Gemini is primary and Groq is the fallback, both behind one rate limiter. Adzuna
calls are cached for a day and retried with backoff.

## Human-in-the-loop

`intake` writes up to three questions; `clarify` pauses with `interrupt({"questions": ...})`.
The web app or CLI resumes the same `thread_id` with `Command(resume=answers)`, and the
`MemorySaver` checkpointer restores the run exactly where it stopped. Questions are written
by `intake`, not `clarify`, because a node re-runs from its first line on resume, so nothing
before `interrupt()` may have side effects. After two rounds the agent stops asking, assumes
sensible defaults and logs them in the run notes. Unsupported countries are caught by Python,
not left to the model, and end with a brief that explains and lists the covered countries.

A second, optional pause shows the search plan for approval. Edits are validated with
Pydantic; an invalid edit returns to the same card with the error. Answers, assumptions and
retries all appear in the brief's run notes, and the UI's decision trail lists every node the
run passed through with the reason it gave for the next step.

## Failure modes (honest)

- **The weekly rate was fragile in busy markets (changed).** Searches stop at the newest ~200
  postings, which in Texas span 3 to 24 days depending on the day. Measuring the rate over
  those days let the outlook flip between runs (Competitive on a 24-day window, Hard to fill
  on a 6-day one). The rate now scales each search's Adzuna match count for the whole date
  range by the share of its own downloads that were unique and relevant. A first version used
  one pooled share, and a live run showed why that is wrong: a broad "Engineer" search matched
  5,349 of 6,641 Texas ads, mostly other kinds of engineer. The estimate assumes older ads look
  like the newest ones, and the brief says when the rate is an estimate.
- **Skills are undercounted.** Adzuna gives about 500 characters of each ad, so SQL shows up
  in only 9% of Bangalore data analyst ads, very likely an undercount. Shares are labelled as
  "mention it in the visible text", and most skill insights come out Low or Medium.
- **Model judgement drifts slightly.** The same search can give 42 or 43 relevant postings.
- **Salary edge cases.** Adzuna already turns some hourly ads into yearly figures; the agent
  first multiplied those by 2,080 again and dropped them as implausible, losing 5 Texas
  salaries (fixed: a period is used only if the value fits it). Bare ambiguous values are
  still a heuristic.
- **Bugs the tests or live runs caught:** a structured answer of `None` that skipped the
  fallback model; a repost missed because of "Inc" vs no suffix; "Oracle" and "Oracle
  Corporation" counted as two employers; the model's exclude words sent to Adzuna, which
  matches them anywhere in an ad, so "sales support" cut Texas software engineer matches from
  1,283 to 203 (exclusions now apply to titles only, and never to seniority words when every
  level is wanted). Each was fixed with a failing test first. Variants
  like "JPMorgan Chase Bank, N.A." still split.
- **Quota and restarts.** At 5 model calls a minute a run takes one to three minutes. Without a
  Groq key there is no second model; intake then falls back to a simple parser and the brief
  to templates, so a brief still ships. Paused runs and saved preferences live in memory and
  are lost on restart.
- **Prompt injection** from ad text is contained (data tags, structured output, unknown posting
  ids dropped), but not proven impossible.

## What's next

1. Sample a few pages from across the date range, not only the newest, so the relevance share
   behind the volume estimate is not taken from the freshest ads alone.
2. Postgres checkpointer and store (`PERSISTENCE=postgres`) so pauses and preferences survive
   restarts and sleeping hosts.
3. A small labelled evaluation set of briefs (relevance, salary period, skills) run in CI
   with the live prompts, beyond today's eight intake cases.
4. Fuller ad text where licensing allows, for skill shares that reflect the whole ad.
5. A supply-side signal (for example candidate profiles) so the outlook is not demand-only.
