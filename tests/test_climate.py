import pytest

from inim.prime.native import climate


def _record(mode, season, manual, daily, weekly):
    return bytes([mode, season, manual]) + bytes(daily) + bytes(weekly)


def test_table_address():
    table = bytearray(climate.ADDRESS_TABLE_LENGTH)
    table[0x10 + 4 * 15:0x10 + 4 * 16] = (0xC43C).to_bytes(4, "little")
    assert climate.thermostat_table_address(bytes(table)) == 0xC43C
    assert climate.thermostat_record_address(0xC43C, 2) == 0xC43C + 195
    with pytest.raises(ValueError):
        climate.thermostat_record_address(0xC43C, 46)


def test_temperatures():
    assert climate.decode_temperature(0x46) == 17.0
    assert climate.decode_temperature(0x7E) == 22.6
    assert climate.encode_temperature(20.5) == 105
    assert climate.encode_temperature(10) == 0 and climate.encode_temperature(35.5) == 255
    for bad in (9.9, 35.6):
        with pytest.raises(ValueError):
            climate.encode_temperature(bad)


def test_parse_record():
    # a 5.00 PR060 record: manual, winter, 15.0 °C, a daily program
    daily = [0x50] * 5 + [0x7E] * 4 + [0x5A] * 6 + [0x7E] * 8 + [0x50]
    weekly = [0x64] * 168
    weekly[24:48] = [0x3C] * 24  # Tuesday 16.0
    raw = _record(1, 0, 0x32, daily, weekly)
    program = climate.parse_thermostat_program(2, raw)
    assert program.mode == "manual" and program.season == "winter" and program.manual == 15.0
    assert program.daily[0] == 18.0 and program.daily[5] == 22.6 and len(program.daily) == 24
    assert program.weekly[1] == (16.0,) * 24 and program.weekly[0][0] == 20.0
    assert program.set_point(1, 7) == 15.0  # manual
    off = climate.parse_thermostat_program(1, b"\xff" * 195)
    assert off is None
    table = b"\xff" * 195 + raw
    assert list(climate.parse_thermostat_programs(table)) == [2]


def test_writes():
    assert climate.mode_write("weekly") == (0, b"\x03")
    assert climate.season_write("summer") == (1, b"\x01")
    assert climate.manual_write(21.5) == (2, bytes([115]))
    offset, data = climate.daily_write([20.0] * 24)
    assert offset == 3 and data == b"\x64" * 24
    offset, data = climate.weekly_write(6, [18.0] * 24)
    assert offset == 27 + 6 * 24 and data == b"\x50" * 24
    with pytest.raises(ValueError):
        climate.mode_write("eco")
    with pytest.raises(ValueError):
        climate.daily_write([20.0] * 23)


def test_blinds():
    data = climate.blind_command_data([(1, 25)])
    assert len(data) == 600 and data[:3] == b"\x00\x80\x08" and not any(data[3:])
    data = climate.blind_command_data([(2, 100), (4, 0)])
    assert data[:6] == b"\x01\x80\x05\x03\x80\x06"
    assert climate.nearest_blind_position(30) == 25 and climate.nearest_blind_position(90) == 100
    assert climate.nearest_blind_position(12.5) == 0
    with pytest.raises(ValueError):
        climate.blind_command_data([(1, 30)])


class _FakeProtocol:
    def __init__(self, memory):
        self.memory = memory
        self.commands = []

    async def read_memory(self, address, length):
        return bytes(self.memory.get(address + i, 0xFF) for i in range(length))

    async def write_memory(self, address, data):
        for i, b in enumerate(data):
            self.memory[address + i] = b

    async def execute_command_with_pin(self, operation, data, pin, response_payload_data_length = None):
        self.commands.append((int(operation), data, pin, response_payload_data_length))
        return b"\x00"


def _client(memory):
    from inim.prime.native.client import Client
    client = Client("127.0.0.1", "pw", use_outer_frame = False)
    client._protocol = _FakeProtocol(memory)
    return client


def test_client_thermostat_and_blinds():
    import asyncio
    memory = {}
    entry = climate.ADDRESS_TABLE + 0x10 + 4 * 15
    for i, b in enumerate((0x18000).to_bytes(4, "little")):
        memory[entry + i] = b
    base = 0x18000 + 195  # thermostat 2
    for i, b in enumerate(_record(0, 0, 0x64, [0x64] * 24, [0x64] * 168)):
        memory[base + i] = b
    client = _client(memory)

    async def run():
        programs = await client.get_thermostat_programs([2])
        assert programs[2].mode == "off"
        program = await client.set_thermostat_manual(2, 21.0)
        assert program.manual == 21.0 and memory[base + 2] == 110
        program = await client.set_thermostat_weekly_day(2, 0, [19.0] * 24)
        assert program.weekly[0] == (19.0,) * 24
        await client.set_shutter_position(1, 25)
        operation, data, pin, answer = client._protocol.commands[-1]
        assert operation == 65 and data[:3] == b"\x00\x80\x08" and answer == 1
    asyncio.run(run())
