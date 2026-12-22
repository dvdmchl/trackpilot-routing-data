#!/usr/bin/env bash
# Joins a region's extract with the strips of its neighbours that the region's map reaches into (trackpilot-android
# #243): the map ends about 30 km behind the border, not at it. Needs osmium-tool.
#
#   cut-area.sh <area.poly> <output.osm.pbf> <region.osm.pbf> <neighbour.osm.pbf>...
#
# The region's own extract is taken whole; Planetiler limits the tiles to the area (--polygon).
set -euo pipefail

area=$1 output=$2 region=$3
shift 3
strips=$(mktemp -d -p "$(dirname "$output")")
trap 'rm -rf "$strips"' EXIT

parts=("$region")
for neighbour in "$@"; do
  strip="$strips/$(basename "$neighbour")"
  # "smart" keeps ways and multipolygons that cross the edge complete, so no lake or forest falls apart there.
  osmium extract --no-progress --strategy smart --polygon "$area" --output "$strip" "$neighbour"
  parts+=("$strip")
done
osmium merge --no-progress --overwrite --output "$strips/merged.osm.pbf" "${parts[@]}"
# Extracts of different days hold an object at the border in several versions; only the newest may stay.
osmium time-filter --no-progress --overwrite --output "$output" "$strips/merged.osm.pbf"
