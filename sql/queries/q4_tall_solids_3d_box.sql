-- 3D query: LOD1 solids that reach above 40 m inside a 400 m box around the station building
-- The &&& operator compares n-dimensional bounding boxes, so the box has a height range as well as a plan extent;
-- it can use the n-D GiST index on building_solid.solid.
-- expect-index: building_solid_gix_nd
WITH station AS (
    SELECT ST_Expand(footprint, 400) AS box FROM building WHERE building_id = 'way/93841127'
)
SELECT s.building_id,
       b.height_m,
       b.height_source,
       b.name
FROM building_solid s
JOIN building b USING (building_id), station st
WHERE s.solid &&& ST_SetSRID(ST_3DMakeBox(ST_MakePoint(ST_XMin(st.box), ST_YMin(st.box), 40),
                                          ST_MakePoint(ST_XMax(st.box), ST_YMax(st.box), 1000))::geometry, 3414)
ORDER BY b.height_m DESC, s.building_id;
