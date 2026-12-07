# Can We Trust the Road Condition Report? Checking TMR Road Roughness Data Before Reporting It

![Road roughness map, Gold Coast area](docs/condition_map.png)

Road condition data drives maintenance planning, so a report is only as good as the records behind it. This project takes real, published Queensland road roughness data, checks it for data-integrity problems, and only then reports road condition for the Gold Coast area in tables, charts and a map.

## Why I built this

I built it to show how I would approach the work of a road asset data officer: processing inspection data, keeping it accurate, and reporting it in tables, graphs and maps. Each part of the project matches one part of that work.

| Part of the job | What this project does |
| --- | --- |
| Collect and process data | Loads the statewide roughness file (35,029 records) and a road-name lookup into SQLite |
| Maintain high data integrity | Runs 11 automated checks and holds back records with serious problems |
| Analyse and interpret data | Reports condition by road, weighted by length, with traffic volume for priority |
| Report in tables, graphs and maps | Produces CSV tables, a condition chart and a map of the Gold Coast area |

## Where the data comes from

All data is **real open data** published by the Queensland Department of Transport and Main Roads (TMR) on data.qld.gov.au. Nothing in it is made up.

| File | TMR dataset | What I use it for |
| --- | --- | --- |
| `data/raw/road-system-condition-roughness-1km-and-class.csv` | Road system condition — roughness data and class (1 km segments), extracted 8 July 2024 | Roughness (NAASRA and IRI), condition class, survey date and location for every 1 km segment of state-controlled road |
| `data/raw/section_names.csv` | Road location and traffic data (file dated 26 October 2026) | Road names and traffic volume (AADT) for each road section. The source file is about 290 MB, so I kept only one row per section with `make_section_names.py` |

The Gold Coast area is an approximate box (latitude -28.27 to -27.72, longitude 153.05 to 153.60). It is not an official TMR region boundary.

## How it works

`pipeline.py` loads both files into a SQLite database and checks every record statewide:

* duplicate segment IDs
* roughness recorded as -99 (TMR's "no value" code) on sealed roads
* only one of the two roughness measures missing
* condition class recorded as "No data"
* placeholder survey dates (1 January 1900) and surveys older than three years
* coordinates outside Queensland
* segment length that does not match its chainage
* NAASRA and IRI values that disagree with the standard conversion (NAASRA ≈ 26.49 × IRI − 1.27)
* a condition class that does not match its roughness band
* chainage overlaps within a road section
* road sections listed twice, or missing, in the name lookup

Records with serious problems are held back, and the SQL in `sql/reports.sql` builds the reports from the rest: a Gold Coast summary, condition mix by road, a list of poor segments with traffic volume, and the statewide class mix.

![Summary charts](docs/summary_charts.png)

## What it found

**The -99 code would break any average.** About 3,450 records use -99 for "no value", mostly on unsurfaced roads. Left in, they make the statewide average IRI **-7.24**, which is impossible. Removed, it is **2.80**.

**304 data-integrity findings statewide.** The largest group is 207 segments where NAASRA and IRI disagree by more than 20 counts, so it is unclear which value to trust. There are also 28 sealed segments with no roughness value, 28 placeholder survey dates and 26 segments classed as "No data". In total 235 records were held back from the report until they can be checked.

**The road-name lookup had its own problems.** Two road sections appeared twice, one with two different traffic volumes, and one section had no name. This happened partly because of my own first extract: I read section IDs without fixing their type, and IDs like `1000` and `89B` were treated differently. `make_section_names.py` now reads them as text.

**Gold Coast area condition.** 738 km of sealed state-controlled road were surveyed between March 2022 and March 2024, with 12.8% of length rated poor or very poor. The Pacific Motorway, the busiest road (about 72,000 vehicles a day), has no poor length. The hinterland roads are the roughest: Lamington National Park Road (80% poor or worse), Tamborine Mountain Road (50%) and Gold Coast - Springbrook Road (23%).

The point of the project is that the checks run before the report, not after. If a manager asks why a number looks odd, the answer should already be in the data issues list.

## How I built it

I built this project with help from an AI coding assistant. I downloaded the data, ran the pipeline, checked the results against the source files, and adjusted the checks myself.

## Run it

You need Python 3.10 or later.

```
pip install -r requirements.txt
python pipeline.py
```

To rebuild the road-name lookup, download "Road location and traffic data" from data.qld.gov.au and run `python make_section_names.py <file name>`.

## Files

```
pipeline.py               checks the data, runs the reports, draws the map and charts
sql/reports.sql           the report queries
make_section_names.py     builds the road-name lookup from TMR's location data
data/raw/                 the TMR roughness file and the road-name lookup
output/                   data_issues.csv, lookup_issues.csv and the report tables
docs/                     map and charts
```

Data source: Queensland Government, Department of Transport and Main Roads, data.qld.gov.au.
