# Profile: IP-authenticated trunk (baseline)

> **In short:** The simplest carrier. It is authenticated by its address
> alone, and its signalling and media come from that same address. It is
> the baseline: if this fails, the problem is in the SBC's basic trunk
> handling, not in a carrier habit. It follows the general shape of a
> simple IP-authenticated trunk such as Flowroute's, and is not built from
> a capture.

## Addresses (lab-WAN)

| Address | Role |
|---|---|
| 198.51.100.10:5060 | signalling and media (the lab trunk) |

The SBC must have a trunk at 198.51.100.10 (address or inbound networks),
set as the default trunk. The PBX side is FreePBX: extension 7000 echoes
inbound calls, and the `pbx-call` stub places the outbound one.

## Run it

```sh
python3 run_profile.py ip-auth-basic
```

Or by hand, as the split-media profile shows: start the carrier side on
the SIP host first, then the PBX stub on FreePBX.

## Expected

- I-TRK-1 and I-TRK-3: every phase passes, and every RTP packet comes back
  through the relay.

If either gets nothing back at all, look at the basics before any carrier
habit: the trunk match, the automatic firewall rule for the relay range,
and the PBX's own interface rule (RB-SBC-0004).
