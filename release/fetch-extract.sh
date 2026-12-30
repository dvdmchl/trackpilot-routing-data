#!/usr/bin/env bash
# Downloads an OpenStreetMap extract of regions.json (trackpilot-android #288):
#
#   fetch-extract.sh <path at Geofabrik>[=<path at openstreetmap.fr>] <output.osm.pbf>
#   fetch-extract.sh <path at Geofabrik>[=<path at openstreetmap.fr>] <output.poly>      # its outline instead
#
# Geofabrik refuses connections from the runners at times (December 2026): the same extract from openstreetmap.fr is taken
# then, where it has one. Prints the URL that was used. With SOURCE=geofabrik or SOURCE=mirror only that one is asked: extracts
# that are joined have to come from one place (#287).
set -euo pipefail

extract=$1 output=$2
if [[ "$output" == *.poly ]]; then
  geofabrik="https://download.geofabrik.de/europe/${extract%%=*}.poly"
  mirror="https://download.openstreetmap.fr/polygons/europe/${extract#*=}.poly"
else
  geofabrik="https://download.geofabrik.de/europe/${extract%%=*}-latest.osm.pbf"
  mirror="https://download.openstreetmap.fr/extracts/europe/${extract#*=}-latest.osm.pbf"
fi
fetch() { curl --fail --location --silent --show-error --retry 5 --retry-delay 60 --retry-all-errors -o "$output" "$1"; }

if [[ "${SOURCE:-}" != mirror ]] && fetch "$geofabrik"; then
  echo "$geofabrik"
elif [[ "${SOURCE:-}" != geofabrik && "$extract" == *=* ]]; then
  echo "::warning::$geofabrik not available, taking $mirror" >&2
  fetch "$mirror"
  echo "$mirror"
else
  echo "The extract $extract is not available from ${SOURCE:-Geofabrik}" >&2
  exit 1
fi
