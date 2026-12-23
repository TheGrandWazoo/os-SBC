#!/bin/sh
# spike 125: end every call the SBC holds, as the #120 stop helper would.
# Answered (state 3, 4): dlg.end_dlg. Ringing (1, 2): tm.cancel. 5: skip.
kamcmd dlg.list > /root/spike125/listall.txt
awk '/h_entry:/ {e=$2} /h_id:/ {i=$2} /call-id:/ {c=$2} /state:/ {s=$2}
     /cseq:/ && !q[e" "i]++ {print s, e, i, c, $2}' /root/spike125/listall.txt > /root/spike125/calls.txt
echo "calls:"; cat /root/spike125/calls.txt
tcpdump -i vtnet0 -nn -s0 -A -c 30 'port 5060' > /root/spike125/wanall.txt 2>/dev/null &
tw=$!
tcpdump -i vtnet1 -nn -s0 -A -c 200 'udp' > /root/spike125/lanall.txt 2>/dev/null &
tl=$!
sleep 1
date -u
while read s e i c q; do
  case "$s" in
  3|4) echo "end $c"; kamcmd dlg.end_dlg "$e" "$i" ;;
  1|2) echo "cancel $c"; kamcmd tm.cancel "$c" "s:$q" ;;
  esac
done < /root/spike125/calls.txt
sleep 3
kill $tw $tl 2>/dev/null
for f in wanall lanall; do echo "== $f"; grep -a " IP .*SIP" /root/spike125/$f.txt | head -16; done
echo "dialogs left: $(kamcmd dlg.list | grep -c h_entry)"
