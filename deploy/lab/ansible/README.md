# Lab Ansible

> **In short:** After `terraform apply` and the OPNsense first boot
> ([RB-SBC-0003](../../../docs/runbooks/RB-SBC-0003-lab-opnsense-first-boot.md)),
> `ansible-playbook site.yml` installs FreePBX 17 and the SIP test tools.
> Terraform writes `inventory.yml`; `inventory.example.yml` shows its shape.

```sh
cd deploy/lab/ansible
export ANSIBLE_CONFIG="$PWD/ansible.cfg"
ansible-playbook site.yml
```

`ANSIBLE_CONFIG` is needed when the checkout is on a Windows drive under
WSL (`/mnt/c/...`): every directory there looks world-writable, and Ansible
then ignores `ansible.cfg` in the current directory for safety.

| Playbook | Host | What it does |
|---|---|---|
| `freepbx.yml` | `sbc-lab-freepbx` | Sangoma's FreePBX 17 installer (pinned commit and checksum, open-source modules only, 20–40 minutes); nftables drops SIP and RTP on the management interface so the lab PBX never meets the real phones on the voice VLAN |
| `siptools.yml` | `sbc-lab-siptools` | SIPp (`sip-tester`), sngrep, SIPVicious, nmap, tcpdump; remote-phone addresses 198.51.100.11–.19 on lab-WAN; `sip-probe` from os-SBC's tests |

The OPNsense VM is set up by hand once (RB-SBC-0003); this directory does
not configure it yet.

Configuring FreePBX for the tests (extensions with Path, the trunk port, a
trunk towards the SBC) belongs to spike #9; its files and steps are in
`deploy/lab/spikes/9/README.md`.

A quick check that the SBC answers, from the SIP host:

```sh
sip-probe --host 198.51.100.1 --expect 200
sip-probe --host 198.51.100.1 --bind 198.51.100.11 --expect 200
```

The first sends from the host's own lab address (198.51.100.10). The second
sends as a "remote phone". Rerun `siptools.yml` to pick up a newer
`sip-probe`.
