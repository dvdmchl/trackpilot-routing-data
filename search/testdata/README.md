# Test data of the search pack

Small excerpts of real data, for the tests of the build and of the app's reader:

- `ruian.csv`: rows of RÚIAN (30 November 2026) and `geonames.tsv`: names of the Geonames (17 December 2026), © ČÚZK,
  CC BY 4.0, selected; the CSV is converted to UTF-8, the points of the Geonames are written as numbers.
- `slovakia.tsv`: addresses of Slovakia from Overture Maps 2026-12-16.0 (Ministerstvo vnútra Slovenskej republiky,
  OpenAddresses), CC0 1.0.
- `austria.tsv`: addresses of Austria from Overture Maps 2026-12-16.0, © Österreichisches Adressregister, Stichtagsdaten vom
  01.04.2026 (OpenAddresses), CC BY 4.0, selected.
- `poland.tsv`: addresses of Poland from Overture Maps 2026-12-16.0 (Główny Urząd Geodezji i Kartografii, state register of borders,
  through OpenAddresses), "No conditions to access and use", selected.
- `everyday.osm`: a few made-up objects with the tags of OpenStreetMap, around the made-up borders of four countries.
- `cz-small.tps`, `sk-small.tps`, `at-small.tps`, `pl-small.tps`: the packs made of them by `python test_build_search.py --write`.
