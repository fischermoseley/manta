import os
import shutil
from pathlib import Path
from random import sample

import pytest
from amaranth.sim import Simulator
from amaranth_boards.icestick import ICEStickPlatform
from amaranth_boards.nexys4ddr import Nexys4DDRPlatform

_DEVBOARD_INVENTORY = {
    Nexys4DDRPlatform: ("xc3sprog", "NEXYS4DDR_PORT"),
    ICEStickPlatform: ("iceprog", "ICESTICK_PORT"),
}


def has_tool(tool: str) -> bool:
    return tool.upper() in os.environ or shutil.which(tool) is not None


def check_tools(platform, need_prog_tool: bool = True, need_port: bool = True) -> str | None:
    if not any(isinstance(platform, p) for p in _DEVBOARD_INVENTORY):
        raise KeyError(f"Platform {platform} is not in devboard inventory!")

    if not platform.has_required_tools():
        pytest.skip(
            f"Not all required build tools ({', '.join(platform.required_tools)}) are present!"
        )

    for cls, (prog_tool, port) in _DEVBOARD_INVENTORY.items():
        if isinstance(platform, cls):
            if need_prog_tool and not has_tool(prog_tool):
                pytest.skip(f"Programming tool {prog_tool} not present!")

            if need_port:
                if port not in os.environ:
                    pytest.skip(f"Serial port declared via {port} envvar is not present!")

                return os.environ[port]


def jumble(iterable):
    """
    Returns the provided iterable, but with every element moved to a random
    index. Very similar to random.shuffle, but returns an iterable, instead
    of modifying one in-place.
    """
    return sample(iterable, len(iterable))


async def verify_register(module, ctx, addr, expected_data):
    """
    Read the contents of a register out over a module's bus connection, and
    verify that it contains the expected data.

    Unfortunately because Amaranth uses generator functions to define processes,
    this must be a generator function and thus cannot return a value - it must
    yield the next timestep. This means that the comparison with the expected
    value must occur inside this function and not somewhere else, it's not
    possible to return a value from here, and compare it in the calling
    function.
    """

    # Place read transaction on the bus
    ctx.set(module.bus_i.addr, addr)
    ctx.set(module.bus_i.data, 0)
    ctx.set(module.bus_i.valid, True)
    ctx.set(module.bus_i.rw, 0)
    await ctx.tick()
    ctx.set(module.bus_i.addr, 0)
    ctx.set(module.bus_i.valid, 0)

    # Wait for output to be valid
    while not ctx.get(module.bus_o.valid):
        await ctx.tick()

    # Compare returned value with expected
    data = ctx.get(module.bus_o.data)
    if data != expected_data:
        raise ValueError(f"Read from {addr} yielded {data} instead of {expected_data}")


async def write_register(module, ctx, addr, data):
    """
    Write to a register over a module's bus connection, placing the contents of `data`
    at `addr`.
    """

    ctx.set(module.bus_i.addr, addr)
    ctx.set(module.bus_i.data, data)
    ctx.set(module.bus_i.rw, 1)
    ctx.set(module.bus_i.valid, True)
    await ctx.tick()
    ctx.set(module.bus_i.addr, 0)
    ctx.set(module.bus_i.data, 0)
    ctx.set(module.bus_i.rw, 0)
    ctx.set(module.bus_i.valid, False)
    await ctx.tick()


def simulate(top):
    """
    A decorator for running behavioral simulation using Amaranth's built-in
    simulator. Requires the top-level module in the simulation as an argument,
    and automatically names VCD file containing the waveform dump in build/
    with the name of the function being decorated.
    """

    def decorator(testbench):

        def wrapper(*args, **kwargs):
            sim = Simulator(top)
            sim.add_clock(1e-6)  # 1 MHz
            sim.add_testbench(testbench)

            vcd_path = get_build_dir().with_suffix(".vcd")
            vcd_path.parent.mkdir(parents=True, exist_ok=True)

            with sim.write_vcd(str(vcd_path)):
                sim.run()

        return wrapper

    return decorator


def get_build_dir() -> Path:
    """
    Return a directory under build/ named after the currently running pytest test.
    For example, "build/test_mem_core_hw/test_mem_core__platform45_fpga_to_host_1_2".
    """

    # test_name is of the form "test_mem_core_hw.py::test_mem_core[platform47-fpga_to_host-1-1024] (call)"
    test_name = os.environ.get("PYTEST_CURRENT_TEST")
    if test_name is None:
        return Path("build")

    # When passing test files to pytest explicitly, PYTEST_CURRENT_TEST will be prefixed with
    # tests/. For instance, running `pytest tests/test_mem_core_hw.py` sets PYTEST_CURRENT_TEST
    # to "test_mem_core_hw.py::test_mem_core[platform47-fpga_to_host-1-1024] (call)"
    dir_name = test_name.removeprefix("tests/")

    dir_name = dir_name.split(" ")[0].replace(".py::", "/")
    dir_name = dir_name.replace("[", "__").replace("]", "").replace("-", "_")
    return Path("build") / dir_name
