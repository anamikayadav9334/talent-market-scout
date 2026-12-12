# Hiring brief: Data Analyst, Bangalore (within 25 km)

_Generated 2026-12-12 12:41 UTC_

We found 47 relevant Data Analyst postings in Bangalore (within 25 km) over the last 30 days, averaging about 11 a week. The middle half of stated salaries is INR 1,100,000 to INR 1,562,500 a year. Lead the job ad with SQL, Power BI, Python.

## Hiring outlook

**Favourable**: Demand is moderate (about 11 postings a week from 42 employers), so a fair offer should attract candidates.

## Recommendations

- **Job title:** Data Analyst
- **Salary band:** INR 1,100,000 to INR 1,562,500 a year (middle half of stated salaries)
- **Lead with:** SQL, Power BI, Python

## Insights

- 47 relevant postings going back 30 days, about 11 a week; 32% were posted in the last 7 days. _(confidence: Medium, based on 47 postings)_
  - [Clinical Data Analyst II, Labcorp](https://www.adzuna.in/details/6000805333)
  - [Data Analyst, Kyndryl](https://www.adzuna.in/details/6000805227)
  - [Data Analyst, Insight Global](https://www.adzuna.in/details/6000804540)
  - [Senior Data Analyst, Scripbox](https://www.adzuna.in/details/5997996462)
  - [Senior Data Analyst, Smiths Detection](https://www.adzuna.in/details/5996767200)
- 42 employers are hiring; Eurofins GSC IT DC has the most postings (3). _(confidence: Medium, based on 47 postings)_
  - [Senior Data Analyst, Eurofins GSC IT DC](https://www.adzuna.in/details/5988869393)
  - [Senior Data Analyst, Smiths Detection](https://www.adzuna.in/details/5996767200)
  - [Senior Data Analyst, Ingredients (6 Months Fixed Contract), Euromonitor](https://www.adzuna.in/details/5993356835)
  - [Clinical Data Analyst, HyrHub](https://www.adzuna.in/details/5964494066)
  - [Clinical Data Analyst II, Labcorp](https://www.adzuna.in/details/6000805333)
- The median stated salary is INR 1,275,000 a year; the middle half pay INR 1,100,000 to INR 1,562,500, from 6 postings that state pay (13% of relevant postings). _(confidence: Low, based on 6 postings)_
  - [Senior Data Analyst, Scripbox](https://www.adzuna.in/details/5997996462)
  - [Clinical Data Analyst, HyrHub](https://www.adzuna.in/details/5964494066)
  - [Senior Clinical Data Analyst, HyrHub](https://www.adzuna.in/details/5963084588)
  - [Sr. Data Analyst, Time Hack Consulting](https://www.adzuna.in/details/5987233012)
  - [Data Operation Analyst, Acme Services Private Limited](https://www.adzuna.in/details/5993596793)
- SQL is asked for in 11% of relevant postings (5). _(confidence: Low, based on 47 postings)_
  - [Data Analyst, Kyndryl](https://www.adzuna.in/details/6000805227)
  - [Senior Data Analyst, Smiths Detection](https://www.adzuna.in/details/5996767200)
  - [Data Operation Analyst, Acme Services Private Limited](https://www.adzuna.in/details/5993596793)
  - [Data Analyst, Smiths Detection](https://www.adzuna.in/details/5983734064)
  - [Lead Data Management Analyst(UR Regulatory Reporting) - R01571480, Brillio](https://www.adzuna.in/details/5979867013)
- Power BI is asked for in 4% of relevant postings (2). _(confidence: Low, based on 47 postings)_
  - [Senior Data Analyst, Smiths Detection](https://www.adzuna.in/details/5996767200)
  - [Data Analyst, Smiths Detection](https://www.adzuna.in/details/5983734064)
- Python is asked for in 4% of relevant postings (2). _(confidence: Low, based on 47 postings)_
  - [Data Analyst, Kyndryl](https://www.adzuna.in/details/6000805227)
  - [Data Operation Analyst, Acme Services Private Limited](https://www.adzuna.in/details/5993596793)

## Run notes

- Postings fetched: 70; candidates after cleaning: 66; analysed: 66; relevant: 47; search widened 0 time(s).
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
1. clean: 70 fetched, 4 duplicates, 0 off-title, 0 excluded, 66 candidates -> analyse_batch (2 parallel batches)
1. analyse_batch 0: 40 of 40 analysed, 25 relevant
1. analyse_batch 1: 26 of 26 analysed, 22 relevant
1. aggregate: 47 relevant of 66 candidates (100% analysed), 6 salaries used, outlook Favourable -> write_brief
1. write_brief: model wording used, 0 piece(s) failed the checks -> render
1. render: brief written to samples/data-analyst-bangalore
