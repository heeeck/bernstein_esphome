# bernstein_esphome

ESPHome replacement for the 2.4 GHz remote control of a shower toilet,
plus the tools used to reverse engineer its radio protocol.

An ESP32 with an nRF24L01+ module (AS01-ML01S) sends exactly the frames the
original remote sends, so every function of the toilet can be controlled from
Home Assistant. The same module can also listen to the original remote and
log its frames.

## Features

| Home Assistant entity | Function |
|---|---|
| Buttons Po-Dusche, Ladydusche, Föhn, Stop | start/stop a program with the stored settings |
| Numbers Wassertemperatur, Dusche Skalierung (intensity), Dusche Position | shower settings, shared by both showers |
| Numbers Föhn Skalierung, Föhntemperatur, Sitztemperatur | dryer and seat settings |
| Select Modus | Normal / Pulsierend / Massage / Oszillierend |
| Select Licht | Aus / An / Nachtlicht |
| Switch Absaugung | odour extraction on/off |
| Text sensors Fernbedienung Frame / Befehl | last frame received from the original remote |
| Action `send_raw(function, parameter)` | any frame, for experiments |

## Protocol in short

nRF24L01+ on channel 60 (2460 MHz), address `01:10:10:43:34`, 1-byte CRC,
dynamic payload length. Every button press sends one 6-byte frame:

```
30  FUNC  PARAM  SUM  ID0  ID1      SUM = (FUNC + PARAM) & 0xFF
```

The link is one-way (the toilet never answers), so the remote — and the
ESP — keep all settings themselves and send absolute values. `ID0 ID1`
identify the remote; the toilet ignores them. Details, function codes and
open questions: [toilette_reverse/docs/PROTOCOL.md](toilette_reverse/docs/PROTOCOL.md).

## Repository layout

| Path | Content |
|---|---|
| [`toilette_reverse/esphome/`](toilette_reverse/esphome/) | ESPHome firmware (`toilette.yaml`) and the external component `toilet_remote` |
| [`toilette_reverse/docs/PROTOCOL.md`](toilette_reverse/docs/PROTOCOL.md) | protocol documentation |
| [`toilette_reverse/toilet_re/`](toilette_reverse/toilet_re/) | Python tools: SPI capture with a R&S RTB2004 logic analyzer, nRF24 decoder, protocol reference |
| [`toilette_reverse/captures/`](toilette_reverse/captures/) | raw SPI captures of the original remote |

Wiring, build and usage: [toilette_reverse/README.md](toilette_reverse/README.md).

## Quick start

```bash
cd toilette_reverse
python3 -m venv .venv && .venv/bin/pip install esphome
cp esphome/secrets.yaml.example esphome/secrets.yaml   # fill in WiFi and keys
cd esphome
../.venv/bin/esphome run toilette.yaml --device /dev/ttyUSB0   # later: --device OTA
```
