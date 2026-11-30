"""Thermostat names (two label tables) and temperatures (status command)."""
from __future__ import annotations

from inim.prime.native.const import FrameOperation, Memory
from inim.prime.native.models.thermostats import (
    KEYPAD_LABELS_ADDRESS,
    KEYPAD_LABELS_COUNT,
    SENSOR_LABELS_ADDRESS,
    SENSOR_LABELS_COUNT,
    THERMOSTAT_STATUS_LENGTH,
    parse_labels,
    parse_temperatures,
    thermostat_status_payload,
)
from inim.prime.native.wire.protocol import Protocol


async def get_thermostat_labels(protocol: Protocol) -> tuple[dict[int, str], dict[int, str]]:
    """(keypad labels 1..30, sensor labels 1..15)."""
    keypad = await protocol.read_memory(KEYPAD_LABELS_ADDRESS, KEYPAD_LABELS_COUNT * Memory.LABEL_SIZE)
    sensor = await protocol.read_memory(SENSOR_LABELS_ADDRESS, SENSOR_LABELS_COUNT * Memory.LABEL_SIZE)
    return (
        parse_labels(keypad, KEYPAD_LABELS_COUNT, Memory.LABEL_SIZE),
        parse_labels(sensor, SENSOR_LABELS_COUNT, Memory.LABEL_SIZE),
    )


async def get_thermostat_temperatures(protocol: Protocol) -> dict[int, float]:
    """{thermostat index: °C} for every thermostat present."""
    status = await protocol.exchange_payload(
        payload = thermostat_status_payload(),
        operation = FrameOperation.COMMAND,
        response_payload_length = THERMOSTAT_STATUS_LENGTH,
    )
    return parse_temperatures(status)
