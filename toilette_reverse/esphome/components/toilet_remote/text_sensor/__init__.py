"""Text sensors: last frame received from the original remote (needs ``receive: true``).

``frame`` is the payload as hex (``30 04 23 27 ff 2d``), ``command`` its
decoded meaning (``Föhn: Skalierung 2, Z 3``). Identical consecutive frames
do not create a new state in Home Assistant; the ESP log lists every frame.
"""

import esphome.codegen as cg
from esphome.components import text_sensor
import esphome.config_validation as cv
from esphome.const import CONF_TYPE

from .. import CONF_TOILET_REMOTE_ID, TOILET_REMOTE_CHILD_SCHEMA, toilet_remote_ns

DEPENDENCIES = ["toilet_remote"]

ToiletRemoteTextSensor = toilet_remote_ns.class_(
    "ToiletRemoteTextSensor", text_sensor.TextSensor, cg.Component
)
TextSensorType = toilet_remote_ns.enum("TextSensorType", is_class=True)

TYPES = {
    "frame": TextSensorType.FRAME,
    "command": TextSensorType.COMMAND,
}

CONFIG_SCHEMA = (
    text_sensor.text_sensor_schema(ToiletRemoteTextSensor)
    .extend(TOILET_REMOTE_CHILD_SCHEMA)
    .extend({cv.Required(CONF_TYPE): cv.enum(TYPES, lower=True)})
    .extend(cv.COMPONENT_SCHEMA)
)


async def to_code(config):
    var = await text_sensor.new_text_sensor(config)
    await cg.register_component(var, config)
    await cg.register_parented(var, config[CONF_TOILET_REMOTE_ID])
    cg.add(var.set_type(config[CONF_TYPE]))
