"""Interpretation of nRF24L01(+) SPI traffic.

Turns raw SPI transfers into readable commands, tracks the register state
written by the MCU (a "shadow" register file) and extracts every radio
transmission together with the RF configuration in effect at that moment.

Reference: Nordic nRF24L01+ Product Specification v1.0, chapters 8 and 9.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from .spi import PinEdge, SpiTransfer

# --------------------------------------------------------------------------
# Register map
# --------------------------------------------------------------------------

REGISTER_NAMES: dict[int, str] = {
    0x00: "CONFIG",
    0x01: "EN_AA",
    0x02: "EN_RXADDR",
    0x03: "SETUP_AW",
    0x04: "SETUP_RETR",
    0x05: "RF_CH",
    0x06: "RF_SETUP",
    0x07: "STATUS",
    0x08: "OBSERVE_TX",
    0x09: "RPD",
    0x0A: "RX_ADDR_P0",
    0x0B: "RX_ADDR_P1",
    0x0C: "RX_ADDR_P2",
    0x0D: "RX_ADDR_P3",
    0x0E: "RX_ADDR_P4",
    0x0F: "RX_ADDR_P5",
    0x10: "TX_ADDR",
    0x11: "RX_PW_P0",
    0x12: "RX_PW_P1",
    0x13: "RX_PW_P2",
    0x14: "RX_PW_P3",
    0x15: "RX_PW_P4",
    0x16: "RX_PW_P5",
    0x17: "FIFO_STATUS",
    0x1C: "DYNPD",
    0x1D: "FEATURE",
}

#: Registers whose value is a multi-byte address transmitted LSByte first.
ADDRESS_REGISTERS = {0x0A, 0x0B, 0x10}

# --------------------------------------------------------------------------
# Field decoders
# --------------------------------------------------------------------------


def _flags(value: int, names: dict[int, str]) -> str:
    set_flags = [name for bit, name in names.items() if value & (1 << bit)]
    return "|".join(set_flags) if set_flags else "-"


def describe_status(status: int) -> str:
    """Human-readable STATUS register (returned as first MISO byte)."""
    parts = []
    if status & 0x40:
        parts.append("RX_DR")
    if status & 0x20:
        parts.append("TX_DS")
    if status & 0x10:
        parts.append("MAX_RT")
    pipe = (status >> 1) & 0x07
    parts.append("RX_FIFO_EMPTY" if pipe == 7 else f"RX_P{pipe}")
    if status & 0x01:
        parts.append("TX_FULL")
    return ",".join(parts)


def rf_data_rate(rf_setup: int) -> str:
    """Decode the data-rate bits of RF_SETUP (RF_DR_LOW=bit5, RF_DR_HIGH=bit3)."""
    low, high = bool(rf_setup & 0x20), bool(rf_setup & 0x08)
    if low and high:
        # Reserved per datasheet; real nRF24L01+ silicon is reported to
        # prioritise RF_DR_LOW, i.e. run at 250 kbps. Must be verified.
        return "reserved (RF_DR_LOW+RF_DR_HIGH, likely 250 kbps)"
    if low:
        return "250 kbps"
    return "2 Mbps" if high else "1 Mbps"


def rf_power(rf_setup: int) -> str:
    return {0: "-18 dBm", 1: "-12 dBm", 2: "-6 dBm", 3: "0 dBm"}[(rf_setup >> 1) & 0x03]


def describe_register(reg: int, data: bytes) -> str:
    """Decode the meaning of a register value."""
    if reg in ADDRESS_REGISTERS:
        return "addr " + format_address(data)
    if not data:
        return ""
    v = data[0]
    if reg == 0x00:
        mode = "PRX" if v & 0x01 else "PTX"
        power = "PWR_UP" if v & 0x02 else "PWR_DOWN"
        crc = f"CRC{2 if v & 0x04 else 1}" if v & 0x08 else "CRC_OFF"
        masked = _flags(v, {6: "MASK_RX_DR", 5: "MASK_TX_DS", 4: "MASK_MAX_RT"})
        return f"{power} {mode} {crc} masks={masked}"
    if reg in (0x01, 0x02, 0x1C):
        return "pipes=" + _flags(v, {i: f"P{i}" for i in range(6)})
    if reg == 0x03:
        return f"address width {(v & 0x03) + 2} bytes"
    if reg == 0x04:
        return f"ARD={((v >> 4) + 1) * 250} us ARC={v & 0x0F}"
    if reg == 0x05:
        return f"channel {v & 0x7F} = {2400 + (v & 0x7F)} MHz"
    if reg == 0x06:
        return f"{rf_data_rate(v)}, {rf_power(v)}" + (", CONT_WAVE" if v & 0x80 else "")
    if reg == 0x07:
        return "clear " + _flags(v, {6: "RX_DR", 5: "TX_DS", 4: "MAX_RT"})
    if reg == 0x08:
        return f"PLOS_CNT={v >> 4} ARC_CNT={v & 0x0F}"
    if reg == 0x1D:
        return _flags(v, {2: "EN_DPL", 1: "EN_ACK_PAY", 0: "EN_DYN_ACK"})
    if 0x11 <= reg <= 0x16:
        return f"{v & 0x3F} bytes"
    return ""


def format_address(lsb_first: bytes) -> str:
    """Format an address as sent over SPI (LSByte first) in on-air order."""
    return ":".join(f"{b:02X}" for b in reversed(lsb_first))


# --------------------------------------------------------------------------
# Command decoding
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Command:
    """One decoded SPI command."""

    t: float
    name: str
    status: int | None
    register: int | None = None
    data: bytes = b""
    raw: SpiTransfer | None = None

    @property
    def is_write(self) -> bool:
        return self.name == "W_REGISTER"

    def __str__(self) -> str:
        parts = [self.name]
        if self.register is not None:
            parts.append(REGISTER_NAMES.get(self.register, f"REG_{self.register:02X}"))
        if self.data:
            parts.append(self.data.hex(" "))
            if self.register == 0x07 and not self.is_write:
                parts.append(f"({describe_status(self.data[0])})")
            elif self.register is not None:
                desc = describe_register(self.register, self.data)
                if desc:
                    parts.append(f"({desc})")
        return " ".join(parts)


def decode_command(transfer: SpiTransfer) -> Command:
    """Decode one SPI transfer into an nRF24L01 command."""
    if not transfer.mosi:
        return Command(transfer.t_start, "EMPTY", None, raw=transfer)
    op = transfer.mosi[0]
    status = transfer.miso[0] if transfer.miso else None
    tx_data, rx_data = transfer.mosi[1:], transfer.miso[1:]

    def cmd(name: str, register: int | None = None, data: bytes = b"") -> Command:
        return Command(transfer.t_start, name, status, register, data, transfer)

    if op & 0xE0 == 0x00:
        return cmd("R_REGISTER", op & 0x1F, rx_data)
    if op & 0xE0 == 0x20:
        return cmd("W_REGISTER", op & 0x1F, tx_data)
    if op & 0xF8 == 0xA8:
        return cmd(f"W_ACK_PAYLOAD_P{op & 0x07}", data=tx_data)
    fixed = {
        0x61: ("R_RX_PAYLOAD", rx_data),
        0xA0: ("W_TX_PAYLOAD", tx_data),
        0xB0: ("W_TX_PAYLOAD_NOACK", tx_data),
        0xE1: ("FLUSH_TX", b""),
        0xE2: ("FLUSH_RX", b""),
        0xE3: ("REUSE_TX_PL", b""),
        0x60: ("R_RX_PL_WID", rx_data),
        0x50: ("ACTIVATE", tx_data),
        0xFF: ("NOP", b""),
    }
    if op in fixed:
        name, data = fixed[op]
        return cmd(name, data=data)
    return cmd(f"UNKNOWN_{op:02X}", data=tx_data)


# --------------------------------------------------------------------------
# Radio state tracking
# --------------------------------------------------------------------------


@dataclass
class RadioConfig:
    """Snapshot of the RF-relevant registers written by the MCU."""

    registers: dict[int, bytes] = field(default_factory=dict)

    def get(self, reg: int) -> int | None:
        value = self.registers.get(reg)
        return value[0] if value else None

    def summary(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for reg in (0x05, 0x06, 0x00, 0x03, 0x10, 0x0A, 0x01, 0x04, 0x1C, 0x1D):
            if reg in self.registers:
                out[REGISTER_NAMES[reg]] = describe_register(reg, self.registers[reg])
        return out


@dataclass
class Transmission:
    """One payload sent over the air."""

    t_load: float
    payload: bytes
    no_ack: bool
    config: RadioConfig
    t_ce_high: float | None = None
    result: str = "unknown"  # "acked", "max_rt" or "unknown"
    ack_payload: bytes = b""

    @property
    def tx_address(self) -> str:
        addr = self.config.registers.get(0x10)
        return format_address(addr) if addr else "?"


@dataclass
class Session:
    """All commands, pin events and transmissions of one capture."""

    events: list[Command | PinEdge]
    transmissions: list[Transmission]
    final_config: RadioConfig


def analyse(timeline: Iterable[SpiTransfer | PinEdge]) -> Session:
    """Replay the SPI/pin timeline and extract the transmissions.

    A transmission is created on every ``W_TX_PAYLOAD``. Its outcome is taken
    from the next STATUS value that has TX_DS or MAX_RT set; a payload read
    with ``R_RX_PAYLOAD`` after a successful (acked) transmission while the
    radio is still in PTX mode is attached to it as ACK payload. Incomplete
    transfers (cut off by the capture window) are listed but otherwise
    ignored.
    """
    config = RadioConfig()
    events: list[Command | PinEdge] = []
    transmissions: list[Transmission] = []
    pending: Transmission | None = None

    for item in timeline:
        if isinstance(item, PinEdge):
            events.append(item)
            if pending and item.pin == "CE" and item.level == 1 and pending.t_ce_high is None:
                pending.t_ce_high = item.t
            continue

        command = decode_command(item)
        events.append(command)
        if not item.complete:
            # A cut-off transfer must not alter the register model or
            # produce a transmission with a partial payload.
            continue

        if command.status is not None and pending is not None:
            if command.status & 0x20:
                pending.result = "acked"
                pending = None
            elif command.status & 0x10:
                pending.result = "max_rt"
                pending = None

        if command.is_write and command.register is not None:
            config.registers[command.register] = command.data
        elif command.name in ("W_TX_PAYLOAD", "W_TX_PAYLOAD_NOACK"):
            pending = Transmission(
                t_load=command.t,
                payload=command.data,
                no_ack=command.name.endswith("NOACK"),
                config=RadioConfig(dict(config.registers)),
            )
            transmissions.append(pending)
        elif (
            command.name == "R_RX_PAYLOAD"
            and transmissions
            and transmissions[-1].result == "acked"
            and not (config.get(0x00) or 0) & 0x01  # still PTX, i.e. an ACK payload
        ):
            transmissions[-1].ack_payload = command.data

    return Session(events=events, transmissions=transmissions, final_config=config)
