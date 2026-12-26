cd "$B"
while ! test -e monitor.stop; do
  awk '/^MemTotal:/{t=$2}/^MemAvailable:/{print systime(),t-$2,$2}' /proc/meminfo | tr '\n' ' ' >>resources.tsv
  df -Pk . |tail -1 | awk '{print $3,$4}' >>resources.tsv
  sleep 5
done
