#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
exec 9>run.lock
flock -n 9 || { echo "Run already active."; exit 73; }
if [ -e run.exit ] && [ "$(cat run.exit)" = "0" ]; then echo "Batch already complete."; exit 0; fi
finish() { result=$?; printf '%s\n' "$result" >run.exit.tmp; mv run.exit.tmp run.exit; date -u '+%FT%TZ' >finished.utc; }
trap finish EXIT
date -u '+%FT%TZ' >launch.utc
image="ghcr.io/scaleapi/swe-bench_pro-v2:$(sed -n '4p' ../h0-train2-probe/train2.txt)"
expected='sha256:90940e921f7d3035aacf03b8c5536fb3b150214156e348d1f0368c072a2b1924'
index='sha256:4105eaaf0d03d1dfd98bb81e8e703c09c73e8f5928e05316d80f8dba59884597'
for n in $(seq 1 260); do
  if found=$(docker image inspect --format '{{.Os}}/{{.Architecture}} {{.Id}}' "$image" 2>/dev/null); then break; fi
  if [ "$n" = 1 ]; then echo "Waiting for the v1 offline probe image."; fi
  sleep 5
done
[ "${found:-}" = "linux/amd64 $expected" ] || [ "${found:-}" = "linux/amd64 $index" ] || { echo 'Offline image mismatch or absent.'; exit 72; }
echo "Offline image OK $found"
./python.sh preflight.py | tee preflight-final.log
date -u '+%FT%TZ' >started.utc
./python.sh run.py --run --workers ds plus --limit 12 --out-dir "$PWD"
date -u '+%FT%TZ'
