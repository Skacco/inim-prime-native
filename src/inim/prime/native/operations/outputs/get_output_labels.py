from inim.prime.native.const import Address
from inim.prime.native.operations.base import get_labels
from inim.prime.native.operations.outputs.const import OUTPUT_TERMINAL_IDS_INTERVAL
from inim.prime.native.utils import Interval
from inim.prime.native.wire.protocol import Protocol


async def get_output_labels(
        protocol: Protocol,
        interval: Interval = OUTPUT_TERMINAL_IDS_INTERVAL,
        address: int | None = None,
) -> dict[int, str]:
    return await get_labels(
        protocol, interval, Address.OUTPUT_LABELS if address is None else address, - interval.start,
    )