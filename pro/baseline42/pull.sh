set -eu
cd "$B"
i=$1
t=$(sed -n "${i}p" train1.txt)
image=$(awk '/^docker_image =/ {gsub(/"/,"",$3);print $3}' "$V2/v2/tasks/$t/task.toml")
test "$image" = "ghcr.io/scaleapi/swe-bench_pro-v2:$t"
if ! docker image inspect "$image" >/dev/null 2>&1; then
  docker pull --platform linux/amd64 "$image"
fi
docker image inspect "$image" --format '{{.Os}}/{{.Architecture}} {{.Size}}' >images/$i.ok
