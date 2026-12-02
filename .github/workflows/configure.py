import os
from pathlib import Path
import re
import shutil


version = os.environ["MARLIN_VERSION"]
port = os.environ["PROBE_PORT"]
offset = os.environ["PROBE_OFFSET"]
if port not in ("dedicated", "z-min"):
    raise ValueError("Unsupported probe port")
if not re.fullmatch(r"\s*-?\d+(?:\.\d+)?\s*,\s*-?\d+(?:\.\d+)?\s*,\s*-?\d+(?:\.\d+)?\s*", offset):
    raise ValueError("PROBE_OFFSET must contain three decimal numbers: X,Y,Z")

source = Path("build/configurations/config/examples/Creality/Ender-5 Pro")
if version != "2.0.6":
    source /= "CrealityV422"
target = Path("build/marlin/Marlin")
for file in source.glob("*.h"):
    shutil.copyfile(file, target / file.name)

config = target / "Configuration.h"
text = config.read_text()


def define(name, value="", enabled=True):
    global text
    pattern = rf"(?m)^[ \t]*(?://[ \t]*)?#define[ \t]+{name}\b[^\n]*"
    replacement = ("" if enabled else "//") + f"#define {name}" + (f" {value}" if value else "")
    text, count = re.subn(pattern, lambda _: replacement, text)
    if count == 0:
        raise ValueError(f"Missing expected option: {name}")


if version == "2.0.6":
    define("MOTHERBOARD", "BOARD_CREALITY_V4")
    define("SERIAL_PORT", "1")
    text += "\n#define RET6_12864_LCD\n"

# Enable the version-specific wrapper before enabling options inside it.
for name in ("ENDER5_USE_BLTOUCH", "USE_BLTOUCH"):
    if re.search(rf"(?m)^\s*//#define {name}\b", text):
        define(name)

for name in ("BLTOUCH", "USE_PROBE_FOR_Z_HOMING", "AUTO_BED_LEVELING_BILINEAR", "Z_SAFE_HOMING"):
    define(name)
define("Z_MIN_PROBE_USES_Z_MIN_ENDSTOP_PIN", enabled=port == "z-min")
if port == "dedicated":
    define("Z_MIN_PROBE_PIN", "PB1")
else:
    define("Z_MIN_PROBE_PIN", enabled=False)
define("NOZZLE_TO_PROBE_OFFSET", "{ " + offset.strip() + " }")
define("FILAMENT_RUNOUT_SENSOR", enabled=False)
config.write_text(text)

# Do not switch an unidentified probe output to 5 V.
advanced = target / "Configuration_adv.h"
text = advanced.read_text()
text = re.sub(r"(?m)^([ \t]*)#define BLTOUCH_SET_5V_MODE\b[^\n]*", r"\1//#define BLTOUCH_SET_5V_MODE", text)
advanced.write_text(text)
