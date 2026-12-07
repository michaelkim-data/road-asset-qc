-- Condition reports. Each query below starts with a name line and becomes output/<name>.csv
-- Records with serious data issues (table excluded) are left out until fixed.
-- Shares are weighted by segment length, so short end-of-road segments count less.

-- name: gc_summary
-- Headline figures for sealed roads in the Gold Coast area.
SELECT
    COUNT(*)                                                                    AS segments,
    ROUND(SUM(SEGMENT_LENGTH), 1)                                               AS km_surveyed,
    ROUND(SUM(IRIRoughness * SEGMENT_LENGTH) / SUM(SEGMENT_LENGTH), 2)          AS avg_iri,
    ROUND(100.0 * SUM(CASE WHEN RoughnessClass IN ('2 Poor', '1 Very poor') THEN SEGMENT_LENGTH ELSE 0 END)
          / SUM(SEGMENT_LENGTH), 1)                                             AS pct_poor_or_worse,
    MIN(survey_date)                                                            AS oldest_survey,
    MAX(survey_date)                                                            AS newest_survey
FROM roughness
WHERE in_gc_area = 1
  AND RoughnessClass NOT IN ('6 Unsurfaced', '0 No data')
  AND APRoad1kmID NOT IN (SELECT segment_id FROM excluded);

-- name: gc_condition_by_road
-- Condition mix for each road in the Gold Coast area, longest first.
WITH clean AS (
    SELECT r.*, COALESCE(s.road_name, 'Section ' || r.ROAD_SECTION_ID) AS road_name, s.AADT
    FROM roughness r
    LEFT JOIN sections s ON s.Road_Section_Id = r.ROAD_SECTION_ID
    WHERE r.in_gc_area = 1
      AND r.RoughnessClass NOT IN ('6 Unsurfaced', '0 No data')
      AND r.APRoad1kmID NOT IN (SELECT segment_id FROM excluded)
)
SELECT
    ROAD_SECTION_ID                                                             AS road_section_id,
    road_name,
    ROUND(SUM(SEGMENT_LENGTH), 1)                                               AS km_surveyed,
    ROUND(SUM(IRIRoughness * SEGMENT_LENGTH) / SUM(SEGMENT_LENGTH), 2)          AS avg_iri,
    ROUND(100.0 * SUM(CASE WHEN RoughnessClass = '5 Very good' THEN SEGMENT_LENGTH ELSE 0 END) / SUM(SEGMENT_LENGTH), 1) AS pct_very_good,
    ROUND(100.0 * SUM(CASE WHEN RoughnessClass = '4 Good'      THEN SEGMENT_LENGTH ELSE 0 END) / SUM(SEGMENT_LENGTH), 1) AS pct_good,
    ROUND(100.0 * SUM(CASE WHEN RoughnessClass = '3 Fair'      THEN SEGMENT_LENGTH ELSE 0 END) / SUM(SEGMENT_LENGTH), 1) AS pct_fair,
    ROUND(100.0 * SUM(CASE WHEN RoughnessClass = '2 Poor'      THEN SEGMENT_LENGTH ELSE 0 END) / SUM(SEGMENT_LENGTH), 1) AS pct_poor,
    ROUND(100.0 * SUM(CASE WHEN RoughnessClass = '1 Very poor' THEN SEGMENT_LENGTH ELSE 0 END) / SUM(SEGMENT_LENGTH), 1) AS pct_very_poor,
    ROUND(100.0 * SUM(CASE WHEN RoughnessClass IN ('2 Poor', '1 Very poor') THEN SEGMENT_LENGTH ELSE 0 END)
          / SUM(SEGMENT_LENGTH), 1)                                             AS pct_poor_or_worse,
    MAX(AADT)                                                                   AS aadt
FROM clean
GROUP BY ROAD_SECTION_ID, road_name
ORDER BY km_surveyed DESC;

-- name: gc_poor_segments
-- Poor and very poor segments in the Gold Coast area, roughest first:
-- a starting list for maintenance planning, with traffic volume for priority.
SELECT
    r.APRoad1kmID                                                               AS segment_id,
    COALESCE(s.road_name, 'Section ' || r.ROAD_SECTION_ID)                      AS road_name,
    r.TDIST_START                                                               AS start_km,
    r.TDIST_END                                                                 AS end_km,
    r.IRIRoughness                                                              AS iri,
    r.NAASRARoughness                                                           AS naasra,
    r.RoughnessClass                                                            AS class,
    s.AADT                                                                      AS aadt,
    r.survey_date
FROM roughness r
LEFT JOIN sections s ON s.Road_Section_Id = r.ROAD_SECTION_ID
WHERE r.in_gc_area = 1
  AND r.RoughnessClass IN ('2 Poor', '1 Very poor')
  AND r.APRoad1kmID NOT IN (SELECT segment_id FROM excluded)
ORDER BY r.NAASRARoughness DESC;

-- name: statewide_class_mix
-- Statewide length by condition class, for context.
SELECT
    RoughnessClass                                                              AS class,
    COUNT(*)                                                                    AS segments,
    ROUND(SUM(SEGMENT_LENGTH), 0)                                               AS km
FROM roughness
WHERE APRoad1kmID NOT IN (SELECT segment_id FROM excluded)
GROUP BY RoughnessClass
ORDER BY RoughnessClass;
