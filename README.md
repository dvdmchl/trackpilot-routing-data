# TrackPilot routing data

Offline data for the [TrackPilot](https://github.com/dvdmchl/trackpilot-android) Android app, per region. Built from
OpenStreetMap data: Valhalla routing tiles (decision: ADR-0011 and issue #88 of trackpilot-android), packs of
points of interest (ADR-0014, issue #194) and vector maps (ADR-0015, issue #243). Search packs
with addresses are built from data of the ČÚZK and of Overture Maps (ADR-0020, issues #278 and #258); those with everyday places such as
shops are from OpenStreetMap too (ADR-0021, issue #285). This repository holds only the build workflows and their releases; there is
no server.

## What is published

The regions are Czechia (`cz`), Slovakia (`sk`), Austria (`at`) and Poland (`pl`), the entries of [`regions.json`](regions.json).
The roads and the map of Poland are in two parts, Southern Poland (`pl-south`) and Northern Poland (`pl-north`), as one file would be over the 2 GiB of a
release asset; its places and search data are one for the whole country (owner decision of 2027-01-01).

- **Dated releases** `<region>-<version>` (for example `cz-2026-11-30`) with one asset, `valhalla_tiles.tar`: the
  region's pack of tiles, a tile extract like that of `valhalla_build_extract`. A release is never changed after it is published; a new build is a
  new release. The newest two of each region are kept, older ones are deleted: the one the manifest points at, and the one
  it pointed at before, for a phone that is still downloading it.
- **The release `manifest`** with the asset `manifest.json`, replaced by every build. The app reads it from
  <https://github.com/dvdmchl/trackpilot-routing-data/releases/download/manifest/manifest.json>:

  ```json
  {"format": 1, "regions": [{"id": "cz", "name": "Czechia", "version": "2026-11-30",
    "url": "https://github.com/dvdmchl/trackpilot-routing-data/releases/download/cz-2026-11-30/valhalla_tiles.tar",
    "size": 691000000, "sha256": "<64 hex digits>", "graph": "2026-11-30"}]}
  ```

  `version` is the build date (a second build on the same day adds the run number, `2026-11-30.17`) and compares as
  text. `graph` is the build of the joint graph that the pack was cut from: the app uses packs together only when it is the same. The
  other manifests do not have it. The app checks `size` and `sha256` before it uses a file. The format is described in trackpilot-android,
  `docs/architecture/offline-data.md`.

## Regions and publishing

The builds of the tiles, the POI packs and the maps share two things:

- [`regions.json`](regions.json) has for each region its id, its name, the path of its extract at
  [Geofabrik](https://download.geofabrik.de/) and, after `=`, at [openstreetmap.fr](https://download.openstreetmap.fr/extracts/),
  which is taken when Geofabrik cannot be reached, and the extracts of the neighbours within 30 km for the map. The paths are below `europe/`;
  one that begins with a slash is not (`/russia/kaliningrad`). A region with a coast has `"sea": true` (Northern Poland): its map takes the sea from the
  [water polygons](https://osmdata.openstreetmap.de/data/water-polygons.html) of OpenStreetMap, 940 MB more to download. A new region
  also needs its area `map/regions/<id>.poly` (see [Vector maps](#vector-maps)) and its id in the `options` of the workflows of the POI packs, the maps and the search packs.
  A region with `"only"` is in the builds that it names and in no other, scheduled or by hand: a new country with `["search"]` has search packs and
  nothing else, as Poland had at first (trackpilot-android #258), and needs no neighbours and no `.poly`.
  A country in parts has an entry for the whole, with the builds that are not split (`pl`: `["pois", "search"]`), and one for each part (`pl-south`:
  `["tiles", "maps"]`) with the extract of the whole country, which the joint graph takes once, and in `outline` the paths of the provinces of the part,
  whose outlines make its routing pack. Every province belongs to one part.
- [`release/release.py`](release/release.py) does what must not go wrong for the other regions. It stops the build before
  anything is published when the file is empty or over the limit of a release asset (2 GiB): such a country has to be split
  into parts. It puts the region into the manifest and keeps the others; when the published manifest cannot be read, or
  is missing though other regions have releases, the build fails instead of starting a new one. A failed upload is tried again
  three times; the text of the manifest is in the log, to be uploaded by hand if all fail. It deletes only old releases of the same region and kind. It also tells each workflow its regions: `release.py regions <tiles|pois|maps|search> <all|id>`, and for the joint graph `release.py extracts tiles` and `release.py outlines tiles`. Its tests run first
  (`cd release && python -m unittest`).

The schedule builds the POI packs and the maps of every region that has them, one after the other; a region that fails does not stop the next. By hand
a single one can be built, and the others stay as they are: `gh workflow run build-pois.yml -f region=sk`, and the same for
`build-maps.yml`. Without `-f region` all are built. Runs of one workflow wait for each other.

The tiles are different: all regions that have them are built as one graph and published together (trackpilot-android #287, ADR-0022), so that a route can
cross a border. A single country cannot be built, and when one fails nothing is published.

## Build of the tiles

[`.github/workflows/build-tiles.yml`](.github/workflows/build-tiles.yml) runs every Monday and by hand
(Actions > Build routing tiles > Run workflow, or `gh workflow run build-tiles.yml`):

1. downloads the extract and the outline of every region (`release/fetch-extract.sh`) and joins the extracts with osmium. All come from
   Geofabrik or, when it refuses the runner or sends less than 1 MB/s, all from openstreetmap.fr, and at most 6 hours apart, otherwise the build stops: at the
   border a deleted road could stay;
2. removes the mountain bike difficulty (`mtb:scale`, `mtb:scale:uphill`) from roads mapped as paved
   ([`tiles/paved_roads.py`](tiles/paved_roads.py), trackpilot-android #265; its tests run first): Valhalla would take
   them for unpaved and lead cars around them;
3. builds timezones, admin areas, tiles and the tile extract with the Valhalla Docker image pinned in the workflow
   (`ghcr.io/valhalla/valhalla:3.9.3`); it is upgraded only together with valhalla-mobile in the app;
4. cuts a pack for each region ([`tiles/split_packs.py`](tiles/split_packs.py)): every tile that its outline touches. Tiles at a border are in
   the packs of both countries, unchanged;
5. checks all packs, publishes a dated release for each with the same version, and then replaces `manifest.json` once;
6. deletes the oldest dated releases of each region beyond two.

The memory of the build grows with every country: 3.7 GB for Czechia and Slovakia, 4.2 GB with Austria too and 6.1 GB with
Poland (the whole runner, in a trial build); a rough extrapolation gives 21 GB with Germany, while a standard runner has 16 GB (ADR-0022).

The tiles have no elevation yet (ADR-0011).

## POI packs

- **Dated releases** `poi-<region>-<version>` (for example `poi-cz-2026-12-21`) with one asset, `pois.jsonl.gz`: the
  region's points of interest (castles, viewpoints, caves, waterfalls, technical and military heritage, museums,
  abandoned places, sacral sites, memorials, other historic sites, peaks and rocks, passes), about 5 MB for Czechia. A
  release is never changed; the newest two of each region are kept.
- **`poi-manifest.json`** in the release `manifest`, in the format of `manifest.json`, replaced by every POI build:
  <https://github.com/dvdmchl/trackpilot-routing-data/releases/download/manifest/poi-manifest.json>.

The pack is gzipped JSON lines: a header line (format version, region, OSM data time stamp, licence, attribution and
the link to this repository), then one POI per line with its OSM reference, position, categories, type, names, some
tags and the fields of its Wikidata item. The format is described in trackpilot-android,
`docs/architecture/poi-pack-format.md`; the tag mapping is [`poi/taxonomy.py`](poi/taxonomy.py).

[`.github/workflows/build-pois.yml`](.github/workflows/build-pois.yml) runs every Monday, apart from the tile build,
and by hand (`gh workflow run build-pois.yml -f region=<id>`):

1. runs the tests of the build (`python -m unittest` in `poi/`, on the small extract `poi/testdata/fixture.osm`);
2. downloads the region's extract from Geofabrik (or openstreetmap.fr);
3. `poi/build_pack.py` writes a small extract with only the objects of the taxonomy, because osmium would hold the position of every node in
   memory, more than 10 GB for Poland, reads them with [pyosmium](https://osmcode.org/pyosmium/) and asks
   Wikidata's entity API for the labels, short descriptions and Wikipedia article titles (Czech and English) of their
   items and for the facts that the app's audio guide tells (year, architect, style, height …), then for the labels of the
   items those facts link: 50 items per request, one request a second, User-Agent `TrackPilotPoiBuild/1.0` with this repository's URL,
   waiting on 429 and 5xx. Czechia takes about 45 minutes (34 for its 67 000 items, 8 for the 14 000 linked ones). With a
   generic User-Agent, Wikidata slowed a local run down to about 350 items a minute;
4. publishes the dated release, updates `poi-manifest.json` and deletes the region's POI releases beyond two. The tile
   releases are not touched.

To build a pack locally:

```sh
pip install osmium==4.4.0
cd poi && python -m unittest
python build_pack.py --region cz --extract czech-republic-latest.osm.pbf --output pois.jsonl.gz \
    --wikidata-cache wikidata.json    # the cache keeps Wikidata's answers for the next run
```

The source of these workflows, `regions.json`, `release/`, `tiles/`, `poi/`, `map/`, `search/` and this README is `tools/routing-data/` in trackpilot-android; change it there
and copy it here. Its `test-fixture/` directory (the app's test data) is not copied.

## Vector maps

- **Dated releases** `map-<region>-<version>` (for example `map-cz-2026-12-22`) with one asset, `map.pmtiles`: the vector
  map of the region and about 30 km around it, zoom 0 to 14 (1.2 GB for Czechia as for Austria). A release is never changed; the newest
  two of each region are kept.
- **`map-manifest.json`** in the release `manifest`, in the format of `manifest.json`, replaced by every map build:
  <https://github.com/dvdmchl/trackpilot-routing-data/releases/download/manifest/map-manifest.json>.

The tiles have the [OpenMapTiles schema](https://openmaptiles.org/schema/) and two layers of our own (ADR-0015):

- `tp_road`: every road class with its exact `highway` value (`class`) from z8, track `grade` from z10, `surface` from z12.
  `closed` names who may not use the road according to OpenStreetMap, as letters: `m` motorcycle, `c` car, `b` bicycle,
  `f` foot (`mc` is closed to motor vehicles). It is there at all zooms and missing where nobody is banned. The most
  specific of `access`, `vehicle`, `motor_vehicle` and the vehicle's own tag decides; `no` and `private` ban everybody,
  `agricultural` and `forestry` only motor vehicles, and an untagged road bans nobody.
- `tp_waymarked`: waymarked hiking, cycling, MTB, horse and ski routes from z8.

[`.github/workflows/build-maps.yml`](.github/workflows/build-maps.yml) runs every Monday, apart from the other builds, and
by hand (`gh workflow run build-maps.yml -f region=<id>`):

1. runs the tests of the build (`map/MapBuildTest.java`);
2. downloads the extracts of the region and of its neighbours from Geofabrik, or from openstreetmap.fr where it has them;
3. `map/cut-area.sh` cuts the neighbours to `map/regions/<region>.poly` with osmium and joins them with the region;
4. `map/MapBuild.java` builds the file with [Planetiler](https://github.com/onthegomap/planetiler), limited to that area;
5. publishes the dated release, updates `map-manifest.json` and deletes the region's map releases beyond two. The build
   stops before publishing when the file is too large for a release asset (2 GiB).

`map/margin.py` writes the area of a new region: its border in OpenStreetMap moved out by 30 km. To build a map
locally (JDK 25, 6 GB of memory, 8 GB for Austria):

```sh
curl -LO https://github.com/onthegomap/planetiler/releases/download/v0.11.2/planetiler.jar
cd map && java -ea -cp ../planetiler.jar MapBuildTest.java && cd ..
bash map/cut-area.sh map/regions/cz.poly area.osm.pbf czech-republic-latest.osm.pbf bayern-latest.osm.pbf ...
java -Xmx6g -cp planetiler.jar map/MapBuild.java --download --osm_path=area.osm.pbf --polygon=map/regions/cz.poly \
    --output=cz.pmtiles    # --waymarked=false leaves the routes out, --closed=false the bans, --sea=true adds the sea (Poland)
```

## Search packs

- **Dated releases** `search-<region>-<version>` (for example `search-cz-2027-01-03`) with one asset, `search.tps`: the
  municipalities, their parts, streets and all house numbers of the region, in Czechia also the local names of hills, woods, fields,
  waters and the like. About 19 MB for Czechia with 3 million house numbers, 8 MB for Slovakia with 1.7 million, 12 MB for Austria with 2.5 million, 41 MB for Poland with 8.6 million. A release is never changed; the newest four of
  each region are kept.
- **Dated releases** `search-everyday-<region>-<version>` with one asset, `search.tps`: the shops, places to eat, drink and stay,
  filling and charging stations, health, repair, services, offices, banks and post offices of the region. About 1.6 MB for Czechia
  with 110 000 places; 2.5 MB for Slovakia with 64 000 and, from OpenStreetMap too, 130 000 local names; 3.8 MB for Austria with 164 000 and 106 000 local names; 6.5 MB for Poland with 357 000 and 132 000 local names. In the manifest they are the entry `<region>-everyday`. The newest four are kept.
- **`search-manifest.json`** in the release `manifest`, in the format of `manifest.json`, replaced by every search build:
  <https://github.com/dvdmchl/trackpilot-routing-data/releases/download/manifest/search-manifest.json>.

The format is described in trackpilot-android, `docs/architecture/search-pack-format.md`. A pack holds data of one licence
only; what is under another one goes into a pack of its own.

[`.github/workflows/build-search.yml`](.github/workflows/build-search.yml) is started by hand for now, there is no schedule. It is
apart from the other builds and makes one kind of pack for one country or for all, leaving everything else as it is:
`gh workflow run build-search.yml -f pack=addresses -f region=sk`, `-f pack=everyday`, `-f region=all`. When the published manifest cannot
be downloaded, it fails and does not start an empty one. For the addresses it:

1. runs the tests of the build (`python -m unittest` in `search/`, on the excerpts in `search/testdata/`);
2. downloads the sources (`search/build_search.py --download`). For Slovakia, Austria and Poland, `search/overture.py` reads the addresses from the newest
   release of [Overture Maps](https://docs.overturemaps.org/guides/addresses/) (35, 45 and 158 MB, only the rows of that country; a release is kept for about two months). For Czechia,
   `search/feeds.py` gets the newest files of the ČÚZK's ATOM feeds: the address points of
   [RÚIAN](https://atom.cuzk.gov.cz/RUIAN-CSV-ADR-ST/RUIAN-CSV-ADR-ST.xml) (63 MB, new on the 1st of each month) and the
   [Geonames](https://atom.cuzk.gov.cz/GEONAMES-GPKG/GEONAMES-GPKG.xml) (36 MB);
3. `search/build_search.py` writes the pack, unpacks it again and compares its counts with the sources. It fails when a source
   lacks a column or table or has far fewer rows than usual, so the last release and the manifest stay as they are.
   **Austria** also fails when Overture has read the register anew: its credit has to name the day of the data, which Overture does not
   have. `RECORD_DATE` in [`search/austria.py`](search/austria.py) says where to look it up;
4. publishes the dated release, updates `search-manifest.json` and deletes the region's search releases beyond four.

For the everyday places, steps 2 and 3 are: it downloads the region's extract from Geofabrik (or openstreetmap.fr),
and [`search/osm_places.py`](search/osm_places.py) writes a small extract with only the objects it needs, because osmium would hold the position of every
node in memory, more than 10 GB for Poland (now about 2 GB for any country). From it the build selects the places by their tags, leaves out those without a name and those mapped
twice, and everything beyond the state border, adds the local names of Slovakia, Austria and Poland (`search/osm_names.py`), writes the pack and reads it again. It fails when the extract has far fewer places than usual.

The Geonames are taken in S-JTSK (EPSG 5514). In their ETRS89 edition of December 2026 every point lies about 117 m to the
north-east; the S-JTSK edition agrees with OpenStreetMap.

To build a pack locally:

```sh
pip install pyproj==3.8.0 osmium==4.4.0 duckdb==2.0.1
cd search && python -m unittest
mkdir work && python build_search.py --region sk --sources work --download
python build_search.py --region sk --sources work --output search.tps
python osm_places.py --region cz --extract czech-republic-latest.osm.pbf --output everyday/search.tps
```

## Licence

The search pack of Czechia with the addresses is made from RÚIAN and the Geonames, © [ČÚZK](https://geoportal.cuzk.gov.cz), selected, combined and
converted to WGS 84. It is available under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), like its sources, as its header
and its release text say.

The search pack of Slovakia with the addresses is made from [Overture Maps](https://overturemaps.org), whose Slovak addresses are those of
the Ministerstvo vnútra Slovenskej republiky through [OpenAddresses](https://openaddresses.io), under
[CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/). The pack is under CC0 1.0 too.

The search pack of Austria with the addresses is made from the
[address register](https://www.bev.gv.at/Services/Produkte/Adressregister/Oesterreichisches-Adressregister.html) of the BEV, which Overture Maps has through
OpenAddresses: © Österreichisches Adressregister, Stichtagsdaten vom 01.04.2026, selected and combined, available under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

The search pack of Poland with the addresses is made from the state register of addresses (PRG) of the
[Główny Urząd Geodezji i Kartografii](https://www.geoportal.gov.pl/pl/dane/panstwowy-rejestr-granic-prg/), which Overture Maps has through OpenAddresses. There are
[no conditions to access and use](https://inspire.ec.europa.eu/metadata-codelist/ConditionsApplyingToAccessAndUse/noConditionsApply); the pack names the
source all the same and has no conditions of its own.

The tiles, the POI packs and the maps are derived from OpenStreetMap data, © OpenStreetMap contributors, available under the
[Open Database License (ODbL)](https://www.openstreetmap.org/copyright). So are the search packs of everyday places. Each POI pack
and each of those search packs is a derivative database and is published under the [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/); its header and its release text
say so. So is each map, whose design follows the OpenMapTiles schema (© [OpenMapTiles](https://www.openmaptiles.org/),
CC BY 4.0) and which also contains Natural Earth data (public domain). The labels, descriptions and article titles in the packs come from [Wikidata](https://www.wikidata.org/)
(CC0). The workflows and scripts are MIT licensed like the app.
