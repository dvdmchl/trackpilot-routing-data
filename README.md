# TrackPilot routing data

Offline routing tiles for the [TrackPilot](https://github.com/dvdmchl/trackpilot-android) Android app: Valhalla tile
extracts per region, built from OpenStreetMap data (decision: ADR-0011 and issue #88 of trackpilot-android). This
repository holds only the build workflow and its releases; there is no server.

## What is published

- **Dated releases** `<region>-<version>` (for example `cz-2026-11-30`) with one asset, `valhalla_tiles.tar`: the
  tile extract written by `valhalla_build_extract`. A release is never changed after it is published; a new build is a
  new release. The newest four of each region are kept, older ones are deleted.
- **The release `manifest`** with the asset `manifest.json`, replaced by every build. The app reads it from
  <https://github.com/dvdmchl/trackpilot-routing-data/releases/download/manifest/manifest.json>:

  ```json
  {"format": 1, "regions": [{"id": "cz", "name": "Czechia", "version": "2026-11-30",
    "url": "https://github.com/dvdmchl/trackpilot-routing-data/releases/download/cz-2026-11-30/valhalla_tiles.tar",
    "size": 691000000, "sha256": "<64 hex digits>"}]}
  ```

  `version` is the build date (a second build on the same day adds the run number, `2026-11-30.17`) and compares as
  text. The app checks `size` and `sha256` before it uses a file. The format is described in trackpilot-android,
  `docs/architecture/offline-data.md`.

## Build

[`.github/workflows/build-tiles.yml`](.github/workflows/build-tiles.yml) runs every Monday and by hand
(Actions > Build routing tiles > Run workflow, or `gh workflow run build-tiles.yml`):

1. downloads the region's extract from [Geofabrik](https://download.geofabrik.de/) (Czech Republic:
   `europe/czech-republic-latest.osm.pbf`);
2. builds timezones, admin areas, tiles and the tile extract with the Valhalla Docker image pinned in the workflow
   (`ghcr.io/valhalla/valhalla:3.9.3`); it is upgraded only together with valhalla-mobile in the app;
3. publishes the dated release and updates `manifest.json`, keeping the other regions in it;
4. deletes the oldest dated releases of the region beyond four.

A region is one entry of the workflow's matrix (id, name, Geofabrik URL). The tiles have no elevation yet (ADR-0011).

The source of this workflow and README is `tools/routing-data/` in trackpilot-android; change it there and copy it here.

## Licence

The tiles are derived from OpenStreetMap data, © OpenStreetMap contributors, available under the
[Open Database License (ODbL)](https://www.openstreetmap.org/copyright). The workflow is MIT licensed like the app.
