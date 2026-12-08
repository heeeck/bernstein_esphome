"""Buttons: start/stop programs and select the person profile."""

import esphome.codegen as cg
from esphome.components import button
import esphome.config_validation as cv
from esphome.const import CONF_TYPE

from .. import CONF_TOILET_REMOTE_ID, TOILET_REMOTE_CHILD_SCHEMA, Command, toilet_remote_ns

DEPENDENCIES = ["toilet_remote"]

ToiletRemoteButton = toilet_remote_ns.class_("ToiletRemoteButton", button.Button)

COMMANDS = {
    "stop": Command.STOP,
    "po_dusche": Command.PO_DUSCHE,
    "lady_dusche": Command.LADY_DUSCHE,
    "foehn": Command.FOEHN,
    "person_1": Command.PERSON_1,
    "person_2": Command.PERSON_2,
}

CONFIG_SCHEMA = button.button_schema(ToiletRemoteButton).extend(TOILET_REMOTE_CHILD_SCHEMA).extend(
    {cv.Required(CONF_TYPE): cv.enum(COMMANDS, lower=True)}
)


async def to_code(config):
    var = await button.new_button(config)
    await cg.register_parented(var, config[CONF_TOILET_REMOTE_ID])
    cg.add(var.set_command(config[CONF_TYPE]))
