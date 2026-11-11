-- Height statistics and modelled volume by height source
-- An aggregate over every building: a sequential scan is the right plan here, so no index is expected.
-- expect-index: none
SELECT h.priority,
       b.height_source,
       count(*)                                                              AS buildings,
       min(b.height_m)                                                       AS min_m,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY b.height_m)               AS median_m,
       max(b.height_m)                                                       AS max_m,
       round(sum(b.footprint_area_m2 * b.height_m))                          AS volume_m3
FROM building b
JOIN height_source h ON h.code = b.height_source
GROUP BY h.priority, b.height_source
ORDER BY h.priority;
