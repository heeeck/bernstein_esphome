"""Switch: Absaugung (odour extraction) on/off, optimistic."""

import esphome.codegen as cg
from esphome.components import switch
import esphome.config_validation as cv

from .. import CONF_TOILET_REMOTE_ID, TOILET_REMOTE_CHILD_SCHEMA, toilet_remote_ns

DEPENDENCIES = ["toilet_remote"]

ToiletRemoteSwitch = toilet_remote_ns.class_("ToiletRemoteSwitch", switch.Switch, cg.Component)

CONFIG_SCHEMA = (
    switch.switch_schema(ToiletRemoteSwitch, default_restore_mode="RESTORE_DEFAULT_OFF")
    .extend(TOILET_REMOTE_CHILD_SCHEMA)
    .extend(cv.COMPONENT_SCHEMA)
)


async def to_code(config):
    var = await switch.new_switch(config)
    await cg.register_component(var, config)
    await cg.register_parented(var, config[CONF_TOILET_REMOTE_ID])
