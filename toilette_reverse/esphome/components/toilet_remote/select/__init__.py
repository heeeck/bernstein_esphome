"""Selects: shower Modus, Licht (Aus/An/Nachtlicht) and the receiver's data rate.

The remote cycles Modus and Licht on repeated presses; here they are set
directly. Both are optimistic (the toilet never answers).

``rx_data_rate`` changes RF_SETUP of the receiver (``receive: true``) to find
out which data rate the remote's reserved RF_SETUP value 0x2E really uses.
"""

import esphome.codegen as cg
from esphome.components import select
import esphome.config_validation as cv
from esphome.const import CONF_TYPE

from .. import CONF_TOILET_REMOTE_ID, TOILET_REMOTE_CHILD_SCHEMA, toilet_remote_ns

DEPENDENCIES = ["toilet_remote"]

ToiletRemoteSelect = toilet_remote_ns.class_("ToiletRemoteSelect", select.Select, cg.Component)
SelectType = toilet_remote_ns.enum("SelectType", is_class=True)

#: type -> (C++ type, option labels, on-air value of the first option)
TYPES = {
    # Shower mode; the toilet starts every shower in Normal (0)
    "modus": (SelectType.MODUS, ["Normal", "Pulsierend", "Massage", "Oszillierend"], 0),
    # 0 = off, 1 = on, 2 = night light (hypothesis, docs/PROTOCOL.md)
    "licht": (SelectType.LICHT, ["Aus", "An", "Nachtlicht"], 0),
    # Options in the order of RX_RF_SETUP in toilet_remote_select.h
    "rx_data_rate": (SelectType.RX_DATA_RATE, ["Remote (0x2E)", "250 kbps", "1 Mbps", "2 Mbps"], 0),
}

CONFIG_SCHEMA = (
    select.select_schema(ToiletRemoteSelect)
    .extend(TOILET_REMOTE_CHILD_SCHEMA)
    .extend({cv.Required(CONF_TYPE): cv.one_of(*TYPES, lower=True)})
    .extend(cv.COMPONENT_SCHEMA)
)


async def to_code(config):
    kind, options, _ = TYPES[config[CONF_TYPE]]
    var = await select.new_select(config, options=options)
    await cg.register_component(var, config)
    await cg.register_parented(var, config[CONF_TOILET_REMOTE_ID])
    cg.add(var.set_type(kind))
