set -eu
root="$(cd "$(dirname "$0")" && pwd)"
base="$root/../baseline42"
native="$root/../native-amd64-6urJlLsB"
cd "$root"
test -s preflight.ok
test -s images/03.ok
test -s images/04.ok
test -s "$HOME/.swe-b42-key"
export N="$native"
export V2="$root/upstream"
export PATH="$native/nativepy/python/bin:$PATH"
export PYTHONPATH="$base:$HOME/swe-step0:$base/pkg:$HOME/swe-step0/src:$native/offline/pkg"
mkdir -m 700 session
for role_index in L03 S03 L04 S04; do
    role=${role_index:0:1}
    number=$((10#${role_index:1}))
    printf '%s start %s\n' "$(date +%FT%T%z)" "$role_index"
    rc=0
    python3 -B -u run_candidate.py "$role" "$number" >"session/$role_index.log" 2>&1 || rc=$?
    printf '%s\n' "$rc" >"session/$role_index.exit"
    printf '%s finish %s exit=%s\n' "$(date +%FT%T%z)" "$role_index" "$rc"
done
