"""Thermostat names (two label tables) and temperatures (status command)."""
from __future__ import annotations

from inim.prime.native import extras, peripherals
from inim.prime.native.const import FrameOperation, Memory
from inim.prime.native.models.thermostats import (
    KEYPAD_LABELS_ADDRESS,
    KEYPAD_LABELS_COUNT,
    SENSOR_LABELS_ADDRESS,
    SENSOR_LABELS_COUNT,
    THERMOSTAT_STATUS_LENGTH,
    keypad_temperature_address,
    parse_keypad_temperature,
    parse_labels,
    parse_temperatures,
    thermostat_status_payload,
)
from inim.prime.native.wire.protocol import Protocol


async def _keypad_labels_address(protocol: Protocol, major: str) -> int:
    """Firmware 1.x to 3.x: the keypad names from the panel's pointer table."""
    raw = await protocol.read_memory(extras.LABEL_POINTERS_ADDRESS + extras.LABEL_POINTERS["keypad"], 4)
    return extras.label_address("keypad", int.from_bytes(raw, "little"), major)


async def get_thermostat_labels(protocol: Protocol, major: str = "4") -> tuple[dict[int, str], dict[int, str]]:
    """(keypad labels 1..30, sensor labels 1..15); no sensors on firmware 1.x and 2.x."""
    if major in ("1", "2"):
        base = await _keypad_labels_address(protocol, major)
        count = peripherals.mask_size(major, "keypad") * 8 - 1   # 15 keypads
        return parse_labels(await protocol.read_memory(base, count * Memory.LABEL_SIZE), count, Memory.LABEL_SIZE), {}
    keypad_at, sensor_at = KEYPAD_LABELS_ADDRESS, SENSOR_LABELS_ADDRESS
    if major == "3":
        keypad_at = await _keypad_labels_address(protocol, major)
        if not keypad_at:
            return {}, {}
        sensor_at = keypad_at + peripherals.PROBE_LABEL_OFFSET
    keypad = await protocol.read_memory(keypad_at, KEYPAD_LABELS_COUNT * Memory.LABEL_SIZE)
    sensor = await protocol.read_memory(sensor_at, SENSOR_LABELS_COUNT * Memory.LABEL_SIZE)
    return (
        parse_labels(keypad, KEYPAD_LABELS_COUNT, Memory.LABEL_SIZE),
        parse_labels(sensor, SENSOR_LABELS_COUNT, Memory.LABEL_SIZE),
    )


async def _get_keypad_temperatures(protocol: Protocol, major: str) -> dict[int, float]:
    mask_at, (missing_at, _) = peripherals.PERIPHERAL_ADDRESSES[major]["keypad"]
    size = peripherals.mask_size(major, "keypad")
    present = peripherals.mask_indexes(await protocol.read_memory(mask_at, size))
    missing = peripherals.mask_indexes(await protocol.read_memory(missing_at, size)) if present else []
    found: dict[int, float] = {}
    for keypad in present:
        if keypad not in missing:
            value = parse_keypad_temperature(await protocol.read_memory(keypad_temperature_address(keypad), 2))
            if value is not None:
                found[keypad] = value
    return found


async def get_thermostat_temperatures(protocol: Protocol, major: str = "4") -> dict[int, float]:
    """{thermostat index: °C} for every thermostat present."""
    if major in ("1", "2"):
        return await _get_keypad_temperatures(protocol, major)
    status = await protocol.exchange_payload(
        payload = thermostat_status_payload(),
        operation = FrameOperation.COMMAND,
        response_payload_length = THERMOSTAT_STATUS_LENGTH,
    )
    return parse_temperatures(status)
