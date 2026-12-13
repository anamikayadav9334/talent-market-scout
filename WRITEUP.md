# Talent Market Scout Agent: write-up

## Architecture

A LangGraph `StateGraph` with one typed state (`AgentState`): each field has one writer node,
and reducers merge parallel results. Thirteen nodes plus `ToolNode` are joined by five
conditional edges at the real decisions: ask or proceed, pause for plan approval, accept a plan
edit, did the model call the tool, broaden or analyse. Routers are pure functions, unit-tested
without a model.

The core rule: **the LLM judges, Python counts.** The model reads the request, plans the
searches, chooses the tool calls (`search_jobs` bound to Gemini) and judges each posting's
relevance and skills. Python does deduplication, salaries, skill shares, confidence levels and
the outlook label. A model-written sentence is kept only if every number in it appears in
Python's draft, so every figure traces to postings in the evidence table. Postings are
analysed in parallel `Send` batches of 40, and Groq backs up Gemini.

## Human-in-the-loop

`intake` writes up to three questions and `clarify` pauses with `interrupt()`. The web app or
CLI resumes the same `thread_id` with `Command(resume=answers)`, and the `MemorySaver`
checkpointer restores the run where it stopped. Questions are written in `intake` because a
node re-runs from its first line on resume. After two rounds the agent uses defaults and
records them in the run notes. An optional second pause lets the user edit the search plan,
validated with Pydantic.

## Failure modes (honest)

- **Volume in busy markets is an estimate.** Searches keep the newest ~200 postings, which in
  Texas span 3 to 24 days, so the weekly rate flipped the outlook between runs. It now scales
  Adzuna's whole-range match count by the relevant share of downloads, assuming older ads
  resemble newer ones.
- **Skills are undercounted.** Adzuna shares about 500 characters of each ad, so SQL appears
  in only 12% of Bangalore data analyst ads. The brief leads only with skills at Medium
  confidence or better; otherwise it lists the most mentioned as a starting point, marked Low.
- **Bugs caught by tests or live runs:** yearly pay read as hourly and multiplied by 2,080,
  losing 5 Texas salaries; "Oracle" and "Oracle Corporation" counted as two employers; exclude
  words matched anywhere in an ad, cutting Texas matches from 1,283 to 203. Each got a failing
  test first.
- **Quota and restarts.** A run takes one to three minutes at 5 model calls a minute; if the
  models fail, the brief ships from templates. Paused runs and preferences are lost on restart.
- **Prompt injection** from ad text is contained (data tags, structured output, unknown posting
  ids dropped) but not proven impossible.

## What's next

1. Sample postings from the whole date range, not only the newest, for the volume estimate.
2. A Postgres checkpointer and store, so pauses and preferences survive restarts.
3. A labelled evaluation set run in CI, and fuller ad text for truer skill shares.
