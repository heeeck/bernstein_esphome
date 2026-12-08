#pragma once

#include "esphome/components/button/button.h"
#include "esphome/components/toilet_remote/toilet_remote.h"

namespace esphome::toilet_remote {

/// Button that executes one Command (program start/stop, person profile).
class ToiletRemoteButton : public button::Button, public Parented<ToiletRemote> {
 public:
  void set_command(Command command) { this->command_ = command; }

 protected:
  void press_action() override { this->parent_->press(this->command_); }

  Command command_{Command::STOP};
};

}  // namespace esphome::toilet_remote
