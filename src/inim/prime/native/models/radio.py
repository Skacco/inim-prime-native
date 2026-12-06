"""Wireless devices of the Air2 receivers (BS200) and their live status.

Found on a Prime with firmware 5.00 from two Prime/STUDIO captures (the
firmware 4 address is derived below)
("Ricevitori via radio" and "Monitoraggio radio"):

* the receivers' device tables: 30 blocks of 50 records of 65 bytes from
  0x1406E384, one record per enrolled device. Bytes 0..2 are the device serial
  (as Prime/STUDIO shows it, e.g. F06E23), byte 3 the device type, bytes 56..58
  the terminals the device's inputs are assigned to (FF: not used), and byte 64
  the record index (0..49 in every block). Empty records start with FF FF FF.
  The terminal byte counts from the first terminal of the block's own
  expansion slot: terminal id = 10 + 5 x block + byte. On Giovanni's panel the
  devices are in block 0 (byte 1 = Espans. 01 T02); on a Prime 60S (firmware 5)
  with two BS200/50 at addresses 005 and 006 they are in block 3, and byte 5
  is Espans. 05 T01, byte 10 Espans. 06 T01 (as Prime/STUDIO lists the zones).
  The block is the receiver's number less one (Prime/STUDIO's "Monitoraggio
  radio" shows those devices under "Ricevitore 4"). Every block is checked. An MC100 uses bytes 57 and 58 for its two inputs
  (byte 56 FF).
* the live values, read like the wired line resistances from the expansion
  the terminal belongs to: the wireless field at offset 0x40D + n (low nibble,
  0..7, Prime/STUDIO shows it as "x/7") and the battery at 0x443 + n (percent),
  n being the terminal's index on the expansion (T01 = 0).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from inim.prime.native.models.line_resistances import (
    EXPANSION_TERMINALS,
    PANEL_TERMINALS,
    terminal_location,
)

RADIO_DEVICES_ADDRESS_FW5: Final[int] = 0x1406E384
# Firmware 4: found on a Prime120 4.07 without wireless devices. On both
# firmwares the table follows 30 blocks of 100 x 33-byte records (the key fob
# tables: on 5.00 they start at 0x140560CC, read by Prime/STUDIO, and end
# exactly at 0x1406E384); on 4.07 the same blocks end at 0x14057BC4, where
# 30 blocks of 50 x 65-byte records with the record index at byte 64 start.
RADIO_DEVICES_ADDRESS_FW4: Final[int] = 0x14057BC4
RADIO_DEVICE_RECORD_SIZE: Final[int] = 65
RADIO_DEVICE_RECORDS: Final[int] = 50
RADIO_DEVICE_BLOCKS: Final[int] = 30
RADIO_DEVICE_BLOCK_SIZE: Final[int] = RADIO_DEVICE_RECORD_SIZE * RADIO_DEVICE_RECORDS
RADIO_DEVICE_TERMINAL_OFFSET: Final[int] = 56
RADIO_DEVICE_TERMINAL_SLOTS: Final[int] = 3
RADIO_DEVICE_INDEX_OFFSET: Final[int] = 64
RADIO_FIELD_OFFSET: Final[int] = 0x40D
RADIO_BATTERY_OFFSET: Final[int] = 0x443
RADIO_FIELD_MAX: Final[int] = 7

# device type byte -> model, as Prime/STUDIO names them
RADIO_DEVICE_TYPES: Final[dict[int, str]] = {
    0x03: "MC100",
    0x09: "DT200T",
    0x0C: "UT100",
    0x0E: "SondaTem",
    0x13: "MC300",
    0x1C: "UT100S",
}
# devices that are not zones (temperature probes): no terminal of their own
_NOT_ZONES: Final[frozenset[int]] = frozenset({0x0E})


@dataclass(frozen = True)
class RadioDevice:
    serial: str             # "F06E23"
    type_code: int
    terminal_id: int

    @property
    def model(self) -> str | None:
        return RADIO_DEVICE_TYPES.get(self.type_code)


@dataclass(frozen = True)
class RadioStatus:
    terminal_id: int
    field: int | None       # 0..7
    battery: int | None     # percent


def radio_devices_address(firmware: str | None) -> int | None:
    """Device table address for a firmware, None where it isn't known yet."""
    major, _, _ = (firmware or "").strip().partition(".")
    if not major.isdigit():
        return None
    if int(major) >= 5:
        return RADIO_DEVICES_ADDRESS_FW5
    if int(major) == 4:
        return RADIO_DEVICES_ADDRESS_FW4
    return None


def parse_radio_devices(data: bytes, block: int = 0) -> dict[int, RadioDevice]:
    """{terminal_id: RadioDevice} for the zone devices of one block of the device table.

    Records that don't look right (wrong index, terminal out of range) are
    skipped: on an unknown layout the result is empty.
    """
    devices: dict[int, RadioDevice] = {}
    for index in range(len(data) // RADIO_DEVICE_RECORD_SIZE):
        record = data[index * RADIO_DEVICE_RECORD_SIZE:(index + 1) * RADIO_DEVICE_RECORD_SIZE]
        if record[:3] in (b"\xff\xff\xff", b"\x00\x00\x00"):
            continue
        if record[RADIO_DEVICE_INDEX_OFFSET] != index:
            continue
        type_code = record[3]
        if type_code in _NOT_ZONES:
            continue
        slots = record[RADIO_DEVICE_TERMINAL_OFFSET:RADIO_DEVICE_TERMINAL_OFFSET + RADIO_DEVICE_TERMINAL_SLOTS]
        for slot in slots:
            if slot == 0xFF:
                continue
            terminal_id = PANEL_TERMINALS + block * EXPANSION_TERMINALS + slot
            if terminal_location(terminal_id) is None:
                continue
            devices[terminal_id] = RadioDevice(record[:3].hex().upper(), type_code, terminal_id)
    return devices


def radio_status_reads(terminal_ids) -> dict[int, tuple[int, int]]:
    """{expansion: (field address, battery address)} covering the terminals."""
    reads: dict[int, tuple[int, int]] = {}
    for terminal_id in terminal_ids:
        location = terminal_location(terminal_id)
        if location is None or location[0] == 0:
            continue
        expansion = location[0]
        base = (0x0200 | expansion) << 32       # the expansion's own address space
        reads[expansion] = (base + RADIO_FIELD_OFFSET, base + RADIO_BATTERY_OFFSET)
    return reads


def parse_radio_status(expansion: int, field: bytes, battery: bytes) -> dict[int, RadioStatus]:
    """{terminal_id: RadioStatus} for the 5 terminals of an expansion."""
    first = PANEL_TERMINALS + (expansion - 1) * EXPANSION_TERMINALS
    status: dict[int, RadioStatus] = {}
    for n in range(EXPANSION_TERMINALS):
        f = field[n] & 0x0F if n < len(field) else None
        b = battery[n] if n < len(battery) else None
        status[first + n] = RadioStatus(
            first + n,
            f if f is not None and f <= RADIO_FIELD_MAX else None,
            b if b is not None and b <= 100 else None,
        )
    return status
