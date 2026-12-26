#!/bin/bash
set -eu
cd "$(dirname "$0")"
native=../native-amd64-6urJlLsB
export PYTHONPATH="../../src:../ahe-balanced:../baseline42/pkg:$native/offline/pkg"
exec "$native/nativepy/python/bin/python3" -B -u "$@"
