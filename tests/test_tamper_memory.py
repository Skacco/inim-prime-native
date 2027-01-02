"""Tampering as Prime/STUDIO reads it (AreeRealTime and ZoneRealTime)."""
import pytest

from inim.prime.native.models.partitions import PartitionState, PartitionStatus
from inim.prime.native.models.zones import ZoneStatus


@pytest.mark.parametrize("raw, state, alarm, tamper", [
    ("000400", PartitionState.OK, False, False),
    ("000402", PartitionState.OK, False, True),        # over, still in memory
    ("020402", PartitionState.TAMPER, False, True),    # in progress, disarmed too
    ("000403", PartitionState.OK, True, True),
    ("010101", PartitionState.ALARM, True, False),
])
def test_area(raw, state, alarm, tamper):
    status = PartitionStatus.decode(bytes.fromhex(raw))
    assert (status.partition_state, status.alarm_memory, status.tamper_memory) == (state, alarm, tamper)


def test_zone():
    # bits: 0 alarm memory, 1 tamper memory, 2 short circuit memory, 3 enabled, 4 bypassed
    assert [ZoneStatus.decode_tamper_memory_byte(b) for b in (0x08, 0x09, 0x0A, 0x0C, 0x18)] == [
        False, False, True, True, False]
