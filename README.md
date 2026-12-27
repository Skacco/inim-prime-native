# inim-prime-native

> Published on PyPI as [`inim-prime-native`](https://pypi.org/project/inim-prime-native/) and maintained by [Skacco](https://github.com/Skacco). Original author: [Pitscheider](https://github.com/Pitscheider/inim-prime-native).

An unofficial Python library for communicating with **Inim Prime** alarm panels using the native binary protocol, the same protocol used by the official Inim Prime/STUDIO software.

> **Legal notice:** This library was developed through passive observation of network traffic between Inim Prime/STUDIO and an Inim Prime panel owned by the author, for personal interoperability purposes. No proprietary code or firmware was decompiled or reproduced. This work is published in good faith under the GNU GPL v3.0. See [LEGAL.md](LEGAL.md) for a full statement.

> **Status: beta.**
> The wire layer and the `Client` class are functional and used daily by a Home Assistant integration on firmware 4.x and 5.x panels. The API surface may still change.

---

## Background

Inim alarm panels can be controlled via an HTTP-based API when a Prime LAN network card is installed. I previously developed a Python library for interacting with a Prime panel using this interface: https://github.com/Pitscheider/inim-prime-primelan.

In practice, however, this API is slow, incomplete, and partially unreliable on certain firmware versions (e.g. 4.07). The native protocol used by Inim Prime STUDIO communicates directly over TCP and is significantly faster and more capable.

No public specification exists for this native protocol. This library was developed through analysis of network communications between Inim Prime/STUDIO and an Inim Prime panel owned by the author, captured using Wireshark on a local network.

The goal is to provide a Home Assistant integration that communicates with Inim Prime panels using this native protocol.

---

## What Is Implemented

**Wire layer** (`inim/prime/native/wire/`)

- AES-128-CBC encryption and decryption, with key and IV derived from the panel password
- CRC-16/ARC frame integrity checking
- Frame assembly and disassembly (outer header, inner header, encrypted payload)
- Read request and response payloads, with 8-bit additive checksum
- Command request and response payloads
- Async TCP transport with connection lifecycle, rate limiting, and chunked memory reads

**Operations** (`inim/prime/native/operations/`)

- `get_panel_info` — serial number, firmware version, model
- `get_partition_names` — names of configured partitions
- `get_partition_statuses` — current armed mode and alarm state per partition
- `get_partitions` — combined names and statuses
- `set_partition_arming_statuses` — arm or disarm partitions (total, partial, instant, disarmed)
- `reset_partition_memories` — reset partition alarm state
- `resolve_address` — internal address indirection lookup
- Zones (single and double): state, bypass, alarm memory; bypass of single zones or of all zones
- Outputs, including those on expansion and virtual terminals: state and control
- Shutter modules ("Modulo tapparella Smart"): move to 0/25/50/75/100 %, as the Inim app does
- Icons: read the panel's 80 icons and draw them
- Thermostats: mode (off, manual, daily, weekly, antifreeze), season, manual set point and the daily and weekly programs, read and write
- Firmware 4.x and 5.x panels

**Decoding modules** (pure functions, no I/O: addresses, payloads and parsers)

- `peripherals` — bus peripherals as Prime/STUDIO's "Periferiche" page shows them: keypads, expansions, readers, sirens, Nexus (signal, credit, network), home automation modules, temperature probes and isolators; firmware, supply voltage and state, firmware 4.x and 5.x (1.x to 3.x too, from Prime/STUDIO's address map, not tried on a panel yet); home automation module type and shutter times (4.x) and the SMS commands kept by the Nexus
- `climate` — thermostat programming records (mode, season, set points, daily and weekly programs) and the shutter position command
- `icons` — the panel's 80 icons (20 x 16 pixels): read and draw
- `extras` — scenarios (active, programmed, activation), system status (faults, supply voltage) and the event log
- `timers` — the timer table: programmed times per day, astronomical offsets and exceptions (read and write payloads)
- `users` — the user table, with the outputs each user may command (firmware 4.x and 5.x)

**Client** (`inim/prime/native/client.py`)

- A single `Client` class that handles the connection, reads the panel configuration once (`initialize()`) and keeps partitions, zones and outputs up to date (`update_status()`)
- Commands: arm/disarm partitions, reset alarm memories, bypass zones, set outputs

**Developer tools** (`tools/`)

- A REPL for interactive exploration of a live panel
- A pcap loader and packet inspector for analysing Wireshark captures
- A packet filter DSL for navigating captured traffic

---

## What Is Not Yet Implemented

- Complete handling of the command response envelope

---

## Protocol Notes

The protocol runs over TCP, default port `6004`. Each message is a frame composed of:

- A 12-byte outer header (magic `0x5053`, frame length fields)
- A 10-byte inner header (magic `0x5050`, CRC-16/ARC, operation type, frame length)
- An AES-128-CBC encrypted payload

The encryption key and IV are derived deterministically from the panel password. The IV is not random, it is defined by the panel's own derivation scheme and cannot be changed without breaking compatibility.

Read operations carry an 8-bit additive checksum in the plaintext payload. Command operations do not.

Memory reads support chunking up to 1024 bytes per request. Larger reads are split and merged transparently.

---

## Requirements

- Python 3.11+
- `pycryptodome` (AES encryption)
- `pyyaml` (configuration)
- `scapy` (optional, developer tools only — for pcap analysis)

---

## Configuration

The REPL and tools read from a `config.yaml` file in the project root:

```yaml
host: 192.168.1.100   # IP address of your panel
password: yourpass    # Panel connection password
port: 6004            # TCP port (default: 6004)
pin: "1234"           # User PIN for arming/disarming (optional)
use_outer_frame: true # Set false if using the OnboardLAN, true if using the PrimeLAN
poll: 1.0             # Poll interval in seconds (for future use)
```

---

## Quick Example

```python
import asyncio
from inim.prime.native.client import Client


async def main():
    async with Client(host = "192.168.1.100", password = "yourpass", use_outer_frame = True) as client:
        await client.initialize()
        await client.update_status()
        for partition in client.partitions.values():
            print(partition)
        for zone in client.zones.values():
            print(zone)


asyncio.run(main())
```

---

## Legal and Disclaimer

This project is not affiliated with, endorsed by, or supported by Inim Electronics s.r.l. in any way. "Inim", "Inim Prime", and "Inim Prime/STUDIO" are trademarks of Inim Electronics s.r.l., used here solely to identify the hardware and software this library is designed to interoperate with.

Use this software at your own risk. The author takes no responsibility for any damage to your alarm system or its configuration.

This software is released under the **GNU General Public License v3.0**. See [LICENSE](LICENSE) for the full text.

See [LEGAL.md](LEGAL.md) for a full statement covering the legal basis for this work, the applicable EU legislation, the EULA of Inim Prime/STUDIO, trademark usage, warranty disclaimer, and contact information.

---
made with ❤️ by Pitscheider
