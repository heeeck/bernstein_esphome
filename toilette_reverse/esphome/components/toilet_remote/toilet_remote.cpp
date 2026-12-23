#include "toilet_remote.h"

#include <cinttypes>

#include "esphome/core/log.h"

namespace esphome::toilet_remote {

static const char *const TAG = "toilet_remote";

// ---------------------------------------------------------------------------
// nRF24L01+ registers and commands
// ---------------------------------------------------------------------------

static constexpr uint8_t CMD_R_REGISTER = 0x00;
static constexpr uint8_t CMD_W_REGISTER = 0x20;
static constexpr uint8_t CMD_R_RX_PL_WID = 0x60;
static constexpr uint8_t CMD_R_RX_PAYLOAD = 0x61;
static constexpr uint8_t CMD_W_TX_PAYLOAD = 0xA0;
static constexpr uint8_t CMD_FLUSH_TX = 0xE1;
static constexpr uint8_t CMD_FLUSH_RX = 0xE2;
static constexpr uint8_t CMD_NOP = 0xFF;

static constexpr uint8_t REG_CONFIG = 0x00;
static constexpr uint8_t REG_EN_AA = 0x01;
static constexpr uint8_t REG_EN_RXADDR = 0x02;
static constexpr uint8_t REG_SETUP_AW = 0x03;
static constexpr uint8_t REG_SETUP_RETR = 0x04;
static constexpr uint8_t REG_RF_CH = 0x05;
static constexpr uint8_t REG_RF_SETUP = 0x06;
static constexpr uint8_t REG_STATUS = 0x07;
static constexpr uint8_t REG_RX_ADDR_P0 = 0x0A;
static constexpr uint8_t REG_TX_ADDR = 0x10;
static constexpr uint8_t REG_DYNPD = 0x1C;
static constexpr uint8_t REG_FEATURE = 0x1D;

static constexpr uint8_t STATUS_RX_DR = 0x40;
static constexpr uint8_t STATUS_TX_DS = 0x20;
static constexpr uint8_t STATUS_MAX_RT = 0x10;
static constexpr uint8_t STATUS_CLEAR_IRQS = 0x70;
/// STATUS.RX_P_NO (bits 3:1) reads 7 when the RX FIFO is empty.
static constexpr uint8_t STATUS_RX_P_NO_EMPTY = 0x0E;
static constexpr uint8_t MAX_PAYLOAD = 32;

// ---------------------------------------------------------------------------
// Radio parameters of the remote (docs/PROTOCOL.md section 1)
// ---------------------------------------------------------------------------

static constexpr uint8_t RF_CHANNEL = 60;  // 2460 MHz
/// RF_DR_LOW and RF_DR_HIGH both set (reserved combination), 0 dBm - same value as the remote.
static constexpr uint8_t RF_SETUP_VALUE = 0x2E;
/// PWR_UP, PTX, CRC enabled, 1-byte CRC, all IRQs unmasked.
static constexpr uint8_t CONFIG_TX = 0x0A;
/// CONFIG_TX with PRIM_RX set: receiver for the remote's frames.
static constexpr uint8_t CONFIG_RX = 0x0B;
static constexpr uint8_t CONFIG_POWER_DOWN = 0x00;
/// Address 01:10:10:43:34, written LSByte first.
static constexpr uint8_t ADDRESS_LSB_FIRST[5] = {0x34, 0x43, 0x10, 0x10, 0x01};

/// Power-down -> standby (Tpd2stby, 1.5 ms max). The remote gets this for free from its slow bit-banged SPI.
static constexpr uint32_t POWER_UP_DELAY_MS = 2;
/// CE high time; the remote holds CE for about 1 ms.
static constexpr uint32_t CE_PULSE_US = 1000;
/// Upper bound for TX_DS/MAX_RT; with ARD 250 us and ARC 1 a transmission takes ~1 ms.
static constexpr uint32_t TX_TIMEOUT_MS = 10;

// ---------------------------------------------------------------------------
// Application frame (docs/PROTOCOL.md section 2)
// ---------------------------------------------------------------------------

static constexpr uint8_t FRAME_HEADER = 0x30;
static constexpr uint8_t FRAME_TRAILER[2] = {0xFF, 0x2D};

/// Which running program a setting is transmitted for (like plus/minus on the remote).
enum class Scope : uint8_t { GLOBAL, SHOWER, FOEHN };

/// Setting index T of the `T6 VV` frame and the program(s) the setting belongs to.
struct SettingInfo {
  uint8_t index;
  Scope scope;
};

/// Indexed by Setting (docs/PROTOCOL.md sections 3.3 and 4).
static constexpr SettingInfo SETTING_INFO[] = {
    {1, Scope::GLOBAL},  // WATER_TEMP: has its own code, Toggle reaches it in any context
    {4, Scope::SHOWER},  // SHOWER_SKALIERUNG
    {3, Scope::SHOWER},  // SHOWER_POSITION
    {4, Scope::FOEHN},   // FOEHN_SKALIERUNG
    {0, Scope::GLOBAL},  // FAN_TEMP: has its own code, Toggle reaches it in any context
    {2, Scope::GLOBAL},  // SEAT_TEMP
};
static_assert(sizeof(SETTING_INFO) / sizeof(SETTING_INFO[0]) == static_cast<size_t>(Setting::COUNT),
              "SETTING_INFO must cover every Setting");

static const char *program_name(Program program) {
  switch (program) {
    case Program::PO:
      return "Po-Dusche";
    case Program::LADY:
      return "Ladydusche";
    case Program::FOEHN:
      return "Föhn";
    default:
      return "none";
  }
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

void ToiletRemote::setup() {
  this->spi_setup();
  this->ce_pin_->setup();
  this->ce_pin_->digital_write(false);
  if (this->irq_pin_ != nullptr)
    this->irq_pin_->setup();

  // Presence check: RF_CH and SETUP_AW must read back what was written.
  this->write_register_(REG_RF_CH, RF_CHANNEL);
  this->write_register_(REG_SETUP_AW, 0x03);
  uint8_t channel = this->read_register_(REG_RF_CH);
  uint8_t address_width = this->read_register_(REG_SETUP_AW);
  this->write_register_(REG_CONFIG, CONFIG_POWER_DOWN);
  if (channel != RF_CHANNEL || address_width != 0x03) {
    ESP_LOGE(TAG, "nRF24 not responding (RF_CH=0x%02X, SETUP_AW=0x%02X) - check wiring", channel, address_width);
    this->mark_failed();
    return;
  }
  ESP_LOGI(TAG, "nRF24 detected, channel %u", channel);
  if (this->receive_)
    this->start_rx_();
}

void ToiletRemote::dump_config() {
  ESP_LOGCONFIG(TAG,
                "Toilet remote (nRF24L01+):\n"
                "  Channel: %u (%u MHz)\n"
                "  Address: 01:10:10:43:34\n"
                "  Repeat: %u\n"
                "  Receive: %s (RX RF_SETUP 0x%02X)",
                RF_CHANNEL, 2400 + RF_CHANNEL, this->repeat_, YESNO(this->receive_), this->rx_rf_setup_);
  LOG_PIN("  CE Pin: ", this->ce_pin_);
  LOG_PIN("  IRQ Pin: ", this->irq_pin_);
  if (this->is_failed())
    ESP_LOGE(TAG, "  Radio not found!");
}

void ToiletRemote::press(Command command) {
  switch (command) {
    case Command::STOP:
      this->send_frame(FUNC_STOP, 0x00);
      this->active_program_ = Program::NONE;
      break;
    case Command::PO_DUSCHE:
      // X1 YZ: X = water temperature, Y = Skalierung, Z = Position
      this->send_frame((this->get_(Setting::WATER_TEMP) << 4) | FUNC_PO_DUSCHE,
                       (this->get_(Setting::SHOWER_SKALIERUNG) << 4) | this->get_(Setting::SHOWER_POSITION));
      this->active_program_ = Program::PO;
      break;
    case Command::LADY_DUSCHE:
      this->send_frame((this->get_(Setting::WATER_TEMP) << 4) | FUNC_LADY_DUSCHE,
                       (this->get_(Setting::SHOWER_SKALIERUNG) << 4) | this->get_(Setting::SHOWER_POSITION));
      this->active_program_ = Program::LADY;
      break;
    case Command::FOEHN:
      // 04 YZ: Y = Föhn Skalierung, Z = fan temperature
      this->send_frame(FUNC_FOEHN, (this->get_(Setting::FOEHN_SKALIERUNG) << 4) | this->get_(Setting::FAN_TEMP));
      this->active_program_ = Program::FOEHN;
      break;
  }
}

void ToiletRemote::set_setting(Setting setting, uint8_t value, bool transmit) {
  const auto idx = static_cast<size_t>(setting);
  this->settings_[idx] = value & 0x0F;  // every setting is sent as a nibble in the start frames
  const SettingInfo &info = SETTING_INFO[idx];
  if (!transmit)
    return;
  const bool shower_active = this->active_program_ == Program::PO || this->active_program_ == Program::LADY;
  if ((info.scope == Scope::SHOWER && !shower_active) ||
      (info.scope == Scope::FOEHN && this->active_program_ != Program::FOEHN)) {
    ESP_LOGD(TAG, "Setting %u stored for the next %s start (active: %s)", info.index,
             info.scope == Scope::SHOWER ? "shower" : "Föhn", program_name(this->active_program_));
    return;
  }
  this->send_frame((info.index << 4) | FUNC_SET_VALUE, this->settings_[idx]);
}

bool ToiletRemote::send_frame(uint8_t function, uint8_t parameter) {
  if (this->is_failed())
    return false;

  const uint8_t payload[6] = {FRAME_HEADER,    function, parameter, static_cast<uint8_t>(function + parameter),
                              FRAME_TRAILER[0], FRAME_TRAILER[1]};
  ESP_LOGD(TAG, "TX %02x %02x %02x %02x %02x %02x", payload[0], payload[1], payload[2], payload[3], payload[4],
           payload[5]);

  // Leave RX mode: CONFIG may only be changed with CE low.
  this->ce_pin_->digital_write(false);

  bool ok = true;
  for (uint8_t i = 0; i < this->repeat_; i++) {
    this->configure_radio_();

    this->enable();
    this->write_byte(CMD_W_TX_PAYLOAD);
    this->write_array(payload, sizeof(payload));
    this->disable();

    this->ce_pin_->digital_write(true);
    delayMicroseconds(CE_PULSE_US);
    this->ce_pin_->digital_write(false);

    uint8_t status = this->wait_tx_done_();
    this->write_register_(REG_STATUS, STATUS_CLEAR_IRQS);
    // The toilet never ACKs, so MAX_RT is the normal outcome. Only a timeout indicates a problem.
    if ((status & (STATUS_TX_DS | STATUS_MAX_RT)) == 0) {
      ESP_LOGW(TAG, "Transmission timed out (STATUS=0x%02X)", status);
      ok = false;
    }
  }
  if (this->receive_) {
    this->start_rx_();
  } else {
    this->write_register_(REG_CONFIG, CONFIG_POWER_DOWN);
  }
  return ok;
}

void ToiletRemote::configure_radio_() {
  // Same order as the remote: STATUS, DYNPD/FEATURE, register block, flush, STATUS.
  this->write_register_(REG_STATUS, STATUS_CLEAR_IRQS);
  this->write_register_(REG_DYNPD, 0x01);    // dynamic payload length on pipe 0
  this->write_register_(REG_FEATURE, 0x07);  // EN_DPL | EN_ACK_PAY | EN_DYN_ACK
  this->write_register_(REG_CONFIG, CONFIG_TX);
  this->write_register_(REG_EN_AA, 0x01);       // auto-ack on pipe 0
  this->write_register_(REG_EN_RXADDR, 0x01);   // pipe 0
  this->write_register_(REG_SETUP_AW, 0x03);    // 5-byte addresses
  this->write_register_(REG_SETUP_RETR, 0x01);  // ARD 250 us, ARC 1
  this->write_register_(REG_RF_CH, RF_CHANNEL);
  this->write_register_(REG_RF_SETUP, RF_SETUP_VALUE);
  this->write_register_(REG_TX_ADDR, ADDRESS_LSB_FIRST, sizeof(ADDRESS_LSB_FIRST));
  this->write_register_(REG_RX_ADDR_P0, ADDRESS_LSB_FIRST, sizeof(ADDRESS_LSB_FIRST));
  this->command_(CMD_FLUSH_RX);
  this->command_(CMD_FLUSH_TX);
  this->write_register_(REG_STATUS, STATUS_CLEAR_IRQS);
  delay(POWER_UP_DELAY_MS);
}

uint8_t ToiletRemote::wait_tx_done_() {
  const uint32_t start = millis();
  uint8_t status = 0;
  while (millis() - start < TX_TIMEOUT_MS) {
    // IRQ is active low; without an IRQ pin poll STATUS via NOP.
    if (this->irq_pin_ == nullptr || !this->irq_pin_->digital_read()) {
      status = this->command_(CMD_NOP);
      if (status & (STATUS_TX_DS | STATUS_MAX_RT))
        return status;
    }
    delayMicroseconds(100);
  }
  return this->command_(CMD_NOP);
}

// ---------------------------------------------------------------------------
// Receiver (debugging aid: log the original remote's frames)
// ---------------------------------------------------------------------------

void ToiletRemote::set_rx_rf_setup(uint8_t rf_setup) {
  this->rx_rf_setup_ = rf_setup;
  ESP_LOGI(TAG, "RX RF_SETUP set to 0x%02X", rf_setup);
  if (this->receive_ && !this->is_failed())
    this->start_rx_();
}

void ToiletRemote::start_rx_() {
  this->ce_pin_->digital_write(false);
  this->write_register_(REG_STATUS, STATUS_CLEAR_IRQS);
  // Dynamic payload length requires auto-ack on the pipe, so the remote's packets get acknowledged.
  this->write_register_(REG_DYNPD, 0x01);
  this->write_register_(REG_FEATURE, 0x04);  // EN_DPL
  this->write_register_(REG_CONFIG, CONFIG_RX);
  this->write_register_(REG_EN_AA, 0x01);
  this->write_register_(REG_EN_RXADDR, 0x01);
  this->write_register_(REG_SETUP_AW, 0x03);
  this->write_register_(REG_RF_CH, RF_CHANNEL);
  this->write_register_(REG_RF_SETUP, this->rx_rf_setup_);
  this->write_register_(REG_RX_ADDR_P0, ADDRESS_LSB_FIRST, sizeof(ADDRESS_LSB_FIRST));
  this->command_(CMD_FLUSH_RX);
  this->command_(CMD_FLUSH_TX);
  this->write_register_(REG_STATUS, STATUS_CLEAR_IRQS);
  delay(POWER_UP_DELAY_MS);
  this->ce_pin_->digital_write(true);  // receiver active after 130 us
}

void ToiletRemote::loop() {
  if (!this->receive_ || this->is_failed())
    return;
  // IRQ is active low; without an IRQ pin STATUS is polled every loop.
  if (this->irq_pin_ != nullptr && this->irq_pin_->digital_read())
    return;
  this->poll_rx_();
}

void ToiletRemote::poll_rx_() {
  uint8_t status = this->command_(CMD_NOP);
  while ((status & STATUS_RX_P_NO_EMPTY) != STATUS_RX_P_NO_EMPTY) {
    uint8_t width;
    this->enable();
    this->write_byte(CMD_R_RX_PL_WID);
    width = this->transfer_byte(CMD_NOP);
    this->disable();
    if (width == 0 || width > MAX_PAYLOAD) {
      // Corrupt length (datasheet: flush the RX FIFO).
      ESP_LOGW(TAG, "RX invalid payload width %u, flushing", width);
      this->command_(CMD_FLUSH_RX);
      break;
    }
    uint8_t payload[MAX_PAYLOAD];
    this->enable();
    this->write_byte(CMD_R_RX_PAYLOAD);
    this->read_array(payload, width);
    this->disable();
    this->handle_frame_(payload, width);
    status = this->command_(CMD_NOP);
  }
  if (status & STATUS_RX_DR)
    this->write_register_(REG_STATUS, STATUS_RX_DR);
}

void ToiletRemote::handle_frame_(const uint8_t *payload, size_t length) {
  const uint32_t now = millis();
  char hex[MAX_PAYLOAD * 3 + 1];
  size_t pos = 0;
  for (size_t i = 0; i < length; i++)
    pos += snprintf(hex + pos, sizeof(hex) - pos, i == 0 ? "%02x" : " %02x", payload[i]);
  const std::string description = describe_frame(payload, length);
  this->rx_count_++;
  if (this->rx_count_ > 1) {
    ESP_LOGI(TAG, "RX #%" PRIu32 "  %s  %s  (+%.1f s)", this->rx_count_, hex, description.c_str(),
             (now - this->last_rx_ms_) / 1000.0f);
  } else {
    ESP_LOGI(TAG, "RX #%" PRIu32 "  %s  %s", this->rx_count_, hex, description.c_str());
  }
  this->last_rx_ms_ = now;
  this->frame_callback_.call(std::string(hex), description);
}

std::string ToiletRemote::describe_frame(const uint8_t *p, size_t length) {
  if (length != 6 || p[0] != FRAME_HEADER)
    return "unknown frame layout";
  // Bytes 4..5 differ between remotes (ff 2d on the sniffed one, 04 ff on a second one): show foreign ones.
  std::string command = describe_command_(p);
  if (p[4] != FRAME_TRAILER[0] || p[5] != FRAME_TRAILER[1]) {
    char trailer[24];
    snprintf(trailer, sizeof(trailer), "  [trailer %02x %02x]", p[4], p[5]);
    command += trailer;
  }
  return command;
}

std::string ToiletRemote::describe_command_(const uint8_t *p) {
  const uint8_t func = p[1], param = p[2];
  if (static_cast<uint8_t>(func + param) != p[3])
    return "checksum error";
  const uint8_t hi = func >> 4, lo = func & 0x0F;
  const uint8_t y = param >> 4, z = param & 0x0F;
  char buf[96];
  switch (func) {
    case FUNC_STOP:
      return "Stop";
    case FUNC_MODUS:
      if (param <= 3) {
        static const char *const MODES[] = {"Modus Normal", "Modus Pulsierend", "Modus Massage", "Modus Oszillierend"};
        return MODES[param];
      }
      snprintf(buf, sizeof(buf), "Modus %u", param);
      return buf;
    case FUNC_PERSON:
      snprintf(buf, sizeof(buf), "Person %u", param + 1);
      return buf;
    case FUNC_ABSAUGUNG:
      return param ? "Absaugung on" : "Absaugung off";
    case FUNC_LICHT:
      // 0 = off, 1 = on, 2 = night light (hypothesis); the sniffed remote also sent 3
      if (param <= 2) {
        static const char *const MODES[] = {"Licht aus", "Licht an", "Licht Nachtlicht"};
        return MODES[param];
      }
      snprintf(buf, sizeof(buf), "Licht %u", param);
      return buf;
    default:
      break;
  }
  if (lo == FUNC_SET_VALUE && hi <= 4) {
    static const char *const NAMES[] = {"Föhntemperatur", "Wassertemperatur", "Sitztemperatur", "Position",
                                        "Skalierung"};
    if (hi == 3) {
      snprintf(buf, sizeof(buf), "Position = %u (display %u)", param, param + 1);
    } else {
      snprintf(buf, sizeof(buf), "%s = %u", NAMES[hi], param);
    }
    return buf;
  }
  if (lo == FUNC_PO_DUSCHE || lo == FUNC_LADY_DUSCHE) {
    snprintf(buf, sizeof(buf), "%s: Wassertemperatur %u, Skalierung %u, Position %u (display %u)",
             lo == FUNC_PO_DUSCHE ? "Po-Dusche" : "Ladydusche", hi, y, z, z + 1);
    return buf;
  }
  if (lo == FUNC_FOEHN) {
    snprintf(buf, sizeof(buf), "Föhn: Skalierung %u, Föhntemperatur %u", y, z);
    return buf;
  }
  snprintf(buf, sizeof(buf), "unknown function 0x%02x, parameter 0x%02x", func, param);
  return buf;
}

uint8_t ToiletRemote::command_(uint8_t cmd) {
  this->enable();
  uint8_t status = this->transfer_byte(cmd);
  this->disable();
  return status;
}

void ToiletRemote::write_register_(uint8_t reg, const uint8_t *data, size_t length) {
  this->enable();
  this->write_byte(CMD_W_REGISTER | reg);
  this->write_array(data, length);
  this->disable();
}

uint8_t ToiletRemote::read_register_(uint8_t reg) {
  this->enable();
  this->write_byte(CMD_R_REGISTER | reg);
  uint8_t value = this->transfer_byte(CMD_NOP);
  this->disable();
  return value;
}

}  // namespace esphome::toilet_remote
