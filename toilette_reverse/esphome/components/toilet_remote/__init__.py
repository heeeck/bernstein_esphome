"""ESPHome external component: nRF24L01+ replacement for the shower-toilet remote.

Protocol: see docs/PROTOCOL.md in the repository root. Example::

    toilet_remote:
      id: toilette
      cs_pin: GPIO5
      ce_pin: GPIO4
      irq_pin: GPIO16   # optional, STATUS is polled otherwise
      receive: true     # optional, log frames of the original remote

The entity platforms (button, number, select, switch, text_sensor) bind to this hub.
"""

from esphome import automation, pins
import esphome.codegen as cg
from esphome.components import spi
import esphome.config_validation as cv
from esphome.const import CONF_ID, CONF_REPEAT

CODEOWNERS = ["@heck"]
DEPENDENCIES = ["spi"]
MULTI_CONF = False

CONF_CE_PIN = "ce_pin"
CONF_IRQ_PIN = "irq_pin"
CONF_RECEIVE = "receive"
CONF_TOILET_REMOTE_ID = "toilet_remote_id"
CONF_FUNCTION = "function"
CONF_PARAMETER = "parameter"

toilet_remote_ns = cg.esphome_ns.namespace("toilet_remote")
ToiletRemote = toilet_remote_ns.class_("ToiletRemote", cg.Component, spi.SPIDevice)
SendFrameAction = toilet_remote_ns.class_("SendFrameAction", automation.Action)

# C++ enums shared by the platforms
Command = toilet_remote_ns.enum("Command", is_class=True)
Setting = toilet_remote_ns.enum("Setting", is_class=True)

CONFIG_SCHEMA = (
    cv.Schema(
        {
            cv.GenerateID(): cv.declare_id(ToiletRemote),
            cv.Required(CONF_CE_PIN): pins.gpio_output_pin_schema,
            cv.Optional(CONF_IRQ_PIN): pins.gpio_input_pin_schema,
            cv.Optional(CONF_REPEAT, default=1): cv.int_range(min=1, max=10),
            cv.Optional(CONF_RECEIVE, default=False): cv.boolean,
        }
    )
    .extend(cv.COMPONENT_SCHEMA)
    .extend(spi.spi_device_schema(cs_pin_required=True, default_data_rate=1e6))
)

#: Schema snippet for the entity platforms.
TOILET_REMOTE_CHILD_SCHEMA = cv.Schema(
    {cv.GenerateID(CONF_TOILET_REMOTE_ID): cv.use_id(ToiletRemote)}
)


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    await spi.register_spi_device(var, config)
    cg.add(var.set_ce_pin(await cg.gpio_pin_expression(config[CONF_CE_PIN])))
    if CONF_IRQ_PIN in config:
        cg.add(var.set_irq_pin(await cg.gpio_pin_expression(config[CONF_IRQ_PIN])))
    cg.add(var.set_repeat(config[CONF_REPEAT]))
    cg.add(var.set_receive(config[CONF_RECEIVE]))


@automation.register_action(
    "toilet_remote.send_frame",
    SendFrameAction,
    cv.Schema(
        {
            cv.GenerateID(): cv.use_id(ToiletRemote),
            cv.Required(CONF_FUNCTION): cv.templatable(cv.hex_uint8_t),
            cv.Required(CONF_PARAMETER): cv.templatable(cv.hex_uint8_t),
        }
    ),
    synchronous=True,
)
async def send_frame_to_code(config, action_id, template_arg, args):
    """Send a raw frame ``30 function parameter sum ff 2d``."""
    var = cg.new_Pvariable(action_id, template_arg)
    await cg.register_parented(var, config[CONF_ID])
    cg.add(var.set_function(await cg.templatable(config[CONF_FUNCTION], args, cg.uint8)))
    cg.add(var.set_parameter(await cg.templatable(config[CONF_PARAMETER], args, cg.uint8)))
    return var
