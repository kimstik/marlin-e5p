import os
import re
import subprocess
from pathlib import Path

Import("env")

selection = os.environ.get("BUILD_TOOLCHAIN", "stock")
optimization = os.environ.get("BUILD_OPTIMIZATION", "os")
if selection not in ("stock", "gcc", "clang"):
    raise ValueError("Unsupported BUILD_TOOLCHAIN: " + selection)
if optimization not in ("os", "os-lto", "o2", "o2-fastmath", "o2-lto", "o3-lto", "o3-pta-lto", "o3-unroll-lto"):
    raise ValueError("Unsupported BUILD_OPTIMIZATION: " + optimization)

clang = selection == "clang"
tools = {}
if selection != "stock":
    root = Path(os.environ["GITHUB_WORKSPACE"]) / "build" / "toolchains" / selection
    names = {
        "CC": "clang" if clang else "arm-none-eabi-gcc",
        "CXX": "clang++" if clang else "arm-none-eabi-g++",
        "LINK": "clang++" if clang else "arm-none-eabi-g++",
        "AS": "clang" if clang else "arm-none-eabi-as",
        "AR": "llvm-ar" if clang else "arm-none-eabi-gcc-ar",
        "RANLIB": "llvm-ranlib" if clang else "arm-none-eabi-gcc-ranlib",
        "OBJCOPY": "llvm-objcopy" if clang else "arm-none-eabi-objcopy",
        "SIZETOOL": "llvm-size" if clang else "arm-none-eabi-size",
    }
    tools = {key: str(root / "bin" / name) for key, name in names.items()}
    for executable in set(tools.values()):
        if not Path(executable).is_file():
            raise FileNotFoundError(executable)
    if selection == "gcc":
        # Resolve nano.specs paths without overriding GCC's internal program search.
        specs = Path(subprocess.check_output([tools["CC"], "-print-file-name=nano.specs"], text=True).strip())
        contents = specs.read_text()
        contents = re.sub(r"%:getenv\(GCC_EXEC_PREFIX ([^)]+)\)", lambda match: str(root / "lib" / "gcc") + "/" + match[1], contents)
        specs.chmod(specs.stat().st_mode | 0o200)
        specs.write_text(contents)
    if clang:
        for required in (root / "bin" / "newlib-nano.cfg", root / "lib" / "clang-runtimes" / "newlib-nano"):
            if not required.exists():
                raise FileNotFoundError("Extract the matching newlib-nano overlay first: " + str(required))


def clean_flags(flags, link=False):
    result = []
    skip = False
    for flag in flags:
        if skip:
            skip = False
            continue
        text = str(flag)
        if re.fullmatch(r"-O(?:[0-3sgz]|fast)", text) or text in ("-ffast-math", "-fno-fast-math"):
            continue
        if text == "-flto" or text.startswith("-flto=") or text == "-fno-lto":
            continue
        if clang:
            if text == "--param":
                skip = True
                continue
            if text.startswith("--param=") or text.startswith(("--specs=", "-specs=")):
                continue
            if text in ("--specs", "-specs"):
                skip = True
                continue
            if link and text in ("-nostdlib", "-nodefaultlibs"):
                continue
            # LLD ignores --default-script when the framework also supplies -T.
            if link and text == "-Wl,--default-script":
                result.append("-Wl,--script")
                continue
        result.append(flag)
    return result


configured = set()


def configure(build_env):
    if build_env is None or id(build_env) in configured:
        return
    configured.add(id(build_env))
    build_env.Replace(**tools)
    for key in ("CCFLAGS", "CFLAGS", "CXXFLAGS", "ASFLAGS", "ASPPFLAGS", "LINKFLAGS"):
        build_env.Replace(**{key: clean_flags(build_env.Flatten(build_env.get(key, [])), key == "LINKFLAGS")})
    if clang:
        target = ["--target=arm-none-eabi", "-mcpu=cortex-m3", "-mthumb", "-mfpu=none", "-mfloat-abi=soft", "--config=newlib-nano.cfg", "-fgnuc-version=12.3.0"]
        build_env.AppendUnique(CCFLAGS=target, ASFLAGS=target, LINKFLAGS=target + ["-fno-exceptions", "-fno-rtti", "-nostartfiles", "-fuse-ld=lld"])
        # Keep the STM32 startup and syscalls; the driver supplies compiler-rt and libc++.
        libraries = [lib for lib in build_env.Flatten(build_env.get("LIBS", [])) if str(lib) not in ("gcc", "stdc++")]
        build_env.Replace(LIBS=libraries)
        build_env.AppendUnique(LIBS=["nosys"])
    level = "-O3" if optimization.startswith("o3") else "-O2" if optimization.startswith("o2") else "-Os"
    build_env.AppendUnique(CCFLAGS=[level], LINKFLAGS=[level])
    if optimization == "o3-pta-lto":
        if selection != "gcc":
            raise ValueError("IPA-PTA comparison requires the GCC toolchain")
        build_env.AppendUnique(CCFLAGS=["-fipa-pta"], LINKFLAGS=["-fipa-pta"])
    if optimization == "o3-unroll-lto":
        build_env.AppendUnique(CCFLAGS=["-funroll-loops"], LINKFLAGS=["-funroll-loops"])
    if optimization == "o2-fastmath":
        build_env.AppendUnique(CCFLAGS=["-ffast-math"], LINKFLAGS=["-ffast-math"])
    if optimization.endswith("-lto"):
        build_env.AppendUnique(CCFLAGS=["-flto"], LINKFLAGS=["-flto"])


# PlatformIO runs post scripts after BuildProgram, so framework and library clones
# already exist. Follow declared nodes without starting scanners or build actions.
pending = list(env.Flatten(env.get("PIOMAINPROG", [])))
seen_nodes = set()


def collect(build_env):
    if build_env is None:
        return
    for key in ("PIOBUILDFILES", "LIBS"):
        pending.extend(node for node in build_env.Flatten(build_env.get(key, [])) if hasattr(node, "get_executor"))


collect(env)
configure(env)
while pending:
    node = pending.pop()
    if id(node) in seen_nodes:
        continue
    seen_nodes.add(id(node))
    for attribute in ("sources", "depends", "implicit"):
        pending.extend(getattr(node, attribute, None) or [])
    executor = getattr(node, "executor", None)
    if executor is None and node.has_builder():
        executor = node.get_executor()
    if executor is None:
        continue
    # Update both the original clone and its cached per-builder override env.
    for build_env in (getattr(executor, "env", None), executor.get_build_env()):
        if build_env is not None and id(build_env) not in configured:
            collect(build_env)
            configure(build_env)
    pending.extend(executor.get_all_sources())

compiler = env.subst("$CXX")
version = subprocess.check_output([compiler, "--version"], text=True, env={**os.environ, **env["ENV"]})
print("Toolchain " + selection + ", " + optimization + ": " + version.splitlines()[0])
print("Configured compiler environments: " + str(len(configured)))
