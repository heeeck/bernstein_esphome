"""Container for raw logic-analyzer samples and the board wiring.

A capture is stored as a compressed ``.npz`` file so it can be re-decoded
offline at any time without the scope.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class Wiring:
    """Mapping of nRF24L01 module pins to logic channels D0..D7.

    The default reflects the probe setup on the AS01-ML01S V4.0 module of the
    shower-toilet remote control.
    """

    ce: int = 0
    csn: int = 1
    sck: int = 2
    mosi: int = 3
    miso: int = 4
    irq: int = 5


@dataclass
class LogicCapture:
    """Raw samples of one acquisition.

    Attributes:
        samples: One byte per sample; bit *n* holds the level of channel D*n*.
        t_start: Time of the first sample relative to the trigger, in seconds.
        sample_period: Time between two samples, in seconds.
        wiring: Pin mapping used when the capture was taken.
        label: Free-form tag, typically the button that was pressed.
        source: Instrument identification string.
        meta: Additional free-form metadata (stored as JSON).
    """

    samples: np.ndarray
    t_start: float
    sample_period: float
    wiring: Wiring = field(default_factory=Wiring)
    label: str = ""
    source: str = ""
    meta: dict = field(default_factory=dict)

    def channel(self, index: int) -> np.ndarray:
        """Return the 0/1 level of digital channel ``index`` as ``uint8``."""
        return (self.samples >> index) & 1

    def time_of(self, sample_index: int | np.ndarray) -> float | np.ndarray:
        """Convert a sample index to seconds relative to the trigger."""
        return self.t_start + sample_index * self.sample_period

    @property
    def duration(self) -> float:
        return len(self.samples) * self.sample_period

    # ------------------------------------------------------------ persistence

    def save(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        info = {
            "t_start": self.t_start,
            "sample_period": self.sample_period,
            "wiring": asdict(self.wiring),
            "label": self.label,
            "source": self.source,
            "meta": self.meta,
        }
        np.savez_compressed(path, samples=self.samples, info=json.dumps(info))
        return path if path.suffix == ".npz" else path.with_suffix(path.suffix + ".npz")

    @classmethod
    def load(cls, path: str | Path) -> "LogicCapture":
        with np.load(path) as data:
            info = json.loads(str(data["info"]))
            return cls(
                samples=data["samples"],
                t_start=info["t_start"],
                sample_period=info["sample_period"],
                wiring=Wiring(**info["wiring"]),
                label=info.get("label", ""),
                source=info.get("source", ""),
                meta=info.get("meta", {}),
            )
