-- Relational model of the LOD1 outputs in PostgreSQL / PostGIS.
--
-- Run by `python -m lod1.db` inside one transaction, after `SET search_path TO <schema>, public`, so the same file
-- builds the production schema (`lod1`) and the throw-away schemas the tests use. Every statement is idempotent
-- (IF NOT EXISTS / guarded DO blocks): re-running the file on a loaded schema changes nothing.
--
-- Coordinates: SVY21 / EPSG:3414, metres. Heights: metres above a flat ground plane (no vertical datum), exactly as
-- in the CityJSON model. The constraints mirror config/bishan.toml; tests/test_db_rows.py fails if they drift apart.
-- Column meanings, units and sources: docs/data_dictionary.md (also written into the catalogue as COMMENTs).

CREATE TABLE IF NOT EXISTS dataset_release (
    release_id        text PRIMARY KEY,
    planning_area     text NOT NULL,
    osm_snapshot      timestamptz NOT NULL,
    previous_snapshot timestamptz NOT NULL,
    hdb_last_updated  timestamptz NOT NULL,
    model_file        text NOT NULL,
    model_sha256      text NOT NULL CHECK (model_sha256 ~ '^[0-9a-f]{64}$'),
    CHECK (previous_snapshot < osm_snapshot)
);

CREATE TABLE IF NOT EXISTS height_source (
    code        text PRIMARY KEY,
    priority    smallint NOT NULL UNIQUE CHECK (priority BETWEEN 1 AND 4),
    description text NOT NULL
);

CREATE TABLE IF NOT EXISTS planning_subzone (
    subzone_code  text PRIMARY KEY CHECK (subzone_code ~ '^[A-Z]{4}[0-9]{2}$'),
    subzone_name  text NOT NULL,
    planning_area text NOT NULL,
    geom          geometry(MultiPolygon, 3414) NOT NULL CHECK (ST_IsValid(geom)),
    geom_wgs84    geometry(MultiPolygon, 4326) NOT NULL
);

CREATE TABLE IF NOT EXISTS hdb_block (
    blk_no               text NOT NULL,
    street               text NOT NULL,
    max_floor_lvl        smallint NOT NULL CHECK (max_floor_lvl > 0),
    year_completed       smallint CHECK (year_completed BETWEEN 1900 AND 2100),
    bldg_contract_town   text NOT NULL,
    total_dwelling_units integer NOT NULL CHECK (total_dwelling_units >= 0),
    residential          boolean NOT NULL,
    commercial           boolean NOT NULL,
    PRIMARY KEY (blk_no, street)
);

CREATE TABLE IF NOT EXISTS building (
    building_id          text PRIMARY KEY CHECK (building_id ~ '^(way|relation)/[1-9][0-9]*$'),
    cityobject_id        text NOT NULL UNIQUE,
    osm_type             text NOT NULL CHECK (osm_type IN ('way', 'relation')),
    osm_id               bigint NOT NULL CHECK (osm_id > 0),
    osm_version          integer CHECK (osm_version > 0),
    osm_building         text NOT NULL,
    height_m             numeric(7, 3) NOT NULL CHECK (height_m > 0 AND height_m <= 250),
    height_source        text NOT NULL REFERENCES height_source (code),
    storeys_above_ground numeric(5, 1) CHECK (storeys_above_ground > 0),
    footprint_area_m2    numeric(12, 2) NOT NULL CHECK (footprint_area_m2 >= 2),
    addr_housenumber     text,
    addr_street          text,
    name                 text,
    osm_building_levels  text,
    osm_height           text,
    year_of_construction smallint CHECK (year_of_construction BETWEEN 1900 AND 2100),
    footprint            geometry(MultiPolygon, 3414) NOT NULL CHECK (ST_IsValid(footprint)),
    -- A point guaranteed to lie inside the footprint: the same "representative point" rule the pipeline uses to
    -- decide which planning area a building belongs to. Stored and indexed, so point-in-polygon joins use an index.
    anchor               geometry(Point, 3414) GENERATED ALWAYS AS (ST_PointOnSurface(footprint)) STORED,
    UNIQUE (osm_type, osm_id),
    CHECK (building_id = osm_type || '/' || osm_id),
    CHECK (height_source <> 'default' OR storeys_above_ground IS NULL)
);

-- One row per LOD1 Solid: a Building, or each BuildingPart of a footprint made of disjoint parts.
CREATE TABLE IF NOT EXISTS building_solid (
    building_id text NOT NULL REFERENCES building (building_id) ON DELETE CASCADE,
    part_no     smallint NOT NULL CHECK (part_no >= 1),
    solid       geometry(PolyhedralSurfaceZ, 3414) NOT NULL,
    PRIMARY KEY (building_id, part_no)
);

CREATE TABLE IF NOT EXISTS building_hdb_join (
    building_id text PRIMARY KEY REFERENCES building (building_id) ON DELETE CASCADE,
    blk_no      text NOT NULL,
    street      text NOT NULL,
    join_method text NOT NULL CHECK (join_method IN ('address', 'spatial')),
    FOREIGN KEY (blk_no, street) REFERENCES hdb_block (blk_no, street)
);

CREATE TABLE IF NOT EXISTS hdb_block_unmatched (
    blk_no text NOT NULL,
    street text NOT NULL,
    reason text NOT NULL CHECK (reason IN ('no_official_footprint_in_area', 'osm_footprint_joined_to_another_block',
                                           'one_osm_outline_covers_several_blocks', 'osm_overlap_below_iou_threshold',
                                           'no_osm_footprint_over_official_footprint')),
    PRIMARY KEY (blk_no, street),
    FOREIGN KEY (blk_no, street) REFERENCES hdb_block (blk_no, street)
);

CREATE TABLE IF NOT EXISTS building_qa_flag (
    building_id text NOT NULL REFERENCES building (building_id) ON DELETE CASCADE,
    flag        text NOT NULL CHECK (flag ~ '^[a-z][a-z_]*$'),
    PRIMARY KEY (building_id, flag)
);

-- Hard errors and warnings of the QA log (notes are representation-only and are counted, not stored).
-- object_id is not a foreign key: quarantined objects are, by definition, not in the building table.
CREATE TABLE IF NOT EXISTS qa_finding (
    check_code text NOT NULL,
    severity   text NOT NULL CHECK (severity IN ('hard', 'warning')),
    action     text NOT NULL CHECK (action IN ('quarantined', 'fixed', 'normalised', 'flagged')),
    object_id  text NOT NULL,
    detail     text NOT NULL DEFAULT '',
    PRIMARY KEY (check_code, object_id, detail),
    CHECK (severity <> 'hard' OR action IN ('quarantined', 'fixed'))
);

-- Change detection between two OSM snapshots, one row per (object, kind of change).
CREATE TABLE IF NOT EXISTS change_record (
    from_snapshot timestamptz NOT NULL,
    to_snapshot   timestamptz NOT NULL,
    object_id     text NOT NULL CHECK (object_id ~ '^(way|relation)/[1-9][0-9]*$'),
    change_type   text NOT NULL CHECK (change_type IN ('added_new', 'added_remapped', 'removed_gone',
                                                       'removed_remapped', 'geometry_changed', 'height_changed',
                                                       'attributes_changed', 'version_only')),
    PRIMARY KEY (from_snapshot, to_snapshot, object_id, change_type),
    CHECK (from_snapshot < to_snapshot)
);

-- Append-only audit trail: one row per load, with what the merge inserted, updated and deleted per table.
CREATE TABLE IF NOT EXISTS load_audit (
    load_id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    release_id     text NOT NULL REFERENCES dataset_release (release_id),
    loaded_at      timestamptz NOT NULL DEFAULT now(),
    loader         text NOT NULL,
    changes        jsonb NOT NULL
);

-- Indexes: spatial (GiST) for the geometry columns that queries filter on, B-tree for the attribute filters and
-- the foreign keys that are not already the leading column of a primary key.
CREATE INDEX IF NOT EXISTS building_footprint_gix ON building USING gist (footprint);
CREATE INDEX IF NOT EXISTS building_anchor_gix ON building USING gist (anchor);
CREATE INDEX IF NOT EXISTS building_height_source_idx ON building (height_source);
CREATE INDEX IF NOT EXISTS building_height_idx ON building (height_m);
CREATE INDEX IF NOT EXISTS building_solid_gix_nd ON building_solid USING gist (solid gist_geometry_ops_nd);
CREATE INDEX IF NOT EXISTS planning_subzone_geom_gix ON planning_subzone USING gist (geom);
CREATE INDEX IF NOT EXISTS building_hdb_join_block_idx ON building_hdb_join (blk_no, street);
CREATE INDEX IF NOT EXISTS qa_finding_object_idx ON qa_finding (object_id);
CREATE INDEX IF NOT EXISTS change_record_type_idx ON change_record (change_type);
CREATE INDEX IF NOT EXISTS change_record_object_idx ON change_record (object_id);

-- Least privilege: consumers (analysts, the read-only API) get SELECT and nothing else. The role is cluster-wide;
-- the grants are per schema.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lod1_reader') THEN
        CREATE ROLE lod1_reader NOLOGIN;
    END IF;
    EXECUTE format('GRANT USAGE ON SCHEMA %I TO lod1_reader', current_schema());
    EXECUTE format('GRANT SELECT ON ALL TABLES IN SCHEMA %I TO lod1_reader', current_schema());
END
$$;
