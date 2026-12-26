#!/bin/bash
set -eu
umask 077
cd "$(dirname "$0")"
pro="$(dirname "$PWD")"
export N="$pro/native-amd64-6urJlLsB"
export B="$pro/baseline42"
export PATH="$N/nativepy/python/bin:$PATH"
export PYTHONPATH="$pro/../src:$pro/..:$pro/stage1-h0-train20:$pro/stage2-train20:$B:$B/pkg:$N/offline/pkg:$N/v2/tooling"
export HARBOR_TELEMETRY=0 LITELLM_LOCAL_MODEL_COST_MAP=True HF_HUB_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1
exec "$N/nativepy/python/bin/python3" -B -u "$@"
