# Data dictionary

Generated from `config/data_dictionary.toml` by `python -m lod1.governance`.

| attribute | columns | type | unit | required | allowed | source | description |
|---|---|---|---|---|---|---|---|
| `osm_id` | `building.building_id`<br>`building_solid.building_id`<br>`building_hdb_join.building_id`<br>`building_qa_flag.building_id` | string |  | yes | ^(way\|relation)/[1-9][0-9]*$ | OpenStreetMap element type and id | OSM element the footprint comes from, as type/id; primary key of the building table |
| `osm_version` | `building.osm_version` | integer |  | yes | 1 ..  | OpenStreetMap element version | Version of the OSM element in the snapshot |
| `osm_building` | `building.osm_building` | string |  | yes |  | OpenStreetMap tag building=* | OSM building type as tagged (yes, house, residential, school, ...); values outside the OSM wiki list are flagged |
| `height_m` | `building.height_m` | number | m | yes | 0.001 .. 250.0 | lod1.heights (priority rule over OSM height, HDB storeys, OSM levels, default) | Height of the LOD1 solid above the flat ground plane |
| `height_source` | `building.height_source`<br>`height_source.code` | string |  | yes | osm_height, hdb_levels, osm_levels, default | lod1.heights | Which rule produced height_m; default means no height information and a flagged 6 m assumption |
| `footprint_area_m2` | `building.footprint_area_m2` | number | m2 | yes | 2.0 ..  | lod1.buildings (area of the SVY21 footprint on the 1 mm grid) | Plan area of the footprint, holes excluded |
| `storeysAboveGround` | `building.storeys_above_ground` | number | storeys | no | 0.5 ..  | HDB max_floor_lvl or OSM building:levels, whichever produced the height | Storey count used for a levels-based height; absent for explicit and default heights |
| `osm_addr_housenumber` | `building.addr_housenumber` | string |  | no |  | OpenStreetMap tag addr:housenumber | House or block number as tagged in OSM |
| `osm_addr_street` | `building.addr_street` | string |  | no |  | OpenStreetMap tag addr:street | Street name as tagged in OSM (not normalised) |
| `osm_name` | `building.name` | string |  | no |  | OpenStreetMap tag name | Building name as tagged in OSM |
| `osm_building_levels` | `building.osm_building_levels` | string |  | no |  | OpenStreetMap tag building:levels | Raw tag value, kept as text because OSM does not enforce a number |
| `osm_height` | `building.osm_height` | string |  | no |  | OpenStreetMap tag height | Raw tag value, kept as text; zero and implausible values are rejected by the height rule |
| `hdb_blk_no` | `building_hdb_join.blk_no`<br>`hdb_block.blk_no`<br>`hdb_block_unmatched.blk_no` | string |  | no | ^[0-9]+[A-Z]?$ | HDB Property Information blk_no | HDB block number of the joined block |
| `hdb_street` | `building_hdb_join.street`<br>`hdb_block.street`<br>`hdb_block_unmatched.street` | string |  | no |  | HDB Property Information street | HDB street name of the joined block, in HDB's abbreviated form |
| `hdb_max_floor_lvl` | `hdb_block.max_floor_lvl` | integer | storeys | no | 1 ..  | HDB Property Information max_floor_lvl | Highest floor level of the joined HDB block |
| `hdb_join` | `building_hdb_join.join_method` | string |  | no | address, spatial | lod1.join | How the HDB block was joined: normalised address, or the spatial fallback through HDB footprints |
| `yearOfConstruction` | `building.year_of_construction`<br>`hdb_block.year_completed` | integer | year | no | 1900 .. 2100 | HDB Property Information year_completed | Completion year of the joined HDB block; absent for buildings without an HDB join |
| `qa_flags` | `building_qa_flag.flag` | string[] |  | no | default_height, height_levels_outlier, levels_disagree, near_duplicate, overlap, unrecognised_building_value | lod1.buildings and lod1.heights | Footprint and height warnings on the building; HDB join warnings are in the QA report and the qa_finding table |
|  | `building.cityobject_id` | string |  | yes |  | lod1.cityjson | Key of the Building in the CityJSON file (osm-way-<id> / osm-relation-<id>) |
|  | `building.osm_type` | string |  | yes | way, relation | OpenStreetMap element type | OSM element type |
|  | `building.osm_id` | integer |  | yes | 1 ..  | OpenStreetMap element id | Numeric OSM id; unique together with osm_type |
|  | `building.footprint` | geometry(MultiPolygon, 3414) | m | yes |  | Roof surfaces of the CityJSON solids, projected to plan | Footprint in SVY21; must be valid (checked by a constraint) |
|  | `building.anchor` | geometry(Point, 3414) | m | yes |  | Generated column: ST_PointOnSurface(footprint) | Point inside the footprint, used to assign buildings to subzones |
|  | `building_solid.part_no` | integer |  | yes | 1 ..  | lod1.cityjson (BuildingPart order) | 1 for a single solid; 1..n for the BuildingParts of a footprint made of disjoint parts |
|  | `building_solid.solid` | geometry(PolyhedralSurfaceZ, 3414) | m | yes |  | The LOD1 Solid of the CityJSON model, surface by surface | Closed, outward-oriented LOD1 solid in SVY21 with heights above the ground plane |
|  | `hdb_block.bldg_contract_town` | string |  | yes |  | HDB Property Information bldg_contract_town | HDB town code (BH = Bishan) |
|  | `hdb_block.total_dwelling_units` | integer | units | yes | 0 ..  | HDB Property Information total_dwelling_units | Number of flats in the block |
|  | `hdb_block.residential` | boolean |  | yes |  | HDB Property Information residential (Y/N) | Block has residential use |
|  | `hdb_block.commercial` | boolean |  | yes |  | HDB Property Information commercial (Y/N) | Block has commercial use |
|  | `hdb_block_unmatched.reason` | string |  | yes | no_official_footprint_in_area, osm_footprint_joined_to_another_block, one_osm_outline_covers_several_blocks, osm_overlap_below_iou_threshold, no_osm_footprint_over_official_footprint | lod1.join | Why an HDB block of the town was not joined to an OSM footprint |
|  | `qa_finding.check_code` | string |  | yes |  | lod1.qa log | Name of the QA check that raised the finding |
|  | `qa_finding.severity` | string |  | yes | hard, warning | lod1.qa log | hard = would put a wrong object into the model; warning = kept and flagged |
|  | `qa_finding.action` | string |  | yes | quarantined, fixed, normalised, flagged | lod1.qa log | What the pipeline did about the finding |
|  | `qa_finding.object_id`<br>`change_record.object_id` | string |  | yes | ^(way\|relation)/[1-9][0-9]*$ | OpenStreetMap element type and id | OSM element concerned; not a foreign key, because quarantined and removed objects are not in the model |
|  | `qa_finding.detail` | string |  | yes |  | lod1.qa log | Human-readable detail of the finding |
|  | `change_record.from_snapshot`<br>`dataset_release.previous_snapshot` | timestamp |  | yes |  | Overpass attic query date (config/bishan.toml) | Earlier OSM snapshot of the comparison |
|  | `change_record.to_snapshot`<br>`dataset_release.osm_snapshot` | timestamp |  | yes |  | Overpass osm_base timestamp of the current snapshot | Later OSM snapshot of the comparison; the snapshot the model is built from |
|  | `change_record.change_type` | string |  | yes | added_new, added_remapped, removed_gone, removed_remapped, geometry_changed, height_changed, attributes_changed, version_only | lod1.changes | Kind of change between the snapshots; one object can have several |
|  | `dataset_release.release_id`<br>`load_audit.release_id` | string |  | yes |  | lod1.db: <area slug>-<snapshot date> | Identifier of a release of the model |
|  | `dataset_release.planning_area` | string |  | yes |  | config/bishan.toml | URA planning area the release covers |
|  | `dataset_release.hdb_last_updated` | timestamp |  | yes |  | data.gov.sg metadata of HDB Property Information | Publication time of the HDB table the release was joined to |
|  | `dataset_release.model_file` | string |  | yes |  | lod1.db | Path of the CityJSON file the release was loaded from |
|  | `dataset_release.model_sha256` | string |  | yes | ^[0-9a-f]{64}$ | SHA-256 of the CityJSON file | Content hash tying the database release to one exact model file |
|  | `height_source.priority` | integer |  | yes | 1 .. 4 | lod1.heights | Rank of the height rule (1 is tried first) |
|  | `height_source.description` | string |  | yes |  | lod1.db | What the height rule means |
|  | `planning_subzone.subzone_code` | string |  | yes | ^[A-Z]{4}[0-9]{2}$ | URA Master Plan 2019 Subzone Boundary SUBZONE_C | URA subzone code |
|  | `planning_subzone.subzone_name` | string |  | yes |  | URA Master Plan 2019 Subzone Boundary SUBZONE_N | URA subzone name |
|  | `planning_subzone.planning_area` | string |  | yes |  | URA Master Plan 2019 Subzone Boundary PLN_AREA_N | Planning area the subzone belongs to |
|  | `planning_subzone.geom` | geometry(MultiPolygon, 3414) | m | yes |  | URA subzone polygon, reprojected with pyproj | Subzone boundary in SVY21 |
|  | `planning_subzone.geom_wgs84` | geometry(MultiPolygon, 4326) | degree | yes |  | URA subzone polygon as published | Subzone boundary in WGS84, kept to cross-check pyproj against PostGIS ST_Transform |
|  | `load_audit.load_id` | integer |  | yes | 1 ..  | identity column | Sequence number of the load |
|  | `load_audit.loaded_at` | timestamp |  | yes |  | database clock | When the load committed |
|  | `load_audit.loader` | string |  | yes |  | lod1.db | Name and version of the loader |
|  | `load_audit.changes` | json |  | yes |  | lod1.db merge | Rows inserted, updated and deleted per table by this load |
