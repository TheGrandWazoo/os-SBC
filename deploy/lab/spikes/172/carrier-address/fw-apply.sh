#!/bin/sh
# Spike ADR-SBC-0022 on the lab firewall: add the carrier LAN address as a
# runtime IP alias and run Kamailio with the hand-patched config.
# Run as root: ssh root@<firewall> sh -s < fw-apply.sh
# Needs /root/spike172/kamailio.cfg.spike: the live kamailio.cfg with
# kamailio-carrier-address.patch applied. Undo with fw-restore.sh.
set -e
mkdir -p /root/spike172
cp -p /usr/local/etc/kamailio/kamailio.cfg /root/spike172/kamailio.cfg.orig
ifconfig vtnet1 inet 192.168.202.2/32 alias
ifconfig vtnet1 | grep "inet 192.168.202"
cp /root/spike172/kamailio.cfg.spike /usr/local/etc/kamailio/kamailio.cfg
if ! kamailio -c -f /usr/local/etc/kamailio/kamailio.cfg > /root/spike172/check.log 2>&1; then
    echo "config FAILED"
    tail -5 /root/spike172/check.log
    cp -p /root/spike172/kamailio.cfg.orig /usr/local/etc/kamailio/kamailio.cfg
    exit 1
fi
/usr/local/etc/rc.d/kamailio restart > /dev/null 2>&1
sleep 2
sockstat -l | grep kamailio | grep "192.168.202" | awk '{print $5, $6}' | sort -u
