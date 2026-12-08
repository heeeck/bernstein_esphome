"""Reverse-engineering toolkit for the shower-toilet remote control.

The remote uses an AS01-ML01S V4.0 module (nRF24L01+ compatible). Its SPI
bus is probed with an R&S RTB2004 MSO; this package captures the logic
channels, decodes SPI in software and interprets the nRF24L01 traffic.

Modules:
    scope    -- SCPI remote control of the RTB2004 logic analyzer
    capture  -- raw sample container, wiring definition, persistence
    spi      -- software SPI / pin-edge decoder
    nrf24    -- nRF24L01 command, register and transmission interpreter
    protocol -- known radio parameters, command codes, frame builders/decoder
    cli      -- command line front end (``python -m toilet_re``)
"""

__version__ = "0.1.0"
