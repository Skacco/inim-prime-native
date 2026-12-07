import asyncio

from inim.prime.native.const import FrameOperation
from inim.prime.native.wire.frame import InnerFrame, OuterFrame
from inim.prime.native.wire.header import OuterHeader
from inim.prime.native.wire.transport import Transport


def _response(outer_length_delta: int = 0) -> bytes:
    inner = InnerFrame.build(encrypted_payload=bytes(range(48)), operation=list(FrameOperation)[0])
    frame = OuterFrame.from_bytes(OuterFrame.assemble(inner))
    frame.header.inner_frame_length_int += outer_length_delta
    return frame.to_bytes()


def _receive(raw: bytes) -> bytes:
    async def run():
        reader = asyncio.StreamReader()
        reader.feed_data(raw)
        reader.feed_eof()
        transport = Transport("x", 0)
        transport._reader = reader
        return await transport._receive(OuterHeader)
    return asyncio.run(run())


def test_outer_length_shorter_than_inner_frame_reads_the_rest():
    # PrimeLAN 4.00: outer header declares 16 bytes less than the inner frame
    good = _response()
    got = _receive(_response(-16))
    assert got == good
    OuterFrame.disassemble(got)


def test_consistent_frame_unchanged():
    good = _response()
    assert _receive(good) == good


def test_no_extra_read_when_the_inner_header_is_not_valid():
    raw = bytearray(_response(-16))
    raw[12:14] = b"\x00\x00"  # break the inner magic (outer header is 12 bytes)
    got = _receive(bytes(raw))
    assert len(got) == len(raw) - 16
