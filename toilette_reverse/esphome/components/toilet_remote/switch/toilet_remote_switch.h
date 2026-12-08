#pragma once

#include "esphome/components/switch/switch.h"
#include "esphome/components/toilet_remote/toilet_remote.h"
#include "esphome/core/component.h"

namespace esphome::toilet_remote {

/// Absaugung on/off (`4a 01` / `4a 00`). The restored state is only published, not transmitted.
class ToiletRemoteSwitch : public switch_::Switch, public Component, public Parented<ToiletRemote> {
 public:
  void setup() override {
    auto initial = this->get_initial_state_with_restore_mode();
    if (initial.has_value())
      this->publish_state(*initial);
  }

 protected:
  void write_state(bool state) override {
    this->parent_->set_absaugung(state);
    this->publish_state(state);
  }
};

}  // namespace esphome::toilet_remote
