"""
Road condition data-integrity and reporting pipeline on real TMR open data.

Source: Queensland Department of Transport and Main Roads, "Road system
condition - roughness data and class" (1 km segments) and "Road location and
traffic data", published on data.qld.gov.au.

1. Loads the statewide roughness file and the road-name lookup into SQLite.
2. Checks every record for data-integrity problems.
3. Builds a condition report for the Gold Coast area with SQL, using only
   records that passed the checks.
4. Writes CSV tables to output/ and a map and charts to docs/.

Run:  python pipeline.py
"""

from pathlib import Path
import sqlite3

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker

RAW = Path("data/raw")
DB = Path("data/roads.db")
OUT = Path("output")
DOCS = Path("docs")
SQL_FILE = Path("sql/reports.sql")

MISSING = -99                      # value TMR uses when no measurement exists
QLD_LAT, QLD_LON = (-29.5, -9.0), (137.5, 154.0)
# Gold Coast area used for the regional report (approximate box)
GC_LAT, GC_LON = (-28.27, -27.72), (153.05, 153.60)
NAASRA_PER_IRI = 26.49             # standard approximate conversion NAASRA = 26.49 x IRI - 1.27
NAASRA_OFFSET = -1.27
CONVERSION_TOLERANCE = 20          # NAASRA counts
STALE_YEARS = 3
EXTRACT_DATE = pd.Timestamp("2024-07-08")

CLASS_ORDER = ["5 Very good", "4 Good", "3 Fair", "2 Poor", "1 Very poor"]
CLASS_COLOURS = {"5 Very good": "#1a9850", "4 Good": "#91cf60", "3 Fair": "#fee08b",
                 "2 Poor": "#fc8d59", "1 Very poor": "#d73027"}
# NAASRA bands for each class, as found in the data
CLASS_BANDS = {"5 Very good": (0, 39), "4 Good": (40, 69), "3 Fair": (70, 109),
               "2 Poor": (110, 139), "1 Very poor": (140, 10_000)}


def load():
    rough = pd.read_csv(RAW / "road-system-condition-roughness-1km-and-class.csv",
                        dtype={"ROAD_SECTION_ID": str})
    rough["survey_date"] = pd.to_datetime(rough["RoughnessSurveyDate"], dayfirst=True, errors="coerce")
    names = pd.read_csv(RAW / "section_names.csv", dtype={"Road_Section_Id": str})
    return rough, names


# ------------------------------------------------------------------ checks
def integrity_checks(df, names):
    found = []

    def add(mask, check, severity, detail, exclude=True):
        for _, r in df[mask].iterrows():
            found.append({"segment_id": r["APRoad1kmID"], "road_section_id": r["ROAD_SECTION_ID"],
                          "check": check, "severity": severity, "detail": detail(r),
                          "exclude_from_report": exclude})

    sealed = df["RoughnessClass"] != "6 Unsurfaced"
    add(df["APRoad1kmID"].duplicated(keep="first"), "Duplicate segment ID", "High",
        lambda r: "Segment appears more than once")
    add(sealed & ((df["IRIRoughness"] == MISSING) | (df["NAASRARoughness"] == MISSING)),
        "Missing roughness on sealed road", "High",
        lambda r: f"NAASRA {r['NAASRARoughness']}, IRI {r['IRIRoughness']} (-99 = no value)")
    add((df["IRIRoughness"] == MISSING) != (df["NAASRARoughness"] == MISSING),
        "Only one roughness measure missing", "Medium",
        lambda r: f"NAASRA {r['NAASRARoughness']}, IRI {r['IRIRoughness']}")
    add(df["RoughnessClass"] == "0 No data", "Class recorded as 'No data'", "Medium",
        lambda r: "No condition class")
    add(df["survey_date"].dt.year < 1950, "Placeholder survey date", "Medium",
        lambda r: f"Survey date {r['RoughnessSurveyDate']}", exclude=False)
    stale = (EXTRACT_DATE - df["survey_date"]).dt.days > 365 * STALE_YEARS
    add(stale & (df["survey_date"].dt.year >= 1950), f"Survey older than {STALE_YEARS} years", "Low",
        lambda r: f"Surveyed {r['RoughnessSurveyDate']}", exclude=False)
    add(~(df["Latitude"].between(*QLD_LAT) & df["Longitude"].between(*QLD_LON)),
        "Coordinates outside Queensland", "High", lambda r: f"{r['Latitude']}, {r['Longitude']}")
    add(((df["TDIST_END"] - df["TDIST_START"]) - df["SEGMENT_LENGTH"]).abs() > 0.01,
        "Length does not match chainage", "Medium",
        lambda r: f"{r['TDIST_START']}-{r['TDIST_END']} km vs length {r['SEGMENT_LENGTH']}")

    # The two roughness measures should agree with the standard conversion
    both = (df["IRIRoughness"] > 0) & (df["NAASRARoughness"] > 0)
    expected = NAASRA_PER_IRI * df["IRIRoughness"] + NAASRA_OFFSET
    add(both & ((df["NAASRARoughness"] - expected).abs() > CONVERSION_TOLERANCE),
        "NAASRA and IRI disagree", "Medium",
        lambda r: f"NAASRA {r['NAASRARoughness']} vs about {NAASRA_PER_IRI * r['IRIRoughness'] + NAASRA_OFFSET:.0f} from IRI {r['IRIRoughness']}")

    # Class must match the NAASRA band
    def class_ok(r):
        band = CLASS_BANDS.get(r["RoughnessClass"])
        return band is None or r["NAASRARoughness"] < 0 or band[0] <= r["NAASRARoughness"] <= band[1]
    add(~df.apply(class_ok, axis=1), "Class does not match roughness", "High",
        lambda r: f"{r['RoughnessClass']} but NAASRA {r['NAASRARoughness']}")

    # Chainage gaps and overlaps within each section and carriageway
    for (sec, cw), grp in df.sort_values("TDIST_START").groupby(["ROAD_SECTION_ID", "CARRIAGEWAY_CODE"]):
        prev_end = None
        for _, r in grp.iterrows():
            if prev_end is not None and r["TDIST_START"] < prev_end - 0.01:
                found.append({"segment_id": r["APRoad1kmID"], "road_section_id": sec,
                              "check": "Chainage overlap", "severity": "Medium",
                              "detail": f"Starts {r['TDIST_START']} km, previous ends {prev_end} km",
                              "exclude_from_report": False})
            prev_end = r["TDIST_END"]

    issues = pd.DataFrame(found)

    # Lookup table checks
    lookup = []
    for sid, cnt in names["Road_Section_Id"].value_counts().items():
        if cnt > 1:
            lookup.append({"road_section_id": sid, "check": "Section listed more than once in name lookup",
                           "detail": "; ".join(f"{d} (AADT {a})" for d, a in
                                               names.loc[names["Road_Section_Id"] == sid, ["Description", "AADT"]].values)})
    for sid in sorted(set(df["ROAD_SECTION_ID"]) - set(names["Road_Section_Id"])):
        lookup.append({"road_section_id": sid, "check": "Section has no road name", "detail": "Not in location data"})
    return issues, pd.DataFrame(lookup)


# ------------------------------------------------------------------ SQL
def to_sqlite(df, names, issues):
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB)
    out = df.drop(columns=["survey_date"]).copy()
    out["survey_date"] = df["survey_date"].dt.strftime("%Y-%m-%d")
    out["in_gc_area"] = (df["Latitude"].between(*GC_LAT) & df["Longitude"].between(*GC_LON)).astype(int)
    out.to_sql("roughness", con, if_exists="replace", index=False)
    clean_names = names.drop_duplicates("Road_Section_Id").copy()
    clean_names["road_name"] = clean_names["Description"].str.split("|").str[1].str.strip().str.title()
    clean_names.to_sql("sections", con, if_exists="replace", index=False)
    excl = issues.loc[issues["exclude_from_report"], ["segment_id"]].drop_duplicates()
    excl.to_sql("excluded", con, if_exists="replace", index=False)
    return con


def run_sql(con):
    results = {}
    for block in SQL_FILE.read_text().split("-- name:")[1:]:
        name, query = block.split("\n", 1)
        results[name.strip()] = pd.read_sql_query(query, con)
    return results


# ------------------------------------------------------------------ visuals
def draw_map(df, issues):
    gc = df[df["Latitude"].between(*GC_LAT) & df["Longitude"].between(*GC_LON)]
    flagged = set(issues.loc[issues["severity"].isin(["High", "Medium"]), "segment_id"])
    fig, ax = plt.subplots(figsize=(6.6, 7.0))
    other = gc[~gc["RoughnessClass"].isin(CLASS_ORDER)]
    ax.scatter(other["Longitude"], other["Latitude"], s=10, c="#bbbbbb", label="Unsurfaced / no data")
    for cls in CLASS_ORDER:
        part = gc[gc["RoughnessClass"] == cls]
        ax.scatter(part["Longitude"], part["Latitude"], s=14, c=CLASS_COLOURS[cls], label=cls)
    bad = gc[gc["APRoad1kmID"].isin(flagged)]
    ax.scatter(bad["Longitude"], bad["Latitude"], s=60, facecolors="none", edgecolors="black",
               linewidths=0.9, label="Data issue flagged")
    for name, (lon, lat) in {"Southport": (153.41, -27.97), "Surfers Paradise": (153.43, -28.00),
                             "Nerang": (153.335, -27.99), "Coolangatta": (153.54, -28.17),
                             "Coomera": (153.34, -27.86), "Mudgeeraba": (153.37, -28.08)}.items():
        ax.annotate(name, (lon, lat), fontsize=7.5, color="#333333")
    ax.set_title("Road roughness class, Gold Coast area (TMR data, 1 km segments)", fontsize=10)
    ax.set_xlabel("Longitude")
    ax.set_ylabel("Latitude")
    ax.set_aspect(1 / np.cos(np.radians(28)))
    ax.legend(loc="lower left", fontsize=7.5, frameon=False)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.tight_layout()
    fig.savefig(DOCS / "condition_map.png", dpi=130)
    plt.close(fig)


def draw_charts(by_road, issues):
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.6), gridspec_kw={"width_ratios": [1.25, 1]})
    ax = axes[0]
    top = by_road.head(10).iloc[::-1]
    left = np.zeros(len(top))
    for cls, col in zip(CLASS_ORDER, ["pct_very_good", "pct_good", "pct_fair", "pct_poor", "pct_very_poor"]):
        vals = top[col].fillna(0).values
        ax.barh(top["road_name"], vals, left=left, color=CLASS_COLOURS[cls], label=cls)
        left += vals
    ax.set_xlim(0, 100)
    ax.set_xlabel("Share of surveyed length (%)")
    ax.set_title("Condition mix, 10 longest roads in the Gold Coast area", fontsize=10)
    ax.legend(ncol=5, fontsize=7.5, loc="upper center", bbox_to_anchor=(0.5, -0.14), frameon=False)
    ax.tick_params(axis="y", labelsize=8)
    ax = axes[1]
    counts = issues.groupby("check").size().sort_values()
    ax.barh(counts.index, counts.values, color="#455a64")
    for y, v in enumerate(counts.values):
        ax.text(v + 2, y, f"{v:,}", va="center", fontsize=8)
    ax.set_title("Data-integrity findings, statewide file", fontsize=10)
    ax.set_xlabel("Records")
    ax.tick_params(axis="y", labelsize=8)
    for a in axes:
        for s in ("top", "right"):
            a.spines[s].set_visible(False)
    fig.tight_layout()
    fig.savefig(DOCS / "summary_charts.png", dpi=130)
    plt.close(fig)


# ------------------------------------------------------------------ main
def main():
    rough, names = load()
    OUT.mkdir(exist_ok=True)
    DOCS.mkdir(exist_ok=True)
    issues, lookup_issues = integrity_checks(rough, names)
    issues.to_csv(OUT / "data_issues.csv", index=False)
    lookup_issues.to_csv(OUT / "lookup_issues.csv", index=False)

    con = to_sqlite(rough, names, issues)
    reports = run_sql(con)
    for name, df in reports.items():
        df.to_csv(OUT / f"{name}.csv", index=False)

    draw_map(rough, issues)
    draw_charts(reports["gc_condition_by_road"], issues)

    naive = rough["IRIRoughness"].mean()
    print(f"Statewide records: {len(rough):,} segments on {rough['ROAD_SECTION_ID'].nunique()} road sections")
    print(f"Average IRI if -99 placeholders are not removed: {naive:.2f}  (impossible)")
    print(f"Average IRI after removing them: {rough.loc[rough['IRIRoughness'] > 0, 'IRIRoughness'].mean():.2f}")
    print(f"\nData-integrity findings: {len(issues):,}")
    print(issues.groupby(["severity", "check"]).size().to_string())
    print(f"\nRecords held back from the report: {issues.loc[issues['exclude_from_report'], 'segment_id'].nunique()}")
    print("\nLookup table findings:")
    print(lookup_issues.to_string(index=False))
    print("\nGold Coast area summary:")
    print(reports["gc_summary"].to_string(index=False))
    print("\nGold Coast area, 10 longest roads:")
    print(reports["gc_condition_by_road"].head(10)[["road_name", "km_surveyed", "avg_iri", "pct_poor_or_worse",
                                                     "aadt"]].to_string(index=False))


if __name__ == "__main__":
    main()
