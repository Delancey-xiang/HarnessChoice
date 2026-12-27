#!/bin/bash
set -eu
cd "$(dirname "$0")"
base=/home/vipuser/swe-step0
export PYTHONPATH="$base/src:$base/pro/ahe-balanced:$base/pro/baseline42/pkg:$base/pro/native-amd64-6urJlLsB/offline/pkg"
exec "$base/pro/native-amd64-6urJlLsB/nativepy/python/bin/python3" -B -u "$@"
