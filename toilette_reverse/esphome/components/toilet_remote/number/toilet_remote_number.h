#pragma once

#include "esphome/components/number/number.h"
#include "esphome/components/toilet_remote/toilet_remote.h"
#include "esphome/core/component.h"
#include "esphome/core/preferences.h"

namespace esphome::toilet_remote {

/**
 * A stored setting. Changing it behaves like plus/minus on the remote: the value is sent at once
 * if it belongs to the running program (or to no program), otherwise it is only stored and used
 * by the next program start. The state is restored from flash after a reboot without transmitting.
 */
class ToiletRemoteNumber : public number::Number, public Component, public Parented<ToiletRemote> {
 public:
  void set_setting(Setting setting) { this->setting_ = setting; }
  /// Displayed value - on-air value (1 for Position, 0 otherwise).
  void set_offset(uint8_t offset) { this->offset_ = offset; }
  void set_initial_value(float value) { this->initial_value_ = value; }
  void set_restore_value(bool restore) { this->restore_value_ = restore; }

  void setup() override {
    float value = this->initial_value_;
    if (this->restore_value_) {
      this->pref_ = this->make_entity_preference<float>();
      if (!this->pref_.load(&value))
        value = this->initial_value_;
    }
    this->parent_->set_setting(this->setting_, this->to_air_(value), false);
    this->publish_state(value);
  }

 protected:
  void control(float value) override {
    this->parent_->set_setting(this->setting_, this->to_air_(value), true);
    this->publish_state(value);
    if (this->restore_value_)
      this->pref_.save(&value);
  }

  uint8_t to_air_(float value) const { return static_cast<uint8_t>(value) - this->offset_; }

  Setting setting_{Setting::PO_WATER_TEMP};
  uint8_t offset_{0};
  float initial_value_{0};
  bool restore_value_{true};
  ESPPreferenceObject pref_;
};

}  // namespace esphome::toilet_remote
