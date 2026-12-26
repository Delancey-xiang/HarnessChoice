set -eu
cd "$B"
read -r digest _ <"image-tools/manifests/8.mirror-match"
pattern="^docker pull --platform linux/amd64 ghcr\.1ms\.run/scaleapi/swe-bench_pro-v2@$digest$"
while ! test -s images/8.ok && pgrep -f "$pattern" >/dev/null; do sleep 6; done
if ! test -s images/8.ok; then
  bash image-tools/promote-1ms.sh 8
fi
