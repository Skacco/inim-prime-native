from typing import Final

from inim.prime.native.utils import Interval

OUTPUT_TERMINAL_IDS_INTERVAL: Final[Interval] = Interval(1005, 1009)

# The panel's own dedicated outputs (relay, "Uscita 1"...) are the 5 terminals
# after the zone terminals. Firmware 5 put 500 more zone terminals before them
# (video, radio, "and" zones), so there they are 1505..1509; their labels moved
# too (0x14041D30, read by Prime/STUDIO on a 5.00 and holding "RELE' 001",
# "USCITA 001", ... there, while 0x1403CBB0 holds user code names).
OUTPUT_TERMINAL_IDS_INTERVAL_FW5: Final[Interval] = Interval(1505, 1509)
OUTPUT_LABELS_ADDRESS_FW5: Final[int] = 0x14041D30


def _major(firmware: str | None) -> int | None:
    major, _, _ = (firmware or "").strip().partition(".")
    return int(major) if major.isdigit() else None


def get_output_terminal_ids_interval(firmware: str | None) -> Interval:
    major = _major(firmware)
    return OUTPUT_TERMINAL_IDS_INTERVAL_FW5 if major is not None and major >= 5 else OUTPUT_TERMINAL_IDS_INTERVAL


def get_output_labels_address(firmware: str | None) -> int | None:
    """None: the default (Address.OUTPUT_LABELS)."""
    major = _major(firmware)
    return OUTPUT_LABELS_ADDRESS_FW5 if major is not None and major >= 5 else None
