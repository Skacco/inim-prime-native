"""Native scenarios, system status and event log: payloads and decoding.

Pure functions (no I/O): payloads to send and answers to decode. The commands are the ones the
Inim app sends to the panel in local mode; the event texts and the names come
from the panel's own tables, so the log reads like PrimeLAN's.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from typing import Final

# Native scenarios, system status and event log: the commands the Inim app
# sends in local (P2P) mode, read from a decrypted capture. Like the
# thermostat status, they carry the master PIN (74 00 00 00 00 00) instead of
# a user code. Each payload starts with the operation (4 bytes LE).
MASTER_PIN: Final[bytes] = b"\x74\x00\x00\x00\x00\x00"
# op 5: scenarios, + partition mask (4) + PIN + 0 = active / 1 = programmed;
# the answer holds the scenario bitmask from byte 20 on.
SCENARIOS_OPERATION: Final[int] = 5
SCENARIOS_PARTITION_MASK: Final[bytes] = b"\xff\xff\x0f\x00"
SCENARIOS_LENGTH: Final[int] = 27
SCENARIOS_MASK_OFFSET: Final[int] = 20
SCENARIOS_MASK_SIZE: Final[int] = 7
# op 60 then op 59 activate a scenario (0-based), as the app does.
SCENARIO_PREPARE_OPERATION: Final[int] = 60
SCENARIO_PREPARE_LENGTH: Final[int] = 270
SCENARIO_ACTIVATE_OPERATION: Final[int] = 59
SCENARIO_ACTIVATE_LENGTH: Final[int] = 271
# with the PT protocol (firmware 5) the answers are longer: a PrimeLAN 4.00
# declared 426 bytes for op 60 (400..415 plain with the 6-byte PT tail)
# and sends only what is asked for
SCENARIO_PREPARE_LENGTH_PT: Final[int] = 400
SCENARIO_ACTIVATE_LENGTH_PT: Final[int] = 401
# op 13: system status, fault bits (same bits as PrimeLAN) at byte 4 and the
# supply voltage in tenths of a volt at byte 20.
SYSTEM_STATUS_OPERATION: Final[int] = 13
SYSTEM_STATUS_LENGTH: Final[int] = 58
FAULTS_OFFSET: Final[int] = 4
SUPPLY_VOLTAGE_OFFSET: Final[int] = 20
# op 18: event log (next index, record size, address, capacity); op 31: the
# address and size of the event type table (5 bytes per type).
LOG_INFO_OPERATION: Final[int] = 18
LOG_INFO_LENGTH: Final[int] = 18
LOG_TABLES_OPERATION: Final[int] = 31
LOG_TABLES_LENGTH: Final[int] = 28
EVENT_TYPE_SIZE: Final[int] = 5
# Label pointer table (one 4-byte LE address per table).
LABEL_POINTERS_ADDRESS: Final[int] = 0x1A002400
LABEL_POINTERS: Final[dict[str, int]] = {
    "area": 20, "zone": 24, "user": 28, "reader": 32, "keypad": 36,
    "expansion": 40, "key": 44, "phone": 48, "scenario": 52, "timer": 56,
    "event_text": 64, "siren": 68,
}
# Firmware 1.x and 2.x: Prime/STUDIO uses fixed addresses, here only for a
# pointer that is not set
LABEL_ADDRESSES_2: Final[dict[str, int]] = {
    "area": 0x14030D20, "user": 0x14032D00, "reader": 0x14033340, "keypad": 0x14033520,
    "expansion": 0x14033700, "key": 0x14033980, "phone": 0x140342E0, "scenario": 0x140343D0,
    "timer": 0x140346F0, "siren": 0x140349F0,
}


def label_address(kind: str, pointer: int, major: str) -> int:
    """Address of a label table from its pointer; 0 when it is not known."""
    if 0x14000000 <= pointer < 0x14800000:
        return pointer
    return LABEL_ADDRESSES_2.get(kind, 0) if major in ("1", "2") else 0


# Object kind (4th byte of an event type) -> label table.
EVENT_OBJECT_KINDS: Final[dict[int, str]] = {
    0x01: "zone", 0x0C: "zone", 0x02: "area", 0x03: "user", 0x04: "key",
    0x05: "phone", 0x06: "timer", 0x08: "expansion", 0x09: "keypad",
    0x0A: "reader", 0x0B: "siren", 0x0D: "scenario",
}

_EPOCH = datetime(2000, 1, 1)
_LABEL_SIZE = 16


def _op(operation: int) -> bytes:
    return operation.to_bytes(4, "little")


# ── Scenarios ───────────────────────────────────────────────────────────────
def scenarios_payload(programmed: bool) -> bytes:
    """Active scenarios (programmed=False) or programmed ones (True)."""
    return (
        _op(SCENARIOS_OPERATION) + SCENARIOS_PARTITION_MASK
        + MASTER_PIN + bytes([1 if programmed else 0])
    )


def parse_scenario_mask(response: bytes) -> frozenset[int]:
    """0-based scenario ids set in the answer's bitmask."""
    raw = response[SCENARIOS_MASK_OFFSET:SCENARIOS_MASK_OFFSET + SCENARIOS_MASK_SIZE]
    mask = int.from_bytes(raw, "little")
    return frozenset(i for i in range(len(raw) * 8) if mask >> i & 1)


def scenario_prepare_payload(scenario_id: int) -> bytes:
    return _op(SCENARIO_PREPARE_OPERATION) + bytes(16) + bytes([scenario_id, 1]) + MASTER_PIN


def scenario_activate_payload(scenario_id: int) -> bytes:
    return _op(SCENARIO_ACTIVATE_OPERATION) + scenario_id.to_bytes(2, "little") + MASTER_PIN


# ── System status ───────────────────────────────────────────────────────────
def command_payload(operation: int) -> bytes:
    """A command with no data (system status, event log info and tables)."""
    return _op(operation) + b"\x00"


def parse_system_status(response: bytes) -> tuple[int, float | None]:
    """(fault bits, supply voltage): the bits are PrimeLAN's SystemFault ones."""
    faults = int.from_bytes(response[FAULTS_OFFSET:FAULTS_OFFSET + 2], "little")
    raw = response[SUPPLY_VOLTAGE_OFFSET:SUPPLY_VOLTAGE_OFFSET + 2]
    voltage = int.from_bytes(raw, "little") / 10 if len(raw) == 2 else None
    return faults, voltage


# The same answer also carries the battery voltage (tenths of a volt, after the
# supply voltage) and, in the bytes after the fault word, the panel's own flags:
# {flag: (byte offset in the answer, bit)}.
SYSTEM_BATTERY_VOLTAGE_OFFSET = 22
SYSTEM_FLAG_BITS: dict[str, tuple[int, int]] = {
    "panel_dislodged": (10, 0),
    "panel_open": (10, 1),
    "service_jumper": (10, 3),
    "programming": (10, 4),
    "tamper_readers": (14, 6),
    "tamper_keypads": (14, 7),
    "tamper_expansions": (15, 0),
    "tamper_nexus": (16, 1),          # verified on a PR060 fw 5.00
}


def parse_system_extras(response: bytes) -> tuple[float | None, dict[str, bool] | None]:
    """(battery voltage, panel flags) from the system status answer."""
    raw = response[SYSTEM_BATTERY_VOLTAGE_OFFSET:SYSTEM_BATTERY_VOLTAGE_OFFSET + 2]
    battery = int.from_bytes(raw, "little") / 10 if len(raw) == 2 else None
    if len(response) <= max(offset for offset, _ in SYSTEM_FLAG_BITS.values()):
        return battery, None
    flags = {name: bool(response[offset] >> bit & 1) for name, (offset, bit) in SYSTEM_FLAG_BITS.items()}
    return battery, flags


# Power supply values (what Prime/STUDIO's Power page shows): little-endian
# 16-bit values after the 4-byte echo; FFFF = not reported by this panel.
POWER_VALUES_OPERATION = 0x31
POWER_VALUES_LENGTH = 52
# {value: (byte offset, scale)}, matched against Prime/STUDIO's Power page and
# checked with the mains removed (battery current out) and restored (charging)
POWER_VALUES: dict[str, tuple[int, float]] = {
    "charger_temperature": (6, 1),        # °C
    "diode_temperature": (8, 1),          # °C
    "battery_temperature": (10, 1),       # °C
    "battery_resistance": (12, 1),        # mΩ
    "battery_voltage": (14, 0.1),         # V
    "battery_current_out": (16, 1),       # mA
    "battery_charge_current": (18, 1),    # mA
    "output_current": (20, 1),            # mA
    "output_voltage": (22, 0.1),          # V
    "switching_voltage": (24, 0.1),       # V
    "aux1_voltage": (36, 0.1),            # V
    "aux2_voltage": (38, 0.1),
    "aux3_voltage": (40, 0.1),
    "bus_voltage": (42, 0.1),
    "aux1_current": (44, 1),              # mA
    "aux2_current": (46, 1),
    "aux3_current": (48, 1),
    "bus_current": (50, 1),
}


def parse_power_values(response: bytes) -> dict[str, float | int]:
    """The power supply values the panel reports (FFFF = not reported: left out)."""
    values: dict[str, float | int] = {}
    for name, (offset, scale) in POWER_VALUES.items():
        raw = response[offset:offset + 2]
        if len(raw) < 2 or raw == b"\xff\xff":
            continue
        value = int.from_bytes(raw, "little")
        values[name] = round(value * scale, 1) if scale != 1 else value
    return values


# The same answer carries the lights of Prime/STUDIO's Power page as bits:
# {flag: (byte offset, bit)}. Byte 27 follows the page's first column (read on a
# PR060 5.00 with the battery taken out and the mains removed, against the page):
# bit 1 "Resistenza interna batteria" (the battery just removed reads as
# inefficient), bit 3 "Batteria disconnessa" (after the panel's battery test,
# with the system fault bit 8 "Batteria non presente"), bit 4 "Guasto di rete".
POWER_FLAG_BITS: dict[str, tuple[int, int]] = {
    "battery_inefficient": (27, 1),
    "battery_disconnected": (27, 3),
}


def parse_power_flags(response: bytes) -> dict[str, bool]:
    """The battery lights of the power answer ({} if too short)."""
    if len(response) <= max(offset for offset, _ in POWER_FLAG_BITS.values()):
        return {}
    return {name: bool(response[offset] >> bit & 1) for name, (offset, bit) in POWER_FLAG_BITS.items()}


# ── Event log ───────────────────────────────────────────────────────────────
@dataclass(frozen = True)
class LogInfo:
    next_index: int
    record_size: int
    address: int
    capacity: int


def parse_log_info(response: bytes) -> LogInfo:
    data = response[4:]
    return LogInfo(
        next_index = int.from_bytes(data[0:2], "little"),
        record_size = int.from_bytes(data[4:6], "little"),
        address = int.from_bytes(data[6:10], "little"),
        capacity = int.from_bytes(data[10:14], "little"),
    )


def parse_log_tables(response: bytes) -> tuple[int, int]:
    """(address, size) of the event type table."""
    data = response[4:]
    return int.from_bytes(data[0:4], "little"), int.from_bytes(data[4:8], "little")


@dataclass(frozen = True)
class EventType:
    start: int      # first event code of this type
    count: int      # codes in the range (one per zone, area, user...)
    flags: int      # 0x80: the record says who/where (0x01 user, 0x10 keypad)
    kind: int       # what the code offset points to (zone, area, user...)
    text: str       # the panel's 16-character text


def parse_event_types(table: bytes, texts: bytes) -> list[EventType]:
    entries = [
        table[o:o + EVENT_TYPE_SIZE]
        for o in range(0, len(table) - EVENT_TYPE_SIZE + 1, EVENT_TYPE_SIZE)
    ]
    types = []
    for i, entry in enumerate(entries):
        start = int.from_bytes(entry[0:2], "little")
        end = int.from_bytes(entries[i + 1][0:2], "little") if i + 1 < len(entries) else start + 1
        raw = texts[i * _LABEL_SIZE:(i + 1) * _LABEL_SIZE]
        text = raw.split(b"\x00", 1)[0].decode("latin-1")
        types.append(EventType(start, max(end - start, 1), entry[2], entry[3], text))
    return types


def find_event_type(types: list[EventType], code: int) -> tuple[EventType, int] | None:
    """The type of an event code and the code offset (the object index)."""
    for event_type in reversed(types):
        if event_type.start <= code:
            offset = code - event_type.start
            return (event_type, offset) if offset < event_type.count else None
    return None


@dataclass(frozen = True)
class LogRecord:
    index: int
    timestamp: datetime     # panel local time
    code: int
    tail: bytes             # user, flags, keypad, ...


def record_indexes(info: LogInfo, count: int, skip: int = 0) -> list[int]:
    """Indexes of the newest `count` records, oldest first, leaving out the
    `skip` newest ones."""
    count = max(0, min(count, info.capacity - skip))
    newest = (info.next_index - 1 - skip) % info.capacity
    return [(newest - back) % info.capacity for back in range(count - 1, -1, -1)]


def parse_record(index: int, raw: bytes) -> LogRecord | None:
    if len(raw) < 14 or raw[0:4] in (b"\x00\x00\x00\x00", b"\xff\xff\xff\xff"):
        return None
    seconds = int.from_bytes(raw[0:4], "little")
    return LogRecord(
        index = index,
        timestamp = _EPOCH + timedelta(seconds = seconds),
        code = int.from_bytes(raw[8:10], "little"),
        tail = bytes(raw[10:14]),
    )


def is_restore(record: LogRecord) -> bool:
    """The end of a condition ("Fine ..."): bit 7 of the second tail byte clear."""
    return not record.tail[1] & 0x80


# Who/where of an event, from its type flags and the record tail.
USER_FLAG = 0x01
KEYPAD_FLAG = 0x10
DETAILS_FLAG = 0x80
REMOTE_SOURCES = (0xFE, 0xFF)
NO_USER = 0xFF  # no user code (keypad quick arming, Home Assistant)


def record_user(event_type: EventType, record: LogRecord) -> int | None:
    if event_type.flags & DETAILS_FLAG and event_type.flags & USER_FLAG:
        return record.tail[0]
    return None


def record_source(event_type: EventType, record: LogRecord) -> int | None:
    """Keypad index, or -1 for a remote command (app, Home Assistant)."""
    if event_type.flags & DETAILS_FLAG and event_type.flags & KEYPAD_FLAG:
        return -1 if record.tail[2] in REMOTE_SOURCES else record.tail[2]
    return None


def contiguous_runs(indexes: list[int]) -> list[tuple[int, int]]:
    """(first index, count) runs, so each run is read in one go."""
    runs: list[tuple[int, int]] = []
    for index in sorted(indexes):
        if runs and runs[-1][0] + runs[-1][1] == index:
            runs[-1] = (runs[-1][0], runs[-1][1] + 1)
        else:
            runs.append((index, 1))
    return runs
