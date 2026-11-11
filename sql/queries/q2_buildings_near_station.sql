-- Buildings within 400 m of an MRT station building, by height source
-- The station is OSM way/93841127 (building=train_station, railway=station, station=subway); the OSM way named
-- "Bishan station" (way/665452427, not a building, so not in the model) lies about 100 m from it (Overpass, 2026-11-09).
-- Distance is footprint edge to footprint edge in SVY21 metres; ST_DWithin can use the GiST index on the footprint.
-- expect-index: building_footprint_gix
WITH station AS (
    SELECT footprint FROM building WHERE building_id = 'way/93841127'
)
SELECT b.height_source,
       count(*)                          AS buildings,
       round(sum(b.footprint_area_m2))   AS footprint_m2,
       round(avg(b.height_m), 1)         AS mean_height_m,
       max(b.height_m)                   AS max_height_m
FROM building b, station st
WHERE ST_DWithin(b.footprint, st.footprint, 400)
GROUP BY b.height_source
ORDER BY b.height_source;
