from inim.prime.native.wire.payload import CommandWithPinRequestPayload
from inim.prime.native.wire.protocol import Protocol
from inim.prime.native.const import CommandOperation


def test_debug_hex_masks_the_pin():
    payload = CommandWithPinRequestPayload.assemble(CommandOperation.GET_TERMINAL_STATUSES, pin="123456", data=b"\x00\x00\x14\x00")
    dump = Protocol._hex(payload, CommandWithPinRequestPayload.Layout.pin)
    assert dump == "07 00 00 00 ** ** ** ** ** ** 00 00 14 00"
    assert "01 02 03" not in dump
