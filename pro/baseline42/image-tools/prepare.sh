set -eu
cd "$B/image-tools"
if ! test -x crane; then
  python3 - <<'PY'
import shutil, urllib.request
url = "https://github.com/google/go-containerregistry/releases/download/v0.21.6/go-containerregistry_Linux_x86_64.tar.gz"
with urllib.request.urlopen(url,timeout=30) as response, open("crane-release.tgz","wb") as output:
    shutil.copyfileobj(response,output)
PY
  tar -xzf crane-release.tgz crane
fi
./crane version
./crane pull --help | sed -n '/format string/p'
