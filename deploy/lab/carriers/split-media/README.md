# Profile: split media (AT&T style)

> **In short:** A carrier that signals from one address and sends media
> from others, and moves its media during the call: early media in the 183
> from one server, the 200 OK from a second, a re-INVITE to a third.
> Built from Kevin's description of AT&T SIP trunks (#48), not from a
> capture. Results: RES-SBC-0004.

## Addresses (lab-WAN)

| Address | Role |
|---|---|
| 198.51.100.10:5060 | signalling (the lab trunk) |
| 198.51.100.13 | media server A: 183 early media; the inbound SDP |
| 198.51.100.14 | media server B: the 200 OK; inbound RTP in the asymmetric case |
| 198.51.100.15 | media server C: after the re-INVITE |
| 198.51.100.19 | attacker (S-5) |

The SBC must have a trunk at 198.51.100.10 (address or inbound networks).
Don't run phone tests at the same time: the phones use .11 to .19 too.

## Run it

Outbound, media moves at 183, 200 and re-INVITE (I-TRK-5). Start the
carrier first, then the PBX stub within the timeout:

```sh
python3 carrier_sim.py carrier-answer --listen 198.51.100.10:5060 \
    --early 198.51.100.13 --answer 198.51.100.14 --reinvite 198.51.100.15
python3 carrier_sim.py pbx-call --listen 192.168.202.20:5090 --sbc 192.168.202.1:5060
```

Inbound, SDP and RTP from a media server, then a re-INVITE (I-TRK-4):

```sh
python3 carrier_sim.py carrier-call --listen 198.51.100.10:5060 --sbc 198.51.100.1:5060 \
    --sdp 198.51.100.13 --reinvite 198.51.100.15
```

Inbound, RTP from a host the SDP doesn't name (I-TRK-6). Expected to fail
its first phase until beta.1 (FR-SBC-SEC-0009):

```sh
python3 carrier_sim.py carrier-call --listen 198.51.100.10:5060 --sbc 198.51.100.1:5060 \
    --sdp 198.51.100.13 --rtp-from 198.51.100.14 --reinvite 198.51.100.15
```

RTP bleed, an attacker before the carrier's first packet and during the call
(S-5):

```sh
python3 carrier_sim.py carrier-call --listen 198.51.100.10:5060 --sbc 198.51.100.1:5060 \
    --sdp 198.51.100.13 --rtp-delay 2 --attacker 198.51.100.19
```

## Expected (os-sbc with RES-SBC-0004's `eir` flags)

- I-TRK-4 and I-TRK-5: every phase passes.
- I-TRK-6: `answered` fails (rtpproxy drops RTP from a host the SDP doesn't
  name); `re-INVITE` passes.
- S-5: `no bleed: the attacker received nothing`.

If I-TRK-4 or I-TRK-5 gets nothing back at all, Kamailio is giving rtpproxy
the signalling address in place of the SDP's (RES-SBC-0004 F-1). Check that
the trunk is matched and that `WAN_MEDIA` uses `eir`.
