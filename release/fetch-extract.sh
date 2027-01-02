#!/usr/bin/env bash
# Downloads an OpenStreetMap extract of regions.json (trackpilot-android #288):
#
#   fetch-extract.sh <path at Geofabrik>[=<path at openstreetmap.fr>] <output.osm.pbf>
#   fetch-extract.sh <path at Geofabrik>[=<path at openstreetmap.fr>] <output.poly>      # its outline instead
#
# The paths are below europe/; one that begins with a slash is not (`/russia/kaliningrad`).
#
# Geofabrik refuses connections from the runners at times (December 2026), or sends so slowly that a build would run out of
# time (160 kB/s on 2027-01-01): after three attempts the same extract from openstreetmap.fr is taken, where it has one.
# Prints the URL that was used. With SOURCE=geofabrik or SOURCE=mirror only that one is asked: extracts that are joined
# have to come from one place (#287).
set -euo pipefail

extract=$1 output=$2
below_europe() { if [[ "$1" == /* ]]; then echo "${1#/}"; else echo "europe/$1"; fi; }
first=$(below_europe "${extract%%=*}") second=$(below_europe "${extract#*=}")
if [[ "$output" == *.poly ]]; then
  geofabrik="https://download.geofabrik.de/$first.poly"
  mirror="https://download.openstreetmap.fr/polygons/$second.poly"
else
  geofabrik="https://download.geofabrik.de/$first-latest.osm.pbf"
  mirror="https://download.openstreetmap.fr/extracts/$second-latest.osm.pbf"
fi
fetch() { curl --fail --location --silent --show-error --retry-delay 60 --retry-all-errors "${@:2}" -o "$output" "$1"; }
# Where there is a mirror, an attempt ends when less than 1 MB/s came for a minute.
patience=(--retry 5)
if [[ "$extract" == *=* ]]; then patience=(--retry 2 --speed-limit 1000000 --speed-time 60); fi

if [[ "${SOURCE:-}" != mirror ]] && fetch "$geofabrik" "${patience[@]}"; then
  echo "$geofabrik"
elif [[ "${SOURCE:-}" != geofabrik && "$extract" == *=* ]]; then
  echo "::warning::$geofabrik not available, taking $mirror" >&2
  fetch "$mirror" --retry 5
  echo "$mirror"
else
  echo "The extract $extract is not available from ${SOURCE:-Geofabrik}" >&2
  exit 1
fi
