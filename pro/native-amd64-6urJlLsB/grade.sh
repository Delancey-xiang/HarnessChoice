set -eu
. ./localenv
test "$(cat pull.rc)" = 0
tag=$(awk '/^FROM /{print $2}' v2/tasks/*/environment/Dockerfile)
docker image inspect "$tag" --format '{{.Os}}/{{.Architecture}} {{.Id}} {{.RepoDigests}}' | tee image.txt
grep -q '^linux/amd64 ' image.txt
grep -q 'sha256:2c6d53c235a04be7c6f188bf7004a9bc3b94a1f7ad058ae43b786259dbe0123f' image.txt
docker run --rm --pull=never --network none "$tag" sh -ec 'uname -m; cd /app; git rev-parse HEAD; python --version' >baseline.txt
cat baseline.txt
grep -qx df29852f3a48160e1a60635692c202531dd8b14a baseline.txt
python3 -u replay.py
