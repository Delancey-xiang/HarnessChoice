set -eu
cd "$B"
until test -s images/1.ok; do
  pgrep -f "^docker pull .*$(head -1 train1.txt)$" >/dev/null || { echo "Check first pull"; exit 1; }
  sleep 10
done
python3 probe.py "ghcr.io/scaleapi/swe-bench_pro-v2:$(head -1 train1.txt)" >probe1.log 2>&1
python3 -u one.py L 1

