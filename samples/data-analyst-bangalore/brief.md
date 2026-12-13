# Hiring brief: Data Analyst, Bangalore (within 25 km)

_Generated 2026-12-13 16:57 UTC_

We found 50 relevant Data Analyst postings in Bangalore (within 25 km) over the last 30 days, though too few listings state pay to recommend a salary band. Because the skills evidence is thin, treat SQL, Python, and Power BI as the most mentioned skills and only a starting point.

## Hiring outlook

**Favourable**: Demand is moderate (about 12 postings a week from 44 employers), so a fair offer should attract candidates.

## Recommendations

- **Job title:** Data Analyst
- **Salary band:** not enough postings state pay to recommend a band
- **Skills to consider:** SQL, Python, Power BI _(low confidence: too few postings mention them to call them requirements)_

## Insights

- 50 relevant postings over the last 30 days, about 12 a week; 42% were posted in the last 7 days. _(confidence: High, based on 50 postings)_
  - [Data Analyst, Target](https://www.adzuna.in/details/6002220974)
  - [Data Analyst, Cisco](https://www.adzuna.in/details/6002218969)
  - [Senior Analyst/Associate - Data Analyst, Future Standard](https://www.adzuna.in/details/6001429083)
  - [Sr. Data Analyst, Stanley Black and Decker](https://www.adzuna.in/details/6000814523)
  - [Clinical Data Analyst II, Labcorp](https://www.adzuna.in/details/6000805333)
- 44 employers are hiring; Eurofins GSC IT DC has the most postings (3). _(confidence: High, based on 50 postings)_
  - [Senior Data Analyst, Eurofins GSC IT DC](https://www.adzuna.in/details/5988869393)
  - [Data Analyst, Target](https://www.adzuna.in/details/6002220974)
  - [Analyst, Data Management, BlackRock](https://www.adzuna.in/details/5999171090)
  - [Senior Data Analyst, Smiths Detection](https://www.adzuna.in/details/5996767200)
  - [Senior Data Analyst, Ingredients (6 Months Fixed Contract), Euromonitor](https://www.adzuna.in/details/5993356835)
- Only 3 postings state pay, too few for a salary figure (at least 5 are needed). _(confidence: Low, based on 3 postings)_
- SQL is asked for in 12% of relevant postings (6). _(confidence: Low, based on 50 postings)_
  - [Data Analyst, Kyndryl](https://www.adzuna.in/details/6000805227)
  - [GIS Analyst - Data Solutions, Azira](https://www.adzuna.in/details/5998119869)
  - [Senior Data Analyst, Smiths Detection](https://www.adzuna.in/details/5996767200)
  - [Data Operation Analyst, Acme Services Private Limited](https://www.adzuna.in/details/5993596793)
  - [Data Analyst, Smiths Detection](https://www.adzuna.in/details/5983734064)
- Python is asked for in 6% of relevant postings (3). _(confidence: Low, based on 50 postings)_
  - [Data Analyst, Kyndryl](https://www.adzuna.in/details/6000805227)
  - [GIS Analyst - Data Solutions, Azira](https://www.adzuna.in/details/5998119869)
  - [Data Operation Analyst, Acme Services Private Limited](https://www.adzuna.in/details/5993596793)
- Power BI is asked for in 4% of relevant postings (2). _(confidence: Low, based on 50 postings)_
  - [Senior Data Analyst, Smiths Detection](https://www.adzuna.in/details/5996767200)
  - [Data Analyst, Smiths Detection](https://www.adzuna.in/details/5983734064)

## Run notes

- Postings fetched: 69; candidates after cleaning: 65; analysed: 65; relevant: 50; search widened 0 time(s).
- Assumption: Search area: Bangalore (within 25 km); searched postings from the last 30 days.
- Assumption: Pay is per year; hourly, daily and monthly pay was converted at 2,080 hours, 260 days or 12 months a year. Salaries Adzuna estimated were not used.
- Assumption: All seniority levels are included.
- Assumption: Skills come from the short extract of each ad the job API shares (about 500 characters), so skill shares understate how often a skill is asked for.
- Assumption: The outlook reads demand from postings; it cannot see how many candidates exist.
- Left out (duplicate id): 3
- Left out (duplicate repost): 1

## Decision trail

1. load_prefs: no saved preferences
1. intake: clear: Data Analyst in Bangalore (in) -> plan
1. plan: search Data Analyst, Business Data Analyst, BI Analyst in Bangalore, last 30 days -> fetch_agent
1. fetch_agent: round 1, model chose 'Data Analyst' in Bangalore (titles only); 'Business Data Analyst' in Bangalore (titles only); 'BI Analyst' in Bangalore (titles only) -> tools
1. clean: 69 fetched, 4 duplicates, 0 off-title, 0 excluded, 65 candidates -> analyse_batch (2 parallel batches)
1. analyse_batch 0: 40 of 40 analysed, 38 relevant
1. analyse_batch 1: 25 of 25 analysed, 12 relevant
1. aggregate: 50 relevant of 65 candidates (100% analysed), 3 salaries used, outlook Favourable -> write_brief
1. write_brief: model wording used, 0 piece(s) failed the checks -> render
1. render: brief written to samples/data-analyst-bangalore
