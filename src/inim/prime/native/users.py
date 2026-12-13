"""Users: the table of the panel's users, with the outputs each may command."""
from __future__ import annotations

# User table: one record per user, with a bitmask of the terminals the user
# may command at +0x60 (127 bytes, bit = terminal id), what PrimeLAN shows
# to its linked user. {firmware major: (first record, record size, users)}:
# 4.07 found from a full Prime/STUDIO read (Cristiano: the same 45 outputs as
# PrimeLAN), 5.00 from a PR060's.
USER_TABLE = {"4": (0x14088164, 224, 200), "5": (0x140A2190, 288, 150)}
USER_OUTPUTS_OFFSET = 0x60
USER_OUTPUTS_SIZE = 127
