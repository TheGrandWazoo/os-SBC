# Lab carrier profiles

> **In short:** Profiles that imitate a carrier's SIP habits, so a carrier
> problem can be reproduced in the lab and kept as a regression test (#58,
> DES-SBC-0002). `carrier_sim.py` plays the carrier and the PBX side and
> checks that every RTP packet comes back through the SBC's relay. No
> credentials or real numbers go in here (THR-SBC-0023).

## The simulator

`carrier_sim.py` needs only Python 3.11 or later, with no packages. Copy it to the
SIP host (`debian@192.168.70.42`) and to FreePBX (`debian@192.168.70.41`).

| Role | Runs on | Plays |
|---|---|---|
| `carrier-answer` | SIP host | a carrier answering an outbound call: optional 183 with early media, 200, optional re-INVITE, each from its own media address |
| `carrier-call` | SIP host | a carrier calling the PBX (7000 echoes), with SDP and RTP addresses chosen separately |
| `pbx-call` | FreePBX | the PBX placing an outbound call, echoing RTP from the first packet |

`--attacker ADDR` sprays the relay port from another address and reports
whether it received any audio (S-5, RTP bleed). `-v` prints each SIP
message's first line.

Each phase prints `PASS` or `FAIL`. The exit status is 0 when every phase
passed, 1 when one failed, and 2 when the call itself failed.

## Profiles

| Profile | Imitates | Tests |
|---|---|---|
| [split-media](split-media/README.md) | AT&T style: media servers separate from signalling, media moving at 183, 200 and re-INVITE | I-TRK-4, I-TRK-5, I-TRK-6, S-5 |

To add a profile, make a folder named after the carrier's behaviour, write
down what it imitates and where that came from (a capture with private
details removed, or the carrier's interop guide), and give the commands that
reproduce it.
