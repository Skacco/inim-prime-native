from inim.prime.native.models.thermostats import (
    parse_labels,
    parse_temperatures,
    thermostat_name,
    thermostat_status_payload,
)


def test_status_payload():
    assert thermostat_status_payload() == bytes.fromhex("2b000000" "7400000000000000")


def test_parse_temperatures():
    status = bytearray(122)
    status[24 + 1 * 2:24 + 1 * 2 + 2] = (215).to_bytes(2, "little")     # 21.5 °C
    status[24 + 31 * 2:24 + 31 * 2 + 2] = (183).to_bytes(2, "little")    # 18.3 °C
    status[24 + 2 * 2:24 + 2 * 2 + 2] = b"\xff\xff"                       # absent
    assert parse_temperatures(bytes(status)) == {1: 21.5, 31: 18.3}


def test_names():
    labels = parse_labels(b"Soggiorno".ljust(16, b"\x00") + b"\xff" * 16 + b"Camera".ljust(16, b"\x00"), 3)
    assert labels == {1: "Soggiorno", 3: "Camera"}
    assert thermostat_name(1, labels, {1: "Sonda taverna"}) == "Soggiorno"
    assert thermostat_name(31, labels, {1: "Sonda taverna"}) == "Sonda taverna"
    assert thermostat_name(2, labels, {}) == "Termostato 2"
