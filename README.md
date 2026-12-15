# juSAR

**juSAR** is Juuri for SAR and SAtellite data: a SAR-only knowledge layer on top of [Juuri](https://pypi.org/project/juuri/). It turns SAR metadata, mission documents and research text into a typed, provenance-tracked knowledge graph. It does not process pixels.

```
pip install juSAR
pip install "juSAR[rdf]"     # also load OWL/Turtle ontologies and SHACL shapes
```

Requires Python 3.9+ and `juuri>=0.5.0,<0.6`. The core install pulls in nothing else.

## Status

v0.2.0 is early and the API may change. It ships SAR ontology release `v2`; the code here, not yet released, is on `v3`. Upgrading a 0.1.0 store is covered under [Ontology releases](#ontology-releases), and every change is listed in `CHANGELOG.md`. Implemented so far:

| Part | What you get |
|---|---|
| SAR ontology | `jusar.SAR`, a Juuri module named `sar` that requires `core` |
| Classes | Mission, Platform, Sensor, ImagingMode, Acquisition, Product, ProductType, FrequencyBand, Polarization, Orbit, Track, Frame, Footprint, AreaOfInterest, GroundTarget, ProcessingStep, Algorithm, Organization, Publication |
| Vocabularies | Bands (`XBand`, `CBand`, `SBand`, `LBand`, `PBand`), polarizations (HH, HV, VH, VV), modes (Stripmap, ScanSAR, Spotlight, SlidingSpotlight, IW, EW, SM, WV), product types (RAW, SLC, GRD, Interferogram, Coherence, Displacement, and vendor types GEC, GTC, GEO, SICD, SIDD, CPHD, RSLC, GSLC, GCOV), orbit states (Ascending, Descending, Geostationary, Crossing), event kinds (Flood, OilSpill, Subsidence, ShipDetection) |
| Relations | `CARRIES`, `ACQUIRED_BY`, `IN_MODE`, `HAS_POLARIZATION`, `ON_TRACK`, `COVERS`, `DERIVED_FROM`, `PROCESSED_WITH`, `OBSERVES`, `DETECTED`, `PART_OF`, `OPERATED_BY`, `DESCRIBED_IN`, `IN_BAND`, `HAS_PRODUCT_TYPE`, `HAS_ORBIT_STATE`, `ACQUIRED_AT`, `STARTS_AT`, `ENDS_AT`, `HAS_GEOMETRY`, `ON_ORBIT` |
| Rules | `PART_OF` and `DERIVED_FROM` are transitive. `ACQUIRED_BY` and `IN_MODE` are functional, and `IN_MODE` allows at most one per acquisition |
| InSAR check | `is_insar_pair()` and `insar_pair_problems()` check that two acquisitions share track and mode |
| Standards mapping | Ontology terms mapped to STAC `sar:` / `sat:` / `product:` / `instrument:` fields and CEOS CARD4L NRB v5.5 items |
| Ontology releases | `sar_schema()` versions the store by ontology release, `upgrade()` runs each release's migrate step, and `stale_scenes()` lists the scenes to re-ingest |
| STAC ingest | `ingest_stac()` reads STAC Items (dict, file or folder) into the graph with no LLM call |
| SAFE ingest | `ingest_safe()` reads Sentinel-1 SAFE products (folder, manifest or zip) from `manifest.safe` and the annotation XML, with no LLM call |
| Commercial and new missions | Capella, ICEYE and Umbra STAC Items through `ingest_stac()`; NISAR granule metadata (NASA CMR UMM-G) through `ingest_nisar()` |
| Footprints and AOIs | `aoi()` reads WGS84 polygons from GeoJSON or WKT; `add_aoi()` stores an area of interest; `footprint_of()` and `geometry_of()` read polygons back |
| Spatial filters | `intersects`, `within` and `contains` on any entity or query result, and a `SpatialIndex` (R-tree) for finding scenes in an area |
| Time windows | Acquisition start and stop as UTC datetimes; `overlaps` and `within` window filters exact to the second, and a `TimeIndex` |
| Numeric parameters | Incidence angle, frequency, wavelength, resolution, pixel spacing, looks, NESZ and baselines with units; `range_filter()` |
| Coverage | `coverage()` finds the acquisitions over an AOI in a time window, filtered by mode, band, polarization and orbit direction |
| InSAR pairs | `insar_pairs()` finds pair candidates over an AOI: same track and mode, overlapping footprints, within a temporal and perpendicular baseline |
| Lineage and impact | `lineage()` walks a product back to its sources and `impact()` forward to every product made from it, over `DERIVED_FROM`, with cited chains |
| Revisit | `revisit()` gives the visits over an AOI per track and overall, with the gaps between them and their statistics |
| Event chains | `event_chains()` lists events (flood, oil spill, subsidence, ship) with the products that detected them, in time order |
| `query()` and `ask()` | Every SAR operation as query JSON, filters on Juuri's own queries, and `ask()` so an LLM can pick any of them |
| Cited context | `context()` gives Juuri's retrieved facts as prompt text, citing each scene by ID and UTC acquisition time |
| Grounding checks | `verify()` adds SAR rules to Juuri's check, so a claim the store's metadata contradicts is flagged with cited evidence |
| Conflicts | `conflicts()` finds contradicting specs across sources, such as two incidence ranges for one mode, without Juuri's false alarms for equal values written differently |
| Reasoner plugins | A `Reasoner` subclass returns new facts from the store and ontology; `reason()` adds them as Juuri inferred facts under their own provenance tag, all or nothing, so `explain()` shows how each was reached and `inferred=False` leaves them out. Installed packages add reasoners by entry point |
| Benchmark | `jusar.bench`: 110 gold questions over real Capella, ICEYE, Umbra, NISAR and Sentinel-1 metadata, scored with Juuri's `evaluate()`; `python -m jusar.bench` |
| Reader interface | A new metadata format is one `Reader` subclass. `SceneBuilder` gives every reader the same scene shape |
| Text extraction | `ingest_text()` extracts facts from papers, mission handbooks and event reports with an LLM and SAR-tuned prompts, checked against the SAR ontology |
| Turtle and GeoSPARQL export | `to_turtle()` exports the ontology as OWL and the facts with provenance, with every polygon as a GeoSPARQL WKT literal; `ontology_to_turtle()` exports the ontology alone |
| EO ontology import | `load_turtle()` and `load_shacl()` layer existing OWL/Turtle ontologies and SHACL shapes on top of `sar` |

Not built yet:

- GeoJSON export of query results (FR-G2).

See `juSAR-library-requirements.md` for the plan.

## Quick start

```python
import juuri as jr
import jusar as js

kg = jr.TripleStore(schema=js.sar_schema())   # CORE + SAR, schema version "sar-v3"

kg.add("A1", "ON_TRACK", "T124", subject_type="Acquisition", object_type="Track")
kg.add("A1", "IN_MODE", "IW", object_type="IW")
kg.add("A2", "ON_TRACK", "T124", subject_type="Acquisition", object_type="Track")
kg.add("A2", "IN_MODE", "IW", object_type="IW")

js.is_insar_pair(kg, "A1", "A2")          # True
js.insar_pair_problems(kg, "A1", "A2")    # []
```

`insar_pair_problems()` returns the reasons a pair is not valid, including a missing track or mode. It never assumes a value.

## STAC ingest

`ingest_stac()` reads STAC Items with the `sar` and `sat` extensions. Pass an Item or ItemCollection dict, a JSON file, a folder (every `*.json` under it, in sorted order), or a list of these. Catalog and collection files in a folder are skipped and listed in `ignored`. No LLM is called.

```python
kg = jr.TripleStore(schema=js.sar_schema())
report = js.ingest_stac(kg, "catalog/")
report.items      # IDs of the Items ingested
```

Each Item becomes three entities, plus its platform:

| Entity | Class | Facts |
|---|---|---|
| `<id>` | Product | `HAS_PRODUCT_TYPE`, `DERIVED_FROM <id>#acquisition` |
| `<id>#acquisition` | Acquisition | `IN_MODE`, `IN_BAND`, `HAS_POLARIZATION`, `HAS_ORBIT_STATE`, `ON_TRACK`, `ON_ORBIT`, `ACQUIRED_BY`, `ACQUIRED_AT`, `STARTS_AT`, `ENDS_AT`, `COVERS` |
| `<id>#footprint` | Footprint | `HAS_GEOMETRY` |

The platform also gets `PART_OF <constellation>`, typed Mission. Absolute orbits are named `<platform>/orbit/<sat:absolute_orbit>`.

How values are stored:

- Times are converted to UTC to the second or finer, e.g. `2026-03-14T00:12:45+01:00` becomes the `Instant` entity `2026-03-13T23:12:45Z`. A time without an offset is rejected.
- Footprints must be GeoJSON Polygon or MultiPolygon in WGS84. The geometry is stored as canonical GeoJSON text, as a `Geometry` entity.
- Juuri has no typed literals yet, so times and geometries are entity names for now.
- Tracks are named `<constellation or platform>/track/<sat:relative_orbit>`, e.g. `sentinel-1/track/33`. Sentinel-1A and 1B scenes on one relative orbit therefore share a track.
- `instrument:modes` and `product:type` are read alongside the deprecated `sar:instrument_mode` and `sar:product_type`. If they disagree, the Item is rejected.

Re-ingesting an Item replaces only that Item's facts; see [Re-ingest](#re-ingest). Provenance is described under [Provenance](#provenance).

An unknown value, such as band `Ku` or product type `RTC`, raises `StacError` with the file and Item ID, and nothing is added. Pass `on_error="skip"` to ingest the valid Items and list the rest in `report.skipped`.

First ingest runs at about 5,600 Items per second for a few thousand scenes. It slows down for large archives from one platform, and re-ingesting Items already in the store is much slower; see [Re-ingest](#re-ingest).

## SAFE ingest

`ingest_safe()` reads Sentinel-1 SAFE products. It accepts a `.SAFE` folder, its `manifest.safe`, a zip holding one `.SAFE` folder, a folder of these, or a list. No LLM is called.

```python
report = js.ingest_safe(kg, "S1A_IW_GRDH_1SDV_..._9F3C.SAFE")
report.products   # product IDs: the .SAFE folder names without ".SAFE"
```

| Value | Read from |
|---|---|
| Mission and platform | `safe:platform` familyName and number, e.g. `sentinel-1` and `sentinel-1b` |
| Mode | `s1sarl1:mode` |
| Polarizations | `s1sarl1:transmitterReceiverPolarisation` |
| Product type | `s1sarl1:productType` |
| Orbit, track, pass | `safe:orbitNumber`, `safe:relativeOrbitNumber`, `s1:pass` |
| Start and stop time | `safe:acquisitionPeriod` |
| Footprint | `safe:footPrint` `gml:coordinates` (lat,lon pairs), stored as GeoJSON |
| Band | `radarFrequency` in each product annotation, e.g. 5.405 GHz is C-band |

A product produces the same entities and facts as a STAC Item of that product, apart from `ACQUIRED_AT`, which SAFE does not have. Both use the product ID as their source, so re-ingesting a scene from either reader replaces its earlier facts.

- **Annotation checks:** every product annotation the manifest lists is read. Its `adsHeader` mission, product type, mode, polarisation and pass must agree with the manifest, or the product is rejected.
- **Manifest only:** if you only have `manifest.safe`, pass `annotations=False`. You get no band fact.
- **Times:** SAFE times have no offset. The Sentinel-1 product specification defines them as UTC, so juSAR reads them as UTC.
- **Errors:** as with STAC, an invalid product raises `SafeError` before anything is added, unless you pass `on_error="skip"`.
- **Scope:** only Sentinel-1 is supported. Other SAFE families raise `SafeError`.

## Re-ingest

Both readers use the Item or product ID as the Juuri source. Re-ingesting a scene, from either reader, removes that scene's earlier facts with Juuri's `remove_source()` and then adds the new ones. Pass `replace=False` to keep both versions.

- **Only that scene changes.** Facts from other scenes, other sources (such as an LLM-extracted report) or no source stay. A fact that another source also states loses only this scene's evidence.
- **Old entities go.** An entity that only the old version of the scene used, such as a mode that changed, is removed with its type.
- **Checked before anything changes.** Every new fact is first checked against the store as it will be after the removal, including entity types. Examples of failures are a name used as a platform in one scene and as a mission in another, or an invalid Item. In those cases the store is left unchanged and `StacError` / `SafeError` is raised, or the scene is skipped with `on_error="skip"`.
- **Not a conflict check.** Functional rules such as one mode per acquisition are not enforced on add. If another source still states the old mode, both modes remain, and `js.conflicts()` reports them.

Speed: Juuri checks a new provenance record against every record already on the fact, one by one. Facts every scene from one platform states, such as `sentinel-1a PART_OF sentinel-1`, gain one record per scene, so both ingest and re-ingest slow down as an archive grows:

- **First ingest:** 10,000 scenes from one platform take about 5 s, against 0.17 s for scenes that share no fact.
- **Re-ingest:** Juuri's `remove_source()` also rebuilds the whole store once per re-ingested scene. That takes about 0.26 s per scene on a 2,000-scene store.

Both need fixes in Juuri; the record lookup is proposed in `juuri-proposals.md`.

## Footprints and areas of interest

Footprints and areas of interest (AOIs) are WGS84 polygons. `js.aoi()` reads one from GeoJSON or WKT:

```python
aoi = js.aoi("toronto.geojson")      # also .json and .wkt files, GeoJSON dicts or text, WKT text
aoi = js.aoi("POLYGON ((-79.6 43.6, -79.2 43.6, -79.2 43.85, -79.6 43.85, -79.6 43.6))")
aoi.bbox                              # (-79.6, 43.6, -79.2, 43.85)
aoi.to_wkt(), aoi.to_geojson()

js.add_aoi(kg, "toronto", aoi)        # toronto (AreaOfInterest) HAS_GEOMETRY the polygon
js.geometry_of(kg, "toronto")         # the Area back
js.footprint_of(kg, "S1A_..._9F3C#acquisition")   # a scene's footprint, through COVERS
js.footprints(kg)                     # every (acquisition, Area)
```

- **Accepted input:** GeoJSON `Polygon` and `MultiPolygon` geometries, a `Feature` holding one, or a `FeatureCollection`, whose polygons are combined into one MultiPolygon. WKT `POLYGON` and `MULTIPOLYGON`, with an optional `SRID=4326;` prefix.
- **Storage:** a polygon is stored as a `Geometry` entity named by its canonical GeoJSON text. The same polygon gives the same entity whether it came as GeoJSON or WKT, with integer or decimal coordinates. Readers' footprints go through the same code, so an AOI drawn on a scene's footprint is the same entity.
- **Checks:**
  - each ring is closed, has at least 4 positions and 3 distinct ones, and encloses an area;
  - each coordinate is a finite longitude in [-180, 180] and latitude in [-90, 90];
  - anything else raises `GeometryError`.
- **Heights** (a third coordinate) are dropped, because footprints are 2D.
- **Not checked yet:** self-intersecting rings, and polygons that cross the antimeridian. Split those at 180°, as RFC 7946 asks.
- **Replacing an AOI:** `add_aoi()` with a name already stored replaces that AOI's polygon. Its provenance source is `aoi:<name>` unless you pass `source=`.

## Spatial filters

Three predicates compare a geometry with an area, boundary included:

| Op | True when |
|---|---|
| `intersects` | they share at least one point |
| `within` | every point of the entity's geometry is in the area |
| `contains` | every point of the area is in the entity's geometry |

```python
index = js.SpatialIndex(kg)                          # R-tree over every footprint and AOI
index.acquisitions(aoi, "intersects")                # acquisitions whose footprint meets the AOI
index.search(aoi, "within")                          # footprints and AOIs inside it

# Filter the result of any query: a list of entities, query rows, or a QueryResult
result = kg.query({"op": "match", "patterns": [{"subject": "?scene", "predicate": "IN_MODE", "object": "IW"}]})
js.spatial_filter(kg, result, aoi, "intersects", var="?scene")
js.spatial_query(kg, spec, aoi, "within", var="?scene")   # run and filter in one call

js.intersects(a, b), js.within(a, b), js.contains(a, b)    # on Areas, GeoJSON or WKT
```

- **Which geometry:** the entity's own `HAS_GEOMETRY` (a footprint or an AOI); else the footprints it `COVERS` (an acquisition); else the footprints of what it is `DERIVED_FROM` (a product, or an interferogram made from two scenes). Several footprints count as one MultiPolygon. Entities with no geometry are dropped by a filter.
- **Snapshot:** the index is a snapshot of the store. Call `index.rebuild()` after ingesting.
- **Contradicting geometry:** a footprint with two different geometries is left out of the index and listed in `index.skipped`.
- **Speed:** with 100,000 acquisitions, building the index takes about 1.1 s. Then a city-sized AOI query takes under 1 ms, and a 30°×20° area takes about 25 ms.
- **Query limit:** a query's own `limit` applies before `spatial_query()` filters, so raise it when the area is selective. Putting spatial ops inside `query()` and `ask()` is FR-D6.
- **Geometry model:** planar in longitude/latitude degrees, like GeoJSON. Holes and MultiPolygons are handled.
- **Checked against shapely:** 4,632 results on random concave polygons with holes and MultiPolygons, and 23,004 on polygons that share edges with decimal coordinates, match shapely's `intersects`, `covers` and `covered_by`. A computed edge midpoint counts as on an edge within 1e-9 of the edge length, about 0.1 mm on a 100 km edge, to absorb rounding.
- **Antimeridian:** polygons that cross it are not handled.

## Time windows

Every reader stores acquisition times in UTC, as `STARTS_AT`, `ENDS_AT` and (STAC) `ACQUIRED_AT`. `times_of()` reads them back as datetimes:

```python
(span,) = js.times_of(kg, "S1A_..._9F3C#acquisition")
span.start, span.end          # aware UTC datetimes
span.start_text               # '2026-03-01T23:12:33.12Z', exactly as stored
span.seconds                  # Decimal('25.00'), exact

js.time_filter(kg, scenes, "2026-01-01", "2026-06-30")                    # overlaps (default)
js.time_filter(kg, result, "2026-03-01T23:12:00Z", "2026-03-01T23:13:00Z", "within", var="?scene")
js.time_query(kg, spec, start="2026-03-10", var="?scene")                 # run and filter, open end

index = js.TimeIndex(kg)
index.acquisitions("2026-03-01", "2026-03-31")
```

- **Spans:** an acquisition's span runs from `STARTS_AT` (else `ACQUIRED_AT`) to `ENDS_AT` (else `ACQUIRED_AT`). A STAC Item with only `datetime` has a span of zero length. A product takes the spans of the acquisitions it is `DERIVED_FROM`.
- **Ops:**
  - `overlaps`: some part of the span is in the window.
  - `within`: the whole span is in the window.
  - An interferogram made from two scenes overlaps if either scene does, and is within if both are.
- **Window bounds:** RFC 3339 times with an offset, aware `datetime`s, or dates. Bounds are inclusive. A date is its whole UTC day, so `end="2026-06-30"` includes all of 30 June. Either bound may be left out. A time without an offset raises `TimeError`, since it cannot be placed in UTC.
- **Precision:** comparisons are exact to any number of fractional-second digits. `span.start` and `span.end` are Python datetimes, which stop at microseconds.
- **Contradicting times:** two different `STARTS_AT` values on one acquisition raise `TimeError` and show up in `js.conflicts()`.
- **Index:** `TimeIndex` is a snapshot. Call `rebuild()` after ingesting. An acquisition with contradicting times is left out and listed in `index.skipped`. With 100,000 acquisitions it builds in about 1.1 s, a one-day window takes 0.2 ms, and a one-month window takes about 5 ms.
- **Query limit:** as with `spatial_query()`, the query's own `limit` applies before filtering.

## Numeric parameters

Values with units are stored as `Quantity` entities in their dimension's canonical unit, so the same value always has the same name:

| Dimension | Canonical unit | Accepted units | Parameters |
|---|---|---|---|
| Angle | deg | `deg`, `degree(s)`, `°` | `INCIDENCE_ANGLE` |
| Length | m | `m`, `km`, `cm`, `mm` | `WAVELENGTH`, `RESOLUTION_RANGE`, `RESOLUTION_AZIMUTH`, `PIXEL_SPACING_RANGE`, `PIXEL_SPACING_AZIMUTH`, `PERPENDICULAR_BASELINE` |
| Frequency | Hz | `Hz`, `kHz`, `MHz`, `GHz` | `CENTER_FREQUENCY`, `BANDWIDTH` |
| Duration | s | `s`, `min`, `h`, `d`, `day(s)` | `TEMPORAL_BASELINE` |
| Decibel | dB | `dB` | `NESZ` |
| Number | none | none | `LOOKS_RANGE`, `LOOKS_AZIMUTH`, `LOOKS_EQUIVALENT_NUMBER` |

```python
js.add_value(kg, "C-SAR", "wavelength", 5.55, "cm", source="s1_handbook.txt", subject_type="Sensor")   # '0.0555 m'
js.add_value(kg, "IW", "incidence_angle", (29.1, 46.0), "deg", source="s1_handbook.txt", subject_type="IW")
js.value_of(kg, "IW", "incidence_angle").text       # '29.1..46 deg'
js.Quantity.parse("5.405 GHz").text                 # '5405000000 Hz'

js.range_filter(kg, scenes, "incidence_angle", 30, 40, "deg")             # overlaps (default)
js.range_filter(kg, modes, "incidence_angle", "29..46 deg", op="within")
js.range_filter(kg, ifgs, "temporal_baseline", high="12 days")
js.range_query(kg, spec, "resolution_range", high="1 m", var="?scene")
```

- **Conversion:** values are converted exactly with decimal arithmetic. `5.55 cm` and `0.0555 m` are the same entity.
- **Ranges:** a value can be a range, both ends included. A mode's incidence range from a handbook is one fact.
- **Unit checks:** a value in the wrong dimension, an unknown unit, or a number without a unit for a parameter that needs one raises `QuantityError`. Radians are not accepted, because converting them would not be exact. `M` and `MM` are not read as metres, because they may mean mega.
- **Conflicts:** parameter relations are functional, so two different values for one entity show up in `js.conflicts()`, e.g. two incidence ranges for one mode (FR-E3).
- **Which value a filter uses:** `range_filter()` and `values_for()` use the entity's own value. Else they use the values of what it is `DERIVED_FROM` (a product takes its acquisition's incidence angle). Else they use the products derived from it (a scene takes its product's resolution).
  - `overlaps`: the value shares a point with the bounds.
  - `within`: the value lies inside them.
- **LLM text:** a value written as `"29.1–46.0°"` is parsed when read, so it still filters correctly.

Readers store these values where the metadata has them:

- **STAC:** `sar:center_frequency`, `sar:bandwidth`, `view:incidence_angle`, `sar:resolution_*`, `sar:pixel_spacing_*` and `sar:looks_*`. Resolution, pixel spacing and looks go on the product; frequency, bandwidth and incidence on the acquisition.
- **SAFE:** `radarFrequency`, `incidenceAngleMidSwath` and the range and azimuth pixel spacing from the annotations. A value is stated only when every annotation agrees. The sub-swaths of an IW or EW SLC differ, so those products get no single incidence angle or spacing.

## Coverage

`coverage()` finds the acquisitions over an area of interest in a time window:

```python
scenes = js.coverage(kg, aoi, "2026-01-01", "2026-06-30", mode="IW", polarization="VV", orbit="ascending")
for s in scenes:                       # sorted by start time
    s.acquisition, s.products, s.span.start, s.modes, s.polarizations, s.tracks

js.coverage(kg, "toronto", "2026-03-01", "2026-03-31")            # an AOI stored with add_aoi()
js.coverage(kg, aoi, mode="Spotlight", band="X", spatial="contains")   # scenes that cover the whole AOI

index = js.CoverageIndex(kg)           # build once for repeated queries
index.coverage(aoi, "2026-01-01", "2026-06-30", mode="IW")
```

- **Area:** a polygon (GeoJSON, WKT, a file or an `Area`), or the name of a stored AOI.
- **Filters**, each optional:

| Filter | Takes | A list means |
|---|---|---|
| `mode` | a mode class or vendor name, any letter case; subclasses count, so `"Spotlight"` also finds SlidingSpotlight | any of them |
| `band` | `"C"`, `"C-band"` or `"CBand"` | any of them |
| `polarization` | `"VV"`, `"HH"`, ... | all of them, so `["VV", "VH"]` finds dual-pol scenes |
| `orbit` | `"ascending"`, `"descending"`, or another orbit state | any of them |

- **Ops:** `spatial` is `"intersects"` (default), `"within"` or `"contains"`. `timing` is `"overlaps"` (default) or `"within"`. Time bounds work as in [Time windows](#time-windows).
- **Missing values:** an acquisition that does not state a filtered value is left out; nothing is assumed. NISAR scenes, which have no mode, are never returned by a `mode` filter.
- **Results:** each result is a `Scene` with the acquisition, its products, its time span and the values the store states. A field holds several values only when sources contradict each other.
- **Unknown values:** an unknown filter value, such as band `"Ku"` or orbit `"polar"`, raises `CoverageError`.
- **Contradicting facts:** an acquisition with two start times, or a footprint with two geometries, is left out of what it cannot be placed in, not guessed. It is listed in `index.skipped`, and the rest of the store is still searched.
- **Speed:** with 100,000 acquisitions, building a `CoverageIndex` takes about 1.2 s. A query then takes under 1 ms for a city-sized AOI and up to about 70 ms for a 30°×20° area over a year (1,076 results). `js.coverage(kg, ...)` without `index=` builds the index for that call, which takes about 1 s at that size, so reuse an index for repeated queries.
- **Snapshot:** call `index.rebuild()` after ingesting.

## InSAR pairs

`insar_pairs()` finds InSAR pair candidates over an AOI:

```python
pairs = js.insar_pairs(kg, aoi, max_temporal_days=24, max_perp_baseline_m=150)
for p in pairs:                        # sorted by reference, then secondary, start time
    p.reference.acquisition, p.secondary.acquisition, p.track, p.mode, p.temporal_days, p.baselines
pairs.unpaired                         # {acquisition: reason} for scenes that cannot be paired at all

js.insar_pairs(kg, "toronto", 12, start="2026-01-01", polarization="VV", index=index)
```

- **Which pairs:** two acquisitions over the AOI pair up when they:
  - share track and mode, the FR-A4 rule, so `insar_pair_problems()` is empty for every pair;
  - have footprints that intersect;
  - are 1 to `max_temporal_days` days apart.
- **Temporal baseline:** `temporal_days` counts the days between the two UTC acquisition dates, as InSAR tools do. The fixtures' Sentinel-1 12-day repeat is 12, though the passes are 12 days and 11.88 s apart; `temporal_seconds` holds the exact gap. Scenes from the same date on one track are slices of one pass, so they never pair.
- **Perpendicular baseline:** a baseline belongs to a pair, so it is read from products `DERIVED_FROM` both acquisitions that state `PERPENDICULAR_BASELINE`, such as an interferogram. With `max_perp_baseline_m`, a stated baseline must not exceed it in magnitude, and if several products state baselines, all must. A pair with no stated baseline is kept, with `baselines == ()`. Nothing is estimated from orbits.
- **Narrowing scenes:** `start`, `end`, `mode`, `band`, `polarization` and `orbit` narrow the scenes first, as in `coverage()`. Pass `index=` to reuse a `CoverageIndex`.

Which missions pair, on the real vendor and NISAR metadata used for FR-B7:

| Mission | Pairs | Why |
|---|---|---|
| Sentinel-1 (STAC, SAFE) | yes | track from `sat:relative_orbit` or `relativeOrbitNumber`, mode from metadata |
| Capella | when the Item has `sat:relative_orbit` | 4 pairs found in 25 Items, 3 of them from Capella's own InSAR collections |
| ICEYE, Umbra | no | their STAC Items have no `sat:relative_orbit`, so no track is recorded |
| NISAR | no | the UMM-G metadata names no imaging mode |

`pairs.unpaired` gives the reason for each of these scenes, e.g. `"no track recorded"` or `"no mode recorded"`.

## Lineage and impact

`lineage()` walks a product back to what it was made from. `impact()` walks forward from a scene or product to everything made from it. Both follow `DERIVED_FROM`:

```python
up = js.lineage(kg, "VELOCITY")              # upstream
up.ends                                      # the sources, e.g. every acquisition behind the product
up.depths                                    # every entity reached, with its fewest hops
up.types["IFG_10_11"]                        # 'Product' (its kind is HAS_PRODUCT_TYPE Interferogram)
print(up.to_context())                       # one cited block per branch, for an LLM prompt

down = js.impact(kg, "S1A_..._9F3C#acquisition")   # downstream
down.ends                                    # the final products
```

- **Built on Juuri:** they are Juuri's `root_cause()` and `blast_radius()` over `DERIVED_FROM`. `up.chains` and `down.chains` are Juuri `Chain`s, with each hop's provenance.
- **Stated facts only:** they follow stated facts, so the shortcuts that transitive inference adds to `DERIVED_FROM` never appear as extra chains.
- **Starting point:** a STAC or SAFE scene is a product `<id>` derived from its acquisition `<id>#acquisition`. `impact()` on the acquisition includes the scene's own product. `impact()` on the product starts after it.
- **Cycles and limits:** a branch that comes back on itself sets `cyclic`, and one that stops at `max_hops` (default 10) sets `truncated`. Neither branch adds to `ends`, and `complete` is false.
- **Unknown names:** a name the store does not have raises `LineageError`. Juuri itself would return nothing, which hides a typo.
- **Branch count:** a product with shared ancestors gets one chain per route. A 50-scene SBAS stack with 144 interferograms and one velocity map gives 288 chains back to all 50 sources, in about 1 ms.

## Revisit

`revisit()` gives how often an AOI is imaged, per track and by any pass:

```python
r = js.revisit(kg, aoi, "2026-01-01", "2026-12-31", mode="IW")
s = r.tracks["sentinel-1/track/33"]
s.visits                          # one per pass, sorted by time
[g.days for g in s.gaps]          # e.g. [12, 12, 24, 12]
s.median_days, s.max_days         # Decimal('12'), 24
r.overall.median_seconds          # by any pass, exact; use the *_seconds statistics for sub-daily revisit
r.untracked, r.untimed            # scenes counted only in `overall`, and scenes with no time
```

- **Visits:** a visit is one pass: the acquisitions on one track with the same UTC start date. A pass stored as several slices, seconds apart, is one visit.
- **Gaps:** gaps are between consecutive visits. `days` counts days between UTC dates, as `insar_pairs()` does, so a Sentinel-1 repeat is 12. `seconds` is the exact time between the visits' first starts.
- **Statistics:** each series has `min_`, `max_`, `median_` and `mean_` for both days and seconds, as exact Decimals, or `None` with fewer than two visits.
- **Overall:** `overall` merges every track. Acquisitions with no track recorded, such as ICEYE and Umbra STAC Items, count only there, each as its own visit. On the real ICEYE stack used in the tests (site GFH1JM, May 2024), `overall` has 23 visits in about a week: a median gap of 0 days but 5.0 hours, and a longest gap of 19 hours.
- **Narrowing scenes:** `start`, `end`, `mode`, `band`, `polarization` and `orbit` narrow the acquisitions, as in `coverage()`. Pass `index=` to reuse a `CoverageIndex`.

## Event chains

`event_chains()` lists events with the products that detected them, in time order:

```python
for chain in js.event_chains(kg, kind="flood", aoi="toronto", start="2026-01-01", end="2026-06-30"):
    chain.event, chain.kind, chain.first_seen, chain.last_seen
    [(d.product, d.seen.start_text) for d in chain.detections]
    chain.stated_from, chain.stated_to       # dates a source gives for the event
    print(chain.to_context())                # one cited line per detection, for an LLM prompt
```

- **What a chain is:** an event is an entity of an `Event` class that some product `DETECTED`. Events no product detected are not chains and are not returned.
- **Event kinds:** ontology `v3` adds `Flood`, `OilSpill`, `Subsidence` and `ShipDetection`. A ship is an object, so its event is the detection. `kind` takes `"flood"`, `"oil spill"`, `"subsidence"`, `"ship"` or any `Event` class name, including one from your own module, and subclasses count.
- **When a detection is seen:** each detection is dated by the acquisitions its product was made from, through `DERIVED_FROM`. A product can only show the event as of its newest input, so a change-detection map from a pre/post pair is dated by the post image. `d.spans` keeps every input's span. Detections with no time sort last, and chains sort by their first detection.
- **Stated dates:** `stated_from` and `stated_to` come from the `valid_from` and `valid_to` of the `DETECTED` facts, which is where the event-report extraction prompt puts the dates a text gives.
- **Filters:** `aoi` keeps detections whose product footprint meets it, using the `spatial` op. A product with no footprint falls back to the event's own `HAS_GEOMETRY`. `start` and `end` keep detections seen in the window, using the `timing` op. An event is returned if it keeps at least one detection.

## Cited context

`context()` turns a question into cited prompt text. It runs Juuri's `retrieve()`, then lays the facts out like Juuri's `to_context()`, citing each scene by its ID and UTC acquisition time:

```python
kg.embed(js.OllamaEmbedder("nomic-embed-text"))       # once, as for Juuri's retrieve()
text = js.context(kg, "Which Sentinel-1 scenes cover Toronto?", embedder, tokens=2000)
```

```
FACTS:
- S1A_..._9F3C#acquisition IN_MODE IW [S1A_..._9F3C (2026-03-01T23:12:33.12Z)]
- sentinel-1a PART_OF sentinel-1 [S1A_..._9F3C (2026-03-01T23:12:33.12Z), S1A_..._1B2D (2026-03-13T23:12:45Z)]
- S1B_..._ECC8#acquisition IN_BAND C-band [S1B_..._ECC8 (2021-04-01T05:26:23.794457Z, s1b-iw-grd-vv-....xml)]
- sentinel-1a OPERATED_BY ESA [s1_handbook.txt#0]

SOURCES:
[s1_handbook.txt#0] Sentinel-1A is part of the Sentinel-1 mission and is operated by ESA.
```

- **Same facts as Juuri:** the facts, their order and the budget rules are Juuri's. Only the citation differs.
- **Reader facts:** cite the scene ID, its acquisition time, and the file name when it adds something, such as `manifest.safe` or an annotation file. A product made from several scenes cites their time range.
- **Text facts:** keep Juuri's `<document>#<chunk>`, and their passages follow under `SOURCES:`.
- **Why the change:** Juuri cites by `chunk_id`, which for STAC is `<full file path>#<Item ID>`. That has no date, and it puts a local path into a prompt that may go to a cloud LLM. In the tests the new citations are under 70% of Juuri's length. The full path stays in the provenance, for `js.source_file()`.
- **Capped citations:** each fact cites at most three sources and then `+N more`. A fact thousands of scenes state, like `sentinel-1a PART_OF sentinel-1`, would otherwise make one line too long to fit any budget, and Juuri drops it. Pass `max_refs=None` to cite every source.
- **Elsewhere:** `js.cite(kg, record)` cites one provenance record. `js.to_context(kg, hits)` renders hits you retrieved yourself. Other keyword arguments of `context()` go to `retrieve()`, e.g. `seeds`, `hops`, `classes`, `as_of`. The SAR query results from `js.query()` and `js.ask()` cite the same way.

## Grounding checks

`js.verify()` checks an LLM answer against the store. It runs Juuri's `kg.verify()`, then checks every claim against the store's metadata with SAR rules:

```python
hits = kg.retrieve(question, embedder)
result = js.verify(kg, answer, hits, llm)
result.grounded            # every claim supported, none contradicted
result.contradictions      # e.g. "S1A_..._9F3C#acquisition IN_BAND L-band": the store gives band C-band
print(result.to_context())
```
```
SUPPORTED: S1A_..._9F3C#acquisition IN_MODE IW
  - S1A_..._9F3C#acquisition IN_MODE IW [S1A_..._9F3C]
UNSUPPORTED: S1A_..._9F3C#acquisition IN_BAND L-band
CONTRADICTED: S1A_..._9F3C#acquisition IN_BAND L-band (the store gives band C-band)
  - S1A_..._9F3C#acquisition IN_BAND C-band [S1A_..._9F3C (2026-03-01T23:12:33.12Z)]
```

**Why juSAR adds this.** Juuri marks a claim only supported or unsupported, by whether a retrieved fact backs it. "Unsupported" can mean "not retrieved". juSAR adds **contradicted**: the store states something else.

| Claim | Contradicted when |
|---|---|
| `IN_BAND` | the scene's band differs. If the scene states none, the bands of every other scene its platform and mission took. A C-band claim for a NISAR product is flagged because NISAR's scenes are L-band |
| `IN_MODE`, `HAS_PRODUCT_TYPE` | the stated value is neither the claimed one nor a broader or narrower kind of it, so "Spotlight" for a SlidingSpotlight scene and "SLC" for an RSLC product are fine |
| `HAS_POLARIZATION`, `HAS_ORBIT_STATE`, `ON_TRACK`, `ACQUIRED_BY` | the claimed value is not among the stated ones |
| `ACQUIRED_AT`, `STARTS_AT`, `ENDS_AT` | the claimed UTC date is not the scene's |
| numeric parameters | the claimed value does not overlap the stated one, after unit conversion, so `9650 MHz` matches `9.65 GHz` |

- **Products and platforms:** a claim about a product is checked against the scenes it was made from. A claim about a platform or mission is checked against the scenes it took.
- **No guessing:** an unknown subject, a value the ontology has no term for (such as `Ku-band`), or a relation with no rule gives no verdict.
- **When sources disagree:** a claim matching any stated value is not contradicted. The disagreement itself shows in `js.conflicts()`.
- **Score:** `result.score` is the share of claims that are supported and not contradicted.
- **Without an LLM:** `js.check_claim(kg, subject, predicate, object)` runs the rules on one claim, and `js.check_claims(kg, claims)` on several.

## Conflicts

`js.conflicts()` finds facts that contradict each other, such as two different incidence ranges for one mode:

```python
report = js.conflicts(kg)
print(report.to_context())
report.dismissed           # what Juuri reported that is not a conflict, and why
```
```
CONFLICT (functional): INCIDENCE_ANGLE allows one object per subject, but 'IW' has '29.1..46 deg' and '30..45 deg'
- IW INCIDENCE_ANGLE 29.1..46 deg [s1_handbook.txt]; also stated as 29.1–46.0° [llm.txt]
- IW INCIDENCE_ANGLE 30..45 deg [paper.txt#4]
(dates unknown: they may not overlap)
```

It is Juuri's conflict check, the code behind `kg.conflicts()`, so the validity-period, succession and `cross_source_only` handling are Juuri's. juSAR changes two things.

**More single-valued relations.** The ontology makes `IN_MODE`, `ACQUIRED_BY`, the orbit state, the times, the geometry and the numeric parameters functional. An acquisition is also in one band and on one track, and a product has one type, so `conflicts()` also checks `IN_BAND`, `ON_TRACK` and `HAS_PRODUCT_TYPE` (`jusar.conflicts.SINGLE_VALUED`). Juuri's `kg.conflicts()` misses a scene stated as both C-band and L-band. These conflicts are marked "single-valued in SAR". The ontology itself is unchanged.

**Equal values are not conflicts.** Juuri compares values as text. juSAR moves these to `report.dismissed`, each with the reason:

| Juuri reports | Dismissed because |
|---|---|
| `29.1..46 deg` and `29.1–46.0°`, `5.55 cm` and `0.0555 m` | the same value, after unit conversion |
| `2026-03-01T23:12:45.5Z` and `2026-03-02T00:12:45.5+01:00` | the same instant |
| one footprint as GeoJSON and as WKT | the same polygon |
| mode `Spotlight` and `SlidingSpotlight`, type `SLC` and `RSLC`, `iw` and `IW` | one is a kind of the other, or both are one class |
| platform `Sentinel-1B` and `sentinel-1b` | the same platform |

- **One conflict per disagreement:** values that agree form one side. A disagreement stated with four spellings is one conflict, not Juuri's six pairs, and its line lists the other spellings.
- **Never assumes agreement:** a value that cannot be read as the same one is kept. Times 0.12 s apart, or ranges `29.1..46` and `29.1..46.1`, are conflicts.
- **Same rules elsewhere:** `geometry_of()`, `times_of()` and `value_of()` accept the same agreements. One footprint stated as GeoJSON and as WKT reads as one polygon.
- **Citations:** each conflict cites like `js.context()`, by scene ID and acquisition time for reader facts.
- **Options:** `as_of`, `include_undated`, `relations`, `cross_source_only` and `limit` work as in `kg.conflicts()`.

## Queries and questions

`js.query()` runs every SAR operation from JSON, and `js.ask()` lets an LLM write that JSON from a question:

```python
r = js.query(kg, {"op": "coverage", "aoi": "toronto", "start": "2026-03-01", "end": "2026-03-31",
                  "band": "C", "polarization": "VV"})
r.value                 # what coverage() returned
print(r.to_context(tokens=2000))   # cited lines: time, scene, mode, band, polarizations, orbit, track [scene (time)]

llm = js.OllamaLLM("qwen2.5:7b-instruct")
result = js.ask(kg, "Which C-band VV scenes cover Toronto in March 2026?", llm)
result.query            # the query the LLM wrote
```

| `op` | Keys (required in bold) |
|---|---|
| `coverage` | **`aoi`**, `start`, `end`, `mode`, `band`, `polarization`, `orbit`, `limit` |
| `insar_pairs` | **`aoi`**, **`max_temporal_days`**, `max_perp_baseline_m`, `start`, `end`, `mode`, `band`, `polarization`, `orbit`, `limit` |
| `revisit` | **`aoi`**, `start`, `end`, `mode`, `band`, `polarization`, `orbit` |
| `lineage`, `impact` | **`entity`**, `max_hops` |
| `event_chains` | `kind`, `aoi`, `start`, `end`, `limit` |
| `match`, `instances`, `root_cause`, `blast_radius`, `paths` | Juuri's own ops, run by `kg.query()` unchanged |

- **Juuri has no hook, so juSAR wraps it.** `js.query()` runs a SAR op itself and hands every other op to Juuri.
- **Results:** a SAR op returns a `SarResult` with `value` (what the function returned), `query`, `len()` and `to_context(tokens=)`. That's the same shape as Juuri's `QueryResult`, so the caller can treat both alike.
- **Strict checks:** as in Juuri, unknown keys and bad values raise `juuri.QueryError` and nothing is guessed. An `"as_of"` on a SAR op is an unknown key, because SAR ops take `start` and `end`.
- **Names:** `aoi` is a stored AOI name, WKT or a GeoJSON object. A name, and an `entity` for `lineage`/`impact`, is linked with Juuri's `link_entity()`, which accepts other letter case or punctuation but rejects unknown and ambiguous names.
- **Filters on Juuri queries:** a `match` or `instances` query can carry `"filters"`:

```python
js.query(kg, {"op": "match", "patterns": [{"subject": "?scene", "predicate": "IN_BAND", "object": "?band"}],
              "limit": 20,
              "filters": [{"type": "spatial", "aoi": "toronto", "var": "?scene"},
                          {"type": "time", "start": "2026-03-01", "end": "2026-03-31", "var": "?scene"},
                          {"type": "range", "parameter": "INCIDENCE_ANGLE", "low": 30, "high": 40, "unit": "deg",
                           "var": "?scene"}]})
```

  Juuri runs the query at its largest limit (1,000), the filters are applied, and the query's own `limit` is applied last. So a row that passes the filters is never lost to the limit, which `spatial_query()` and the other `*_query()` helpers cannot promise.

- **What `ask()` sends:** Juuri's own question-to-query prompt for the store's schema, plus a SAR block inserted before its "Worked examples." section. The block lists the SAR ops, the stored AOI names, the date rules ("March 2026" is `2026-03-01` to `2026-03-31`) and the filter syntax. The block is in `jusar/prompts/sar_query.txt`. If Juuri's prompt changes shape, `ask()` raises `QueryPromptError`, so a prompt without the SAR ops is never sent.
- **Plugins:** `js.register_op(SarOp(name, keys, run, prompt))` adds an op to both `query()` and the `ask()` prompt, e.g. for a reasoner plugin.
- **Not tested with a real model yet.** The tests use a fake LLM. They check the prompt and that whatever query comes back runs, but not how well a real model picks the SAR ops.

## Reasoner plugins

A reasoner is your own algorithm as a plugin. It reads the store and the ontology and returns new facts. `js.reason()` adds them as Juuri inferred facts tagged with the reasoner's name:

```python
class FloodMapper(js.Reasoner):
    name = "flood-mapper"
    version = "1.0"

    def infer(self, kg, ontology):            # ontology is kg.schema, with the SAR module
        for product, _, acq in kg.find(predicate="DERIVED_FROM", inferred=False):
            if product.endswith("#floodmap") and list(kg.find(acq, "IN_BAND", "C-band")):
                yield js.Inference(product, "DETECTED", "flood-2026-03",
                                   parents=[(product, "DERIVED_FROM", acq), (acq, "IN_BAND", "C-band")],
                                   rule="cband-water", confidence=0.8)

run = js.reason(kg, FloodMapper())
run.new            # triples that were not in the store before
run.dropped        # triples of the reasoner's earlier output that this run did not conclude again

product = "S1A_..._9F3C#floodmap"          # stated earlier: product DERIVED_FROM acquisition [processing.log]
print(kg.explain(product, "DETECTED", "flood-2026-03").to_context())
```
```
- S1A_..._9F3C#floodmap DETECTED flood-2026-03 [inferred: reasoner:flood-mapper@1.0#cband-water]
  - S1A_..._9F3C#floodmap DERIVED_FROM S1A_..._9F3C#acquisition [processing.log]
  - S1A_..._9F3C#acquisition IN_BAND C-band [stac/sentinel-1-grd/S1A_..._9F3C.json#S1A_..._9F3C]
```

- **Inferred facts:** `kg.is_inferred()` is true for them, `kg.find(..., inferred=False)` leaves them out, and `kg.explain()` shows the rule and the parents, down to the stated facts and their sources. The rule is named `reasoner:<name>@<version>#<rule>`. Juuri's own rules (such as transitive `PART_OF`) build on reasoner facts, and `explain()` follows both kinds.
- **Provenance tag:** each fact's record has source `reasoner:<name>` and chunk ID `reasoner:<name>@<version>#<rule>`, with `inferred=True`. `js.context()` cites it as `inferred: reasoner:flood-mapper@1.0#cband-water`. A fact some source also states stays stated, as with Juuri's rules, and only gains the derivation.
- **Parents are required:** every `Inference` names the stored facts it was concluded from.
- **Known entities only:** an inferred fact may only link entities that some stated fact mentions, as with Juuri's rules. Juuri keeps no type or vector for an entity that only inferred facts mention, and a saved store with one cannot be loaded. If your algorithm finds a new event or product, add it as a stated fact first (`kg.add(..., source="flood-mapper-output")`), then let the reasoner link it.
- **SAR operations read stated facts:** `coverage()`, `event_chains()`, `lineage()`, `verify()` and the other SAR operations read stated facts only, like Juuri's traversals (`root_cause()`, `paths()`). So they do not see reasoner facts. `kg.find()`, `kg.query()`, `kg.retrieve()` and `js.context()` do.
- **Reruns replace:** the reasoner's earlier output is removed before it runs, so it never reasons from its own old facts, and a rerun (also with a new version) replaces them. Other reasoners' facts stay, and those built on the replaced output are concluded again in order.
- **All or nothing:** every fact is checked against the schema the same way the readers check theirs, and every parent must be in the store. If `infer()` raises, returns something that is not an `Inference`, returns a fact that does not fit, or cites a missing parent or unknown entity, nothing is added, the earlier output is kept, and `ReasonerError` says why.
- **Read only:** `infer()` must not write to the store. If the number of triples changes while it runs, `reason()` raises. It restores the earlier output, but it cannot undo the reasoner's own writes, and the error says so.
- **`Inference` fields:** `subject`, `predicate`, `obj`, `subject_type`, `object_type`, `parents`, `rule`, `confidence`, `valid_from` and `valid_to`. Types, if given, must match the store's.

### When reasoner facts disappear

Juuri treats inferred facts as rebuildable. It never saves them, and it drops all of them when it rebuilds its own: `remove_source()` (so every re-ingest), `merge()`, `rename_class()`, `infer()`, `set_inference()` and `drop_inferred()` all do. Juuri recomputes its own rules afterwards, but it cannot rerun yours. juSAR remembers which reasoners ran on each store object:

```python
js.stale_reasoners(kg)    # {"flood-mapper": "2 of its 2 facts are no longer in the store"}
js.rerun(kg)              # run every reasoner again, in the order they first ran; all or nothing
js.reasoner_runs(kg)      # the last run of each
js.remove_reasoner(kg, "flood-mapper")
```

After `TripleStore.load()`, run the reasoners again, because the loaded store is a new object with no reasoner facts. New data needs `rerun()` too, since juSAR cannot tell what a reasoner would conclude from it.

Juuri has no public way to add inferred facts, so `jusar/_inferred.py` writes them through Juuri internals, the same way Juuri's own rule engine does. It is the only juSAR module that does. It checks those internals on every call and raises `InternalsError` if a Juuri release changes them. `juuri-proposals.md` (proposal 2) asks Juuri for a public API.

### Reasoners from other packages

A package that is not part of juSAR, such as a private one, adds reasoners by entry point in the group `jusar.reasoners`. In its `pyproject.toml`:

```toml
[project.entry-points."jusar.reasoners"]
flood-mapper = "juuriplus.flood:FloodMapper"
```

Once that package is installed:

```python
js.plugins()                          # (Plugin(name='flood-mapper', target='juuriplus.flood:FloodMapper', package='juuriplus'),)
js.reason(kg, "flood-mapper")         # load, make with no arguments, run
cls = js.reasoner_class("flood-mapper")
js.reason(kg, cls(threshold=0.9))     # a reasoner that takes arguments
js.reasoners()                        # every installed reasoner, loaded, by name
```

- **Lists without importing:** `plugins()` reads the package metadata only, so listing never runs plugin code.
- **Names must match:** the entry point's name must equal the class's `name`, because that name is the provenance tag (`reasoner:flood-mapper`).
- **Nothing is skipped:** a plugin that fails to import, names something that is not a `Reasoner` subclass, has a mismatched name, or is provided by two installed packages raises `ReasonerError` with the target and package. An unknown name raises `KeyError` with the installed names. `reasoners()` raises on the first plugin that cannot load instead of leaving it out.

## Benchmark

`jusar.bench` is a gold question set over real SAR metadata, scored with Juuri's `kg.evaluate()`:

```bash
python -m jusar.bench --model nomic-embed-text       # needs Ollama
python -m jusar.bench --baseline                     # no model: character trigrams
python -m jusar.bench --baseline --tokens 500 --category orbit --json bench.json
python -m jusar.bench --list
```
```python
from jusar import bench
result = bench.run(js.OllamaEmbedder("nomic-embed-text"), tokens=2000)
print(result.summary())
result.to_dict()            # every metric, overall, per category and per case
```

- **Corpus:** 39 scenes and 672 facts, shipped in the package under `jusar/bench/corpus`. There are 12 Capella, 14 ICEYE and 6 Umbra STAC Items (CC BY 4.0: Capella Space Open Data, ICEYE SAR Open Data, Umbra Open SAR Data), 6 NISAR granules from NASA CMR (courtesy of NASA/JPL-Caltech and ISRO), and one Sentinel-1B SAFE product (contains modified Copernicus Sentinel data [2021]). `corpus/sources.json` lists the catalogs and licences.
- **Gold set:** 110 questions in `jusar/bench/gold.json`, in 12 categories: mode, band, polarization, orbit, platform, product type, track, incidence, resolution, time, mission and aggregate. Each question lists the facts a good retrieval returns. Every gold fact is one the readers state for the corpus, so a miss is retrieval's fault, not ingest's.
- **Metrics:** Juuri's hit rate, coverage, precision, MRR and context coverage, plus context coverage with juSAR's citations (`to_context()`), and a table by category. `run()` passes `seeds`, `hops`, `expand`, `direction` and `min_score` to `retrieve()`, and `kg=` scores a store you built.

No-model baseline (`--baseline`, default retrieval settings). It matches the question's characters only, so treat it as a floor, not a result:

| Token budget | Hit rate | MRR | Context coverage, Juuri | Context coverage, juSAR citations |
|---|---|---|---|---|
| 300 | 0.98 | 0.22 | 0.29 | 0.38 |
| 500 | 0.98 | 0.22 | 0.45 | 0.73 |
| 1000 | 0.98 | 0.22 | 0.88 | 0.96 |
| 2000 | 0.98 | 0.22 | 0.97 | 0.97 |

Retrieval expands to about 130 facts per question by default, so the hit rate is high and precision is 0.01. The useful numbers are MRR and context coverage at small budgets. juSAR's citations name the scene and time instead of a file path, so more gold facts fit in the same budget. No real embedding model has been run on it yet.

## Commercial and new missions

Capella, ICEYE and Umbra publish STAC Items with the `sar` and `sat` fields juSAR reads, so `ingest_stac()` reads them. They need no reader of their own. The tests use real Items from each company's open data catalog.

| Mission | Modes in their STAC | juSAR class | Product types |
|---|---|---|---|
| Capella | `stripmap`, `spotlight`, `sliding_spotlight` | Stripmap, Spotlight, SlidingSpotlight | SLC, GEO, GEC, SICD, SIDD, CPHD |
| ICEYE | `stripmap`, `spotlight`, `scan` | Stripmap, Spotlight, ScanSAR | not on the Item (each Item carries several products as assets) |
| Umbra | `SPOTLIGHT` | Spotlight | GEC |

- **Mode names:** they are matched in any letter case. The two names that differ from a class name are listed in `jusar.ontology.MODE_ALIASES`: Capella `sliding_spotlight`, and ICEYE `scan`, which ICEYE's product specification describes as ScanSAR (TOPSAR). Mode entities are named by their class, so `spotlight` from Capella and `SPOTLIGHT` from Umbra are the same `Spotlight` entity.
- **Platform names:** platform and mission names are lower-cased, e.g. `ICEYE-X31` becomes `iceye-x31`. That matches Sentinel-1, Capella and the text-extraction prompt.
- **Vendor product types:** they are classes under the type they are a kind of, so a query for SLC also finds SICD, RSLC and GSLC. GEO is under GTC.

NISAR metadata comes from NASA CMR as UMM-G JSON (`https://cmr.earthdata.nasa.gov/search/granules.umm_json?short_name=NISAR_L1_RSLC_V1`):

```python
report = js.ingest_nisar(kg, "nisar_granules/")   # CMR responses, CMR items or UMM-G records; files, folders or dicts
```

It reads the platform, the band from the instrument (L-SAR is L-band), the product type, the polarizations of every frequency, the pass, track, orbit, start and end time, and the footprint.

- **Product types:** RSLC, GSLC and GCOV are supported. Pair products (RIFG, RUNW, GUNW, ROFF, GOFF) come from two acquisitions and raise `NisarError`.
- **No mode:** NISAR metadata names no imaging mode, so NISAR scenes have no `IN_MODE` fact. `is_insar_pair()` reports the missing mode, and `insar_pairs()` lists NISAR scenes as unpaired.

## Writing a reader

A new metadata format, such as a vendor JSON or HDF5 metadata, is one `Reader` subclass. It says how to find its units (one unit becomes one scene) and how to parse a unit. `SceneBuilder` makes the standard entities and facts, and checks each value against the ontology.

```python
import json
from pathlib import Path
from jusar.readers import Reader, ReaderError, SceneBuilder, Unit, register

class VendorError(ReaderError):
    pass

@register
class VendorReader(Reader):
    name = "vendor"
    error = VendorError

    def units(self, inputs, ignored):
        for path in sorted(Path(inputs).glob("*.json")):
            yield Unit(json.loads(path.read_text()), where=str(path), file=str(path))

    def parse(self, unit):
        m = unit.data
        scene = SceneBuilder(m["scene"], self.error, unit.where, chunk=unit.file)
        scene.platform(m["sat"], mission=m["fleet"])
        scene.mode(m["beam"])
        scene.polarizations(m["pol"])
        scene.band_from_frequency(m["freq_ghz"])
        scene.starts_at(m["t0"])
        scene.footprint(m["aoi"])
        return scene.build()

report = VendorReader().ingest(kg, "deliveries/")
# or, once registered: jusar.readers.ingest(kg, "deliveries/", "vendor")
```

`Reader.ingest()` does the rest, the same way as for STAC and SAFE:

- It handles `on_error` and rejects duplicate scene IDs.
- It checks the store's schema, dry-runs every fact before anything changes, and replaces re-ingested scenes.
- Every fact gets the scene ID as its source and confidence 1.0.

| `SceneBuilder` method | Fact |
|---|---|
| `platform(name, mission=None)` | `ACQUIRED_BY`, and `PART_OF` the mission |
| `mode`, `band`, `band_from_frequency(ghz)`, `polarizations`, `product_type`, `orbit_state` | `IN_MODE`, `IN_BAND`, `HAS_POLARIZATION`, `HAS_PRODUCT_TYPE`, `HAS_ORBIT_STATE`; a value the ontology lacks raises the reader's error |
| `track(mission, relative_orbit)`, `orbit(platform, absolute_orbit)` | `ON_TRACK <mission>/track/<n>`, `ON_ORBIT <platform>/orbit/<n>` |
| `acquired_at`, `starts_at`, `ends_at` | `ACQUIRED_AT`, `STARTS_AT`, `ENDS_AT`; RFC 3339 times with an offset, stored in UTC |
| `footprint(geojson)` | `COVERS <id>#footprint`, `HAS_GEOMETRY` |
| `fact(s, p, o, subject_type, object_type)` | any other fact; the ontology checks it on ingest |

Each method takes `chunk=` to cite a different file than the scene's default, as the SAFE reader does for its annotations. `jusar.readers.get("stac")` and `get("safe")` return the built-in readers.

## Text extraction

`ingest_text()` extracts facts from SAR text with an LLM. It runs Juuri's `ingest()` on the store, so the prompt lists the SAR ontology and every triple is checked against it.

```python
llm = js.OllamaLLM("qwen2.5:7b-instruct")
report = js.ingest_text(kg, {"s1_handbook.txt": text}, llm, kind="handbook")
report.stored        # triples stored
report.quarantined   # triples that break the ontology, each with its kind and reason
```

- **Input:** pass `{name: text}`, a text file path, or a list of paths.
- **Kinds:** `kind` is `"paper"`, `"handbook"` or `"report"`, and adds rules for that kind of document. Leave it out for the common SAR rules only.
- **Juuri options:** other keyword arguments go to Juuri's `ingest()`, e.g. `max_chars`, `min_confidence`, `on_violation`, `link` and `embedder`.
- **What the SAR rules add.** The rules are in `jusar/prompts/*.txt`.
  - They tell the model to name entities the way the STAC and SAFE readers do, so text facts join metadata facts. Examples: `sentinel-1a`, `C-band`, `IW`, `GRD`, `sentinel-1/track/33`.
  - They tell it how to write numbers with units (`"5.55 cm"`, `"29.1..46 deg"`), and to leave out what the ontology cannot hold yet: footprints, Ku/K/Ka bands, and times without seconds.
  - They say how papers (methods, `PROCESSED_WITH`), handbooks (missions and sensors) and event reports (`DETECTED`, `OBSERVES`) map to the ontology.
- **How the rules reach the model.** Juuri's `ingest()` has no prompt parameter, so `ingest_text()` wraps your LLM. The wrapper inserts the SAR rules into Juuri's extraction prompt, before its `Text:` section. If Juuri's prompt changes shape, the wrapper raises `ExtractPromptError`, so an untuned prompt is never sent unnoticed. A backend with `complete_json()` keeps Juuri's constrained JSON output.
- **Validation:** a triple with an undeclared relation or class, a wrong domain or range, or disjoint types is quarantined by Juuri, not stored. Review it with `kg.quarantined()`.
- **Provenance:** Juuri's own. Source is the document name, `chunk_id` is `<name>#<chunk>`, and confidence is the LLM's. Re-ingesting a document replaces only its facts.

## Provenance

Every fact a reader adds carries a Juuri provenance record:

| Field | STAC | SAFE |
|---|---|---|
| `source` | the Item ID | the product ID |
| `chunk_id` | `<file>#<Item ID>`, or `None` for a dict | the file the fact was read from: `manifest.safe` or an annotation file. In a zip it is `<zip>!/<path>` |
| `confidence` | 1.0 | 1.0 |

The STAC `chunk_id` includes the Item ID because one ItemCollection file can hold many Items, and Juuri cites a fact by its `chunk_id`. `js.source_file(record)` returns the file path for either reader. In prompts, `js.context()` cites scenes by ID and acquisition time instead; see [Cited context](#cited-context).

```python
(record,) = kg.provenance("S1A_..._9F3C#acquisition", "IN_MODE", "IW")
record.source             # 'S1A_..._9F3C'
js.source_file(record)    # 'catalog/sentinel-1-grd/S1A_..._9F3C.json'
```

When several scenes state the same fact, such as `sentinel-1a PART_OF sentinel-1`, the fact keeps one record per scene. Provenance survives `kg.save()` and `TripleStore.load()`.

## Extending the ontology

Add your own classes as a Juuri module that requires `sar`. Load and unload it at runtime:

```python
ext = jr.SchemaBuilder().cls("NisarMode", parent="ImagingMode").module("nisar", requires=["sar"])
kg.load_module(ext)
kg.unload_module("nisar")
```

## Mapping to STAC and CEOS

`jusar.ontology.TABLE` maps each ontology term to the STAC fields and CEOS CARD4L NRB v5.5 items that carry it. Its version, `MAPPING_VERSION`, always equals the ontology version.

```python
from jusar.ontology import for_term, for_stac, stac_class, UNMAPPED_STAC

for_term("IN_BAND").stac                   # ('sar:frequency_band',)
for_term("IN_BAND").ceos                   # ('1.6.4 Source Data Acquisition Parameters: Radar band',)
stac_class("sar:frequency_band", "C")      # 'CBand'
stac_class("sar:frequency_band", "Ku")     # raises MappingError: the ontology has no Ku band
UNMAPPED_STAC["sar:beam_ids"]              # 'no ontology term for beams yet'
```

`sar:product_type` and `sar:instrument_mode` are deprecated in the STAC SAR extension. They map to the same terms as their replacements, `product:type` and `instrument:modes`.

## Loading existing EO ontologies

Needs `pip install juSAR[rdf]`. Classes are matched to the SAR ontology by name. A parent class, domain, range or rule that disagrees with `sar` raises `SchemaError`.

```python
js.load_turtle(kg, "eo", path="eo-ontology.ttl")   # loaded as a module that requires "sar"
js.load_shacl(kg, path="shapes.ttl")               # shapes become constraints on the schema
kg.unload_module("eo")
```

## Turtle and GeoSPARQL export

`js.to_turtle()` writes the store as Turtle: the ontology as OWL 2, the facts, their provenance, and every polygon as a GeoSPARQL WKT literal. `js.ontology_to_turtle()` writes the SAR ontology alone.

```python
js.to_turtle(kg, "archive.ttl", base="https://example.org/sar/")
js.ontology_to_turtle("sar.ttl", base="https://example.org/sar/")              # current release
js.ontology_to_turtle("sar_v2.ttl", base="https://example.org/sar/", version="v2")
```
```turtle
<https://example.org/sar/class/Geometry> rdfs:subClassOf geo:Geometry .
<https://example.org/sar/rel/HAS_GEOMETRY> rdfs:subPropertyOf geo:hasGeometry .
<https://example.org/sar/entity/toronto> a geo:Feature ;
    geo:hasGeometry <https://example.org/sar/entity/%7B%22coordinates%22...> .
<https://example.org/sar/entity/%7B%22coordinates%22...> a geo:Geometry ;
    geo:asWKT "<http://www.opengis.net/def/crs/OGC/1.3/CRS84> POLYGON ((-79.6 43.6, -79.2 43.6, ...))"^^geo:wktLiteral .
```

- **Juuri's export first:** the text starts with Juuri's `kg.to_turtle()` output unchanged, so the OWL classes, relations, rules, entities and `rdf:Statement` provenance are Juuri's. The arguments `path`, `base`, `include_provenance`, `as_of`, `include_undated` and `include_inferred` are Juuri's too. A GeoSPARQL section follows.
- **Geometry:** each entity with `HAS_GEOMETRY`, such as an AOI or a footprint, is a `geo:Feature` with `geo:hasGeometry`. Each geometry is a `geo:Geometry` with `geo:asWKT` in CRS84, which is longitude-latitude order, as juSAR stores it. MultiPolygons export as `MULTIPOLYGON`, and footprints with the same polygon share one geometry.
- **Explicit triples:** the `geo:` facts are written out instead of being left to RDFS reasoning, so GeoSPARQL stores such as GraphDB or Jena index the geometry as loaded. juSAR's `Geometry` class and `HAS_GEOMETRY` relation are also aligned to GeoSPARQL with `rdfs:subClassOf` and `rdfs:subPropertyOf`.
- **Nothing skipped:** a geometry that cannot be read as GeoJSON or WKT raises `GeometryError` with its text.
- **Tested:** the tests parse the output with rdflib, run a GeoSPARQL-pattern SPARQL query over it, and load every WKT with shapely.
- **Not readable by Juuri:** Juuri's `import_turtle()` cannot read this output back. It names classes by local name, so `geo:Geometry` clashes with juSAR's `Geometry`. To move a store between juSAR sessions, use `kg.save()` and `TripleStore.load()`. For Turtle that Juuri imports again, use `kg.to_turtle()`.

## Ontology releases

Each SAR ontology release is a Juuri schema version (`sar-v1`, `sar-v2`, `sar-v3`), and every fact records the release it was added under. `upgrade()` moves a store to a newer release in one `migrate()` call: either every fact fits, or nothing changes. Modules you loaded on top of `sar` stay loaded.

```python
kg = jr.TripleStore(schema=js.sar_schema())
kg.add("A1", "IN_MODE", "IW", subject_type="Acquisition", object_type="IW", source="scene1.json")

js.upgrade(kg)              # [] when the store is on the latest release
js.stale_scenes(kg)         # {} until an upgrade; then {"scene1.json": ["sar-v3"]}
```

A store made with juSAR 0.1.0, or with a plain `jr.Schema(...)`, has no SAR version, so `upgrade()` will not guess which release it is on. For a 0.1.0 store, run `js.upgrade(kg, from_version="v1")`. Stores made with `js.sar_schema()` in 0.2.0 are on `sar-v2`, so a plain `js.upgrade(kg)` works for them. Every release after v1 only adds terms, so an upgrade retypes nothing. After an upgrade, every earlier source shows as stale in `js.stale_scenes(kg)`.

| Release | Shipped in | Adds |
|---|---|---|
| `v1` | 0.1.0 | the SAR classes, vocabularies, relations and rules (FR-A1 to FR-A4) |
| `v2` | 0.2.0 | orbit states, `Instant`, `Geometry`, the `Quantity` classes, vendor modes and product types, and the time, geometry, orbit and numeric relations |
| `v3` | not yet released | the event kinds `Flood`, `OilSpill`, `Subsidence` and `ShipDetection` (FR-D5) |

Each release in `jusar.ontology.RELEASES` carries its notes and its migrate step, `classes={old class: new class}`. Downgrades raise `MigrationError`.

## Development

```
pip install -r requirements.txt
python -m pytest tests
```

See `CHANGELOG.md` for release notes.
