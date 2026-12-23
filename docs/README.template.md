<!-- README.md is generated from docs/README.template.md by `python -m lod1.readme`. Edit the template, not README.md. -->
# sg-3d-city-lod1

A reproducible open-data pipeline that builds an **LOD1 3D city model of the {{ r.area.planning_area | title }} planning area
in Singapore** ({{ r.area.boundary_area_km2 }} km²): building footprints from OpenStreetMap, storey counts from HDB
Property Information, explicit data-quality checks at every step, and a CityJSON 2.0 model that passes the official
schema.

> **Personal project on public data.** It is not URA's 3D city model, not Virtual Singapore, and not produced for or
> endorsed by any agency. All inputs are open data; their licences are listed under
> [Data and licences](#data-and-licences).

**Main limit: {{ r.height_source.default.pct }}% of the {{ r.buildings | , }} buildings ({{ r.height_source.default.area_pct }}% of the footprint area) have an assumed height,
a flagged default of {{ r.config.default_height_m }} m.** Only {{ r.height_source.osm_height.count }} use a tagged height; the rest are storey counts × {{ r.config.storey_height_m }} m, which could
not be validated. Use the model for footprints and coverage as mapped in OSM, not for heights, volumes, shadow
or floor area.

What was found: {{ r.join.matched_total }} of {{ r.join.hdb_rows_in_town }} HDB blocks ({{ r.join.total_rate_pct }}%) join to a footprint; {{ r.explicit_height.rejected }} of the {{ r.explicit_height.tagged }} OSM `height`
tags say zero and are rejected; {{ r.qa.hard_quarantined }} invalid or duplicate footprints are left out. The extrusion is simple; the work is in
the checks around it. The result numbers in this file are filled in from the committed files in `outputs/`, and
`tests/test_readme.py` fails if they disagree.

![Height source per building](outputs/figures/height_source_map.png)

## Results

OSM snapshot {{ r.snapshots.current | date }} (Overpass `osm_base` {{ r.snapshots.current }}); HDB Property
Information as published on {{ s.hdb_property.dataset_last_updated | date }}.

| | |
|---|---|
| Buildings in the model | {{ r.buildings | , }} |
| Footprint area, summed over buildings (overlapping pairs count twice) | {{ r.footprint_area_ha }} ha ({{ r.building_coverage_pct }}% of the planning area) |
| OSM building elements touching the area | {{ r.inputs.osm_elements_touching_area | , }} ({{ r.inputs.outside_area }} outside the boundary, {{ r.inputs.excluded_total }} excluded by type, {{ r.qa.hard_quarantined }} quarantined) |
| HDB blocks of the town joined to a footprint | {{ r.join.matched_total }} of {{ r.join.hdb_rows_in_town }} ({{ r.join.total_rate_pct }}%): {{ r.join.matched_address }} by address ({{ r.join.address_rate_pct }}%), {{ r.join.matched_spatial }} by the spatial fallback |
| Address joins confirmed by HDB's own footprints | {{ r.join.address_join_check.confirmed }} of {{ r.join.address_join_check.checkable }} checkable ({{ r.join.address_join_check.confirmed_pct }}%) |
| Attribute completeness | address {{ r.attribute_completeness.address_pct }}%, storey count (OSM or HDB) {{ r.attribute_completeness.any_levels_pct }}%, name {{ r.attribute_completeness.name_pct }}%, required model attributes {{ r.attribute_completeness.required_attributes_pct }}% |
| QA hard errors found | {{ r.qa.hard_found }}: {{ r.qa.hard_fixed }} fixed by a documented fallback, {{ r.qa.hard_quarantined }} quarantined |
| Output invariants (closed solids, outward normals, volume = area × height, CRS round trip, ...) | {{ r.output_invariants.failures }} failures over {{ r.output_invariants.buildings_checked | , }} buildings |
| CityJSON v2.0.2 JSON Schema (`jsonschema`) / cjval | {{ r.schema_validation.schema_valid | validity }} / {{ r.schema_validation.cjval }} |

### Where the heights come from

| `height_source` | Buildings | Share of buildings | Share of footprint area |
|---|---:|---:|---:|
| `osm_height`: OSM `height` tag | {{ r.height_source.osm_height.count | , }} | {{ r.height_source.osm_height.pct }}% | {{ r.height_source.osm_height.area_pct }}% |
| `hdb_levels`: HDB `max_floor_lvl` × {{ r.config.storey_height_m }} m | {{ r.height_source.hdb_levels.count | , }} | {{ r.height_source.hdb_levels.pct }}% | {{ r.height_source.hdb_levels.area_pct }}% |
| `osm_levels`: OSM `building:levels` × {{ r.config.storey_height_m }} m | {{ r.height_source.osm_levels.count | , }} | {{ r.height_source.osm_levels.pct }}% | {{ r.height_source.osm_levels.area_pct }}% |
| `default`: {{ r.config.default_height_m }} m, flagged | {{ r.height_source.default.count | , }} | {{ r.height_source.default.pct }}% | {{ r.height_source.default.area_pct }}% |

The last row matters most: **{{ r.height_source.default.pct }}% of buildings carry a flagged default, because no usable height
or storey count could be tied to their footprint.** By OSM building type, the default-height buildings are mostly:

{{ r.height_default_by_type | kv:building,buildings }}

Joined HDB blocks get their height from HDB's own storey counts. The
{{ r.join.unmatched_by_reason.one_osm_outline_covers_several_blocks }} blocks that OSM draws as {{ r.qa.counts.osm_footprint_spans_several_blocks }} shared outlines do not: HDB lists {{ u.4.max_floor_lvl }} to {{ u.2.max_floor_lvl }} storeys for
them, but both outlines stand at the {{ r.config.default_height_m }} m default, so they are far too low in the model.

- **Explicit heights are rare and partly wrong.** {{ r.explicit_height.tagged }} buildings carry an OSM `height`
  tag; {{ r.explicit_height.rejected_by_reason.not_positive }} of them say the height is zero
  ({{ r.explicit_height.zero_on_hdb_blocks }} of these are HDB blocks). The pipeline rejects them as hard errors
  and falls back to the next source, leaving {{ r.explicit_height.valid }} usable explicit heights.
- **The levels-based estimate cannot be validated against them.** For the {{ r.height_estimate_check.n }}
  buildings with both an explicit height and a level count, levels × {{ r.config.storey_height_m }} m has a mean
  error of {{ r.height_estimate_check.mean_error_m }} m, median {{ r.height_estimate_check.median_error_m }} m,
  mean absolute error {{ r.height_estimate_check.mae_m }} m and worst case {{ r.height_estimate_check.max_abs_error_m }} m
  (the data imply a median of {{ r.height_estimate_check.median_m_per_storey }} m per storey). But
  {{ r.height_estimate_check.n_exact_levels_x_storey }} of the {{ r.height_estimate_check.n }} explicit heights are
  *exactly* levels × {{ r.config.storey_height_m }} m, so they were most likely typed in from the level count: the
  sample is too small and too circular to support the storey-height assumption. Rows: `outputs/height_estimate_check.csv`.
- **Storey counts agree across sources.** Where a block has both OSM `building:levels` and HDB `max_floor_lvl`
  ({{ r.levels_agreement.n }} buildings), they are identical in {{ r.levels_agreement.exact_pct }}% of cases and
  within one storey in {{ r.levels_agreement.within_1_pct }}%; the largest gap is
  {{ r.levels_agreement.max_abs_diff_levels }} storeys.

### Joining HDB blocks to OSM footprints

The universe is every row of HDB Property Information whose town code is `{{ r.config.hdb_town_code }}`
({{ r.join.hdb_rows_in_town }} blocks). The first pass joins on the normalised address (`BISHAN ST` = `Bishan Street`);
the second pass is a spatial fallback through HDB's *Existing Building* footprints, which carry the block number.

| Outcome | Blocks |
|---|---:|
| Joined by address | {{ r.join.matched_address }} |
| Joined by the spatial fallback | {{ r.join.matched_spatial }} |
| Not joined | {{ r.join.unmatched }} |

The {{ r.join.unmatched }} blocks that were not joined (`outputs/hdb_join_unmatched.csv`):

{{ u | table:blk_no,street,max_floor_lvl,year_completed,reason }}

- `one_osm_outline_covers_several_blocks`: OSM draws some groups of linked HDB blocks as a single outline. The
  pipeline does not split it; both outlines have no OSM levels either and keep the default height.
- `no_official_footprint_in_area`: HDB's footprint layer has no footprint with this block number in the area.
- `no_osm_footprint_over_official_footprint`: no OSM building sits on HDB's footprint of the block.
- The spatial fallback also exposed {{ r.qa.counts.spatial_join_address_conflict }} OSM buildings whose
  address names a different street from HDB's record for the block at that location, e.g.
  `{{ r.join.address_conflict_examples.0 }}`. They are joined to the HDB block and flagged.

**Independent check of the join.** HDB's footprint layer was not used by the first pass, so it can test it: of the
address-joined footprints with an official footprint for that block number, {{ r.join.address_join_check.confirmed_pct }}%
overlap it ({{ r.join.address_join_check.mismatch }} mismatch, listed in `outputs/hdb_join_mismatches.csv`).
The same layer measures how well OSM outlines match HDB's: median IoU {{ r.join.footprint_agreement.median_iou }}
over {{ r.join.footprint_agreement.n_blocks }} address-joined blocks, {{ r.join.footprint_agreement.iou_good_pct }}% at
IoU ≥ {{ r.join.footprint_agreement.iou_good }}, median centroid offset {{ r.join.footprint_agreement.median_centroid_offset_m }} m; and
{{ r.join.footprint_agreement.official_covered_by_osm_pct }}% of HDB's {{ r.join.official_footprints_in_area }}
footprints in the area are at least half covered by OSM buildings.

### QA findings

Severity **hard** = would put a wrong or invalid object into the model; **warning** = kept and flagged;
**note** = a representation-only normalisation. Per-object listing: `outputs/qa_report.md` / `qa_report.json`.

{{ r.qa.by_check | table:check,severity,action,count }}

- `height_not_positive`: the zero heights described above.
- `self_intersection`, `duplicate_geometry`: left out of the model ({{ r.qa.quarantine_pct }}% of candidates; the run
  aborts above {{ r.config.max_quarantine_pct }}%).
- `ring_orientation`: OSM has no winding convention; CityJSON does, so rings are re-oriented.
- `unrecognised_building_value`: `building=*` values not documented on the OSM wiki, including a typo (`schol`).

### Change detection between two OSM snapshots

The same pipeline ran on an Overpass *attic* snapshot of {{ r.snapshots.previous | date }} and the result was
compared building by building (`outputs/changes.json`). An OSM id that disappears is not necessarily a demolition:
mappers re-draw outlines under new ids, so added and removed buildings are split by whether the other snapshot
already covers at least {{ r.config.change_cover_min | pct }} of the footprint.

| Change | Buildings |
|---|---:|
| Previous snapshot | {{ r.changes.buildings_previous | , }} |
| Current snapshot | {{ r.changes.buildings_current | , }} |
| New footprint, no modelled building there before | {{ r.changes.added_new }} ({{ r.changes.added_new_area_m2 | ,.0f }} m²) |
| Footprint gone, no modelled building there now | {{ r.changes.removed_gone }} ({{ r.changes.removed_gone_area_m2 | ,.0f }} m²) |
| Re-drawn under a new id (added / removed side) | {{ r.changes.added_remapped }} / {{ r.changes.removed_remapped }} |
| Same id, footprint changed by ≥ {{ r.config.change_geom_tol_m2 }} m² | {{ r.changes.geometry_changed }} |
| Same id, model height changed | {{ r.changes.height_changed }} |
| Same id, modelled tag changed | {{ r.changes.attributes_changed }} |
| Same id, new OSM version, nothing modelled changed | {{ r.changes.version_only }} |
| Unchanged | {{ r.changes.unchanged | , }} |

These are changes in the *map*, not verified changes on the ground. "No modelled building" includes types the model
leaves out: one of the new footprints was mapped as `building=construction` in the previous snapshot.

## Data engineering layer: PostGIS, BIM to GIS, metadata

### PostGIS

`sql/schema.sql` turns the outputs into a relational model in SVY21 (SRID 3414): {{ pg.tables | len }} tables with
primary and foreign keys, CHECK constraints that mirror `config/bishan.toml` (height above zero and below the ceiling,
the sliver threshold, valid footprints, closed code lists), GiST indexes on footprints, anchor points and subzones,
an n-dimensional GiST index on the LOD1 solids (`PolyhedralSurfaceZ`), B-tree indexes on the attribute filters, a
read-only role `lod1_reader`, and the data dictionary written into the catalogue as column comments.
`python -m lod1.db load` merges the outputs into the database: COPY into staging tables, then
`INSERT ... ON CONFLICT DO UPDATE` only where a row differs, then deletes of rows that left the release, in one
transaction, with one `load_audit` row per load. `python -m lod1.db report` loads a scratch schema twice and writes
`outputs/postgis/load_report.json` and `query_report.json`.

| Table | Rows |
|---|---:|
| `building` | {{ pg.tables.building | , }} |
| `building_solid` | {{ pg.tables.building_solid | , }} |
| `building_hdb_join` / `hdb_block` | {{ pg.tables.building_hdb_join | , }} / {{ pg.tables.hdb_block | , }} |
| `building_qa_flag` / `qa_finding` | {{ pg.tables.building_qa_flag | , }} / {{ pg.tables.qa_finding | , }} |
| `change_record` | {{ pg.tables.change_record | , }} |
| `planning_subzone` | {{ pg.tables.planning_subzone }} |

- **Idempotent:** the second load of the same outputs inserted, updated and deleted {{ pg.second_load_changed_rows }}
  rows. A test changes one building and drops another and checks that exactly those rows move.
- **Checked again inside the database:** {{ pg.checks.solids_failing_directed_edge_check }} solids fail a
  directed-edge closedness test written in SQL (every edge once, its reverse once, inner rings included);
  {{ pg.checks.solid_top_not_at_height }} roofs differ from `height_m`; the largest difference between `ST_Area` of a
  footprint and its `footprint_area_m2` attribute is {{ pg.checks.max_footprint_area_difference_m2 }} m² (the attribute
  is rounded to two decimals); {{ pg.checks.anchors_outside_every_subzone }} buildings fall outside every URA subzone; PostGIS
  `ST_Transform` and pyproj agree on the subzone boundaries to {{ pg.checks.max_postgis_vs_pyproj_subzone_m | .1e }} m.
- **A PostGIS finding:** `ST_IsClosed` calls {{ pg.observations.solids_open_by_st_isclosed }} solids open: exactly the
  {{ pg.observations.solids_with_inner_ring_faces }} whose ground and roof faces have inner rings (courtyards). A
  hand-built closed block with a courtyard reproduces it in `tests/test_postgis.py`, so the gate uses the SQL edge
  test instead.

Documented queries (`sql/queries/`), median of {{ pq.q1_buildings_per_subzone.with_indexes.runs }} runs of
`EXPLAIN (ANALYZE)` with and without index scans; plans in `outputs/postgis/plans/`:

| Query | Rows | ms, indexes | ms, no index scans | Index used |
|---|---:|---:|---:|---|
| {{ pq.q1_buildings_per_subzone.title }} | {{ pq.q1_buildings_per_subzone.rows | len }} | {{ pq.q1_buildings_per_subzone.with_indexes.median_execution_ms }} | {{ pq.q1_buildings_per_subzone.indexes_disabled.median_execution_ms }} | `{{ pq.q1_buildings_per_subzone.expected_index }}` |
| {{ pq.q2_buildings_near_station.title }} | {{ pq.q2_buildings_near_station.rows | len }} | {{ pq.q2_buildings_near_station.with_indexes.median_execution_ms }} | {{ pq.q2_buildings_near_station.indexes_disabled.median_execution_ms }} | `{{ pq.q2_buildings_near_station.expected_index }}` |
| {{ pq.q3_height_statistics.title }} | {{ pq.q3_height_statistics.rows | len }} | {{ pq.q3_height_statistics.with_indexes.median_execution_ms }} | {{ pq.q3_height_statistics.indexes_disabled.median_execution_ms }} | none (aggregate over every row) |
| {{ pq.q4_tall_solids_3d_box.title }} | {{ pq.q4_tall_solids_3d_box.rows | len }} | {{ pq.q4_tall_solids_3d_box.with_indexes.median_execution_ms }} | {{ pq.q4_tall_solids_3d_box.indexes_disabled.median_execution_ms }} | `{{ pq.q4_tall_solids_3d_box.expected_index }}` |

Measured once on PostgreSQL {{ pg.environment.postgresql }} with PostGIS {{ pg.environment.postgis }} on one Windows machine. With
{{ pg.tables.building | , }} buildings the absolute times are small; the point is the plan shape, which the tests
check (row results and the index used), not the milliseconds, which they do not.

### BIM to GIS: IFC to CityJSON

`python -m lod1.ifc2cityjson` converts an IFC4 model with ifcopenshell into `outputs/bim/facade_bim.city.json`. The
building is **fictional**: it comes from the author's own public repository facade-bim (MIT), a curtain-wall model of
an invented office block. It stays in its own file, carries `fictional: true`, and is placed at sea, not in Bishan.

| IFC | CityJSON 2.0 |
|---|---|
| `IfcBuilding` | `Building` with an LOD1 `Solid` (convex hull of all element vertices, extruded to the highest one) |
| `IfcBuildingStorey` ({{ bim.objects_in.IfcBuildingStorey }}) | `BuildingStorey` ({{ bim.objects_out.BuildingStorey }}), name and elevation |
| `IfcPlate` / `IfcSlab` / `IfcMember` ({{ bim.objects_in.IfcPlate }} / {{ bim.objects_in.IfcSlab }} / {{ bim.objects_in.IfcMember }}) | `BuildingConstructiveElement` ({{ bim.objects_out.BuildingConstructiveElement }}) |
| panel built from mapped parts (`IfcRepresentationMap`) | `GeometryInstance` of one of {{ bim.geometry.templates }} geometry templates ({{ bim.geometry.instances }} instances) |
| element with its own geometry | explicit `MultiSurface` ({{ bim.geometry.explicit_elements }} elements) |

- **Geometry check:** every instance re-expanded from its template, reference point and matrix matches the
  IfcOpenShell geometry engine's own world coordinates to {{ bim.geometry.max_instance_deviation_m }} m.
- **Properties:** of the {{ bim.attributes.properties_on_converted_elements }} property definitions on the converted
  elements, {{ bim.attributes.mapped_properties }} become attributes (lengths converted to metres); the rest are listed
  in `config/facade_bim.toml` by reason ({{ bim.attributes.dropped_properties.duplicate }} duplicates,
  {{ bim.attributes.dropped_properties.encoded_in_geometry }} encoded in the geometry,
  {{ bim.attributes.dropped_properties.same_for_every_element }} identical on every element,
  {{ bim.attributes.dropped_properties.out_of_scope_for_a_city_model }} fabrication and logistics detail), and the
  converter fails on any property that is neither mapped nor listed. Reading the written file back,
  {{ bim.attributes.read_back.values_differing }} of {{ bim.attributes.read_back.values_compared | , }} mapped values
  differ from the IFC.
- **Not carried over:** parts are merged into the templates, and CityJSON core has no place for the rest:

{{ bim.not_carried_over | kv:IFC content,count }}

- **Georeferencing:** the file has no `IfcMapConversion` and its `IfcSite` has no placement, so the converter uses
  the {{ bim.georeferencing.method }}, with the same parameters as an `IfcMapConversion` (a file that has one uses
  it). The point is {{ bim.placement_check.distance_to_nearest_planning_area_m | , }} m from the nearest of the
  {{ bim.placement_check.planning_areas_checked }} URA planning areas, i.e. at sea, and
  {{ bim.placement_check.distance_to_bishan_boundary_m | , }} m from Bishan.
- **Validation:** CityJSON v2.0.2 JSON Schema {{ bim.validation.schema_valid | validity }}, cjval {{ bim.validation.cjval }}.

### Metadata, lineage, licences and lifecycle

`python -m lod1.governance` writes, from committed files only:

- `outputs/metadata/bishan_lod1.metadata.json`: the core elements of {{ md.metadataStandardName }}: title, abstract,
  dates, topic, extent (WGS84 bounding box and the two snapshot dates), reference system
  {{ md.referenceSystemInfo.code }}, resolution, formats, licence and lineage statement, and data-quality results
  named after the ISO data-quality elements (completeness, logical consistency, thematic accuracy; positional accuracy is stated as not
  assessed).
- `outputs/metadata/lineage.json`: {{ lin.sources | len }} sources (URL, retrieval time, SHA-256), {{ lin.steps | len }}
  process steps and {{ lin.outputs | len }} outputs, each with its SHA-256 and the licence it inherits: every output
  derived from OpenStreetMap is ODbL (share-alike), derivatives of a single data.gov.sg dataset keep the Singapore
  Open Data Licence, and the converted fictional building keeps facade-bim's MIT licence.
- `docs/data_dictionary.md` (from `config/data_dictionary.toml`): type, unit, source, required and allowed values of
  every model attribute and every database column. Every building of the model is checked against it.

Lifecycle: a release is identified by area and OSM snapshot date and tied to the model file by its SHA-256
(`dataset_release`); loads are merges with an audit row each; what changed between snapshots is in `change_record`;
raw downloads are not kept in the repository; `data/sources.json` records their SHA-256. A new fetch returns
the live map and datasets as published on that day, not necessarily the same files; a release is
superseded by loading the next one, and the previous state remains in git history. The data are public open data
about buildings; the OSM extracts keep no user names or ids (a test checks this), but they do keep tags the model does
not use, such as the public phone number or email of a few institutions.

## Outputs

| File | What |
|---|---|
| `outputs/{{ r.outputs.cityjson.file }}` | CityJSON 2.0, SVY21 (EPSG:3414), LOD1 `Solid`s with `GroundSurface` / `RoofSurface` / `WallSurface` semantics; {{ r.outputs.cityjson.vertices | , }} shared vertices |
| `outputs/{{ r.outputs.glb.file }}` | glTF 2.0 binary for quick viewing, coloured by `height_source` ({{ r.outputs.glb.triangles | , }} triangles) |
| `outputs/bishan_footprints_wgs84.geojson` | the original WGS84 footprints with the same attributes (GitHub renders it as a map) |
| `outputs/results.json` | the model, join, QA and change numbers in this README |
| `outputs/qa_report.md`, `qa_report.json` | QA findings, per object |
| `outputs/changes.json` | change detection, with ids |
| `outputs/hdb_join_unmatched.csv`, `hdb_join_mismatches.csv`, `height_estimate_check.csv` | the rows behind the join and height checks |
| `outputs/postgis/` | load and query reports of the PostGIS layer, query plans |
| `outputs/bim/` | the fictional IFC building as CityJSON, and the conversion report |
| `outputs/metadata/` | metadata record and lineage |

Each `Building` carries `osm_id`, `height_m`, `height_source`, `footprint_area_m2`, the OSM address, and, when
joined, `hdb_blk_no`, `hdb_street`, `hdb_max_floor_lvl`, `hdb_join` (`address` / `spatial`) and
`yearOfConstruction`; `qa_flags` lists footprint and height warnings (HDB join warnings are in the QA report and
the `qa_finding` table). A footprint made of disjoint parts becomes a `Building` with
`BuildingPart` children, because CityJSON does not allow a `MultiSolid` on a `Building`.

To look at the model: drop the `.city.json` into [ninja](https://ninja.cityjson.org/) or the `.glb` into any glTF
viewer, or serve the repository root (`python -m http.server`) and open `/viewer/`, a minimal three.js page.

## How to run

Python 3.11. Everything after the fetch step is offline.

```bash
python -m venv .venv
source .venv/bin/activate                        # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
export PYTHONPATH=src                            # Windows PowerShell: $env:PYTHONPATH="src"

python -m lod1.pipeline      # data/derived/ -> outputs/  (offline, about a minute)
python -m lod1.figures       # outputs/figures/height_source_map.png
python -m lod1.governance    # outputs/metadata/ and docs/data_dictionary.md
python -m lod1.readme        # README.md and docs/sources.md from the templates and outputs
python -m pytest -q tests    # unit, invariant, end-to-end and README checks
python tests/mutate.py       # mutation test (rewrites its report only when the database mutants run too)

# PostGIS (needs a server; LOD1_PG_DSN=postgresql://user@localhost:5432/db)
python -m lod1.db load      # merge outputs/ into schema lod1
python -m lod1.db report    # outputs/postgis/ from a scratch schema

# BIM to GIS (online fetch of the pinned IFC, then offline)
python -m lod1.ifc2cityjson fetch
python -m lod1.ifc2cityjson

# Refresh the inputs (online): downloads into data/raw/ (git-ignored) and rewrites data/sources.json
python -m lod1.fetch
python -m lod1.prepare       # data/raw/ -> data/derived/ (the small committed inputs)
```

The pipeline exits with a non-zero status and writes a `FAILED` QA report when a gate trips: more than
{{ r.config.max_quarantine_pct }}% of candidate buildings quarantined, any output invariant failing, ambiguous HDB
keys, or a schema error.

## Method

**Inputs.** `lod1.fetch` downloads the URA Master Plan 2019 planning-area boundary, HDB Property Information and
HDB Existing Building from data.gov.sg, and every `building=*` way and multipolygon relation in the area's bounding
box from the Overpass API, once live and once as an attic query at {{ r.snapshots.previous }}. `lod1.prepare` cuts
them down to the area and writes the compact inputs in `data/derived/`.

**Footprints and QA.** Ways and multipolygon relations are assembled into polygons (split outer rings are joined
end to end, holes assigned to their outer ring). A building belongs to the area when a point inside its footprint
lies inside the URA boundary. Buildings tagged {{ r.config.excluded_building_values | codes }} are left
out: roofs and link bridges are open or elevated, so a ground-to-top extrusion would misrepresent them, and the
rest are not standing buildings. Footprints are reprojected with pyproj from WGS84 to SVY21 (EPSG:3414), snapped
to the {{ r.config.cityjson_scale_m }} m CityJSON grid, then checked: closed rings, minimum
{{ r.config.min_footprint_area_m2 }} m², GEOS validity (self-intersections), duplicate ids, identical footprints,
overlaps (≥ {{ r.config.overlap_min_area_m2 }} m² and ≥ {{ r.config.overlap_min_pct }}% of the smaller footprint),
unrecognised building values, and ring orientation.

**HDB join.** Street names are normalised on both sides (upper case, punctuation removed, HDB abbreviations such
as `ST`, `AVE`, `DR`, `JLN`, `UPP` expanded; a leading `ST` means *Saint*), block numbers lose leading zeros. The second pass
assigns each still-unjoined OSM footprint to the official HDB footprint it overlaps most (at least
{{ r.config.join_overlap_min | pct }} of the smaller area) and accepts a block when those OSM footprints cover it with
IoU ≥ {{ r.config.join_spatial_min_iou }}. Block numbers must be unique within the town and among the official
footprints in the area; the run aborts otherwise.

**Heights.** Priority: a plausible OSM `height` (above zero and at most {{ r.config.max_height_m }} m), HDB
`max_floor_lvl` × {{ r.config.storey_height_m }} m, OSM `building:levels` × {{ r.config.storey_height_m }} m, and
finally {{ r.config.default_height_m }} m with a flag. {{ r.config.storey_height_m }} m per storey is a common
convention in OSM 3D renderers, not an HDB specification. Explicit heights outside
{{ r.config.plausible_storey_min_m }}–{{ r.config.plausible_storey_max_m }} m per storey and OSM/HDB level counts
more than one storey apart are flagged.

**Model.** Each footprint is extruded from a flat ground plane to its height into one closed `Solid`: a ground surface (exterior
ring reversed, so the normal points down), a roof surface and one wall quad per edge, holes included, with vertices
shared through a single integer vertex list. The written CityJSON is then checked as a whole: every shell is
manifold and consistently oriented (each directed edge appears once and its reverse once), the signed volume is
positive, ground normals point down and roof normals up, the volume equals footprint area × height within a
relative {{ r.config.volume_rel_tol }} (largest error seen: {{ r.output_invariants.max_volume_rel_error }}), and
SVY21 → WGS84 → SVY21 returns every vertex within {{ r.config.crs_roundtrip_tol_m }} m (largest:
{{ r.output_invariants.max_crs_roundtrip_m }} m). Schema validation uses the official CityJSON v2.0.2 JSON Schema
(committed, CC0) with `jsonschema`, and cjval through its Python binding `cjvalpy`, which also checks vertex
indices, semantics arrays, parent/child links and duplicate or unused vertices.

**Change detection.** Both snapshots go through the same QA, join and heights; buildings are matched by OSM id,
and ids present in only one snapshot are split into real additions/removals and re-drawn outlines by footprint
coverage.

## Tests

`python -m pytest -q tests` runs offline on committed data (a guard fails any test that opens a network
connection): address normalisation,
tag parsing and ring assembly; each QA defect planted in a synthetic footprint; height priority and the join on
hand-built cases; geometry invariants (volume = area × height for an L-shape with a hole, closed and consistently
oriented shells, outward wall normals probed against the footprint, SVY21 false origin, CRS round trip); schema
validation, including that the per-type check agrees with the full schema on good and broken documents; GLB read
back; an end-to-end run on a real sample that must be byte-for-byte reproducible and must abort when footprints
are corrupted; and this README against `outputs/results.json`.

**Mutation test of the tests** (`tests/mutate.py`): {{ m.mutants }} deliberate bugs (wrong ground orientation,
volume formula off, sliver threshold too small, height of zero accepted, OSM levels beating HDB levels, a leading
`ST` read as *Street*, a too-loose spatial join, swapped lat/lon in the inverse transform, a loose invariant
tolerance, and so on) are planted one at a time in a copy of the repository, after the unmodified suite has passed
there ({{ m.baseline_tests }} tests; the checks that only compare committed files with each other are skipped in the
copy). Killed: **{{ m.killed }} of {{ m.mutants }}**. Of these, {{ m.new_code.mutants }} are in the PostGIS, IFC and
governance code (a merge that rewrites unchanged rows, deletes never applied, an edge check that ignores reverse
edges, a database that accepts a zero height, a wrong rotation order for template instances, lengths left in
millimetres, ODbL not propagated, ...); each runs that module's tests, against a real PostGIS for the database
ones: **{{ m.new_code.killed }} of {{ m.new_code.mutants }}** killed. Details: `outputs/mutation_report.json`.

CI (GitHub Actions) installs the pinned requirements, runs the tests, re-runs the pipeline from `data/derived/` and
checks that the results match the committed ones, and runs the mutation test without the mutants that need a
database (the committed report is from a run with one). A separate Linux job runs the
database tests against a `postgis/postgis` service container (`LOD1_REQUIRE_DB` set, so they cannot pass by being
skipped); without a server the database tests are skipped.

## Limitations

- **Most heights are assumptions.** {{ r.height_source.default.pct }}% of buildings carry the flagged default and
  the levels-based heights rest on {{ r.config.storey_height_m }} m per storey. The model is fit for footprint and
  coverage questions, not for anything that needs real heights (volume, massing, shadow, sky view, floor area).
- **Footprints are only as complete as OSM.** Outlines were compared with an official layer for HDB blocks only (see the
  join section). Other buildings, which are most of the model, have no such check, so missing or outdated ones are
  not counted.
- **No terrain.** Buildings stand on a flat ground plane and heights are above ground; there is no vertical datum. Roof
  structures, void decks, `building:min_level` and other vertical detail of LOD2 and above are ignored.
- **Explicit-height validation is weak**: {{ r.height_estimate_check.n }} buildings, {{ r.height_estimate_check.n_exact_levels_x_storey }}
  of them circular; see above.
- **HDB town vs planning area.** The join universe is HDB's town code, which is drawn separately from URA's
  planning-area boundary.
- **Multi-block outlines** stay unjoined rather than being split with HDB's footprints, and get the default height.
- **The previous snapshot** is joined to the current HDB table, so a height change between snapshots can come
  from a join that only succeeds now.
- **Change detection sees the map, not the ground.**
- **Query timings are from one machine** and are not compared by any test; row results and index use are.
- **The IFC conversion is not re-run in CI**: the IFC is fetched, not committed, and CI runs offline. Tests check
  the committed output (schema, counts, instance geometry, report) and the transform and mapping code.
- **The fictional building is not georeferenced by its author**; its placement is a documented choice.
- **Metadata** follow the ISO core element names in JSON; there is no ISO XML encoding and no validation against an
  ISO schema, and the ISO texts themselves were not consulted (see `docs/sources.md`).
- **No ArcGIS, ArcPy or FME**: they are commercial; the equivalents here are PostGIS, ifcopenshell, shapely and
  pyproj.
- **cjval** runs where `cjvalpy` publishes wheels (Windows, macOS). CI runs on Linux and Windows; cjval runs in
  the Windows job, the JSON Schema check in both.

## Data and licences

| Input | Publisher | Licence | Committed here |
|---|---|---|---|
| Building footprints and tags | OpenStreetMap contributors via Overpass API | ODbL 1.0 | compact extract for the area, both snapshots (`data/derived/bishan_osm_*.json`) |
| HDB Property Information (`{{ s.hdb_property.dataset_id }}`) | Housing & Development Board, data.gov.sg | Singapore Open Data Licence v1.0 | rows for the area's town and its OSM streets |
| HDB Existing Building (`{{ s.hdb_existing_building.dataset_id }}`) | Housing & Development Board, data.gov.sg | Singapore Open Data Licence v1.0 | footprints touching the area |
| Master Plan 2019 Planning Area Boundary (No Sea) (`{{ s.planning_area_boundary.dataset_id }}`) | Urban Redevelopment Authority, data.gov.sg | Singapore Open Data Licence v1.0 | the area's polygon |
| Master Plan 2019 Subzone Boundary (No Sea) (`{{ s.planning_subzone_boundary.dataset_id }}`) | Urban Redevelopment Authority, data.gov.sg | Singapore Open Data Licence v1.0 | the area's subzones (PostGIS layer only) |
| facade-bim IFC4 model (fictional building) | the author's own repository | MIT | no; fetched by commit and SHA-256, only the converted CityJSON is committed |
| CityJSON v2.0.2 JSON Schema | cityjson/specs | CC0-1.0 | `schemas/` |

Full source list with URLs, retrieval times and SHA-256: [docs/sources.md](docs/sources.md). The data.gov.sg
metadata API returns no per-dataset licence field; data.gov.sg publishes its datasets under the Singapore Open
Data Licence v1.0, which allows redistribution with attribution.

- **Code** is MIT ([LICENSE](LICENSE)); [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) has the note on data.
- **Data in `data/derived/` and `outputs/` is not MIT.** The model, GLB and GeoJSON are derived from OpenStreetMap
  and are therefore shared under the [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/):
  © OpenStreetMap contributors. They also contain information from HDB Property Information, HDB Existing
  Building and the URA Master Plan 2019 Planning Area Boundary, accessed from data.gov.sg (dates in
  `docs/sources.md`), made available under the terms of the
  [Singapore Open Data Licence version 1.0](https://data.gov.sg/open-data-licence).
- `outputs/bim/` derives only from the MIT-licensed facade-bim IFC and is MIT; `outputs/metadata/lineage.json`
  records the licence of every output.
- Raw downloads (`data/raw/`) are not committed; `python -m lod1.fetch` re-creates them.

## Repository layout

```
config/bishan.toml          every assumption and threshold
config/data_dictionary.toml every attribute and column; config/facade_bim.toml: IFC source, placement, mapping
sql/                        PostGIS schema and the documented queries
src/lod1/                   fetch, prepare, osm, address, buildings, join, heights, extrude, cityjson, gltf,
                            changes, qa, report, pipeline, figures, readme, db, ifc2cityjson, governance
data/derived/               small committed inputs (see Data and licences)
data/sources.json           provenance manifest (URL, dataset id, retrieval time, SHA-256)
outputs/                    model, reports, results.json, mutation_report.json, figures/, postgis/, bim/, metadata/
schemas/cityjson-2.0.2/     official CityJSON schema
tests/                      pytest suite and mutate.py
docs/                       README template and generated sources.md
```
