# Radio protocol of the shower-toilet remote

Status: work in progress (2026-12-23). Sections 1–3 were first derived from
SPI captures of the original remote's nRF24L01+ module (2026-12-07). Since
2026-12-23 a second remote of the same model is observed over the air with
the ESP's receiver (`receive: true`, section 5); results from that are marked
*(RX)*. Statements marked *hypothesis* still need confirmation.

## 1. Radio layer (nRF24L01+ configuration)

The remote's MCU re-initialises the radio on every button press with exactly
the same register sequence:

| Register | Value | Meaning |
|---|---|---|
| `DYNPD`      | `0x01` | dynamic payload length on pipe 0 |
| `FEATURE`    | `0x07` | EN_DPL, EN_ACK_PAY, EN_DYN_ACK |
| `CONFIG`     | `0x0A` | PWR_UP, PTX, CRC enabled, **1-byte CRC**, all IRQs unmasked |
| `EN_AA`      | `0x01` | auto-ack on pipe 0 |
| `EN_RXADDR`  | `0x01` | pipe 0 enabled (for the ACK) |
| `SETUP_AW`   | `0x03` | 5-byte addresses |
| `SETUP_RETR` | `0x01` | ARD 250 µs, **1 retransmit** |
| `RF_CH`      | `0x3C` | **channel 60 = 2460 MHz** |
| `RF_SETUP`   | `0x2E` | RF_DR_LOW **and** RF_DR_HIGH set (reserved combination, *hypothesis:* behaves as 250 kbps), 0 dBm |
| `TX_ADDR`    | `34 43 10 10 01` (LSB first) | address **`01:10:10:43:34`** |
| `RX_ADDR_P0` | same as TX_ADDR | needed to receive the auto-ack |

Since dynamic payload length is enabled, the on-air packet uses the
Enhanced ShockBurst format with a 9-bit packet control field.

### Transmission sequence per button press

1. Clear STATUS, write FEATURE/DYNPD and read them back.
2. Write the register block above, `FLUSH_RX`, `FLUSH_TX`, clear STATUS.
3. `W_TX_PAYLOAD` with the 6-byte frame, pulse CE high (~1 ms).
4. Wait for IRQ, read STATUS: in **all** captures so far `MAX_RT` is set,
   i.e. the toilet never sends an ACK. The remote does not care.
5. The init block is repeated once (without payload) and the radio is put
   into power-down (`CONFIG = 0x00`). Total duration ≈ 40 ms.
6. About 30 s after the last press the MCU writes `CONFIG = 0x00` once
   more (a lone SPI transfer without any transmission).

Consequence: the link is **open loop**. The remote keeps all state itself
(e.g. the light mode counter) and sends absolute target values. The remote
never switches its radio to RX, so the toilet cannot send anything back to
it.

## 2. Application frame

Every press sends exactly one 6-byte payload:

```
byte  0     1         2          3          4    5
      30    FUNC      PARAM      SUM        ID0  ID1
      |     |         |          |          `----`-- remote ID
      |     |         |          `-- (FUNC + PARAM) & 0xFF
      |     |         `------------- parameter / value
      |     `----------------------- function code
      `----------------------------- constant header
```

The checksum holds for every frame captured so far.

**Bytes 4..5 identify the remote** *(RX)*: the sniffed remote sends `ff 2d`,
the second remote `04 ff`, constant for every button. The toilet does
**not** check them: it reacts to the second remote and to the ESP, which
sends `ff 2d`.

## 3. Function codes

| Button | Frame (FUNC PARAM) | Notes |
|---|---|---|
| Stop        | `00 00` | stops a running program (Po-/Ladydusche, Föhn); stored values such as X are kept; holding the button sends one frame *(RX)* |
| Po-Dusche   | `X1 YZ` | see 3.1 |
| Ladydusche  | `X2 YZ` | see 3.1 |
| Föhn        | `04 YZ` | Y = Föhn Skalierung, Z = fan temperature, see 3.2 |
| Modus       | `15 0N` | shower mode: 0 = normal, 1 = pulsing, 2 = massage, 3 = oscillating (confirmed by the user). Every shower starts in normal; the first press after any other button sends 1, consecutive presses cycle 1 → 2 → 3 → 0 → 1 … Called "Stärke" in the 2026-12-07 capture labels. |
| Toggle      | `T6 VV` | cycles water temp (`16`) → fan temp (`06`) → seat temp (`26`), VV = current value; plus/minus then adjust the selected temperature *(RX)* |
| plus/minus  | `T6 VV` | sets the selected setting (context, Toggle, Position, Skalierung) to absolute value VV, always in steps of 1 |
| Position    | `36 VV` | selects setting 3 (nozzle position) and sends its value; plus/minus then send `36 VV`; on-air value = displayed position − 1 (0..4, display 1..5, clamped *(RX)*); appears as Z in the shower frames |
| Skalierung  | `46 VV` | selects setting 4 and sends its value; plus/minus then send `46 VV` (0..4, clamped *(RX)*); value appears as Y in the shower and Föhn frames |
| Person1     | `1a 00` | user profile; not implemented in the ESP (handled in software instead) |
| Person2     | `1a 01` | user profile; not implemented in the ESP |
| Absaugung   | `4a 0N` | N toggles 1/0 (on/off) |
| Licht       | `5a 0M` | M = light mode: 0 = off, 1 = on, 2 = night light (*hypothesis*), see 3.4 |

### 3.1 Shower frames `X1 YZ` / `X2 YZ`

The low nibble of FUNC selects the shower (1 = Po, 2 = Lady).

**Both showers share one set of settings** (water temperature, Skalierung,
Position), confirmed *(RX)*: Ladydusche minus `16 04`, Position minus `36 03`
→ Po-Dusche started with `41 43` (X = 4, Z = 3); Po-Dusche → Skalierung minus
`46 03` → Ladydusche started with `42 33` (Y = 3).

* **X = water temperature** (setting T1, adjusted with plus/minus), range **0..5**,
  clamped at both ends. The SPI captures fit as well: Po and Lady both sent
  X=3 at 19:27, Toggle in the Föhn context reported `16 03`, and Po-Dusche
  started with X=0 at 20:04 right after the Ladydusche sequence had ended at
  `16 00`. plus/minus always send `16 VV`, regardless of the active shower.
  Confirmed by the cross-check capture `captures/gegentest_*`:

  | Press | Frame | Setting T1 |
  |---|---|---|
  | Po-Dusche | `41 22` | 4 |
  | plus      | `16 05` | 5 |
  | plus      | `16 05` | 5 (clamped) |
  | minus ×3  | `16 04`, `16 03`, `16 02` | 4, 3, 2 |
  | Po-Dusche | `21 22` | 2 ✓ |

* **Y = Skalierung value** (setting 4), the shower's intensity. Not the
  Modus (Po-Dusche `01 22` → Modus `15 01` → Po-Dusche `01 22`, Y stays 2). After Skalierung was
  adjusted with plus/minus (`captures/seq20261207_201616_*`) the next
  Po-Dusche sent `41 42` (`captures/y_check_20261207_202009_01.npz`): Y moved
  from 2 to 4, while nothing else that could affect Y was pressed. The last
  *recorded* Skalierung value was 3 — an unrecorded plus press (see the note
  on missed presses below).
* **Stop does not reset X** (`captures/seq20261207_200831_*`: Po-Dusche
  `01 22` → plus `16 02` → plus `16 04` → Stop → Po-Dusche `41 22`).
* **plus/minus always step by 1** (confirmed by the user). Larger jumps in
  the captures (Po-Dusche plus 2 → 4 at 19:45 and 0 → 2 → 4 at 20:08,
  Skalierung 3 → 4 → 3 at 20:15–20:16, Position 3 → 0 and water temperature
  4 → 0 around 20:27) are presses the scope missed: it is armed once per
  expected press, so any press while it is downloading goes unrecorded.
  Ladydusche at 19:56 (`02 22` although Po had been left at 2 at 19:52) is
  explained the same way.
* **Z = Position** (setting 3, `36 VV`, 0..4), confirmed by
  `captures/seq20261207_202931_*`: Position `36 02` → minus → `36 01`,
  `36 00`, `36 00` (clamped) → Po-Dusche `01 40` (Z = 0). The value on air is
  the **displayed position − 1**: the remote's lowest position "1" is sent
  as 0.

Ladydusche sequence (`captures/seq20261207_195613_*`): `02 22`, plus ×6 →
`16 01..05, 05`, minus ×6 → `16 04..00, 00`.

So a shower start carries its complete setup; plus/minus additionally send
the new absolute value (`16 VV`) while the shower is running.

### 3.2 Föhn frame `04 YZ`

Föhn has its own settings: Skalierung (Y) and the fan temperature (Z).

* **Y = Föhn's own Skalierung** — confirmed by `captures/seq20261207_203822_*`:
  Föhn `04 23` → Skalierung `46 02` (Föhn's value, while Po was at 4) →
  plus `46 03`, `46 04` → Föhn `04 43`.
* **Föhn has no Position**: in the Föhn context Position sends `36 00` and
  plus/minus leave it at `36 00` (`captures/seq20261207_204014_*`).
  This also explains why Position sent `36 00` six times in the 19:36
  session — the last started program was Föhn.
* **Z = fan temperature** (setting T0) — confirmed *(RX)*: Föhn `04 25` →
  minus `06 04` → Föhn `04 24`. The SPI captures always showed Z = 3; plus
  right after Föhn continued from 3 there (`06 04` at 19:59). The fan
  temperature "set to 0 at 20:00" before the 20:35 capture was apparently
  changed back by unrecorded presses.

### 3.3 Settings family `T6 VV`

Toggle, plus/minus, Position (`36`) and Skalierung (`46`) all use function
codes with low nibble 6; the high nibble T selects one of several settings,
PARAM carries its absolute value. plus/minus adjust the default setting of
the active program (showers: T1, Föhn: T0) in steps of 1; Toggle cycles which
setting plus/minus act on (order T1 → T0 → T2, confirmed *(RX)*). Position and
Skalierung exist once for the showers and (Skalierung only) once for Föhn.

Settings (Toggle cycles 0..2 in the order T1 → T0 → T2; the meaning of
T0..T2 was confirmed by the user, the mapping follows from which setting
plus/minus adjust in the Föhn and shower contexts):

| Setting | Set command | Meaning | Appears in start frame |
|---|---|---|---|
| T0 | `06 VV` | **fan (Föhn) temperature** 0..5 | Föhn frame, Z |
| T1 | `16 VV` | **water temperature** 0..5 | shower frames, X |
| T2 | `26 VV` | **seat temperature** 0..5 (seen 2..5) | — (only set directly) |
| T3 | `36 VV` | **Position** 0..4 (on air = display − 1), shared by the showers | shower frames, Z |
| T4 | `46 VV` | **Skalierung** 0..4, one for the showers, one for Föhn | shower frames Y, Föhn frame Y |

### 3.4 Licht `5a 0M`

Observed on the toilet (2026-12-23):

| Sender | Frame | Light |
|---|---|---|
| ESP | `5a 00` | stayed off (was off) |
| ESP | `5a 01` | turned on |
| ESP | `5a 02` | stayed on |
| ESP | `5a 03` | stayed on |
| second remote | `5a 01` | stayed on |
| second remote | `5a 02` | turned off |
| second remote | `5a 00` | stayed off |

The toilet's light has three modes (off, on, night light). So 0 = off,
1 = on, and 2 is most likely the night light, which is hard to see in
daylight (*hypothesis*, check in the dark). The second remote cycles
0 → 1 → 2; the sniffed remote cycled 1 → 2 → 3, and the meaning of 3 is
unclear.

## 4. State kept by the remote

| Group | Settings | Carried in |
|---|---|---|
| Showers (Po and Lady share them) | water temperature, Skalierung, Position | `X1 YZ` / `X2 YZ` |
| Föhn | Skalierung, fan temperature | `04 YZ` |
| Global | seat temperature | — |

A selector button (Skalierung, Position) sends the value of the group of the
last started program, plus/minus change it, and the next start frame carries
it. Föhn → Skalierung sent `46 02` while the showers' Skalierung was 4 (SPI
capture 20:38 and *(RX)*).

Value ranges: temperatures 0..5, Skalierung 0..4, Position 0..4 (display
1..5); all clamped at both ends (*(RX)*: six plus presses at 4 stayed at 4).

## 4a. Open questions

* Licht `02` = night light: check in the dark.
* Skalierung is most likely the shower's intensity (water pressure); not
  verified on the toilet.
* Whether the reserved `RF_SETUP` data-rate combination really runs at
  250 kbps: switch the ESP's *Empfänger Datenrate* select and see which
  setting still receives the remote.
* Why the toilet never ACKs (possibly ACKs disabled on the receiver side).
* Whether the toilet transmits anything at all (channel scan with RPD).

## 5. Observing the remote with the ESP (receiver)

With `receive: true` the ESP listens on channel 60 / `01:10:10:43:34` between
its own transmissions and logs every frame decoded, e.g.
`RX #55  30 04 24 28 04 ff  Föhn: Skalierung 2, Föhntemperatur 4  [trailer 04 ff]`.

* Dynamic payload length needs auto-ack on the receiving pipe, so the ESP
  **acknowledges** the remote's packets. The remote then skips its single
  retransmission, even if the toilet missed the first packet.
* Reception is not perfect: about 1 in 7 presses was lost in the first
  sessions, and one frame arrived with a flipped bit (`56 03 19` instead of
  `16 03 19`) that the 1-byte radio CRC did not catch; the frame checksum
  did. *Hypothesis:* the ESP's own WiFi (channel 11, 2452–2472 MHz) overlaps
  channel 60 (2460 MHz).

## 6. Complete code table

Generated from `toilet_re/protocol.py` (`python3 -m toilet_re codes`); the
unit test `tests/test_protocol.py` verifies that every frame ever captured
is listed here.

| Button | Payload | Description |
|---|---|---|
| Stop | `30 00 00 00 ff 2d` | stops a running program (showers, Föhn); keeps settings |
| Po-Dusche | `30 31 12 43 ff 2d` | water temp 3, Skalierung 1, Position 2 |
| Po-Dusche | `30 31 22 53 ff 2d` | water temp 3, Skalierung 2 |
| Po-Dusche | `30 21 22 43 ff 2d` | water temp 2 |
| Po-Dusche | `30 41 22 63 ff 2d` | water temp 4 |
| Po-Dusche | `30 01 22 23 ff 2d` | water temp 0 |
| Po-Dusche | `30 41 42 83 ff 2d` | water temp 4, Skalierung 4 |
| Po-Dusche | `30 01 42 43 ff 2d` | water temp 0, Skalierung 4, Position 2 |
| Po-Dusche | `30 01 40 41 ff 2d` | water temp 0, Skalierung 4, Position 0 (display 1) |
| Ladydusche | `30 32 12 44 ff 2d` | water temp 3, Skalierung 1 |
| Ladydusche | `30 02 22 24 ff 2d` | water temp 0 |
| Föhn | `30 04 23 27 ff 2d` | Föhn Skalierung 2, fan temp 3 |
| Föhn | `30 04 43 47 ff 2d` | Föhn Skalierung 4, fan temp 3 |
| Wassertemperatur (+/-, Toggle) | `30 16 00 16 ff 2d` | 0 |
| Wassertemperatur (+/-, Toggle) | `30 16 01 17 ff 2d` | 1 |
| Wassertemperatur (+/-, Toggle) | `30 16 02 18 ff 2d` | 2 |
| Wassertemperatur (+/-, Toggle) | `30 16 03 19 ff 2d` | 3 |
| Wassertemperatur (+/-, Toggle) | `30 16 04 1a ff 2d` | 4 |
| Wassertemperatur (+/-, Toggle) | `30 16 05 1b ff 2d` | 5 |
| Föhntemperatur (+/-, Toggle) | `30 06 00 06 ff 2d` | 0 |
| Föhntemperatur (+/-, Toggle) | `30 06 01 07 ff 2d` | 1 |
| Föhntemperatur (+/-, Toggle) | `30 06 02 08 ff 2d` | 2 |
| Föhntemperatur (+/-, Toggle) | `30 06 03 09 ff 2d` | 3 |
| Föhntemperatur (+/-, Toggle) | `30 06 04 0a ff 2d` | 4 |
| Föhntemperatur (+/-, Toggle) | `30 06 05 0b ff 2d` | 5 |
| Sitztemperatur (+/-, Toggle) | `30 26 03 29 ff 2d` | 3 (other values by pattern) |
| Modus | `30 15 01 16 ff 2d` | pulsing |
| Modus | `30 15 02 17 ff 2d` | massage |
| Modus | `30 15 03 18 ff 2d` | oscillating |
| Modus | `30 15 00 15 ff 2d` | normal |
| Position / plus/minus | `30 36 00 36 ff 2d` | setting 3 = 0 (display 1) |
| Position / plus/minus | `30 36 01 37 ff 2d` | setting 3 = 1 (display 2) |
| Position / plus/minus | `30 36 02 38 ff 2d` | setting 3 = 2 (display 3) |
| Position / plus/minus | `30 36 03 39 ff 2d` | setting 3 = 3 (display 4) |
| Position / plus/minus | `30 36 04 3a ff 2d` | setting 3 = 4 (display 5) |
| Skalierung / plus/minus | `30 46 00 46 ff 2d` | setting 4 = 0 |
| Skalierung / plus/minus | `30 46 01 47 ff 2d` | setting 4 = 1 |
| Skalierung / plus/minus | `30 46 02 48 ff 2d` | setting 4 = 2 |
| Skalierung / plus/minus | `30 46 03 49 ff 2d` | setting 4 = 3 |
| Skalierung / plus/minus | `30 46 04 4a ff 2d` | setting 4 = 4 |
| Person1 | `30 1a 00 1a ff 2d` |  |
| Person2 | `30 1a 01 1b ff 2d` |  |
| Absaugung | `30 4a 01 4b ff 2d` | on |
| Absaugung | `30 4a 00 4a ff 2d` | off |
| Licht | `30 5a 00 5a ff 2d` | off |
| Licht | `30 5a 01 5b ff 2d` | on |
| Licht | `30 5a 02 5c ff 2d` | night light (hypothesis) |
| Licht | `30 5a 03 5d ff 2d` | sent by the sniffed remote |

Payloads are shown with the sniffed remote's ID `ff 2d`; other remotes send their own ID (section 2).
