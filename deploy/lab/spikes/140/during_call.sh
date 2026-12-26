#!/bin/sh
# spike 140: while one call is up, read topos' stored records, the dialog
# and the live view; then end the call with dlg.end_dlg, capturing WAN and LAN.
D=/root/spike140
tcpdump -U -i vtnet1 -nn -s0 -w $D/lan.pcap 'port 5060 or port 5062' > /dev/null 2>&1 &
tl=$!
tcpdump -U -i vtnet0 -nn -s0 -w $D/wan-bye.pcap 'port 5060' > /dev/null 2>&1 &
tw=$!
sleep ${1:-8}
echo "== tables"; kamcmd htable.listTables | grep -A6 -E "topos_(dialog|transaction)" | grep -E "name|autoexpire|dbmode|size"
echo "== topos_dialog"; kamcmd htable.dump topos_dialog | head -30
echo "== topos_transaction count"; kamcmd htable.dump topos_transaction | grep -c name
echo "== dlg"; kamcmd dlg.list > $D/list.txt; grep -E "state:|timeout:|lifetime:|sbc_|contact:" $D/list.txt | head -16
echo "== live"; configctl sbc live calls | head -c 600; echo
pick=$(awk '/h_entry:/ {e=$2} /h_id:/ {i=$2} /state:/ && $2==4 {print e, i; exit}' $D/list.txt)
he=${pick% *}; hi=${pick#* }
[ -n "$he" ] && { date -u; kamcmd dlg.end_dlg "$he" "$hi"; }
sleep 4
echo "== dialogs left: $(kamcmd dlg.list | grep -c h_entry)"
echo "== relay: $(configctl sbc live stats | sed -n 's/.*"relay_sessions": \([0-9]*\).*/\1/p')"
kill $tl $tw
