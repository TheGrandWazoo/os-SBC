# Lab carrier profiles

> **In short:** Profiles that imitate a carrier's SIP habits, so a carrier
> problem can be reproduced in the lab and kept as a regression test (#58,
> DES-SBC-0002). `carrier_sim.py` plays the carrier and the PBX side and
> checks that every RTP packet comes back through the SBC's relay;
> `run_profile.py` runs a profile's cases and checks each result. No
> credentials or real numbers go in here (THR-SBC-0023).

## The simulator

`carrier_sim.py` needs only Python 3.11 or later, with no packages. Copy it to the
SIP host (`debian@192.168.70.42`) and to FreePBX (`debian@192.168.70.41`).

| Role | Runs on | Plays |
|---|---|---|
| `carrier-answer` | SIP host | a carrier answering an outbound call: optional 183 with early media, 200, optional re-INVITE, each from its own media address |
| `carrier-call` | SIP host | a carrier calling the PBX (7000 echoes), with SDP and RTP addresses (and ports) chosen separately; with `--user` and `--secret-file`, a remote phone calling out |
| `pbx-call` | FreePBX | the PBX placing an outbound call, echoing RTP from the first packet |

`--user` makes `carrier-call` answer the PBX's digest challenge as that
user, reading the secret from `--secret-file` so it never appears on a
command line or in a profile. From an address that isn't a trunk, that is a
remote phone calling out. `--rtp-from ADDR:PORT` with the phone's own
address and another port imitates a NAT that changes the RTP port.

`--attacker ADDR` sprays the relay port from another address and reports
whether it received any audio (S-5, RTP bleed). `-v` prints each SIP
message's first line.

Each phase prints `PASS` or `FAIL`. The exit status is 0 when every phase
passed, 1 when one failed, and 2 when the call itself failed.

## Running a profile

`run_profile.py` runs a profile's cases and checks each result against what
the profile expects, so a profile doubles as a regression test. Run it from
the machine you run Ansible from: it copies `carrier_sim.py` to the SIP host
and FreePBX over SSH (the management addresses in DES-SBC-0002), and needs
only Python 3.11 or later.

```sh
python3 run_profile.py split-media ip-auth-basic
python3 run_profile.py split-media --case I-TRK-5 -v
python3 run_profile.py ip-auth-basic --dry-run
```

It prints `MATCH` or `MISMATCH` for each case, with what was expected and
what happened, and the simulator's output for any mismatch (`-v` for every
case). The exit status is 0 when every case matched, 1 when one did not,
and 2 when a profile is invalid. A known gap, such as I-TRK-6 until beta.1,
is written as an expected failure: it matches while the gap stays, and it
shows up as a `MISMATCH` once it is fixed, so the profile gets updated.
`--siptools` and `--pbx` take other SSH targets.

## Profiles

| Profile | Imitates | Tests |
|---|---|---|
| [ip-auth-basic](ip-auth-basic/README.md) | The baseline: an IP-authenticated trunk whose signalling and media come from the same address | I-TRK-1, I-TRK-3 |
| [remote-phone-nat](remote-phone-nat/README.md) | Not a carrier: a remote phone behind a NAT that keeps, or changes, its RTP port (#67) | I-REG-3 |
| [split-media](split-media/README.md) | AT&T style: media servers separate from signalling, media moving at 183, 200 and re-INVITE | I-TRK-4, I-TRK-5, I-TRK-6, S-5 |

To add a profile, make a folder named after the carrier's behaviour, with:

- `README.md`: what it imitates and where that came from (a capture with
  private details removed, or the carrier's interop guide), the addresses it
  uses, and what to expect;
- `profile.toml`: its cases. Copy one of the existing profiles. Each
  `[[case]]` has `id` (the test it serves), `title`, `carrier` (the
  simulator's arguments for the SIP host), optionally `pbx` (the stub's
  arguments, for outbound calls), and the expectation: `expect = "pass"`
  (the default), or `expect = "fail"` with `fail = [phase names]`, and
  `no_bleed = true` when the carrier side has `--attacker`.

CI checks that every profile folder loads and that the simulator accepts
every case's arguments (`tests/test_run_profile.py`). If the carrier has a
habit the simulator can't play yet, add it to `carrier_sim.py` with tests.
