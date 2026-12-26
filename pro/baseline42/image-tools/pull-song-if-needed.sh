set -eu -o pipefail
cd "$B"
i=10
upstream_pid=$(cat "images/$i.direct-resume.pid")
while kill -0 "$upstream_pid" 2>/dev/null && ! test -s "images/$i.ok"; do sleep 10; done
test -s "images/$i.ok" && exit 0
read -r digest _ <"image-tools/manifests/$i.mirror-match"
id=$(sed -n "${i}p" train1.txt)
repo="ghcr.io/scaleapi/swe-bench_pro-v2"
layout="$B/image-tools/$i-song-oci"
HTTPS_PROXY=socks5h://127.0.0.1:32739 NO_PROXY=ghcr.io   "$B/image-tools/crane" pull --format=oci --platform=linux/amd64 "$repo@$digest" "$layout"
python3 - "$layout/index.json" "$digest" <<'PY'
import json,sys
from pathlib import Path
index=json.loads(Path(sys.argv[1]).read_text())
assert any(row["digest"]==sys.argv[2] for row in index["manifests"])
PY
tar -C "$layout" -cf - . | docker image load
test "$(docker image inspect --platform linux/amd64 "$digest" --format '{{.Os}}/{{.Architecture}} {{.Descriptor.digest}}')" = "linux/amd64 $digest"
docker image tag "$digest" "$repo:$id"
docker image inspect "$repo:$id" --format '{{.Os}}/{{.Architecture}} {{.Size}}' >"images/$i.song-ready"
mv "images/$i.song-ready" "images/$i.ok"
