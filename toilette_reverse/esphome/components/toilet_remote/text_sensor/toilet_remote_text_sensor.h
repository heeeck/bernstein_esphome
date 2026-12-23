#pragma once

#include "esphome/components/text_sensor/text_sensor.h"
#include "esphome/components/toilet_remote/toilet_remote.h"
#include "esphome/core/component.h"

namespace esphome::toilet_remote {

enum class TextSensorType : uint8_t { FRAME, COMMAND };

/// Last frame received from the original remote: raw hex or decoded meaning.
class ToiletRemoteTextSensor : public text_sensor::TextSensor, public Component, public Parented<ToiletRemote> {
 public:
  void set_type(TextSensorType type) { this->type_ = type; }

  void setup() override {
    this->parent_->add_on_frame_callback([this](const std::string &hex, const std::string &description) {
      this->publish_state(this->type_ == TextSensorType::FRAME ? hex : description);
    });
  }

 protected:
  TextSensorType type_{TextSensorType::FRAME};
};

}  // namespace esphome::toilet_remote
