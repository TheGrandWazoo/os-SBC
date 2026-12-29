#!/bin/sh
# Undo fw-apply.sh: drop the alias and render the plugin's own config again.
# Run as root: ssh root@<firewall> sh -s < fw-restore.sh
configctl template reload OPNsense/SBC
configctl sbc restart
ifconfig vtnet1 inet 192.168.202.2 -alias
sleep 3
ifconfig vtnet1 | grep "inet "
grep -n "tcp_reuse_port" /usr/local/etc/kamailio/kamailio.cfg
sockstat -46l | grep kamailio | awk '{print $5, $6}' | sort -u
