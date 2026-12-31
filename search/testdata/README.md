# Test data of the search pack

Small excerpts of real data, for the tests of the build and of the app's reader:

- `ruian.csv`: rows of RÚIAN (30 November 2026) and `geonames.tsv`: names of the Geonames (17 December 2026), © ČÚZK,
  CC BY 4.0, selected; the CSV is converted to UTF-8, the points of the Geonames are written as numbers.
- `slovakia.tsv`: addresses of Slovakia from Overture Maps 2026-12-16.0 (Ministerstvo vnútra Slovenskej republiky,
  OpenAddresses), CC0 1.0.
- `everyday.osm`: a few made-up objects with the tags of OpenStreetMap, on both sides of a made-up border.
- `cz-small.tps`, `sk-small.tps`: the packs made of them by `python test_build_search.py --write`.
