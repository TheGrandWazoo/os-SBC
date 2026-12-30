#!/bin/sh
# Undo pbx-apply.sh.
# Run as a sudoer: ssh <user>@<freepbx> sh -s < pbx-restore.sh
set -e
sudo -n cp -p /root/spike172/pjsip_custom.conf.orig /etc/asterisk/pjsip_custom.conf
sudo -n asterisk -rx "module reload res_pjsip.so"
sudo -n asterisk -rx "module reload res_pjsip_endpoint_identifier_ip.so"
sleep 2
sudo -n asterisk -rx "pjsip show identifies" | grep -i match
