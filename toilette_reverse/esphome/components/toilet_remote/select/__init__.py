"""Selects: Stärke (level 0..3) and Licht (mode 1..3).

The remote cycles these values on repeated presses; here they are set
directly. Both are optimistic (the toilet never answers).
"""

import esphome.codegen as cg
from esphome.components import select
import esphome.config_validation as cv
from esphome.const import CONF_TYPE

from .. import CONF_TOILET_REMOTE_ID, TOILET_REMOTE_CHILD_SCHEMA, toilet_remote_ns

DEPENDENCIES = ["toilet_remote"]

ToiletRemoteSelect = toilet_remote_ns.class_("ToiletRemoteSelect", select.Select)
SelectType = toilet_remote_ns.enum("SelectType", is_class=True)

#: type -> (C++ type, option labels, on-air value of the first option)
TYPES = {
    "staerke": (SelectType.STAERKE, ["0", "1", "2", "3"], 0),
    "licht": (SelectType.LICHT, ["1", "2", "3"], 1),
}

CONFIG_SCHEMA = select.select_schema(ToiletRemoteSelect).extend(TOILET_REMOTE_CHILD_SCHEMA).extend(
    {cv.Required(CONF_TYPE): cv.one_of(*TYPES, lower=True)}
)


async def to_code(config):
    kind, options, _ = TYPES[config[CONF_TYPE]]
    var = await select.new_select(config, options=options)
    await cg.register_parented(var, config[CONF_TOILET_REMOTE_ID])
    cg.add(var.set_type(kind))
