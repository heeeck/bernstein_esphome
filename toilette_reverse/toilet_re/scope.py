"""Remote control of a Rohde & Schwarz RTB2004 as a logic analyzer.

The RTB2004 speaks SCPI over a raw TCP socket on port 5025, so no VISA
installation is needed. Only the small command subset required to capture
the MSO logic pod (D0..D7) is implemented here.

Lessons learned on the real instrument (FW 02.400):

* At >= 50 ms/div the scope switches to *roll mode*, which silently caps the
  record length at ~125 kSa. Roll mode is therefore disabled explicitly.
* ``ACQ:POIN:AUT OFF`` is rejected with "Settings conflict" while roll mode
  is active; it must be sent after roll mode has been turned off.
* ``LOG1:DATA?`` with ``FORM UINT,8`` returns one byte per sample, where
  bit *n* is the state of digital channel D*n*.
* ``SING`` acquires ``ACQ:NSIN:COUN`` waveforms (default 16!) before the
  acquisition counts as complete, so the count is forced to 1.
* Completion of a single acquisition is detected via ``STAT:OPER:COND?``
  (see :meth:`RTB2004.single_and_wait`).
"""

from __future__ import annotations

import logging
import socket
import time
from dataclasses import dataclass
from typing import Callable

import numpy as np

from .capture import LogicCapture

log = logging.getLogger(__name__)

DEFAULT_PORT = 5025


class ScopeError(RuntimeError):
    """Raised when the instrument reports an error or misbehaves."""


@dataclass(frozen=True)
class CaptureSettings:
    """Acquisition parameters for a logic capture.

    Attributes:
        time_scale: Horizontal scale in s/div (the screen has 12 divisions).
        reference_percent: Trigger position as a percentage of the screen
            width. The scope snaps this to its own grid (e.g. 5 -> 8.33 %).
        record_length: Requested acquisition memory depth in samples.
        trigger_channel: Digital channel the edge trigger listens on.
        trigger_falling: Trigger on the falling edge if True, rising otherwise.
    """

    time_scale: float = 10e-3
    reference_percent: float = 5.0
    record_length: int = 1_000_000
    trigger_channel: int = 1
    trigger_falling: bool = True


class RTB2004:
    """Minimal SCPI client for the RTB2004 logic analyzer function."""

    def __init__(self, host: str, port: int = DEFAULT_PORT, timeout: float = 10.0) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self._connect()

    # ------------------------------------------------------------------ I/O

    def _connect(self) -> None:
        self._sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        self._rfile = self._sock.makefile("rb")

    def _recover_from_timeout(self, command: str) -> ScopeError:
        """Re-open the connection after a read timeout.

        A buffered socket reader is unusable after a timeout, and a late
        reply would desynchronise all following queries. The instrument
        serves only one connection, so the old one is closed first.
        """
        log.warning("Timeout on %r - reconnecting", command)
        self.close()
        time.sleep(0.5)
        self._connect()
        self.reset_state()
        return ScopeError(f"Timeout waiting for reply to {command!r} (reconnected)")

    def close(self) -> None:
        self._rfile.close()
        self._sock.close()

    def __enter__(self) -> "RTB2004":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def write(self, command: str) -> None:
        log.debug("> %s", command)
        self._sock.sendall(command.encode("ascii") + b"\n")

    def query(self, command: str) -> str:
        self.write(command)
        try:
            reply = self._rfile.readline().decode("ascii", errors="replace").strip()
        except TimeoutError:
            raise self._recover_from_timeout(command) from None
        log.debug("< %s", reply)
        return reply

    def query_block(self, command: str, timeout: float = 300.0) -> bytes:
        """Send a query that returns an IEEE 488.2 block.

        Supports definite-length (``#<n><len><data>``) and indefinite-length
        (``#0<data>\\n``) blocks.
        """
        self.write(command)
        self._sock.settimeout(timeout)
        try:
            header = self._rfile.read(2)
            if len(header) != 2 or header[:1] != b"#" or not header[1:2].isdigit():
                raise ScopeError(f"Unexpected block header {header!r} for {command}")
            n_digits = int(header[1:2])
            if n_digits == 0:
                return self._rfile.readline().rstrip(b"\n")
            digits = self._rfile.read(n_digits)
            if len(digits) != n_digits or not digits.isdigit():
                raise ScopeError(f"Malformed block length {digits!r} for {command}")
            length = int(digits)
            payload = self._rfile.read(length)
            self._rfile.readline()  # trailing newline
        except TimeoutError:
            raise self._recover_from_timeout(command) from None
        finally:
            self._sock.settimeout(self.timeout)
        if len(payload) != length:
            raise ScopeError(f"Short block: got {len(payload)} of {length} bytes")
        return payload

    def check_error(self, context: str = "") -> None:
        """Raise ScopeError if the instrument error queue is not empty."""
        reply = self.query("SYST:ERR?")
        code = int(reply.split(",", 1)[0])
        if code != 0:
            raise ScopeError(f"{context}: {reply}" if context else reply)

    # ------------------------------------------------------------ high level

    def reset_state(self) -> None:
        """Bring the instrument into a known idle state.

        Stops a possibly still armed acquisition (e.g. left over from an
        aborted run) and clears the error queue, which may otherwise contain
        stale errors such as -410 "Query INTERRUPTED".
        """
        self.write("STOP")
        self.query("*OPC?")
        self.write("*CLS")

    def identify(self) -> str:
        return self.query("*IDN?")

    def configure_logic_capture(self, settings: CaptureSettings) -> None:
        """Set up timebase, memory depth and edge trigger for a single shot."""
        self.write("STOP")
        self.write("*CLS")
        self.write("LOG1:STAT ON")
        self.write("TIM:ROLL:AUT OFF")
        self.write("TIM:ROLL:ENAB OFF")
        self.write(f"TIM:SCAL {settings.time_scale:.6E}")
        self.write("TIM:POS 0")
        self.write(f"TIM:REF {settings.reference_percent}")
        # The reference position is snapped by the scope; the resulting
        # "Data out of range" warning is harmless, so clear it here.
        self.query("SYST:ERR?")
        self.write("ACQ:POIN:AUT OFF")
        self.write(f"ACQ:POIN:VAL {settings.record_length}")
        self.write("TRIG:A:TYPE EDGE")
        self.write(f"TRIG:A:SOUR D{settings.trigger_channel}")
        self.write(f"TRIG:A:EDGE:SLOP {'NEG' if settings.trigger_falling else 'POS'}")
        self.write("TRIG:A:MODE NORM")
        # SING acquires ACQ:NSIN:COUN waveforms (factory default 16) before it
        # reports completion - we want exactly one acquisition per press.
        self.write("ACQ:NSIN:COUN 1")
        self.check_error("configure_logic_capture")

    def configure_spi_decoder(self, cs: int, sck: int, mosi: int, miso: int) -> None:
        """Configure the on-screen SPI decoder (BUS1) for visual inspection.

        Purely cosmetic: all decoding in this project is done in software.
        """
        for command in (
            "BUS1:TYPE SPI",
            f"BUS1:SPI:CS:SOUR D{cs}",
            "BUS1:SPI:CS:POL NEG",
            f"BUS1:SPI:CLOC:SOUR D{sck}",
            "BUS1:SPI:CLOC:POL POS",
            f"BUS1:SPI:MOSI:SOUR D{mosi}",
            f"BUS1:SPI:MISO:SOUR D{miso}",
            "BUS1:SPI:BORD MSBF",
            "BUS1:SPI:SSIZ 8",
            "BUS1:STAT ON",
        ):
            self.write(command)
        try:
            self.check_error("configure_spi_decoder")
        except ScopeError as exc:  # display only - never fatal
            log.warning("On-screen SPI decoder not configured: %s", exc)

    #: Bit 3 of STATus:OPERation:CONDition - set while waiting for a trigger.
    WAITING_FOR_TRIGGER = 1 << 3

    def single_and_wait(
        self,
        timeout: float | None = None,
        poll: float = 0.25,
        settle_polls: int = 4,
        should_abort: Callable[[], bool] | None = None,
        on_armed: Callable[[], None] | None = None,
        arm_timeout: float = 3.0,
    ) -> bool:
        """Arm a single acquisition and block until it has completed.

        The instrument needs a moment after ``SING`` before it accepts a
        trigger; a press in that window is lost or only partly captured.
        ``on_armed`` is therefore called only once the scope reports that it
        is waiting for a trigger - that is the moment to prompt the user.

        Completion is detected via the WTRIG bit of ``STAT:OPER:COND?``,
        which is set while the scope is armed. The bit has to stay clear for
        ``settle_polls`` consecutive polls because it briefly drops while the
        instrument re-arms internally.

        ``ACQ:STAT?`` is not usable for this: it reads ``STOP`` both while
        armed and after some completed acquisitions.

        Args:
            timeout: Seconds to wait for a trigger; ``None`` waits forever.
            poll: Polling interval in seconds.
            settle_polls: Consecutive "not waiting" polls required.
            should_abort: Optional callback polled in the wait loop; if it
                returns True the acquisition is stopped and treated as
                complete, so whatever is in memory can still be read out.
            on_armed: Optional callback invoked once the scope is armed.
            arm_timeout: Maximum time to wait for the armed state. If it is
                not seen in time (e.g. the trigger fired immediately),
                ``on_armed`` is called anyway.

        Returns:
            True if an acquisition completed, False on timeout (the
            acquisition is stopped in that case).
        """
        self.write("SING")
        armed_deadline = time.monotonic() + arm_timeout
        while not self._waiting_for_trigger() and time.monotonic() < armed_deadline:
            time.sleep(0.05)
        if on_armed is not None:
            on_armed()
        deadline = None if timeout is None else time.monotonic() + timeout
        idle = 0
        while idle < settle_polls:
            if deadline is not None and time.monotonic() > deadline:
                self.write("STOP")
                return False
            if should_abort is not None and should_abort():
                self.write("STOP")
                time.sleep(0.5)
                return True
            idle = 0 if self._waiting_for_trigger() else idle + 1
            time.sleep(poll)
        return True

    def _waiting_for_trigger(self) -> bool:
        return bool(int(self.query("STAT:OPER:COND?")) & self.WAITING_FOR_TRIGGER)

    def fetch_logic(self, pod: int = 1) -> LogicCapture:
        """Download the full-resolution samples of logic pod ``pod``."""
        self.write("FORM UINT,8")
        self.write(f"LOG{pod}:DATA:POIN DMAX")
        header = self.query(f"LOG{pod}:DATA:HEAD?")
        start_s, stop_s, n_str, _ = header.split(",")
        start, stop, n_samples = float(start_s), float(stop_s), int(n_str)
        raw = self.query_block(f"LOG{pod}:DATA?")
        if len(raw) != n_samples:
            log.warning("Header announced %d samples, received %d", n_samples, len(raw))
        samples = np.frombuffer(raw, dtype=np.uint8).copy()
        if len(samples) < 2:
            raise ScopeError(f"Empty logic record ({len(samples)} samples)")
        return LogicCapture(
            samples=samples,
            t_start=start,
            # start/stop are the times of the first and the last sample
            sample_period=(stop - start) / (len(samples) - 1),
            source=self.identify(),
        )
