set -eu
cd "$B"
i=$1
read -r digest _ <"image-tools/manifests/$i.mirror-match"
id=$(sed -n "${i}p" train1.txt)
name="ghcr.io/scaleapi/swe-bench_pro-v2:$id"
mirror="ghcr.1ms.run/scaleapi/swe-bench_pro-v2@$digest"
format='{{.Os}}/{{.Architecture}} {{.Descriptor.digest}}'
test "$(docker image inspect --platform linux/amd64 "$mirror" --format "$format")" = "linux/amd64 $digest"
docker image tag "$mirror" "$name"
test "$(docker image inspect --platform linux/amd64 "$name" --format "$format")" = "linux/amd64 $digest"
docker image inspect --platform linux/amd64 "$name" --format '{{.Os}}/{{.Architecture}} {{.Size}}' >"images/$i.mirror-ready"
mv "images/$i.mirror-ready" "images/$i.ok"
printf '%s verified with manifest %s\n' "$name" "$digest"
