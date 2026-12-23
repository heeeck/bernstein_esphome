# toilette_reverse

Reverse engineering of a shower-toilet remote control. The remote talks to the
toilet through an **AS01-ML01S V4.0** radio module (nRF24L01+ compatible).
Its SPI bus is sniffed with a **Rohde & Schwarz RTB2004** MSO, decoded in
software, and the nRF24L01 traffic is interpreted down to the application
frames.

Protocol findings: see [docs/PROTOCOL.md](docs/PROTOCOL.md).

## Hardware setup

| Logic channel | nRF24L01 pin | Notes |
|---|---|---|
| D0 | CE   | |
| D1 | CSN  | trigger source (falling edge) |
| D2 | SCK  | bit-banged, ~35 kHz |
| D3 | MOSI | |
| D4 | MISO | |
| D5 | IRQ  | active low |

The scope is reached over LAN at `192.168.0.132` (raw SCPI, port 5025). It
accepts only **one** SCPI connection at a time.

## Installation

Python ≥ 3.10 and NumPy are required.

```bash
pip install -e .          # or simply run from the project root with python3 -m toilet_re
```

## Usage

All commands are run from the project root; captures go to `captures/`.

```bash
# Guided capture of every button (6 presses each, beeps when armed)
python3 -m toilet_re session
python3 -m toilet_re session plus minus          # only selected buttons

# Single button
python3 -m toilet_re capture licht --count 3

# Context-dependent buttons: press a context button (identified from the
# protocol, no name input), then press plus/minus and type +/- after each press
python3 -m toilet_re free

# Offline analysis
python3 -m toilet_re decode captures/licht_*.npz -v -c   # full SPI/nRF24 log + radio config
python3 -m toilet_re summary                             # payloads per button
python3 -m toilet_re sequences                           # free-mode sequences in order
python3 -m toilet_re codes                               # table of all known command codes
```

Tests (no extra dependencies):

```bash
python3 -m unittest discover -s tests -v
```

If an acquisition ever hangs although the remote was pressed, hit **Enter**:
the acquisition is stopped and whatever is in memory is read out.

## ESPHome transmitter (ESP32 + AS01-ML01S)

`esphome/` contains an ESPHome firmware that replaces the remote: an
ESP32-WROOM-32D drives a second AS01-ML01S (nRF24L01+) with exactly the radio
configuration and frames documented in [docs/PROTOCOL.md](docs/PROTOCOL.md).

| AS01-ML01S | ESP32 |
|---|---|
| VCC  | 3V3 (10 µF directly at the module) |
| GND  | GND |
| SCK  | GPIO18 |
| MOSI | GPIO23 |
| MISO | GPIO19 |
| CSN  | GPIO5 |
| CE   | GPIO4 |
| IRQ  | GPIO16 (optional) |

```bash
python3 -m venv .venv && .venv/bin/pip install esphome
cp esphome/secrets.yaml.example esphome/secrets.yaml   # fill in WiFi etc.
cd esphome
../.venv/bin/esphome run toilette.yaml --device /dev/ttyUSB0   # first flash via USB, later OTA
```

The external component `esphome/components/toilet_remote` mirrors the
remote's state model (the link is open loop):

| Entity | Frame |
|---|---|
| Buttons Po-Dusche / Ladydusche / Föhn | start frame with the stored settings (`X1 YZ`, `X2 YZ`, `04 YZ`) |
| Button Stop | `00 00` |
| Numbers Wassertemperatur (0..5), Dusche Skalierung (0..4), Dusche Position (1..5) — shared by both showers; Föhn Skalierung (0..4), Föhntemperatur (0..5), Sitztemperatur (0..5) | stored (restored after reboot); sent as `T6 VV` at once if the setting belongs to the running program or is a temperature, like plus/minus |
| Selects Modus (Normal / Pulsierend / Massage / Oszillierend), Licht (Aus / An / Nachtlicht) | `15 00..03`, `5a 00/01/02` |
| Switch Absaugung | `4a 01/00` |
| HA action `esphome.toilette_send_raw(function, parameter)` | any frame, for experiments |
| Text sensors Fernbedienung Frame / Befehl (diagnostic) | last frame received from the original remote (`receive: true`) |
| Select Empfänger Datenrate (config) | RF_SETUP of the receiver, for the data-rate test |

Position is shown 1-based as on the remote's display and sent 0-based.
Person 1/2 (`1a 00/01`) is deliberately not implemented; user profiles are
handled in Home Assistant (or via `send_raw`).

With `receive: true` the module listens between transmissions and logs every
frame of the original remote, decoded (see docs/PROTOCOL.md section 5):

```bash
../.venv/bin/esphome logs toilette.yaml --device OTA | grep "RX #"
```
To compare the ESP's SPI traffic bit by bit with the original remote, set
`data_rate: 200kHz`, attach the RTB2004 probes to the ESP's module and use
`python3 -m toilet_re capture` / `decode -v -c` as usual.

## Package layout

| Module | Purpose |
|---|---|
| `toilet_re/scope.py`   | SCPI client for the RTB2004 logic analyzer (setup, arm, wait, download) |
| `toilet_re/capture.py` | Raw sample container, wiring definition, `.npz` persistence |
| `toilet_re/spi.py`     | Software SPI decoder (mode 0) and CE/IRQ edge extraction |
| `toilet_re/nrf24.py`   | nRF24L01 command/register interpreter, shadow registers, TX extraction |
| `toilet_re/protocol.py` | Radio parameters, command codes, frame builders and rule-based identification |
| `toilet_re/cli.py`     | Command line front end |

## RTB2004 pitfalls (FW 02.400)

These cost time during development and are handled in `scope.py`:

* **Roll mode** at ≥ 50 ms/div caps the record length at ~125 kSa → disabled.
* **`SING` acquires `ACQ:NSIN:COUN` waveforms** (factory default 16) before
  it counts as complete → forced to 1.
* `ACQ:STAT?` reads `STOP` both while armed and after some acquisitions;
  completion is detected via the WTRIG bit (bit 3) of `STAT:OPER:COND?`.
* Downloading 10 MSa takes several seconds, long enough to miss the next
  press; 1 MSa over 120 ms (≈ 8 MSa/s) is ample for the 35 kHz SPI clock.
* `LOG1:DATA?` with `FORM UINT,8` returns one byte per sample, bit *n* = D*n*.
