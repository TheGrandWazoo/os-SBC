#!/bin/sh
# Spike ADR-SBC-0022 on the lab FreePBX: identify the carrier trunk by the
# carrier LAN address only, and send to it on 5060.
# Run as a sudoer: ssh <user>@<freepbx> sh -s < pbx-apply.sh
# Undo with pbx-restore.sh.
set -e
F=/etc/asterisk/pjsip_custom.conf
sudo -n mkdir -p /root/spike172
sudo -n cp -p $F /root/spike172/pjsip_custom.conf.orig
sudo -n sed -i -e 's/^transport=transport-trunk$/transport=0.0.0.0-udp/' \
  -e 's#^contact=sip:192.168.202.1:5062$#contact=sip:192.168.202.2:5060#' \
  -e 's/^match=192.168.202.1:5062$/match=192.168.202.2/' $F
sudo -n diff /root/spike172/pjsip_custom.conf.orig $F || true
# "pjsip reload" did not apply the identify change in the lab; reload the
# modules instead.
sudo -n asterisk -rx "module reload res_pjsip.so"
sudo -n asterisk -rx "module reload res_pjsip_endpoint_identifier_ip.so"
sleep 2
sudo -n asterisk -rx "pjsip show identifies" | grep -i match
