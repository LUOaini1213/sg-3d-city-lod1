# Sources

Generated from `data/sources.json` by `python -m lod1.readme`; retrieval times are UTC.
Raw files are not committed (see `.gitignore`); `data/sources.json` records the SHA-256 of what this repository
was built from. `python -m lod1.fetch` downloads the data as published on that day, which can differ.

## HDB Existing Building

- Publisher: Housing & Development Board
- Dataset id: `d_16b157c52ed637edd6ba1232e026258d` (last updated by the publisher: 2026-06-21T10:07:14+08:00)
- URL: <https://data.gov.sg/datasets/d_16b157c52ed637edd6ba1232e026258d/view>
- Retrieved: 2026-11-06T09:20:34Z
- Raw file: `data/raw/hdb_existing_building.geojson` (57,012,074 bytes, SHA-256 `7c987511548de3a82da403cabca02702031e02ade8703a9e401417883dfeb702`)
- Licence: [Singapore Open Data Licence v1.0](https://data.gov.sg/open-data-licence). The data.gov.sg metadata API returns no per-dataset licence field; data.gov.sg datasets are published under the Singapore Open Data Licence v1.0.
- Committed derivative: `data/derived/hdb_footprints_bishan.geojson` (582,548 bytes, SHA-256 `ad4b84338be457c617e6b02ac7a119f7f1188640860ae784a6b3d24ae1ef745f`)

## HDB Property Information

- Publisher: Housing & Development Board
- Dataset id: `d_17f5382f26140b1fdae0ba2ef6239d2f` (last updated by the publisher: 2026-10-08T10:40:09+08:00)
- URL: <https://data.gov.sg/datasets/d_17f5382f26140b1fdae0ba2ef6239d2f/view>
- Retrieved: 2026-11-06T09:18:24Z
- Raw file: `data/raw/hdb_property_information.csv` (948,464 bytes, SHA-256 `d528ea2d6fc3f57ab4c8199ed15ea5eaac0109fe659e09ef91910dfe417af2eb`)
- Licence: [Singapore Open Data Licence v1.0](https://data.gov.sg/open-data-licence). The data.gov.sg metadata API returns no per-dataset licence field; data.gov.sg datasets are published under the Singapore Open Data Licence v1.0.
- Committed derivative: `data/derived/hdb_property_bishan.csv` (24,524 bytes, SHA-256 `5a13015bf41a3630359f216f46e0e17a7a7052fe025a83a4998db99960671745`)

## OpenStreetMap building footprints (Overpass API), current snapshot

- Publisher: OpenStreetMap contributors
- URL: <https://overpass-api.de/api/interpreter>
- OSM snapshot: 2026-11-06T09:18:06Z
- Retrieved: 2026-11-06T09:18:35Z
- Raw file: `data/raw/osm_buildings_current.json` (6,276,127 bytes, SHA-256 `a7c05528ec4466ff3a7f4367ff7976c8d8fa6634a4a8e98663f67d7606bd8d93`)
- Licence: [Open Database License (ODbL) v1.0](https://opendatacommons.org/licenses/odbl/1-0/). (c) OpenStreetMap contributors. Any database derived from it (including this repository's CityJSON and GLB) is shared under the ODbL.
- Overpass query:

```
[out:json][timeout:300][bbox:1.339996,103.816537,1.369994,103.862437];
(
  way["building"];
  relation["building"]["type"="multipolygon"];
);
out meta geom;
```
- Committed derivative: `data/derived/bishan_osm_current.json` (1,564,212 bytes, SHA-256 `0d5135476d21f13d78b30139f9309452bb566afad02cd4ce715f02dab860601b`)

## OpenStreetMap building footprints (Overpass API), previous snapshot

- Publisher: OpenStreetMap contributors
- URL: <https://overpass-api.de/api/interpreter>
- OSM snapshot: 2025-11-06T00:00:00Z
- Retrieved: 2026-11-06T09:21:07Z
- Raw file: `data/raw/osm_buildings_previous.json` (6,081,891 bytes, SHA-256 `72082c810e6fc4544f31a7f48db62c654c45be8bc02f2c26c6c4b1d958b51809`)
- Licence: [Open Database License (ODbL) v1.0](https://opendatacommons.org/licenses/odbl/1-0/). (c) OpenStreetMap contributors. Any database derived from it (including this repository's CityJSON and GLB) is shared under the ODbL.
- Overpass query:

```
[out:json][timeout:300][bbox:1.339996,103.816537,1.369994,103.862437][date:"2025-11-06T00:00:00Z"];
(
  way["building"];
  relation["building"]["type"="multipolygon"];
);
out meta geom;
```
- Committed derivative: `data/derived/bishan_osm_previous.json` (1,522,296 bytes, SHA-256 `d5e8f97b3ab6db47bc29d73a0668814ffae8a3ce7081b66473af9f2aa3e45afb`)

## Master Plan 2019 Planning Area Boundary (No Sea)

- Publisher: Urban Redevelopment Authority
- Dataset id: `d_4765db0e87b9c86336792efe8a1f7a66` (last updated by the publisher: 2025-12-05T10:07:55+08:00)
- URL: <https://data.gov.sg/datasets/d_4765db0e87b9c86336792efe8a1f7a66/view>
- Retrieved: 2026-11-06T09:18:23Z
- Raw file: `data/raw/mp2019_planning_area.geojson` (2,092,229 bytes, SHA-256 `f23856251b467089f788d0fff72ef5a38e753f21aa69b4352401d7ed50d380cc`)
- Licence: [Singapore Open Data Licence v1.0](https://data.gov.sg/open-data-licence). The data.gov.sg metadata API returns no per-dataset licence field; data.gov.sg datasets are published under the Singapore Open Data Licence v1.0.
- Committed derivative: `data/derived/bishan_boundary.geojson` (14,935 bytes, SHA-256 `3662914503039af3b69e58a5ba0475fa582677008600d88bc244787c3bc17e86`)

## Master Plan 2019 Subzone Boundary (No Sea)

- Publisher: Urban Redevelopment Authority
- Dataset id: `d_8594ae9ff96d0c708bc2af633048edfb` (last updated by the publisher: 2025-12-03T10:07:59+08:00)
- URL: <https://data.gov.sg/datasets/d_8594ae9ff96d0c708bc2af633048edfb/view>
- Retrieved: 2026-11-08T19:12:56Z
- Raw file: `data/raw/mp2019_subzone.geojson` (3,180,569 bytes, SHA-256 `77e30aa02b1784b649d9b6f23e3b2ebb825af787de554f3a3fb76bbee3013c42`)
- Licence: [Singapore Open Data Licence v1.0](https://data.gov.sg/open-data-licence). The data.gov.sg metadata API returns no per-dataset licence field; data.gov.sg datasets are published under the Singapore Open Data Licence v1.0.
- Committed derivative: `data/derived/bishan_subzones.geojson` (18,519 bytes, SHA-256 `f21b136454cffbad9199ac741062e5e511a66e0815519afe37a6754cc5ecc7c8`)

## CityJSON schema

- `schemas/cityjson-2.0.2/cityjson.min.schema.json`, from <https://github.com/cityjson/specs/blob/2.0.2/schemas/cityjson.min.schema.json> (tag 2.0.2 of github.com/cityjson/specs, CC0-1.0).

## Fictional building for the BIM to GIS test (IFC4)

- `model/facade_bim.ifc` of <https://github.com/LUOaini1213/facade-bim> at commit `fac01b7f1cc2ca9103e49ead88a843be2806f234` (the author's own repository, MIT, Copyright (c) 2026 Wenjie Luo).
- Fetched by `python -m lod1.ifc2cityjson fetch` into `data/raw/bim/facade_bim.ifc` (git-ignored), SHA-256 `acb5cfb093079efb530d57c126164067ddb90b0b9d054752902b4e808ef4aaa7`. Not committed; only the converted CityJSON is.

## Reference documents

- CityJSON 2.0.1 specification, <https://www.cityjson.org/specs/2.0.1/>: section *Building* (a `BuildingConstructiveElement` or `BuildingStorey` must have a `parents` member, and its parent can be a `Building`, `BuildingPart` or `BuildingRoom`) and section *Geometry templates* (`templates`, `vertices-templates`, one reference vertex, a 4x4 `transformationMatrix` in row order).
- <https://www.cityjson.org/dev/geom-templates/>: the formula for world coordinates is only an image there. The converter puts the translation in the reference point and only rotation in the matrix, so the two common readings (with or without the matrix translation) give the same coordinates.
- Station building for query q2: Overpass API, 2026-11-09, `nwr[railway=station]` in the area's bounding box; result recorded in the header of `sql/queries/q2_buildings_near_station.sql`.
- ISO 19115-1:2014 (metadata), ISO 19157-1 (data quality) and W3C PROV-DM: element names only, as used in `outputs/metadata/`. The ISO texts themselves were not consulted (they are not freely available).
