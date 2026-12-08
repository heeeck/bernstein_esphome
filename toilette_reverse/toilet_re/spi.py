"""Software SPI decoder working on raw logic samples.

The remote's MCU drives the nRF24L01 in SPI mode 0 (CPOL=0, CPHA=0), MSB
first: data is sampled on the rising SCK edge while CSN is low. SCK is
bit-banged at roughly 35 kHz, so even a modest sample rate is sufficient.

Besides the SPI transfers, the CE and IRQ lines are turned into edge events
so the radio's state machine can be followed in time.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator

import numpy as np

from .capture import LogicCapture


@dataclass(frozen=True)
class SpiTransfer:
    """One CSN-framed SPI transaction.

    Attributes:
        t_start: Time of the CSN falling edge (s, relative to trigger).
        t_end: Time of the CSN rising edge (s).
        mosi: Bytes sent by the MCU.
        miso: Bytes returned by the radio.
        extra_bits: Number of trailing clocks that did not form a whole byte
            (non-zero indicates a glitch or a truncated capture).
        truncated: CSN was still low at the end of the capture, so the
            transfer is probably incomplete.
    """

    t_start: float
    t_end: float
    mosi: bytes
    miso: bytes
    extra_bits: int = 0
    truncated: bool = False

    @property
    def complete(self) -> bool:
        return not self.truncated and self.extra_bits == 0


@dataclass(frozen=True)
class PinEdge:
    """Level change on a control line (CE or IRQ)."""

    t: float
    pin: str
    level: int


def _edges(signal: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return sample indices of rising and falling edges of a 0/1 signal."""
    diff = np.diff(signal.astype(np.int8))
    return np.flatnonzero(diff == 1) + 1, np.flatnonzero(diff == -1) + 1


def _pack_bits(bits: np.ndarray) -> tuple[bytes, int]:
    whole = len(bits) // 8 * 8
    return bytes(np.packbits(bits[:whole])), len(bits) - whole


def decode_spi(capture: LogicCapture) -> list[SpiTransfer]:
    """Decode all complete SPI transactions in ``capture``.

    A transaction that is still open at the end of the capture is decoded up
    to the last sample; one that started before the capture is skipped since
    its first bits are missing.
    """
    w = capture.wiring
    csn = capture.channel(w.csn)
    sck = capture.channel(w.sck)
    mosi = capture.channel(w.mosi)
    miso = capture.channel(w.miso)

    sck_rise, _ = _edges(sck)
    csn_rise, csn_fall = _edges(csn)

    transfers: list[SpiTransfer] = []
    for start in csn_fall:
        later = csn_rise[csn_rise > start]
        end = int(later[0]) if len(later) else len(csn)
        clocks = sck_rise[(sck_rise > start) & (sck_rise < end)]
        mosi_bytes, extra = _pack_bits(mosi[clocks])
        miso_bytes, _ = _pack_bits(miso[clocks])
        transfers.append(
            SpiTransfer(
                t_start=float(capture.time_of(start)),
                t_end=float(capture.time_of(end)),
                mosi=mosi_bytes,
                miso=miso_bytes,
                extra_bits=extra,
                truncated=not len(later),
            )
        )
    return transfers


def decode_pin_edges(capture: LogicCapture) -> list[PinEdge]:
    """Return CE and IRQ level changes in chronological order."""
    events: list[PinEdge] = []
    for name, index in (("CE", capture.wiring.ce), ("IRQ", capture.wiring.irq)):
        rise, fall = _edges(capture.channel(index))
        events += [PinEdge(float(capture.time_of(i)), name, 1) for i in rise]
        events += [PinEdge(float(capture.time_of(i)), name, 0) for i in fall]
    return sorted(events, key=lambda e: e.t)


def timeline(capture: LogicCapture) -> Iterator[SpiTransfer | PinEdge]:
    """Merge SPI transfers and pin edges into one chronological stream."""
    items: list[SpiTransfer | PinEdge] = [*decode_spi(capture), *decode_pin_edges(capture)]
    return iter(sorted(items, key=lambda x: x.t_start if isinstance(x, SpiTransfer) else x.t))
