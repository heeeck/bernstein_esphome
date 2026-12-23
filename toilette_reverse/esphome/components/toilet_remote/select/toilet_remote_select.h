#pragma once

#include "esphome/components/select/select.h"
#include "esphome/components/toilet_remote/toilet_remote.h"

namespace esphome::toilet_remote {

enum class SelectType : uint8_t { STAERKE, LICHT, RX_DATA_RATE };

/// RF_SETUP per rx_data_rate option (0 dBm): remote's value, 250 kbps, 1 Mbps, 2 Mbps.
static constexpr uint8_t RX_RF_SETUP[] = {0x2E, 0x26, 0x06, 0x0E};

/**
 * Stärke (options "0".."3" -> `15 0N`), Licht (Aus/An/Nachtlicht -> `5a 00/01/02`) or the
 * receiver's data rate (RF_SETUP while listening, not persisted).
 */
class ToiletRemoteSelect : public select::Select, public Component, public Parented<ToiletRemote> {
 public:
  void set_type(SelectType type) { this->type_ = type; }

  void setup() override {
    // Stärke and Licht are unknown until set (open loop); the data rate starts at the remote's value.
    if (this->type_ == SelectType::RX_DATA_RATE)
      this->publish_state(static_cast<size_t>(0));
  }

 protected:
  void control(size_t index) override {
    switch (this->type_) {
      case SelectType::STAERKE:
        this->parent_->set_staerke(index);
        break;
      case SelectType::LICHT:
        this->parent_->set_licht(index);
        break;
      case SelectType::RX_DATA_RATE:
        this->parent_->set_rx_rf_setup(RX_RF_SETUP[index]);
        break;
    }
    this->publish_state(index);
  }

  SelectType type_{SelectType::STAERKE};
};

}  // namespace esphome::toilet_remote
