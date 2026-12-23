"""Known radio parameters and command codes of the shower-toilet remote.

This module is the single source of truth for everything decoded so far and
can be used to *generate* frames (e.g. for an own nRF24L01+ transmitter).
See ``docs/PROTOCOL.md`` for how each code was derived.

Frame layout (6 bytes, sent as one nRF24 payload)::

    30  FUNC  PARAM  SUM  ID0  ID1      SUM = (FUNC + PARAM) & 0xFF

ID0/ID1 identify the remote (``ff 2d`` on the sniffed one, ``04 ff`` on a
second one); the toilet accepts any value.

Status: codes marked *hypothesis* in the docstrings are not yet confirmed.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

# --------------------------------------------------------------------------
# Radio layer (nRF24L01+ register values written by the remote)
# --------------------------------------------------------------------------

RF_CHANNEL = 60  #: 2400 + 60 = 2460 MHz
#: TX address in on-air order (MSByte first); written LSByte first via SPI.
ADDRESS = bytes.fromhex("0110104334")
ADDRESS_WIDTH = 5
CRC_BYTES = 1
#: RF_SETUP = 0x2E: RF_DR_LOW and RF_DR_HIGH both set (reserved
#: combination, *hypothesis*: 250 kbps), output power 0 dBm.
RF_SETUP = 0x2E
#: Dynamic payload length enabled (FEATURE.EN_DPL, DYNPD pipe 0).
DYNAMIC_PAYLOAD = True
#: The receiver never ACKs; the remote uses ARC=1 and ignores MAX_RT.
AUTO_RETRANSMIT_COUNT = 1

#: Register sequence written before every transmission (register, value).
INIT_SEQUENCE: tuple[tuple[int, bytes], ...] = (
    (0x1C, b"\x01"),  # DYNPD: pipe 0
    (0x1D, b"\x07"),  # FEATURE: EN_DPL | EN_ACK_PAY | EN_DYN_ACK
    (0x00, b"\x0a"),  # CONFIG: PWR_UP, PTX, CRC 1 byte
    (0x01, b"\x01"),  # EN_AA: pipe 0
    (0x02, b"\x01"),  # EN_RXADDR: pipe 0
    (0x03, b"\x03"),  # SETUP_AW: 5 bytes
    (0x04, b"\x01"),  # SETUP_RETR: ARD 250 us, ARC 1
    (0x05, bytes([RF_CHANNEL])),  # RF_CH
    (0x06, bytes([RF_SETUP])),  # RF_SETUP
    (0x10, ADDRESS[::-1]),  # TX_ADDR (LSByte first)
    (0x0A, ADDRESS[::-1]),  # RX_ADDR_P0 (for auto-ack)
)

# --------------------------------------------------------------------------
# Application frame
# --------------------------------------------------------------------------

HEADER = 0x30
#: Remote ID (bytes 4..5) of the sniffed remote, used by default. The toilet
#: does not check it: a second remote sends 04 ff, the ESP's ff 2d works too.
TRAILER = b"\xff\x2d"
VALUE_RANGE = range(0, 6)  #: plus/minus values are clamped to 0..5, step 1
#: Limited to the values seen in captures; the real maximum is unknown.
SKALIERUNG_RANGE = range(0, 5)
POSITION_RANGE = range(0, 5)  #: on-air value, displayed as 1..5


class Function(IntEnum):
    """Function codes (FUNC byte, or its low nibble for showers/Föhn)."""

    STOP = 0x00
    PO_DUSCHE = 0x01  #: low nibble; high nibble = water temperature (X)
    LADY_DUSCHE = 0x02  #: low nibble; high nibble = water temperature (X)
    FOEHN = 0x04
    MODUS = 0x15  #: shower mode
    SET_FAN_TEMP = 0x06  #: setting 0, fan (Föhn) temperature 0..5
    SET_WATER_TEMP = 0x16  #: setting 1, water temperature 0..5
    SET_SEAT_TEMP = 0x26  #: setting 2, seat temperature 0..5
    POSITION = 0x36
    SKALIERUNG = 0x46
    PERSON = 0x1A
    ABSAUGUNG = 0x4A
    LICHT = 0x5A


def checksum(func: int, param: int) -> int:
    return (func + param) & 0xFF


def build_frame(func: int, param: int, remote_id: bytes = TRAILER) -> bytes:
    """Assemble a complete 6-byte payload including checksum and remote ID."""
    if not (0 <= func <= 0xFF and 0 <= param <= 0xFF):
        raise ValueError("func and param must be bytes")
    if len(remote_id) != 2:
        raise ValueError("remote_id must be 2 bytes")
    return bytes([HEADER, func, param, checksum(func, param)]) + remote_id


def _nibble(name: str, value: int) -> int:
    if not 0 <= value <= 0x0F:
        raise ValueError(f"{name} must fit into a nibble (0..15), got {value}")
    return value


def _value(value: int, allowed: range = VALUE_RANGE, name: str = "value") -> int:
    if value not in allowed:
        raise ValueError(f"{name} must be in {allowed.start}..{allowed.stop - 1}, got {value}")
    return value


# --------------------------------------------------------------------------
# Frame builders, one per button
# --------------------------------------------------------------------------


def stop() -> bytes:
    return build_frame(Function.STOP, 0x00)


def shower(function: Function, water_temp: int, skalierung: int = 2, position: int = 2) -> bytes:
    """Start a shower (``PO_DUSCHE`` or ``LADY_DUSCHE``).

    The frame carries the complete setup: ``FUNC = X1/X2``, ``PARAM = YZ``.

    All three values are shared by both showers (the remote keeps one set).

    Args:
        water_temp: water temperature 0..5 (X, setting 1).
        skalierung: Skalierung value 0..4 (Y, setting 4).
        position: nozzle position as sent on air, 0..4 (Z, setting 3). The
            remote displays this value + 1, i.e. displayed position 1 is
            sent as 0.
    """
    if function not in (Function.PO_DUSCHE, Function.LADY_DUSCHE):
        raise ValueError("function must be PO_DUSCHE or LADY_DUSCHE")
    func = (_value(water_temp, name="water_temp") << 4) | function
    return build_frame(func, (_value(skalierung, SKALIERUNG_RANGE, "skalierung") << 4)
                       | _value(position, POSITION_RANGE, "position"))


def po_dusche(water_temp: int, skalierung: int = 2, position: int = 2) -> bytes:
    return shower(Function.PO_DUSCHE, water_temp, skalierung, position)


def lady_dusche(water_temp: int, skalierung: int = 2, position: int = 2) -> bytes:
    return shower(Function.LADY_DUSCHE, water_temp, skalierung, position)


def foehn(skalierung: int = 2, fan_temp: int = 3) -> bytes:
    """Start the dryer (``FUNC = 04``, ``PARAM = YZ``).

    Args:
        skalierung: Föhn's own Skalierung 0..4 (Y), confirmed: Föhn →
            Skalierung (`46 02`) → plus, plus (`46 04`) → Föhn sent `04 43`.
        fan_temp: fan temperature 0..5 (Z, setting 0), confirmed: Föhn
            `04 25` → minus `06 04` → Föhn `04 24`.
    """
    return build_frame(Function.FOEHN, (_value(skalierung, SKALIERUNG_RANGE, "skalierung") << 4)
                       | _value(fan_temp, name="fan_temp"))


def set_value(setting: int, value: int) -> bytes:
    """plus/minus/Toggle/Position/Skalierung: set ``setting`` to ``value``.

    Settings: 0 = fan temperature, 1 = water temperature, 2 = seat
    temperature (global; cycled by Toggle in the order 1 → 0 → 2),
    3 = Position, 4 = Skalierung (one set for both showers and a separate
    Skalierung for Föhn; the selector buttons send the value of the last
    started program).
    plus/minus adjust the selected one in steps of 1 (temperatures 0..5,
    Skalierung 0..4, Position 0..4 = displayed value - 1).
    """
    allowed = {3: POSITION_RANGE, 4: SKALIERUNG_RANGE}.get(setting, VALUE_RANGE)
    if setting not in range(5):
        raise ValueError("setting must be 0..4")
    return build_frame((setting << 4) | 0x06, _value(value, allowed))


def fan_temperature(value: int) -> bytes:
    return set_value(0, value)


def water_temperature(value: int) -> bytes:
    return set_value(1, value)


def seat_temperature(value: int) -> bytes:
    return set_value(2, value)


#: Shower modes (confirmed by the user). Every shower starts in normal; the
#: remote's mode button then cycles 1 → 2 → 3 → 0.
MODUS_NAMES = {0: "normal", 1: "pulsing", 2: "massage", 3: "oscillating"}


def modus(mode: int) -> bytes:
    """Shower mode: 0 = normal, 1 = pulsing, 2 = massage, 3 = oscillating."""
    if mode not in MODUS_NAMES:
        raise ValueError("mode must be 0..3")
    return build_frame(Function.MODUS, mode)


def position(value: int = 0) -> bytes:
    """Position button: selects setting 3 and sends its current value.

    Only the showers have a position; in the Föhn context it always sends 0.

    plus/minus afterwards send the same code with the new value. The value
    on air is the displayed position - 1 (display 1 = value 0).
    """
    return set_value(3, value)


def skalierung(value: int = 2) -> bytes:
    """Skalierung button: selects setting 4 and sends its current value.

    plus/minus afterwards send the same code with the new value (0..4).
    """
    return set_value(4, value)


def person(number: int) -> bytes:
    """User profile: 1 or 2."""
    if number not in (1, 2):
        raise ValueError("person must be 1 or 2")
    return build_frame(Function.PERSON, number - 1)


def absaugung(on: bool) -> bytes:
    return build_frame(Function.ABSAUGUNG, int(on))


#: Light modes as observed on the toilet. The second remote cycles 0 → 1 → 2,
#: the sniffed one sent 1 → 2 → 3; with 3 the light stayed on.
LICHT_MODES = {0: "off", 1: "on", 2: "night light (hypothesis)", 3: "sent by the sniffed remote"}


def licht(mode: int) -> bytes:
    """Light mode: 0 = off, 1 = on, 2 = night light (*hypothesis*), 3 = see LICHT_MODES."""
    if mode not in LICHT_MODES:
        raise ValueError("mode must be 0..3")
    return build_frame(Function.LICHT, mode)


# --------------------------------------------------------------------------
# Reference table
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class KnownCode:
    button: str
    frame: bytes
    description: str


#: Every distinct frame observed in the captures, with its meaning.
KNOWN_CODES: tuple[KnownCode, ...] = (
    KnownCode("Stop", stop(), "stops a running program (showers, Föhn); keeps settings"),
    KnownCode("Po-Dusche", po_dusche(3, 1, 2), "water temp 3, Skalierung 1, Position 2"),
    KnownCode("Po-Dusche", po_dusche(3), "water temp 3, Skalierung 2"),
    KnownCode("Po-Dusche", po_dusche(2), "water temp 2"),
    KnownCode("Po-Dusche", po_dusche(4), "water temp 4"),
    KnownCode("Po-Dusche", po_dusche(0), "water temp 0"),
    KnownCode("Po-Dusche", po_dusche(4, 4, 2), "water temp 4, Skalierung 4"),
    KnownCode("Po-Dusche", po_dusche(0, 4, 2), "water temp 0, Skalierung 4, Position 2"),
    KnownCode("Po-Dusche", po_dusche(0, 4, 0), "water temp 0, Skalierung 4, Position 0 (display 1)"),
    KnownCode("Ladydusche", lady_dusche(3, 1, 2), "water temp 3, Skalierung 1"),
    KnownCode("Ladydusche", lady_dusche(0), "water temp 0"),
    KnownCode("Föhn", foehn(), "Föhn Skalierung 2, fan temp 3"),
    KnownCode("Föhn", foehn(4), "Föhn Skalierung 4, fan temp 3"),
    *(KnownCode("Wassertemperatur (+/-, Toggle)", water_temperature(v), f"{v}") for v in VALUE_RANGE),
    *(KnownCode("Föhntemperatur (+/-, Toggle)", fan_temperature(v), f"{v}") for v in VALUE_RANGE),
    KnownCode("Sitztemperatur (+/-, Toggle)", seat_temperature(3), "3 (other values by pattern)"),
    *(KnownCode("Modus", modus(n), MODUS_NAMES[n]) for n in (1, 2, 3, 0)),
    *(KnownCode("Position / plus/minus", position(v), f"setting 3 = {v} (display {v + 1})")
      for v in POSITION_RANGE),
    *(KnownCode("Skalierung / plus/minus", skalierung(v), f"setting 4 = {v}") for v in range(5)),
    KnownCode("Person1", person(1), ""),
    KnownCode("Person2", person(2), ""),
    KnownCode("Absaugung", absaugung(True), "on"),
    KnownCode("Absaugung", absaugung(False), "off"),
    *(KnownCode("Licht", licht(m), LICHT_MODES[m]) for m in LICHT_MODES),
)


# --------------------------------------------------------------------------
# Decoding
# --------------------------------------------------------------------------

#: Function codes that are matched as a whole byte.
_EXACT_FUNCTIONS: dict[int, str] = {
    Function.STOP: "stop",
    Function.MODUS: "modus",
    Function.SET_FAN_TEMP: "fan_temp",
    Function.SET_WATER_TEMP: "water_temp",
    Function.SET_SEAT_TEMP: "seat_temp",
    Function.POSITION: "position",
    Function.SKALIERUNG: "skalierung",
    Function.PERSON: "person",
    Function.ABSAUGUNG: "absaugung",
    Function.LICHT: "licht",
}

#: Functions identified by the low nibble only (high nibble carries a value).
_NIBBLE_FUNCTIONS: dict[int, str] = {
    Function.PO_DUSCHE: "po_dusche",
    Function.LADY_DUSCHE: "lady_dusche",
    Function.FOEHN: "foehn",
}


@dataclass(frozen=True)
class Frame:
    """Parsed application frame."""

    function: int
    parameter: int
    checksum_ok: bool
    remote_id: bytes = TRAILER

    @classmethod
    def parse(cls, payload: bytes) -> "Frame | None":
        """Parse a payload (any remote ID); returns None if it does not match the layout."""
        if len(payload) != 6 or payload[0] != HEADER:
            return None
        func, param = payload[1], payload[2]
        return cls(func, param, checksum(func, param) == payload[3], bytes(payload[4:]))


def identify(payload: bytes) -> str | None:
    """Name the command contained in ``payload`` from the protocol rules.

    Returns a short ASCII name (e.g. ``po_dusche``, ``water_temp``, ``licht``),
    ``unbekannt_XX`` for a valid frame with an unknown function code ``XX``,
    or None if the payload is not a valid frame at all. Note that the
    ``*_temp`` codes are produced by plus, minus and Toggle alike.
    """
    frame = Frame.parse(payload)
    if frame is None or not frame.checksum_ok:
        return None
    if frame.function in _EXACT_FUNCTIONS:
        return _EXACT_FUNCTIONS[frame.function]
    if frame.function & 0x0F in _NIBBLE_FUNCTIONS:
        return _NIBBLE_FUNCTIONS[frame.function & 0x0F]
    return f"unbekannt_{frame.function:02x}"
