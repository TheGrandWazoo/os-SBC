# Profile: remote phone behind a NAT

> **In short:** Not a carrier: a remote phone calling out through the SBC
> as extension 1001, from behind a NAT that either keeps its RTP port or
> changes it. A changed port gives one-way audio today: the relay sends the
> PBX's audio to the port in the phone's SDP (RES-SBC-0004 F-11, #67). This
> profile keeps that gap visible until #67 decides the fix.

## Addresses (lab-WAN)

| Address | Role |
|---|---|
| 198.51.100.17:5070 | the phone's signalling, as seen after its NAT |
| 198.51.100.17:30000 | the RTP port written in the phone's SDP |
| 198.51.100.17:31002 | where its RTP really comes from when the NAT changes the port |

The NAT is simulated: `--rtp-from ADDR:PORT` sends RTP from another port
than the SDP names, which is what such a NAT does to the phone's packets.
Don't run phone tests at the same time: the phones use .11 to .19 too.

## Needs

- FreePBX extension 1001, set up as in RB-SBC-0004 step 2. Its secret is in
  `/home/debian/spike9/1001.secret` on the SIP host, as for spike #44. The
  secret never goes in the repo; the simulator reads it from that file.
- FreePBX's echo test, feature code `*43`. The lab's 7000 echo is only for
  trunk calls; a phone dialling 7000 hears "cannot complete as dialed".

## Run it

```sh
python3 run_profile.py remote-phone-nat
```

## Expected (os-sbc 1.0.0_117)

- I-REG-3: every phase passes.
- I-REG-3-natport: `answered` fails. Nothing comes back to port 31002, and
  the audio goes to 30000 instead. This is the documented 1.0 limit
  (DES-SBC-0001 section 6). Once #84 adopts host-restricted latching
  (sippy/rtpproxy#216), the case reports `MISMATCH`; change it to
  `expect = "pass"`.
