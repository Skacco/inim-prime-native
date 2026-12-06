"""Wireless devices (receiver device table) and their field / battery."""
from __future__ import annotations

from collections.abc import Iterable

from inim.prime.native.models.radio import (
    RADIO_DEVICE_BLOCK_SIZE,
    RADIO_DEVICE_BLOCKS,
    RADIO_DEVICE_RECORD_SIZE,
    RadioDevice,
    RadioStatus,
    parse_radio_devices,
    parse_radio_status,
    radio_status_reads,
)
from inim.prime.native.models.line_resistances import EXPANSION_TERMINALS
from inim.prime.native.operations.terminals.get_terminal_resistances import MemoryReader, read_stable

# records read from each block to see if it is used
RADIO_DEVICE_PROBE_RECORDS = 4


async def get_radio_devices(read: MemoryReader, address: int | None) -> dict[int, RadioDevice]:
    """{terminal_id: RadioDevice} from every receiver block; empty when the firmware's table isn't known.

    Only the first records of each block are read to see if it is used (the panel
    fills a block from its first record; reading all 30 blocks whole would take
    some ten seconds on every start); a used block is then read whole, until two
    reads match (right after a restart the panel can answer with another
    table's bytes).
    """
    if address is None:
        return {}
    devices: dict[int, RadioDevice] = {}
    for block in range(RADIO_DEVICE_BLOCKS):
        block_address = address + block * RADIO_DEVICE_BLOCK_SIZE
        head = await read(block_address, RADIO_DEVICE_RECORD_SIZE * RADIO_DEVICE_PROBE_RECORDS)
        if all(head[i:i + 3] in (b"\xff\xff\xff", b"\x00\x00\x00")
               for i in range(0, len(head), RADIO_DEVICE_RECORD_SIZE)):
            continue
        devices.update(parse_radio_devices(await read_stable(read, block_address, RADIO_DEVICE_BLOCK_SIZE), block))
    return devices


async def get_radio_status(read: MemoryReader, terminal_ids: Iterable[int]) -> dict[int, RadioStatus]:
    """{terminal_id: RadioStatus}: two short reads per expansion."""
    wanted = set(terminal_ids)
    status: dict[int, RadioStatus] = {}
    for expansion, (field_address, battery_address) in radio_status_reads(wanted).items():
        field = await read(field_address, EXPANSION_TERMINALS)
        battery = await read(battery_address, EXPANSION_TERMINALS)
        status.update(parse_radio_status(expansion, field, battery))
    return {t: s for t, s in status.items() if t in wanted}
