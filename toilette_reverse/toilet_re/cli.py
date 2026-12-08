"""Command line interface.

Examples::

    # Guided capture of all buttons (6 presses each)
    python -m toilet_re session

    # Context button (auto-identified), then plus/minus labeled after each press
    python -m toilet_re free

    # Capture presses of one button only
    python -m toilet_re capture licht --count 3

    # Re-decode stored captures, with the full command log
    python -m toilet_re decode captures/licht_*.npz -v

    # Table of all payloads per button across all captures
    python -m toilet_re summary captures/
"""

from __future__ import annotations

import argparse
import logging
import re
import select
import sys
import termios
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from . import nrf24, protocol
from .capture import LogicCapture, Wiring
from .scope import RTB2004, CaptureSettings
from .spi import PinEdge, timeline

DEFAULT_HOST = "192.168.0.132"
DEFAULT_OUTDIR = Path("captures")


def analyse_capture(capture: LogicCapture) -> nrf24.Session:
    return nrf24.analyse(timeline(capture))


def print_session(session: nrf24.Session, verbose: bool) -> None:
    if verbose:
        for event in session.events:
            if isinstance(event, PinEdge):
                print(f"  {event.t * 1e3:9.3f} ms  {event.pin:<4} {'HIGH' if event.level else 'LOW'}")
            else:
                status = f"[{nrf24.describe_status(event.status)}]" if event.status is not None else ""
                print(f"  {event.t * 1e3:9.3f} ms  {event!s:<70} {status}")
        print()
    if not session.transmissions:
        print("  no transmissions found")
    for tx in session.transmissions:
        ack = f" ack_payload={tx.ack_payload.hex(' ')}" if tx.ack_payload else ""
        print(
            f"  TX @ {tx.t_load * 1e3:8.3f} ms  addr={tx.tx_address}  "
            f"payload={tx.payload.hex(' ')}  result={tx.result}{ack}"
        )


#: Buttons of the remote, in the order used by the guided session.
#: Labels are ASCII so they can be used in file names.
REMOTE_BUTTONS = (
    "po_dusche", "lady_dusche", "stop", "foehn", "staerke", "minus", "plus",
    "skalierung", "position", "toggle", "licht", "absaugung", "person1", "person2",
)


def open_scope(args: argparse.Namespace) -> RTB2004:
    """Connect to the scope and prepare it for capturing button presses."""
    scope = RTB2004(args.host)
    print(f"Connected: {scope.identify()}")
    scope.reset_state()
    wiring = Wiring()
    scope.configure_spi_decoder(wiring.csn, wiring.sck, wiring.mosi, wiring.miso)
    scope.configure_logic_capture(
        CaptureSettings(time_scale=args.time_scale, record_length=args.record_length)
    )
    return scope


def flush_stdin() -> None:
    """Discard keystrokes typed while no prompt was active.

    Without this, an Enter hit during a readout would immediately abort the
    *next* acquisition and the previous waveform would be saved again.
    """
    if sys.stdin.isatty():
        termios.tcflush(sys.stdin, termios.TCIFLUSH)


def ask(prompt: str) -> str:
    """input() that treats Ctrl-D as an empty answer."""
    try:
        return input(prompt)
    except EOFError:
        print()
        return ""


def enter_pressed() -> bool:
    """Non-blocking check whether the user hit Enter (POSIX terminals only)."""
    if not sys.stdin.isatty():
        return False
    ready, _, _ = select.select([sys.stdin], [], [], 0)
    if ready:
        sys.stdin.readline()
        return True
    return False


def acquire_press(
    scope: RTB2004, args: argparse.Namespace, prompt: str
) -> tuple[LogicCapture, nrf24.Session] | None:
    """Arm the scope, show ``prompt`` once it is armed, wait and decode.

    The prompt (with a terminal bell) is printed only when the scope really
    waits for the trigger, so a press right after the beep is never lost.

    Acquisitions without any radio transmission are discarded and the scope
    is re-armed silently: the remote performs a lone SPI write
    (``CONFIG = 0x00``, power-down) ~30 s after the last press, which would
    otherwise steal the trigger. A forced readout (Enter) is always returned.

    Returns the capture and its decoded session, or None if no trigger
    occurred within ``args.timeout``. Nothing is saved.
    """
    aborted = False
    announced = False

    def abort_requested() -> bool:
        nonlocal aborted
        aborted = enter_pressed()
        return aborted

    def announce() -> None:
        nonlocal announced
        if not announced:
            print(f"\a{prompt} (Enter = force readout if it hangs)", flush=True)
            announced = True

    flush_stdin()
    while True:
        if not scope.single_and_wait(
            timeout=args.timeout, should_abort=abort_requested, on_armed=announce
        ):
            print("  timeout, no trigger")
            return None
        capture = scope.fetch_logic()
        session = analyse_capture(capture)
        if session.transmissions or aborted:
            break
        print("  (ignored SPI activity without radio transmission - still waiting)",
              flush=True)

    capture.meta["captured_at"] = datetime.now().isoformat(timespec="seconds")
    if aborted:
        # The memory may still hold the previous acquisition - flag it.
        capture.meta["forced_readout"] = True
        print("  (forced readout - verify this is a new press)")
    print_session(session, args.verbose)
    return capture, session


def save_capture(
    capture: LogicCapture, label: str, index: int, args: argparse.Namespace, meta: dict | None = None
) -> Path:
    """Store ``capture`` under ``<outdir>/<label>_<timestamp>_<index>.npz``."""
    capture.label = label
    capture.meta.update(meta or {})
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = capture.save(args.outdir / f"{label}_{stamp}_{index:02d}.npz")
    print(f"  saved {path} ({len(capture.samples)} samples, "
          f"{1 / capture.sample_period / 1e6:.1f} MSa/s)")
    return path


def record_press(
    scope: RTB2004, label: str, index: int, args: argparse.Namespace, prompt: str
) -> nrf24.Session | None:
    """Wait for one press of a known button, save it and return its decode."""
    result = acquire_press(scope, args, prompt)
    if result is None:
        return None
    capture, session = result
    save_capture(capture, label, index, args)
    return session


def cmd_capture(args: argparse.Namespace) -> int:
    with open_scope(args) as scope:
        for n in range(1, args.count + 1):
            record_press(scope, args.label, n, args,
                         f"[{n}/{args.count}] READY - press {args.label.upper()} now")
    return 0


def cmd_session(args: argparse.Namespace) -> int:
    """Guided walk through all buttons; repeats a press if no TX was seen."""
    buttons = args.buttons or REMOTE_BUTTONS
    with open_scope(args) as scope:
        for b_index, button in enumerate(buttons, 1):
            print(f"\n=== Button {b_index}/{len(buttons)}: {button.upper()} ===")
            n = 1
            while n <= args.presses:
                session = record_press(scope, button, n, args,
                                       f"[{n}/{args.presses}] READY - press {button.upper()} now")
                if session is None or not session.transmissions:
                    print("  no transmission captured - please press again")
                    continue
                n += 1
    print("\nSession complete. Run: python -m toilet_re summary")
    return 0


#: Answers accepted after a press in free mode.
FREE_MODE_ANSWERS = {"+": "plus", "-": "minus"}
FREE_MODE_HELP = "[+] plus  [-] minus  [k] new context button  [x] discard  [q] quit"


def cmd_free(args: argparse.Namespace) -> int:
    """Record context-dependent presses (plus/minus) after a context button.

    Workflow:
      1. The user presses a context button (e.g. Po-Dusche). It is identified
         automatically from its payload via the protocol rules
         (:func:`protocol.identify`); the user is never asked for a name.
      2. The user presses any number of buttons and types after each press
         whether it was plus (+) or minus (-). ``k`` marks the press as a new
         context button (identified again), ``x`` discards it.

    All presses are saved with the sequence id, step number, button and
    current context so ``sequences`` can replay them in order.
    """
    sequence = datetime.now().strftime("seq%Y%m%d_%H%M%S")
    context: str | None = None
    step = 0

    def store(capture: LogicCapture, button: str) -> None:
        nonlocal step
        step += 1
        save_capture(capture, f"{sequence}_{step:03d}_{button}", step, args,
                     meta={"sequence": sequence, "step": step,
                           "button": button, "context": context})

    def identify(session: nrf24.Session) -> str | None:
        """Name the pressed button from its payload - never asks the user."""
        if not session.transmissions:
            return None
        payload = session.transmissions[0].payload
        return protocol.identify(payload) or f"ungueltig_{payload.hex()}"

    print(f"Sequence {sequence}")
    with open_scope(args) as scope:
        while True:
            if context is None:
                result = acquire_press(
                    scope, args, "\nREADY - press a CONTEXT button (e.g. Po-Dusche)")
                if result is None:
                    continue
                context = identify(result[1])
                if context is None:
                    print("  no transmission / not identified - please press again")
                    continue
                print(f"  -> context: {context.upper()}")
                store(result[0], context)
                continue

            result = acquire_press(
                scope, args, f"\n[{context.upper()}] READY - press plus/minus")
            if result is None:
                continue
            capture, session = result
            if not session.transmissions:
                print("  no transmission captured - please press again")
                continue
            while True:
                answer = ask(f"  What was it? {FREE_MODE_HELP}: ").strip().lower()
                if answer in FREE_MODE_ANSWERS or answer in ("k", "x", "q"):
                    break
            if answer in FREE_MODE_ANSWERS:
                store(capture, FREE_MODE_ANSWERS[answer])
            elif answer == "k":
                new_context = identify(session)
                if new_context:
                    context = new_context
                    print(f"  -> context: {context.upper()}")
                    store(capture, context)
            elif answer == "q":
                break
    print("\nDone. Run: python -m toilet_re sequences")
    return 0


def cmd_decode(args: argparse.Namespace) -> int:
    for path in args.files:
        capture = LogicCapture.load(path)
        print(f"{path}  label={capture.label!r}")
        session = analyse_capture(capture)
        print_session(session, args.verbose)
        if args.config:
            for name, desc in session.final_config.summary().items():
                print(f"    {name:<11} {desc}")
    return 0


def cmd_summary(args: argparse.Namespace) -> int:
    payloads: dict[str, list[str]] = defaultdict(list)
    addresses: set[str] = set()
    for path in sorted(Path(args.directory).glob("*.npz")):
        capture = LogicCapture.load(path)
        for tx in analyse_capture(capture).transmissions:
            button = capture.meta.get("button") or capture.label or path.stem
            payloads[button].append(tx.payload.hex(" "))
            addresses.add(tx.tx_address)
    print(f"TX addresses seen: {', '.join(sorted(addresses)) or '-'}\n")
    for label in sorted(payloads):
        print(f"{label}:")
        seen: dict[str, int] = defaultdict(int)
        for payload in payloads[label]:
            seen[payload] += 1
        for payload, count in seen.items():
            print(f"    {payload}   x{count}")
    return 0


def cmd_sequences(args: argparse.Namespace) -> int:
    """Print the payloads of free-mode sequences in press order."""
    steps: dict[str, list[tuple[int, str, str]]] = defaultdict(list)
    for path in sorted(Path(args.directory).glob("seq*.npz")):
        capture = LogicCapture.load(path)
        payload = " | ".join(t.payload.hex(" ") for t in analyse_capture(capture).transmissions)
        steps[capture.meta["sequence"]].append(
            (capture.meta["step"], capture.meta["button"], payload or "-")
        )
    for sequence, entries in sorted(steps.items()):
        print(f"{sequence}:")
        for step, button, payload in sorted(entries):
            print(f"  {step:3d}  {button:<14} {payload}")
    return 0


def cmd_codes(args: argparse.Namespace) -> int:
    """Print the table of all known command codes."""
    print(f"Radio: channel {protocol.RF_CHANNEL} ({2400 + protocol.RF_CHANNEL} MHz), "
          f"address {protocol.ADDRESS.hex(':').upper()}, RF_SETUP 0x{protocol.RF_SETUP:02X}, "
          f"CRC {protocol.CRC_BYTES} byte, dynamic payload\n")
    print(f"{'Button':<31} {'Payload':<19} Description")
    for code in protocol.KNOWN_CODES:
        print(f"{code.button:<31} {code.frame.hex(' '):<19} {code.description}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="toilet_re", description=__doc__.split("\n")[0])
    parser.add_argument("--debug", action="store_true", help="log SCPI traffic")
    sub = parser.add_subparsers(dest="command", required=True)

    scope_opts = argparse.ArgumentParser(add_help=False)
    scope_opts.add_argument("--host", default=DEFAULT_HOST)
    scope_opts.add_argument("--outdir", type=Path, default=DEFAULT_OUTDIR)
    scope_opts.add_argument("--time-scale", type=float, default=10e-3,
                            help="s/div, 12 divisions on screen (default: 10 ms)")
    scope_opts.add_argument("--record-length", type=int, default=1_000_000)
    scope_opts.add_argument("--timeout", type=float, default=None,
                            help="seconds to wait per press (default: forever)")
    scope_opts.add_argument("-v", "--verbose", action="store_true",
                            help="print every SPI command")

    p = sub.add_parser("capture", parents=[scope_opts],
                       help="capture presses of a single button")
    p.add_argument("label", help="name of the button being pressed, e.g. 'licht'")
    p.add_argument("--count", type=int, default=1, help="number of presses to record")
    p.set_defaults(func=cmd_capture)

    p = sub.add_parser("session", parents=[scope_opts],
                       help="guided capture of every button of the remote")
    p.add_argument("buttons", nargs="*", help=f"subset of buttons (default: all {len(REMOTE_BUTTONS)})")
    p.add_argument("--presses", type=int, default=6, help="captures per button")
    p.set_defaults(func=cmd_session)

    p = sub.add_parser("free", parents=[scope_opts],
                       help="context button, then plus/minus presses labeled after each press")
    p.set_defaults(func=cmd_free)

    p = sub.add_parser("decode", help="decode stored captures")
    p.add_argument("files", nargs="+", type=Path)
    p.add_argument("-v", "--verbose", action="store_true", help="print every SPI command")
    p.add_argument("-c", "--config", action="store_true", help="print final radio configuration")
    p.set_defaults(func=cmd_decode)

    p = sub.add_parser("summary", help="list payloads per button across captures")
    p.add_argument("directory", type=Path, nargs="?", default=DEFAULT_OUTDIR)
    p.set_defaults(func=cmd_summary)
    p = sub.add_parser("codes", help="list all known command codes")
    p.set_defaults(func=cmd_codes)

    p = sub.add_parser("sequences", help="show free-mode sequences in press order")
    p.add_argument("directory", type=Path, nargs="?", default=DEFAULT_OUTDIR)
    p.set_defaults(func=cmd_sequences)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.WARNING,
                        format="%(levelname)s %(name)s: %(message)s")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
