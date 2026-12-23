# Radio protocol of the shower-toilet remote

Status: work in progress (2026-12-07). Everything below is derived from SPI
captures of the remote's nRF24L01+ module; statements marked *hypothesis*
still need confirmation.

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
(e.g. the light mode counter) and sends absolute target values.

## 2. Application frame

Every press sends exactly one 6-byte payload:

```
byte  0     1         2          3          4    5
      30    FUNC      PARAM      SUM        ff   2d
      |     |         |          |          `----`-- constant trailer
      |     |         |          `-- (FUNC + PARAM) & 0xFF
      |     |         `------------- parameter / value
      |     `----------------------- function code
      `----------------------------- constant header
```

The checksum holds for every frame captured so far.

## 3. Function codes

| Button | Frame (FUNC PARAM) | Notes |
|---|---|---|
| Stop        | `00 00` | stops a running program (Po-/Ladydusche, Föhn); stored values such as X are kept |
| Po-Dusche   | `X1 YZ` | see 3.1 |
| Ladydusche  | `X2 YZ` | see 3.1 |
| Föhn        | `04 YZ` | Y = Föhn Skalierung, Z = 3 so far |
| Stärke      | `15 0N` | level chosen by repeated presses: the first press after any other button sends 1, consecutive presses cycle 1 → 2 → 3 → 0 → 1 … |
| Toggle      | `T6 VV` | cycles water temp (`16`) → fan temp (`06`) → seat temp (`26`), VV = current value |
| plus/minus  | `T6 VV` | sets the selected setting (context, Toggle, Position, Skalierung) to absolute value VV, always in steps of 1 |
| Position    | `36 VV` | selects setting 3 (nozzle position) and sends its value; plus/minus then send `36 VV`; on-air value = displayed position − 1 (0..3, display 1..4); appears as Z in the shower frames |
| Skalierung  | `46 VV` | selects setting 4 and sends its value; plus/minus then send `46 VV` (0..4); value appears as Y in the shower frames |
| Person1     | `1a 00` | user profile; not implemented in the ESP (handled in software instead) |
| Person2     | `1a 01` | user profile; not implemented in the ESP |
| Absaugung   | `4a 0N` | N toggles 1/0 (on/off) |
| Licht       | `5a 0M` | M = light mode, cycles 1 → 2 → 3 → 1 |

### 3.1 Shower frames `X1 YZ` / `X2 YZ`

The low nibble of FUNC selects the shower (1 = Po, 2 = Lady).

* **X = water temperature** (setting T1, adjusted with plus/minus), range **0..5**,
  clamped at both ends. The water temperature is **one global value shared
  by both showers** (confirmed by the user 2026-12-23): Po and Lady both sent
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

* **Y = Skalierung value** (setting 4). Not Stärke (Po-Dusche `01 22` →
  Stärke `15 01` → Po-Dusche `01 22`, Y stays 2). After Skalierung was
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
* **Z = Position** (setting 3, `36 VV`, 0..3), confirmed by
  `captures/seq20261207_202931_*`: Position `36 02` → minus → `36 01`,
  `36 00`, `36 00` (clamped) → Po-Dusche `01 40` (Z = 0). The value on air is
  the **displayed position − 1**: the remote's lowest position "1" is sent
  as 0.

Ladydusche sequence (`captures/seq20261207_195613_*`): `02 22`, plus ×6 →
`16 01..05, 05`, minus ×6 → `16 04..00, 00`.

So a shower start carries its complete setup; plus/minus additionally send
the new absolute value (`16 VV`) while the shower is running.

### 3.2 Föhn frame `04 YZ`

All Föhn captures so far are `30 04 23 27 ff 2d`:

| Capture | Fan temp before | Po Skalierung | Frame |
|---|---|---|---|
| 19:32 (session) | ? | 1 | `04 23` |
| 19:59 (`seq20261207_195904`) | 5 (Toggle at 19:36) | 2 | `04 23` |
| 20:35 (`foehn_check_*`) | 0 (set by minus at 20:00) | 4 | `04 23` |
| 20:38 (`seq20261207_203822`), after Föhn Skalierung → 4 | | 4 | `04 43` |

* **Y = Föhn's own Skalierung** — confirmed by `captures/seq20261207_203822_*`:
  Föhn `04 23` → Skalierung `46 02` (Föhn's value, while Po was at 4) →
  plus `46 03`, `46 04` → Föhn `04 43`.
* **Föhn has no Position**: in the Föhn context Position sends `36 00` and
  plus/minus leave it at `36 00`; Z stays 3 (`captures/seq20261207_204014_*`).
  This also explains why Position sent `36 00` six times in the 19:36
  session — the last started program was Föhn.
* **Z = 3** in all captures, even after the fan temperature had been set to
  0 — so Z is not the current fan temperature and not a Position. Not
  investigated further (decision 2026-12-07): **always send Z = 3**. Possibly the remote resets
  the fan temperature to 3 when Föhn is pressed (plus right after Föhn
  continued from 3 although Toggle had reported 5 before).

### 3.3 Settings family `T6 VV`

Toggle, plus/minus, Position (`36`) and Skalierung (`46`) all use function
codes with low nibble 6; the high nibble T selects one of several settings,
PARAM carries its absolute value. plus/minus adjust the default setting of
the active program (showers: T1, Föhn: T0) in steps of 1; Toggle cycles which
setting plus/minus act on (order T1 → T0 → T2). The temperatures T0..T2 are
global; Position and Skalierung are stored per program.

Settings (Toggle cycles 0..2 in the order T1 → T0 → T2; the meaning of
T0..T2 was confirmed by the user, the mapping follows from which setting
plus/minus adjust in the Föhn and shower contexts):

| Setting | Set command | Meaning | Appears in start frame |
|---|---|---|---|
| T0 | `06 VV` | **fan (Föhn) temperature** 0..5 | — (Föhn frame is constant) |
| T1 | `16 VV` | **water temperature** 0..5 | shower frames, X |
| T2 | `26 VV` | **seat temperature** 0..5 | — (only set directly) |
| T3 | `36 VV` | **Position** 0..3 (on air = display − 1), per program | shower frames, Z |
| T4 | `46 VV` | **Skalierung** 0..4, per program | shower frames, Y |

## 4. Which settings are stored per program

The remote keeps **Skalierung and Position** separately for Po-Dusche,
Ladydusche and Föhn (Föhn has no Position). A selector button (Skalierung,
Position) sends the value belonging to the last started program, plus/minus
change that program's value, and the program's start frame carries it:

* Föhn → Skalierung sent `46 02` while Po-Dusche's Skalierung was 4.

The **temperatures** (water, fan, seat) are global: a single water
temperature is used by both showers (section 3.1).

Value ranges: temperatures 0..5 (clamped, seen at both ends). Skalierung and
Position are limited to the values seen in captures, 0..4 and 0..3 (display
1..4); whether the remote allows more is unknown and deliberately not used.

## 4a. Open questions

* Föhn Z: always 3 so far. It might be the fan temperature, reset to 3 by
  the remote on every Föhn start (plus right after Föhn sent `06 04`). A
  Föhn → plus → Föhn capture would tell; until then Z = 3 is sent.
* Stärke: what level 0 means (off or strongest), and whether the toilet
  resets the level on a program start (the remote always restarts at 1).
* What Skalierung physically controls.
* Toggle followed by plus/minus has never been captured; that plus/minus
  then adjust the toggled setting is inferred. Seat temperature was only
  seen at 3.
* Whether the reserved `RF_SETUP` data-rate combination really runs at
  250 kbps (verify with an SDR or a second nRF24 receiver).
* Why the toilet never ACKs (possibly ACKs disabled on the receiver side).

## 5. Complete code table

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
| Föhn | `30 04 23 27 ff 2d` | Föhn Skalierung 2, Z=3 |
| Föhn | `30 04 43 47 ff 2d` | Föhn Skalierung 4, Z=3 |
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
| Stärke | `30 15 01 16 ff 2d` | level 1 |
| Stärke | `30 15 02 17 ff 2d` | level 2 |
| Stärke | `30 15 03 18 ff 2d` | level 3 |
| Stärke | `30 15 00 15 ff 2d` | level 0 |
| Position / plus/minus | `30 36 00 36 ff 2d` | setting 3 = 0 (display 1) |
| Position / plus/minus | `30 36 01 37 ff 2d` | setting 3 = 1 (display 2) |
| Position / plus/minus | `30 36 02 38 ff 2d` | setting 3 = 2 (display 3) |
| Position / plus/minus | `30 36 03 39 ff 2d` | setting 3 = 3 (display 4) |
| Skalierung / plus/minus | `30 46 00 46 ff 2d` | setting 4 = 0 |
| Skalierung / plus/minus | `30 46 01 47 ff 2d` | setting 4 = 1 |
| Skalierung / plus/minus | `30 46 02 48 ff 2d` | setting 4 = 2 |
| Skalierung / plus/minus | `30 46 03 49 ff 2d` | setting 4 = 3 |
| Skalierung / plus/minus | `30 46 04 4a ff 2d` | setting 4 = 4 |
| Person1 | `30 1a 00 1a ff 2d` |  |
| Person2 | `30 1a 01 1b ff 2d` |  |
| Absaugung | `30 4a 01 4b ff 2d` | on |
| Absaugung | `30 4a 00 4a ff 2d` | off |
| Licht | `30 5a 01 5b ff 2d` | mode 1 |
| Licht | `30 5a 02 5c ff 2d` | mode 2 |
| Licht | `30 5a 03 5d ff 2d` | mode 3 |
