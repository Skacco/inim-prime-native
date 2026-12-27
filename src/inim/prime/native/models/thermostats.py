"""Thermostats (temperature sensors): status table and names.

The panel answers the thermostat-status command (operation 0x2b) with a fixed
table: the temperature of thermostat index ``i`` is a uint16 LE, in tenths of
a degree, at byte offset ``TEMP_BASE + i*2``. ``0xFFFF`` marks a slot that
isn't present.

Each thermostat's name comes from one of two contiguous label tables in panel
memory: indexes 1..30 are keypad-based thermostats (named after the keypad),
31..45 are sensor-based ones (named after the temperature sensor). Found by
decrypting a Prime/STUDIO "Termostati" capture.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Final

THERMOSTAT_STATUS_OPERATION: Final[int] = 0x2B
THERMOSTAT_STATUS_LENGTH: Final[int] = 122
KEYPAD_LABELS_ADDRESS: Final[int] = 335801888
KEYPAD_LABELS_COUNT: Final[int] = 30
SENSOR_LABELS_ADDRESS: Final[int] = 335802368
SENSOR_LABELS_COUNT: Final[int] = 15

TEMP_BASE: Final[int] = 24
MAX_INDEX: Final[int] = 45
KEYPAD_MAX_INDEX: Final[int] = 30  # 1..30 keypad thermostats, 31..45 sensor thermostats


@dataclass(frozen = True)
class Thermostat:
    index: int
    name: str
    temperature: float  # degrees Celsius


# Firmware 1.x and 2.x have no thermostat status command: Prime/STUDIO reads
# each keypad's temperature (tenths of a degree) from the keypad itself.
KEYPAD_TEMPERATURE_OFFSET: Final[int] = 0x75A


def keypad_temperature_address(keypad: int) -> int:
    """Bus address of a keypad's temperature (2 bytes, keypad 1-based)."""
    return (0x0100 | keypad) << 32 | KEYPAD_TEMPERATURE_OFFSET


def parse_keypad_temperature(raw: bytes) -> float | None:
    value = int.from_bytes(raw[:2], "little")
    return None if len(raw) < 2 or value in (0x0000, 0xFFFF) or value > 1000 else round(value / 10, 1)


def thermostat_status_payload() -> bytes:
    # operation (4 LE) + 8 bytes, as Prime/STUDIO sends it for its
    # thermostat page (a read-only status command)
    return THERMOSTAT_STATUS_OPERATION.to_bytes(4, "little") + b"\x74\x00\x00\x00\x00\x00\x00\x00"


def parse_temperatures(status: bytes) -> dict[int, float]:
    """{thermostat index: temperature °C} for every present slot."""
    temps: dict[int, float] = {}
    for index in range(1, MAX_INDEX + 1):
        offset = TEMP_BASE + index * 2
        if offset + 2 > len(status):
            break
        raw = int.from_bytes(status[offset:offset + 2], "little")
        if raw in (0x0000, 0xFFFF) or raw > 1000:  # absent or out of range
            continue
        temps[index] = round(raw / 10, 1)
    return temps


def parse_labels(data: bytes, count: int, size: int = 16) -> dict[int, str]:
    """{1-based index: name} from a label table; empty slots left out."""
    labels: dict[int, str] = {}
    for i in range(count):
        raw = data[i * size:(i + 1) * size]
        name = raw.split(b"\x00", 1)[0].split(b"\xff", 1)[0].decode("latin-1").strip()
        if name:
            labels[i + 1] = name
    return labels


def thermostat_name(
        index: int,
        keypad_labels: dict[int, str],
        sensor_labels: dict[int, str],
) -> str:
    """Name for a thermostat index: keypad name (1..30) or sensor name (31..45)."""
    if index <= KEYPAD_MAX_INDEX:
        name = keypad_labels.get(index)
    else:
        name = sensor_labels.get(index - KEYPAD_MAX_INDEX)
    return name or f"Termostato {index}"
