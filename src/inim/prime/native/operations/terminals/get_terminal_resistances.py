"""Live resistance of the wired terminals and their line settings.

The reads behind models.line_resistances: one read per device for the
resistances (the panel's own terminals, then each expansion over the bus) and
one read of the 12-byte line records for the thresholds and balancing.
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable

from inim.prime.native.models.line_resistances import (
    LINE_RECORD_SIZE,
    LINE_SETTINGS_ADDRESS,
    PANEL_RESISTANCES_ADDRESS,
    LineSetting,
    line_settings_address,
    parse_line_setting,
    KEYPAD_FIRST_TERMINAL,
    is_wired_terminal,
    parse_resistances,
    resistance_reads,
)

MemoryReader = Callable[[int, int], Awaitable[bytes]]

_sleep = asyncio.sleep  # module-level so tests can skip the waits


async def read_stable(
        read: MemoryReader,
        address: int,
        length: int,
        attempts: int = 5,
        delay: float = 0.3,
) -> bytes:
    """Read until two consecutive reads match.

    Right after a restart the panel can answer the first read of a
    configuration table with another table's bytes; the second read is right.
    """
    previous = await read(address, length)
    for _ in range(attempts):
        await _sleep(delay)
        current = await read(address, length)
        if current == previous:
            return current
        previous = current
    return previous


async def get_line_settings(
        read: MemoryReader,
        terminal_ids: Iterable[int],
        base: int = LINE_SETTINGS_ADDRESS,
) -> dict[int, LineSetting]:
    """Thresholds and balancing of the given wired terminals.

    ``base`` is the address of terminal 0's record for the panel firmware
    (see line_settings_base). Terminals whose record does not look like one are
    left out: on a firmware with a different memory layout the result is empty.
    """
    wired = sorted({t for t in terminal_ids if is_wired_terminal(t)})
    settings: dict[int, LineSetting] = {}
    # two blocks: panel and expansions, then the keypads (far apart)
    for block in ([t for t in wired if t < KEYPAD_FIRST_TERMINAL], [t for t in wired if t >= KEYPAD_FIRST_TERMINAL]):
        if not block:
            continue
        first, last = block[0], block[-1]
        data = await read_stable(
            read, line_settings_address(first, base), (last - first + 1) * LINE_RECORD_SIZE,
        )
        for terminal_id in block:
            offset = (terminal_id - first) * LINE_RECORD_SIZE
            setting = parse_line_setting(terminal_id, data[offset:offset + LINE_RECORD_SIZE])
            if setting is not None:
                settings[terminal_id] = setting
    return settings


async def get_terminal_resistances(
        read: MemoryReader,
        terminal_ids: Iterable[int],
        panel_address: int = PANEL_RESISTANCES_ADDRESS,
) -> dict[int, int]:
    """{terminal_id: ohm} for the given wired terminals (whole devices are read).

    ``panel_address``: where the panel's own terminals are read, per firmware
    (see panel_resistances_address).
    """
    wanted = set(terminal_ids)
    ohms: dict[int, int] = {}
    for expansion, (address, length) in resistance_reads(wanted, panel_address).items():
        ohms.update(parse_resistances(expansion, await read(address, length)))
    return {t: v for t, v in ohms.items() if t in wanted}
