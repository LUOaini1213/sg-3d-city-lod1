-- Buildings, footprint coverage and height mix per URA planning subzone
-- A building belongs to the subzone that contains its anchor, a point guaranteed to lie inside its footprint (the
-- rule the pipeline uses for the planning area). The point-in-polygon join can use the GiST index on the anchor.
-- expect-index: building_anchor_gix
SELECT s.subzone_code,
       s.subzone_name,
       count(*)                                                                  AS buildings,
       round(sum(b.footprint_area_m2) / 10000, 1)                                AS footprint_ha,
       round((100 * sum(b.footprint_area_m2) / ST_Area(s.geom))::numeric, 1)      AS coverage_pct,
       round(avg(b.height_m), 1)                                                 AS mean_height_m,
       round(100.0 * count(*) FILTER (WHERE b.height_source = 'default') / count(*), 1) AS default_height_pct
FROM planning_subzone s
JOIN building b ON ST_Contains(s.geom, b.anchor)
GROUP BY s.subzone_code
ORDER BY s.subzone_code;
