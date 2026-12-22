#!/bin/sh
cd /root/spike92
OUT=${1:-samples.txt}
: > "$OUT"
i=0
while [ $i -lt ${2:-14} ]; do
  echo "=== t=$(date +%s)" >> "$OUT"
  CHOWN=1 BASE=/var/run/kamailio python3 -I rpc_probe.py dlg.list >> "$OUT"
  python3 -I rtpp_probe.py I >> "$OUT"
  python3 -I rtpp_probe.py Ib >> "$OUT"
  i=$((i+1)); sleep 2
done
