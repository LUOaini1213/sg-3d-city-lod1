<!-- README.md is generated from docs/README.template.md by `python -m lod1.readme`. Edit the template, not README.md. -->
# sg-3d-city-lod1

A reproducible open-data pipeline that builds an **LOD1 3D city model of the Bishan planning area
in Singapore** (7.61 km²): building footprints from OpenStreetMap, storey counts from HDB
Property Information, explicit data-quality checks at every step, and a CityJSON 2.0 model that passes the official
schema.

> **Personal project on public data.** It is not URA's 3D city model, not Virtual Singapore, and not produced for or
> endorsed by any agency. All inputs are open data; their licences are listed under
> [Data and licences](#data-and-licences).

**Main limit: 82.1% of the 3,683 buildings (55.1% of the footprint area) have an assumed height,
a flagged default of 6.0 m.** Only 8 use a tagged height; the rest are storey counts × 3.0 m, which could
not be validated. Use the model for footprints and coverage as mapped in OSM, not for heights, volumes, shadow
or floor area.

What was found: 285 of 293 HDB blocks (97.3%) join to a footprint; 46 of the 54 OSM `height`
tags say zero and are rejected; 2 invalid or duplicate footprints are left out. The extrusion is simple; the work is in
the checks around it. The result numbers in this file are filled in from the committed files in `outputs/`, and
`tests/test_readme.py` fails if they disagree.

![Height source per building](outputs/figures/height_source_map.png)

## Results

OSM snapshot 2026-11-06 (Overpass `osm_base` 2026-11-06T09:18:06Z); HDB Property
Information as published on 2026-10-08.

| | |
|---|---|
| Buildings in the model | 3,683 |
| Footprint area, summed over buildings (overlapping pairs count twice) | 144.6 ha (19.0% of the planning area) |
| OSM building elements touching the area | 3,755 (6 outside the boundary, 64 excluded by type, 2 quarantined) |
| HDB blocks of the town joined to a footprint | 285 of 293 (97.3%): 266 by address (90.8%), 19 by the spatial fallback |
| Address joins confirmed by HDB's own footprints | 262 of 263 checkable (99.6%) |
| Attribute completeness | address 77.7%, storey count (OSM or HDB) 17.9%, name 4.0%, required model attributes 100.0% |
| QA hard errors found | 48: 46 fixed by a documented fallback, 2 quarantined |
| Output invariants (closed solids, outward normals, volume = area × height, CRS round trip, ...) | 0 failures over 3,683 buildings |
| CityJSON v2.0.2 JSON Schema (`jsonschema`) / cjval | valid / valid |

### Where the heights come from

| `height_source` | Buildings | Share of buildings | Share of footprint area |
|---|---:|---:|---:|
| `osm_height`: OSM `height` tag | 8 | 0.2% | 0.8% |
| `hdb_levels`: HDB `max_floor_lvl` × 3.0 m | 285 | 7.7% | 25.4% |
| `osm_levels`: OSM `building:levels` × 3.0 m | 366 | 9.9% | 18.8% |
| `default`: 6.0 m, flagged | 3,024 | 82.1% | 55.1% |

The last row matters most: **82.1% of buildings carry a flagged default, because no usable height
or storey count could be tied to their footprint.** By OSM building type, the default-height buildings are mostly:

| building | buildings |
|---|---|
| yes | 1783 |
| house | 987 |
| terrace | 121 |
| residential | 36 |
| school | 32 |
| (other values) | 65 |

Joined HDB blocks get their height from HDB's own storey counts. The
6 blocks that OSM draws as 2 shared outlines do not: HDB lists 4 to 23 storeys for
them, but both outlines stand at the 6.0 m default, so they are far too low in the model.

- **Explicit heights are rare and partly wrong.** 54 buildings carry an OSM `height`
  tag; 46 of them say the height is zero
  (43 of these are HDB blocks). The pipeline rejects them as hard errors
  and falls back to the next source, leaving 8 usable explicit heights.
- **The levels-based estimate cannot be validated against them.** For the 8
  buildings with both an explicit height and a level count, levels × 3.0 m has a mean
  error of -5.0 m, median -0.5 m,
  mean absolute error 5.0 m and worst case 19.0 m
  (the data imply a median of 3.25 m per storey). But
  4 of the 8 explicit heights are
  *exactly* levels × 3.0 m, so they were most likely typed in from the level count: the
  sample is too small and too circular to support the storey-height assumption. Rows: `outputs/height_estimate_check.csv`.
- **Storey counts agree across sources.** Where a block has both OSM `building:levels` and HDB `max_floor_lvl`
  (173 buildings), they are identical in 93.6% of cases and
  within one storey in 98.8%; the largest gap is
  4.0 storeys.

### Joining HDB blocks to OSM footprints

The universe is every row of HDB Property Information whose town code is `BH`
(293 blocks). The first pass joins on the normalised address (`BISHAN ST` = `Bishan Street`);
the second pass is a spatial fallback through HDB's *Existing Building* footprints, which carry the block number.

| Outcome | Blocks |
|---|---:|
| Joined by address | 266 |
| Joined by the spatial fallback | 19 |
| Not joined | 8 |

The 8 blocks that were not joined (`outputs/hdb_join_unmatched.csv`):

| blk_no | street | max_floor_lvl | year_completed | reason |
|---|---|---|---|---|
| 23A | SIN MING RD | 2 | 1999 | no_osm_footprint_over_official_footprint |
| 446 | BRIGHT HILL DR | 10 | 1988 | one_osm_outline_covers_several_blocks |
| 447 | BRIGHT HILL DR | 23 | 1989 | one_osm_outline_covers_several_blocks |
| 448 | BRIGHT HILL DR | 12 | 1988 | one_osm_outline_covers_several_blocks |
| 452 | SIN MING AVE | 4 | 1988 | one_osm_outline_covers_several_blocks |
| 453 | SIN MING AVE | 17 | 1988 | one_osm_outline_covers_several_blocks |
| 454 | SIN MING AVE | 12 | 1988 | one_osm_outline_covers_several_blocks |
| 535 | BISHAN ST 13 | 1 | 2026 | no_official_footprint_in_area |

- `one_osm_outline_covers_several_blocks`: OSM draws some groups of linked HDB blocks as a single outline. The
  pipeline does not split it; both outlines have no OSM levels either and keep the default height.
- `no_official_footprint_in_area`: HDB's footprint layer has no footprint with this block number in the area.
- `no_osm_footprint_over_official_footprint`: no OSM building sits on HDB's footprint of the block.
- The spatial fallback also exposed 11 OSM buildings whose
  address names a different street from HDB's record for the block at that location, e.g.
  `OSM address 237A BISHAN STREET 23 vs HDB block 237A BISHAN ST 22`. They are joined to the HDB block and flagged.

**Independent check of the join.** HDB's footprint layer was not used by the first pass, so it can test it: of the
address-joined footprints with an official footprint for that block number, 99.6%
overlap it (1 mismatch, listed in `outputs/hdb_join_mismatches.csv`).
The same layer measures how well OSM outlines match HDB's: median IoU 0.954
over 263 address-joined blocks, 91.3% at
IoU ≥ 0.8, median centroid offset 0.35 m; and
99.0% of HDB's 289
footprints in the area are at least half covered by OSM buildings.

### QA findings

Severity **hard** = would put a wrong or invalid object into the model; **warning** = kept and flagged;
**note** = a representation-only normalisation. Per-object listing: `outputs/qa_report.md` / `qa_report.json`.

| check | severity | action | count |
|---|---|---|---|
| duplicate_geometry | hard | quarantined | 1 |
| height_not_positive | hard | fixed | 46 |
| self_intersection | hard | quarantined | 1 |
| address_join_mismatch | warning | flagged | 1 |
| levels_disagree | warning | flagged | 2 |
| near_duplicate | warning | flagged | 9 |
| osm_footprint_spans_several_blocks | warning | flagged | 2 |
| overlap | warning | flagged | 3 |
| spatial_join_address_conflict | warning | flagged | 11 |
| unrecognised_building_value | warning | flagged | 6 |
| ring_orientation | note | normalised | 2632 |

- `height_not_positive`: the zero heights described above.
- `self_intersection`, `duplicate_geometry`: left out of the model (0.05% of candidates; the run
  aborts above 2.0%).
- `ring_orientation`: OSM has no winding convention; CityJSON does, so rings are re-oriented.
- `unrecognised_building_value`: `building=*` values not documented on the OSM wiki, including a typo (`schol`).

### Change detection between two OSM snapshots

The same pipeline ran on an Overpass *attic* snapshot of 2025-11-06 and the result was
compared building by building (`outputs/changes.json`). An OSM id that disappears is not necessarily a demolition:
mappers re-draw outlines under new ids, so added and removed buildings are split by whether the other snapshot
already covers at least 50% of the footprint.

| Change | Buildings |
|---|---:|
| Previous snapshot | 3,698 |
| Current snapshot | 3,683 |
| New footprint, no modelled building there before | 28 (11,847 m²) |
| Footprint gone, no modelled building there now | 50 (19,332 m²) |
| Re-drawn under a new id (added / removed side) | 12 / 5 |
| Same id, footprint changed by ≥ 1.0 m² | 157 |
| Same id, model height changed | 54 |
| Same id, modelled tag changed | 121 |
| Same id, new OSM version, nothing modelled changed | 30 |
| Unchanged | 3,409 |

These are changes in the *map*, not verified changes on the ground. "No modelled building" includes types the model
leaves out: one of the new footprints was mapped as `building=construction` in the previous snapshot.

## Data engineering layer: PostGIS, BIM to GIS, metadata

### PostGIS

`sql/schema.sql` turns the outputs into a relational model in SVY21 (SRID 3414): 12 tables with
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
| `building` | 3,683 |
| `building_solid` | 3,689 |
| `building_hdb_join` / `hdb_block` | 285 / 351 |
| `building_qa_flag` / `qa_finding` | 3,051 / 82 |
| `change_record` | 457 |
| `planning_subzone` | 3 |

- **Idempotent:** the second load of the same outputs inserted, updated and deleted 0
  rows. A test changes one building and drops another and checks that exactly those rows move.
- **Checked again inside the database:** 0 solids fail a
  directed-edge closedness test written in SQL (every edge once, its reverse once, inner rings included);
  0 roofs differ from `height_m`; the largest difference between `ST_Area` of a
  footprint and its `footprint_area_m2` attribute is 0.004999 m² (the attribute
  is rounded to two decimals); 0 buildings fall outside every URA subzone; PostGIS
  `ST_Transform` and pyproj agree on the subzone boundaries to 2.2e-11 m.
- **A PostGIS finding:** `ST_IsClosed` calls 23 solids open: exactly the
  23 whose ground and roof faces have inner rings (courtyards). A
  hand-built closed block with a courtyard reproduces it in `tests/test_postgis.py`, so the gate uses the SQL edge
  test instead.

Documented queries (`sql/queries/`), median of 7 runs of
`EXPLAIN (ANALYZE)` with and without index scans; plans in `outputs/postgis/plans/`:

| Query | Rows | ms, indexes | ms, no index scans | Index used |
|---|---:|---:|---:|---|
| Buildings, footprint coverage and height mix per URA planning subzone | 3 | 7.431 | 17.512 | `building_anchor_gix` |
| Buildings within 400 m of an MRT station building, by height source | 4 | 1.627 | 8.124 | `building_footprint_gix` |
| Height statistics and modelled volume by height source | 4 | 7.38 | 7.222 | none (aggregate over every row) |
| 3D query: LOD1 solids that reach above 40 m inside a 400 m box around the station building | 12 | 0.175 | 24.58 | `building_solid_gix_nd` |

Measured once on PostgreSQL 16.14 with PostGIS 3.6.2 on one Windows machine. With
3,683 buildings the absolute times are small; the point is the plan shape, which the tests
check (row results and the index used), not the milliseconds, which they do not.

### BIM to GIS: IFC to CityJSON

`python -m lod1.ifc2cityjson` converts an IFC4 model with ifcopenshell into `outputs/bim/facade_bim.city.json`. The
building is **fictional**: it comes from the author's own public repository facade-bim (MIT), a curtain-wall model of
an invented office block. It stays in its own file, carries `fictional: true`, and is placed at sea, not in Bishan.

| IFC | CityJSON 2.0 |
|---|---|
| `IfcBuilding` | `Building` with an LOD1 `Solid` (convex hull of all element vertices, extruded to the highest one) |
| `IfcBuildingStorey` (9) | `BuildingStorey` (9), name and elevation |
| `IfcPlate` / `IfcSlab` / `IfcMember` (810 / 9 / 4) | `BuildingConstructiveElement` (823) |
| panel built from mapped parts (`IfcRepresentationMap`) | `GeometryInstance` of one of 5 geometry templates (810 instances) |
| element with its own geometry | explicit `MultiSurface` (13 elements) |

- **Geometry check:** every instance re-expanded from its template, reference point and matrix matches the
  IfcOpenShell geometry engine's own world coordinates to 7.28e-12 m.
- **Properties:** of the 48 property definitions on the converted
  elements, 16 become attributes (lengths converted to metres); the rest are listed
  in `config/facade_bim.toml` by reason (13 duplicates,
  6 encoded in the geometry,
  2 identical on every element,
  11 fabrication and logistics detail), and the
  converter fails on any property that is neither mapped nor listed. Reading the written file back,
  0 of 12,960 mapped values
  differ from the IFC.
- **Not carried over:** parts are merged into the templates, and CityJSON core has no place for the rest:

| IFC content | count |
|---|---|
| IfcBuildingElementPart objects (merged into the templates; their 8-9 properties each are lost) | 7464 |
| IfcMaterial (no material in the converted geometry) | 7 |
| IfcStyledItem (colours) | 72 |
| IfcTask (4D schedule; install_date is kept per panel) | 950 |
| IfcCurtainWall objects (kept only as the curtain_wall attribute) | 36 |

- **Georeferencing:** the file has no `IfcMapConversion` and its `IfcSite` has no placement, so the converter uses
  the explicit placement in config/facade_bim.toml, with the same parameters as an `IfcMapConversion` (a file that has one uses
  it). The point is 4,320 m from the nearest of the
  55 URA planning areas, i.e. at sea, and
  11,838 m from Bishan.
- **Validation:** CityJSON v2.0.2 JSON Schema valid, cjval valid.

### Metadata, lineage, licences and lifecycle

`python -m lod1.governance` writes, from committed files only:

- `outputs/metadata/bishan_lod1.metadata.json`: the core elements of ISO 19115-1:2014 (core metadata elements, JSON encoding of this repository): title, abstract,
  dates, topic, extent (WGS84 bounding box and the two snapshot dates), reference system
  EPSG:3414, resolution, formats, licence and lineage statement, and data-quality results
  named after the ISO data-quality elements (completeness, logical consistency, thematic accuracy; positional accuracy is stated as not
  assessed).
- `outputs/metadata/lineage.json`: 7 sources (URL, retrieval time, SHA-256), 9
  process steps and 20 outputs, each with its SHA-256 and the licence it inherits: every output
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
| `outputs/bishan_lod1.city.json` | CityJSON 2.0, SVY21 (EPSG:3414), LOD1 `Solid`s with `GroundSurface` / `RoofSurface` / `WallSurface` semantics; 54,276 shared vertices |
| `outputs/bishan_lod1.glb` | glTF 2.0 binary for quick viewing, coloured by `height_source` (107,956 triangles) |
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
2.0% of candidate buildings quarantined, any output invariant failing, ambiguous HDB
keys, or a schema error.

## Method

**Inputs.** `lod1.fetch` downloads the URA Master Plan 2019 planning-area boundary, HDB Property Information and
HDB Existing Building from data.gov.sg, and every `building=*` way and multipolygon relation in the area's bounding
box from the Overpass API, once live and once as an attic query at 2025-11-06T00:00:00Z. `lod1.prepare` cuts
them down to the area and writes the compact inputs in `data/derived/`.

**Footprints and QA.** Ways and multipolygon relations are assembled into polygons (split outer rings are joined
end to end, holes assigned to their outer ring). A building belongs to the area when a point inside its footprint
lies inside the URA boundary. Buildings tagged `no`, `roof`, `bridge`, `construction`, `proposed`, `demolished`, `ruins` are left
out: roofs and link bridges are open or elevated, so a ground-to-top extrusion would misrepresent them, and the
rest are not standing buildings. Footprints are reprojected with pyproj from WGS84 to SVY21 (EPSG:3414), snapped
to the 0.001 m CityJSON grid, then checked: closed rings, minimum
2.0 m², GEOS validity (self-intersections), duplicate ids, identical footprints,
overlaps (≥ 1.0 m² and ≥ 5.0% of the smaller footprint),
unrecognised building values, and ring orientation.

**HDB join.** Street names are normalised on both sides (upper case, punctuation removed, HDB abbreviations such
as `ST`, `AVE`, `DR`, `JLN`, `UPP` expanded; a leading `ST` means *Saint*), block numbers lose leading zeros. The second pass
assigns each still-unjoined OSM footprint to the official HDB footprint it overlaps most (at least
50% of the smaller area) and accepts a block when those OSM footprints cover it with
IoU ≥ 0.5. Block numbers must be unique within the town and among the official
footprints in the area; the run aborts otherwise.

**Heights.** Priority: a plausible OSM `height` (above zero and at most 250.0 m), HDB
`max_floor_lvl` × 3.0 m, OSM `building:levels` × 3.0 m, and
finally 6.0 m with a flag. 3.0 m per storey is a common
convention in OSM 3D renderers, not an HDB specification. Explicit heights outside
2.0–6.0 m per storey and OSM/HDB level counts
more than one storey apart are flagged.

**Model.** Each footprint is extruded from a flat ground plane to its height into one closed `Solid`: a ground surface (exterior
ring reversed, so the normal points down), a roof surface and one wall quad per edge, holes included, with vertices
shared through a single integer vertex list. The written CityJSON is then checked as a whole: every shell is
manifold and consistently oriented (each directed edge appears once and its reverse once), the signed volume is
positive, ground normals point down and roof normals up, the volume equals footprint area × height within a
relative 0.001 (largest error seen: 1.27e-12), and
SVY21 → WGS84 → SVY21 returns every vertex within 0.001 m (largest:
2.12e-09 m). Schema validation uses the official CityJSON v2.0.2 JSON Schema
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

**Mutation test of the tests** (`tests/mutate.py`): 35 deliberate bugs (wrong ground orientation,
volume formula off, sliver threshold too small, height of zero accepted, OSM levels beating HDB levels, a leading
`ST` read as *Street*, a too-loose spatial join, swapped lat/lon in the inverse transform, a loose invariant
tolerance, and so on) are planted one at a time in a copy of the repository, after the unmodified suite has passed
there (153 tests; the checks that only compare committed files with each other are skipped in the
copy). Killed: **35 of 35**. Of these, 15 are in the PostGIS, IFC and
governance code (a merge that rewrites unchanged rows, deletes never applied, an edge check that ignores reverse
edges, a database that accepts a zero height, a wrong rotation order for template instances, lengths left in
millimetres, ODbL not propagated, ...); each runs that module's tests, against a real PostGIS for the database
ones: **15 of 15** killed. Details: `outputs/mutation_report.json`.

CI (GitHub Actions) installs the pinned requirements, runs the tests, re-runs the pipeline from `data/derived/` and
checks that the results match the committed ones, and runs the mutation test without the mutants that need a
database (the committed report is from a run with one). A separate Linux job runs the
database tests against a `postgis/postgis` service container (`LOD1_REQUIRE_DB` set, so they cannot pass by being
skipped); without a server the database tests are skipped.

## Limitations

- **Most heights are assumptions.** 82.1% of buildings carry the flagged default and
  the levels-based heights rest on 3.0 m per storey. The model is fit for footprint and
  coverage questions, not for anything that needs real heights (volume, massing, shadow, sky view, floor area).
- **Footprints are only as complete as OSM.** Outlines were compared with an official layer for HDB blocks only (see the
  join section). Other buildings, which are most of the model, have no such check, so missing or outdated ones are
  not counted.
- **No terrain.** Buildings stand on a flat ground plane and heights are above ground; there is no vertical datum. Roof
  structures, void decks, `building:min_level` and other vertical detail of LOD2 and above are ignored.
- **Explicit-height validation is weak**: 8 buildings, 4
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
| HDB Property Information (`d_17f5382f26140b1fdae0ba2ef6239d2f`) | Housing & Development Board, data.gov.sg | Singapore Open Data Licence v1.0 | rows for the area's town and its OSM streets |
| HDB Existing Building (`d_16b157c52ed637edd6ba1232e026258d`) | Housing & Development Board, data.gov.sg | Singapore Open Data Licence v1.0 | footprints touching the area |
| Master Plan 2019 Planning Area Boundary (No Sea) (`d_4765db0e87b9c86336792efe8a1f7a66`) | Urban Redevelopment Authority, data.gov.sg | Singapore Open Data Licence v1.0 | the area's polygon |
| Master Plan 2019 Subzone Boundary (No Sea) (`d_8594ae9ff96d0c708bc2af633048edfb`) | Urban Redevelopment Authority, data.gov.sg | Singapore Open Data Licence v1.0 | the area's subzones (PostGIS layer only) |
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
