#!/bin/sh
cd /root/spike92
export CHOWN=1 BASE=/var/run/kamailio
python3 -I rpc_probe.py stats.get_statistics core: dialog: shmem: sl:
python3 -I rpc_probe.py htable.stats
python3 -I rpc_probe.py htable.dump ipban
