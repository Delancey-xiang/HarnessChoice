seq 2 10 | xargs -P 2 -n 1 bash -c 'i=$1; test $(df -Pk . | tail -1 | tr -s " " | cut -d" " -f4) -gt 26214400 && bash pull.sh "$i" >"images/$i.log" 2>&1 || echo "$i" >> images/errors' _
