set -eu
cd "$B"
pid=$(cat images/8.1ms.pid)
while kill -0 "$pid" 2>/dev/null && ! test -s images/8.ok; do sleep 10; done
if ! test -s images/8.ok; then
  timeout 10800 bash image-tools/pull-1ms.sh 8
fi
