"""Wireless devices (receiver device table) and their field / battery."""
from __future__ import annotations

from collections.abc import Iterable

from inim.prime.native.models.radio import (
    RADIO_DEVICE_RECORD_SIZE,
    RADIO_DEVICE_RECORDS,
    RadioDevice,
    RadioStatus,
    parse_radio_devices,
    parse_radio_status,
    radio_status_reads,
)
from inim.prime.native.models.line_resistances import EXPANSION_TERMINALS
from inim.prime.native.operations.terminals.get_terminal_resistances import MemoryReader, read_stable


async def get_radio_devices(read: MemoryReader, address: int | None) -> dict[int, RadioDevice]:
    """{terminal_id: RadioDevice}; empty when the firmware's table isn't known."""
    if address is None:
        return {}
    data = await read_stable(read, address, RADIO_DEVICE_RECORD_SIZE * RADIO_DEVICE_RECORDS)
    return parse_radio_devices(data)


async def get_radio_status(read: MemoryReader, terminal_ids: Iterable[int]) -> dict[int, RadioStatus]:
    """{terminal_id: RadioStatus}: two short reads per expansion."""
    wanted = set(terminal_ids)
    status: dict[int, RadioStatus] = {}
    for expansion, (field_address, battery_address) in radio_status_reads(wanted).items():
        field = await read(field_address, EXPANSION_TERMINALS)
        battery = await read(battery_address, EXPANSION_TERMINALS)
        status.update(parse_radio_status(expansion, field, battery))
    return {t: s for t, s in status.items() if t in wanted}
