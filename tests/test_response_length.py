import asyncio

from inim.prime.native.operations.panel.get_panel_info import RESPONSE_PAYLOAD_DATA_LENGTH
from inim.prime.native.const import CommandOperation
from inim.prime.native.wire.payload import CommandResponsePayload, CommandWithPinResponsePayload
from inim.prime.native.wire.protocol import Protocol


class _Probe(Protocol):
    def __init__(self):
        self.asked = None

    async def exchange_payload(self, payload, operation, response_payload_length=None, masked=None):
        self.asked = response_payload_length
        raise RuntimeError("stop")


def _asked(call) -> int:
    probe = _Probe.__new__(_Probe)
    probe.asked = None
    try:
        asyncio.run(call(probe))
    except RuntimeError:
        pass
    return probe.asked


def test_expected_response_counts_the_payload_header():
    # PrimeLAN boards send back only the length asked in the outer header: it must include the header
    asked = _asked(lambda p: p.execute_command(CommandOperation.GET_PANEL_INFO, response_payload_data_length=RESPONSE_PAYLOAD_DATA_LENGTH))
    assert asked == RESPONSE_PAYLOAD_DATA_LENGTH + CommandResponsePayload.Layout.data.start == 38


def test_expected_response_with_pin_counts_both_headers():
    asked = _asked(lambda p: p.execute_command_with_pin(CommandOperation.GET_PANEL_INFO, pin="1234", response_payload_data_length=10))
    assert asked == 10 + CommandWithPinResponsePayload.Layout.data.start
