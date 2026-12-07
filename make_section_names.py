"""
Build data/raw/section_names.csv from TMR's 'Road location and traffic data'.

That file is about 290 MB, so it is not stored in this repository.
Download it from data.qld.gov.au ("Road location and traffic data"), put it in
data/raw/, then run:  python make_section_names.py <file name>

The output has one row per road section: section ID, road name and median AADT.
"""
import sys
import pandas as pd

src = sys.argv[1] if len(sys.argv) > 1 else "data/raw/road-location-and-traffic-data.csv"
# Read IDs as text: some are numbers (1000), some are not (89B). Reading them as
# mixed types split the same section into two rows in my first run.
df = pd.read_csv(src, usecols=["Road_Section_Id", "Description", "AADT"], dtype={"Road_Section_Id": str})
names = (df.groupby("Road_Section_Id")
           .agg(Description=("Description", "first"), AADT=("AADT", "median"))
           .reset_index())
names.to_csv("data/raw/section_names.csv", index=False)
print(len(names), "sections saved")
