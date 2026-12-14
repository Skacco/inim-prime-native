"""The panel's icon table (the pictures the keypads show for scenarios and
the like): address, decoding and encoding. Pure functions (no I/O).

Read from a Prime/STUDIO icon read and write (firmware 4.07, the same address
on a 5.00): 80 icons of 42 bytes, at the address in entry 43 of the panel's
address table (0x14030000). Each icon is 20 x 16 pixels:

    +0      height (16)
    +1      width (20)
    +2      20 column bytes: rows 0..7 (bit 0 = top row)
    +22     20 column bytes: rows 8..15

A set bit is a lit (dark) pixel. The icons are the panel's own pictures:
read them from the panel, don't ship them.

Who uses an icon (icon indexes are 0-based there: 0 = icon 1):

    scenarios       the scenario table (address table entry 76): 19-byte
                    records, the icon at +16
    outputs         two tables of one byte per output id (entries 88 and
                    189): the icon shown when the output is on and when it is
                    off; 0xFF = none
    shortcuts       the keypads' 38 shortcuts (macros): one byte each, the
                    icon (entry 60; Prime/STUDIO's "associazione macro icona")
"""
from __future__ import annotations

from typing import Final, Sequence

ICON_TABLE_ENTRY: Final[int] = 43
ICON_COUNT: Final[int] = 80
ICON_SIZE: Final[int] = 42
ICON_WIDTH: Final[int] = 20
ICON_HEIGHT: Final[int] = 16
_HEADER: Final[bytes] = bytes([ICON_HEIGHT, ICON_WIDTH])
_PAGE: Final[int] = 8

Icon = tuple[tuple[bool, ...], ...]   # ICON_HEIGHT rows of ICON_WIDTH pixels, True = lit


def icon_table_address(address_table: bytes) -> int | None:
    """Address of the icon table, from the panel's address table (read at
    least icon_address_table_length() bytes at climate.ADDRESS_TABLE)."""
    offset = 0x10 + 4 * ICON_TABLE_ENTRY
    if len(address_table) < offset + 4:
        return None
    address = int.from_bytes(address_table[offset:offset + 4], "little")
    return address if address not in (0, 0xFFFFFFFF) else None


def icon_address_table_length() -> int:
    return 0x10 + 4 * (ICON_TABLE_ENTRY + 1)


def icon_address(table_address: int, number: int) -> int:
    """Address of icon ``number`` (1..80)."""
    if not 1 <= number <= ICON_COUNT:
        raise ValueError(f"Invalid icon {number}")
    return table_address + (number - 1) * ICON_SIZE


def parse_icon(raw: bytes) -> Icon | None:
    """The pixels of one 42-byte record; None if it isn't an icon record."""
    if len(raw) < ICON_SIZE or raw[:2] != _HEADER:
        return None
    columns = raw[2:ICON_SIZE]
    return tuple(
        tuple(bool(columns[(row // _PAGE) * ICON_WIDTH + x] >> (row % _PAGE) & 1) for x in range(ICON_WIDTH))
        for row in range(ICON_HEIGHT)
    )


def parse_icons(raw: bytes) -> dict[int, Icon]:
    """{number (1-based): pixels} from the whole table."""
    icons: dict[int, Icon] = {}
    for n in range(min(ICON_COUNT, len(raw) // ICON_SIZE)):
        icon = parse_icon(raw[n * ICON_SIZE:(n + 1) * ICON_SIZE])
        if icon is not None:
            icons[n + 1] = icon
    return icons


def encode_icon(pixels: Sequence[Sequence[bool | int]]) -> bytes:
    """The 42-byte record for ICON_HEIGHT rows of ICON_WIDTH pixels (truthy = lit)."""
    if len(pixels) != ICON_HEIGHT or any(len(row) != ICON_WIDTH for row in pixels):
        raise ValueError(f"An icon is {ICON_HEIGHT} rows of {ICON_WIDTH} pixels")
    columns = bytearray(2 * ICON_WIDTH)
    for row, line in enumerate(pixels):
        for x, lit in enumerate(line):
            if lit:
                columns[(row // _PAGE) * ICON_WIDTH + x] |= 1 << (row % _PAGE)
    return _HEADER + bytes(columns)


def icon_to_text(icon: Icon, lit: str = "#", unlit: str = ".") -> list[str]:
    """One string per row, handy to look at or to store."""
    return ["".join(lit if p else unlit for p in row) for row in icon]


def icon_from_text(rows: Sequence[str], lit: str = "#") -> Icon:
    """The reverse of icon_to_text: any character but ``lit`` is unlit."""
    return tuple(tuple(c == lit for c in row) for row in rows)


# --- who uses each icon ------------------------------------------------------

SCENARIO_TABLE_ENTRY: Final[int] = 76
SCENARIO_RECORD_SIZE: Final[int] = 19
SCENARIO_ICON_OFFSET: Final[int] = 16
OUTPUT_ICON_ON_ENTRY: Final[int] = 88
OUTPUT_ICON_OFF_ENTRY: Final[int] = 189
NO_ICON: Final[int] = 0xFF
SHORTCUT_TABLE_ENTRY: Final[int] = 60
SHORTCUT_COUNT: Final[int] = 38


def table_address(address_table: bytes, entry: int) -> int | None:
    """Address in entry ``entry`` of the panel's address table."""
    offset = 0x10 + 4 * entry
    if len(address_table) < offset + 4:
        return None
    address = int.from_bytes(address_table[offset:offset + 4], "little")
    return address if address not in (0, 0xFFFFFFFF) else None


def icon_users_address_table_length() -> int:
    return 0x10 + 4 * (max(SCENARIO_TABLE_ENTRY, OUTPUT_ICON_ON_ENTRY, OUTPUT_ICON_OFF_ENTRY, SHORTCUT_TABLE_ENTRY) + 1)


def scenario_icons(raw: bytes, scenario_ids) -> dict[int, int]:
    """{scenario id (1-based): icon number} from the scenario table."""
    icons: dict[int, int] = {}
    for sid in scenario_ids:
        offset = (sid - 1) * SCENARIO_RECORD_SIZE + SCENARIO_ICON_OFFSET
        if 0 < sid and offset < len(raw) and raw[offset] < ICON_COUNT:
            icons[sid] = raw[offset] + 1
    return icons


def shortcut_icons(raw: bytes) -> dict[int, int]:
    """{shortcut (1..38): icon number} from the shortcut icon table."""
    return {n + 1: b + 1 for n, b in enumerate(raw[:SHORTCUT_COUNT]) if b < ICON_COUNT}


def output_icons(on: bytes, off: bytes, output_ids) -> dict[int, tuple[int | None, int | None]]:
    """{output id: (icon when on, icon when off)}, None where there is none."""
    def icon(table: bytes, i: int) -> int | None:
        return table[i] + 1 if i < len(table) and table[i] < ICON_COUNT else None
    return {oid: (icon(on, oid), icon(off, oid)) for oid in output_ids}


def icon_users(
        scenarios: dict[int, int],
        outputs: dict[int, tuple[int | None, int | None]],
        shortcuts: dict[int, int] | None = None,
) -> dict[int, list[tuple[str, int]]]:
    """{icon number: [("scenario", id) | ("output_on", id) | ("output_off", id)
    | ("shortcut", n), ...]}."""
    users: dict[int, list[tuple[str, int]]] = {}
    for n, icon in sorted((shortcuts or {}).items()):
        users.setdefault(icon, []).append(("shortcut", n))
    for sid, n in sorted(scenarios.items()):
        users.setdefault(n, []).append(("scenario", sid))
    for oid, (on, off) in sorted(outputs.items()):
        if on is not None:
            users.setdefault(on, []).append(("output_on", oid))
        if off is not None:
            users.setdefault(off, []).append(("output_off", oid))
    return users
