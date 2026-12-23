"""Numbers: stored settings (global temperatures, Skalierung and Position per program).

Values are shown as on the remote's display. Position is displayed 1-based
but sent 0-based (display 1 = on-air 0), see docs/PROTOCOL.md section 3.1.
"""

import esphome.codegen as cg
from esphome.components import number
import esphome.config_validation as cv
from esphome.const import CONF_INITIAL_VALUE, CONF_RESTORE_VALUE, CONF_TYPE

from .. import CONF_TOILET_REMOTE_ID, TOILET_REMOTE_CHILD_SCHEMA, Setting, toilet_remote_ns

DEPENDENCIES = ["toilet_remote"]

ToiletRemoteNumber = toilet_remote_ns.class_("ToiletRemoteNumber", number.Number, cg.Component)

#: type -> (C++ setting, display min, display max, default, display offset)
SETTINGS = {
    # Skalierung and Position are limited to the values seen in captures (on air 0..4 and 0..3).
    "water_temp": (Setting.WATER_TEMP, 0, 5, 0, 0),
    "po_skalierung": (Setting.PO_SKALIERUNG, 0, 4, 2, 0),
    "lady_skalierung": (Setting.LADY_SKALIERUNG, 0, 4, 2, 0),
    "foehn_skalierung": (Setting.FOEHN_SKALIERUNG, 0, 4, 2, 0),
    "po_position": (Setting.PO_POSITION, 1, 4, 3, 1),
    "lady_position": (Setting.LADY_POSITION, 1, 4, 3, 1),
    "fan_temp": (Setting.FAN_TEMP, 0, 5, 3, 0),
    "seat_temp": (Setting.SEAT_TEMP, 0, 5, 3, 0),
}


def _validate_initial(config):
    _, lo, hi, default, _ = SETTINGS[config[CONF_TYPE]]
    value = config.setdefault(CONF_INITIAL_VALUE, default)
    if not lo <= value <= hi:
        raise cv.Invalid(f"{CONF_INITIAL_VALUE} must be in {lo}..{hi} for {config[CONF_TYPE]}")
    return config


CONFIG_SCHEMA = cv.All(
    number.number_schema(ToiletRemoteNumber)
    .extend(TOILET_REMOTE_CHILD_SCHEMA)
    .extend(
        {
            cv.Required(CONF_TYPE): cv.one_of(*SETTINGS, lower=True),
            cv.Optional(CONF_INITIAL_VALUE): cv.int_,
            cv.Optional(CONF_RESTORE_VALUE, default=True): cv.boolean,
        }
    )
    .extend(cv.COMPONENT_SCHEMA),
    _validate_initial,
)


async def to_code(config):
    setting, lo, hi, _, offset = SETTINGS[config[CONF_TYPE]]
    var = await number.new_number(config, min_value=lo, max_value=hi, step=1)
    await cg.register_component(var, config)
    await cg.register_parented(var, config[CONF_TOILET_REMOTE_ID])
    cg.add(var.set_setting(setting))
    cg.add(var.set_offset(offset))
    cg.add(var.set_initial_value(config[CONF_INITIAL_VALUE]))
    cg.add(var.set_restore_value(config[CONF_RESTORE_VALUE]))
