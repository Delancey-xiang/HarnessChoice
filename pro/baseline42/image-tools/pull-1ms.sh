set -eu
cd "$B"
i=$1
read -r digest config <"image-tools/manifests/$i.mirror-match"
id=$(sed -n "${i}p" train1.txt)
name="ghcr.io/scaleapi/swe-bench_pro-v2:$id"
mirror="ghcr.1ms.run/scaleapi/swe-bench_pro-v2@$digest"
if ! test -s "images/$i.ok"; then
  docker pull --platform linux/amd64 "$mirror"
  format='{{.Os}}/{{.Architecture}} {{.Id}}'
  test "$(docker image inspect "$mirror" --format "$format")" = "linux/amd64 $config"
  docker image tag "$mirror" "$name"
  test "$(docker image inspect "$name" --format "$format")" = "linux/amd64 $config"
  docker image inspect "$name" --format '{{.Os}}/{{.Architecture}} {{.Size}}' >"images/$i.mirror-ready"
  mv "images/$i.mirror-ready" "images/$i.ok"
fi
printf '%s verified via %s\n' "$name" "$digest"
