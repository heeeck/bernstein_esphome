#pragma once

/**
 * @file toilet_remote.h
 * nRF24L01+ transmitter that replaces the shower-toilet remote control.
 *
 * The radio configuration and the frame layout are taken 1:1 from the
 * reverse-engineered remote (see docs/PROTOCOL.md and toilet_re/protocol.py,
 * which is the reference implementation in Python):
 *
 *   - channel 60 (2460 MHz), address 01:10:10:43:34, RF_SETUP 0x2E,
 *     1-byte CRC, dynamic payload length, ARC = 1
 *   - 6-byte payload  30 FUNC PARAM SUM ff 2d,  SUM = (FUNC + PARAM) & 0xFF
 *
 * The link is open loop (the toilet never ACKs), so this component keeps the
 * same state the remote keeps: one set of shower settings shared by Po- and
 * Ladydusche (water temperature, Skalierung, Position), Föhn's settings
 * (Skalierung, fan temperature), the seat temperature and the last started
 * program, which decides whether a changed setting is transmitted
 * immediately (like plus/minus) or only stored for the next program start.
 *
 * With `receive: true` the module listens on the remote's channel and address
 * between transmissions and logs every frame of the original remote (decoded
 * like toilet_re/protocol.py). This is a debugging aid for the protocol; the
 * receiver acknowledges the remote's packets because dynamic payload length
 * requires auto-ack on the receiving pipe.
 */

#include <array>
#include <cstdint>
#include <functional>
#include <string>

#include "esphome/components/spi/spi.h"
#include "esphome/core/automation.h"
#include "esphome/core/component.h"
#include "esphome/core/hal.h"

namespace esphome::toilet_remote {

/// Program started by a start button; settings changes of the active program are transmitted at once.
enum class Program : uint8_t { NONE, PO, LADY, FOEHN };

/// One-shot commands (buttons).
enum class Command : uint8_t { STOP, PO_DUSCHE, LADY_DUSCHE, FOEHN };

/// Stored settings. Values are kept as sent on air (Position: displayed value - 1).
enum class Setting : uint8_t {
  WATER_TEMP,         ///< showers (shared by Po and Lady)
  SHOWER_SKALIERUNG,  ///< showers (shared by Po and Lady)
  SHOWER_POSITION,    ///< showers (shared by Po and Lady)
  FOEHN_SKALIERUNG,   ///< Föhn
  FAN_TEMP,           ///< Föhn (Z of the start frame); can also be set via Toggle in any context
  SEAT_TEMP,          ///< global
  COUNT,
};

class ToiletRemote : public Component,
                     public spi::SPIDevice<spi::BIT_ORDER_MSB_FIRST, spi::CLOCK_POLARITY_LOW,
                                           spi::CLOCK_PHASE_LEADING, spi::DATA_RATE_1MHZ> {
 public:
  void setup() override;
  void dump_config() override;
  void loop() override;
  float get_setup_priority() const override { return setup_priority::DATA; }

  void set_ce_pin(GPIOPin *pin) { this->ce_pin_ = pin; }
  void set_irq_pin(GPIOPin *pin) { this->irq_pin_ = pin; }
  /// Number of times each frame is transmitted (the original remote sends it once).
  void set_repeat(uint8_t repeat) { this->repeat_ = repeat; }
  /// Listen for frames of the original remote between transmissions.
  void set_receive(bool receive) { this->receive_ = receive; }
  /// RF_SETUP used while receiving (default: the remote's 0x2E); for testing the remote's data rate.
  void set_rx_rf_setup(uint8_t rf_setup);
  uint8_t get_rx_rf_setup() const { return this->rx_rf_setup_; }
  /// Called for every received frame with the payload as hex string and its decoded meaning.
  void add_on_frame_callback(std::function<void(const std::string &, const std::string &)> &&callback) {
    this->frame_callback_.add(std::move(callback));
  }

  /// Human-readable meaning of a payload (same rules as toilet_re/protocol.py identify()).
  static std::string describe_frame(const uint8_t *payload, size_t length);

  /// Transmit one application frame `30 func param sum ff 2d`. Returns false if the radio did not respond.
  bool send_frame(uint8_t function, uint8_t parameter);

  /// Execute a button: start or stop a program.
  void press(Command command);

  /**
   * Store a setting (on-air value). If @p transmit is set and the setting belongs to the active
   * program (or to no program at all, like the temperatures), the corresponding
   * `T6 VV` frame is sent, exactly like plus/minus on the remote.
   */
  void set_setting(Setting setting, uint8_t value, bool transmit);

  /// Shower mode: 0 = normal, 1 = pulsing, 2 = massage, 3 = oscillating.
  void set_modus(uint8_t mode) { this->send_frame(FUNC_MODUS, mode); }
  /// 0 = off, 1 = on, 2 = night light (hypothesis).
  void set_licht(uint8_t mode) { this->send_frame(FUNC_LICHT, mode); }
  void set_absaugung(bool on) { this->send_frame(FUNC_ABSAUGUNG, on ? 1 : 0); }

  // Function codes (FUNC byte), see docs/PROTOCOL.md section 3.
  static constexpr uint8_t FUNC_STOP = 0x00;
  static constexpr uint8_t FUNC_PO_DUSCHE = 0x01;     ///< low nibble, high nibble = water temperature
  static constexpr uint8_t FUNC_LADY_DUSCHE = 0x02;   ///< low nibble, high nibble = water temperature
  static constexpr uint8_t FUNC_FOEHN = 0x04;
  static constexpr uint8_t FUNC_SET_VALUE = 0x06;     ///< low nibble, high nibble = setting index T
  static constexpr uint8_t FUNC_MODUS = 0x15;
  static constexpr uint8_t FUNC_PERSON = 0x1A;  ///< only decoded (receiver); not sent by this component
  static constexpr uint8_t FUNC_ABSAUGUNG = 0x4A;
  static constexpr uint8_t FUNC_LICHT = 0x5A;

 protected:
  uint8_t command_(uint8_t cmd);
  void write_register_(uint8_t reg, const uint8_t *data, size_t length);
  void write_register_(uint8_t reg, uint8_t value) { this->write_register_(reg, &value, 1); }
  uint8_t read_register_(uint8_t reg);
  /// Write the register block the remote writes before every transmission.
  void configure_radio_();
  /// Wait for TX_DS or MAX_RT (IRQ pin or STATUS polling). Returns the STATUS register.
  uint8_t wait_tx_done_();
  /// Configure the radio as receiver on the remote's channel/address and raise CE.
  void start_rx_();
  /// Read and report all payloads waiting in the RX FIFO.
  void poll_rx_();
  void handle_frame_(const uint8_t *payload, size_t length);
  /// Meaning of FUNC/PARAM (bytes 1..3) of a 6-byte frame.
  static std::string describe_command_(const uint8_t *payload);

  uint8_t get_(Setting setting) const { return this->settings_[static_cast<size_t>(setting)]; }

  GPIOPin *ce_pin_{nullptr};
  GPIOPin *irq_pin_{nullptr};
  uint8_t repeat_{1};
  bool receive_{false};
  uint8_t rx_rf_setup_{0x2E};
  uint32_t rx_count_{0};
  uint32_t last_rx_ms_{0};
  CallbackManager<void(const std::string &, const std::string &)> frame_callback_;
  Program active_program_{Program::NONE};
  /// On-air values, indexed by Setting. Defaults until the number entities restore their values.
  std::array<uint8_t, static_cast<size_t>(Setting::COUNT)> settings_{0, 2, 2, 2, 3, 3};
};

/// `toilet_remote.send_frame` automation action, mainly for experiments with unknown codes.
template<typename... Ts> class SendFrameAction : public Action<Ts...>, public Parented<ToiletRemote> {
 public:
  TEMPLATABLE_VALUE(uint8_t, function)
  TEMPLATABLE_VALUE(uint8_t, parameter)

  void play(const Ts &...x) override {
    this->parent_->send_frame(this->function_.value(x...), this->parameter_.value(x...));
  }
};

}  // namespace esphome::toilet_remote
