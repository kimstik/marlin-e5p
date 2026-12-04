import os
from pathlib import Path
import re
import shutil


version = os.environ["MARLIN_VERSION"]
profile = os.environ["BUILD_PROFILE"]
if (version, profile) not in (("2.0.6", "baseline"), ("2.1.3", "conservative"), ("2.1.3", "enhanced")):
    raise ValueError("Unsupported version/profile combination")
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
# Keep the same cornering and heater control in all three profiles.
define("CLASSIC_JERK", enabled=False)
define("S_CURVE_ACCELERATION", enabled=False)
define("PIDTEMP")
if version != "2.0.6":
    define("MPCTEMP", enabled=False)
config.write_text(text)

# Do not switch an unidentified probe output to 5 V.
advanced = target / "Configuration_adv.h"
text = advanced.read_text()
define("BLTOUCH_SET_5V_MODE", enabled=False)
define("LIN_ADVANCE", enabled=profile == "enhanced")
if version == "2.1.3":
    for name in ("INPUT_SHAPING_X", "INPUT_SHAPING_Y"):
        define(name, enabled=profile == "enhanced")
    for name in ("FT_MOTION", "INPUT_SHAPING_Z", "SMOOTH_LIN_ADVANCE", "NONLINEAR_EXTRUSION"):
        define(name, enabled=False)
    # Compile the controls, but do not invent material K or mechanical resonance.
    if profile == "enhanced":
        define("SHAPING_FREQ_X", "0")
        define("SHAPING_FREQ_Y", "0")
        define("SHAPING_MIN_FREQ", "20.0")
        define("ADVANCE_K", "0")
advanced.write_text(text)

optimization = os.environ.get("BUILD_OPTIMIZATION", "os")
if optimization not in ("os", "os-lto", "o2", "o2-fastmath", "o2-lto", "o3-lto", "o3-pta-lto", "o3-unroll-lto"):
    raise ValueError("Unsupported optimization")
if optimization == "os-lto":
    if version != "2.1.3":
        raise ValueError("LTO is only configured for 2.1.3")
    ini = Path("build/marlin/platformio.ini")
    settings = ini.read_text()
    anchor = "[common]\n"
    if settings.count(anchor) != 1:
        raise ValueError("Unexpected common build section")
    settings = settings.replace("build_flags        = -g3", "build_flags        = -flto -g3", 1)
    ini.write_text(settings)
    # Alternative toolchains normalize link flags in their own post script.
    if os.environ.get("BUILD_TOOLCHAIN", "stock") == "stock":
        linker = Path("build/marlin/buildroot/share/PlatformIO/scripts/ci_lto.py")
        linker.write_text('Import("env")\nenv.Append(LINKFLAGS=["-flto"])\n')
        settings = ini.read_text()
        settings = settings.replace("extra_scripts      =\n", "extra_scripts      =\n  post:buildroot/share/PlatformIO/scripts/ci_lto.py\n", 1)
        ini.write_text(settings)

toolchain = os.environ.get("BUILD_TOOLCHAIN", "stock")
if toolchain not in ("stock", "gcc", "clang"):
    raise ValueError("Unsupported toolchain")
if toolchain != "stock" or optimization.startswith(("o2", "o3")):
    if version != "2.1.3":
        raise ValueError("Alternative compilers are only configured for 2.1.3")
    if toolchain == "clang":
        # LLD does not recognize GNU ld's output-section READONLY attribute.
        linker = Path("build/marlin/buildroot/share/PlatformIO/variants/MARLIN_F103Rx/ldscript.ld")
        code = linker.read_text()
        for section in ("preinit_array", "init_array", "fini_array"):
            original = f".{section} (READONLY) :"
            if code.count(original) != 1:
                raise ValueError("Unexpected STM32 constructor section: " + section)
            code = code.replace(original, f".{section} :")
        # LLD emits the reservation-only heap/stack section as PROGBITS; objcopy then pads the .bin up to RAM (400 MB).
        original = "._user_heap_stack :"
        if code.count(original) != 1:
            raise ValueError("Unexpected STM32 heap/stack section")
        code = code.replace(original, "._user_heap_stack (NOLOAD) :")
        linker.write_text(code)
        # Clang requires a tag before methods establish this type's linkage.
        header = target / "src/module/temperature.h"
        code = header.read_text()
        original = "typedef struct {\n    autotemp_cfg_t cfg;"
        if code.count(original) != 1:
            raise ValueError("Unexpected autotemp type definition")
        header.write_text(code.replace(original, "typedef struct autotemp_t {\n    autotemp_cfg_t cfg;"))
        timers = target / "src/HAL/STM32/timers.cpp"
        code = timers.read_text()
        anchor = "static constexpr struct {uintptr_t base_address; int timer_number;} stm32_timer_map[]"
        if code.count(anchor) != 1:
            raise ValueError("Unexpected STM32 timer conflict table")
        # The conflict checker only needs numeric addresses, not peripheral pointers.
        # Temporarily use CMSIS integer bases so Clang can evaluate the static_assert.
        prefix, suffix = [], []
        for number in range(1, 23):
            name = f"TIM{number}"
            prefix.append(f'#ifdef {name}_BASE\n#pragma push_macro("{name}")\n#undef {name}\n#define {name} {name}_BASE\n#endif\n')
            suffix.append(f'#ifdef {name}_BASE\n#pragma pop_macro("{name}")\n#endif\n')
        code = code.replace(anchor, "".join(prefix) + anchor)
        ending = "#endif // HAL_STM32"
        if code.count(ending) != 1:
            raise ValueError("Unexpected STM32 timer file ending")
        timers.write_text(code.replace(ending, "".join(suffix) + ending))
        mesh = target / "src/gcode/bedlevel/G26.cpp"
        code = mesh.read_text()
        original = "typedef struct {\n  float extrusion_multiplier"
        if code.count(original) != 1:
            raise ValueError("Unexpected G26 helper type definition")
        mesh.write_text(code.replace(original, "typedef struct g26_helper_t {\n  float extrusion_multiplier"))
        display = target / "src/lcd/dogm/marlinui_DOGM.cpp"
        code = display.read_text()
        original = 'char estr[calculateWidth(ftpl) + 3] = "\\0";'
        if code.count(original) != 1:
            raise ValueError("Unexpected DOGM string buffer definition")
        display.write_text(code.replace(original, "char estr[calculateWidth(ftpl) + 3]; estr[0] = '\\0';"))
    helper = Path("build/marlin/buildroot/share/PlatformIO/scripts/ci_toolchain.py")
    shutil.copyfile(Path(__file__).with_name("toolchain.py"), helper)
    ini = Path("build/marlin/platformio.ini")
    settings = ini.read_text()
    settings = settings.replace("  post:buildroot/share/PlatformIO/scripts/donate.py", "  post:buildroot/share/PlatformIO/scripts/donate.py\n  post:buildroot/share/PlatformIO/scripts/ci_toolchain.py", 1)
    ini.write_text(settings)

if version == "2.0.6":
    # Adapt build tooling only: PlatformIO 6 removed PackageManager.parse_pkg_uri.
    dependencies = Path("build/marlin/buildroot/share/PlatformIO/scripts/common-dependencies.py")
    script = dependencies.read_text()
    old_import = "from platformio.managers.package import PackageManager"
    if script.count(old_import) != 1 or script.count("name, _, _ = PackageManager.parse_pkg_uri(dep)") != 5:
        raise ValueError("Unexpected legacy dependency script")
    script = script.replace(old_import, "from platformio.package.meta import PackageSpec")
    script = script.replace("name, _, _ = PackageManager.parse_pkg_uri(dep)", "name = PackageSpec(dep).name")
    dependencies.write_text(script)
    creality = dependencies.with_name("creality.py")
    script = creality.read_text()
    old_loop = "for define in env['CPPDEFINES']:"
    if script.count(old_loop) != 1:
        raise ValueError("Unexpected legacy Creality build script")
    creality.write_text(script.replace(old_loop, "for define in list(env['CPPDEFINES']):"))
