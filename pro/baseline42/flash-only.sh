set -eu
while :; do
  remaining=0
  for index in 8 10; do
    printf -v job 'L%02d' "$index"
    if test -e "runs/$job"; then
      python3 - "$job" <<'PY'
import sys
from batch import completed
assert completed(sys.argv[1])
PY
      continue
    fi
    remaining=1
    test -s "images/$index.ok" || continue
    if test -e "$job.log"; then
      echo "Inspect previous $job launch before continuing."
      exit 1
    fi
    awk '/^MemAvailable:/{ok=$2>=2097152} END{exit !ok}' /proc/meminfo
    test "$(df -Pk . | awk 'NR==2 {print $4}')" -gt 15728640
    image="ghcr.io/scaleapi/swe-bench_pro-v2:$(sed -n "${index}p" train1.txt)"
    echo "preflight $job"
    python3 probe.py "$image" >"probe-$job.log" 2>&1
    echo "start $job"
    python3 -u one.py L "$index" >"$job.log" 2>&1
    python3 - "$job" <<'PY'
import sys
from batch import completed
assert completed(sys.argv[1])
PY
    echo "done $job"
  done
  if test "$remaining" = 0; then
    echo "Flash complete"
    break
  fi
  sleep 15
done

