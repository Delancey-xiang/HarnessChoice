set -eu
docker version --format '{{.Server.Version}} {{.Server.Arch}}'
docker compose version
docker buildx version
tag=$(awk '/^FROM /{print $2}' v2/tasks/*/environment/Dockerfile)
docker pull --platform linux/amd64 "$tag"
docker image inspect "$tag" --format '{{.Os}}/{{.Architecture}} {{.Id}} {{.RepoDigests}}'
