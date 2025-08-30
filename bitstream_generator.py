#!/usr/bin/env python3
#
# Copyright (c) 2025, Fabian Alvarez [SantaCRC] (contact@fabianalvarez.dev)
#
"""
CLI tool to build and load the SoC on the Tang Nano 20K for Zephyr RTOS.
Exposes arguments for selecting `device`, `variant`, `toolchain`, UART baudrate, build actions
(`--build`, `--load`, `--flash`), and peripheral configuration for Zephyr applications.
Example:
    python bitstream_generator.py --toolchain gowin --build --load --uart-baudrate 115200
"""
import logging
import os
import re
import argparse
import shutil
import sys
from litex.soc.integration.builder import Builder
from litex.soc.cores.cpu.vexriscv_smp import VexRiscvSMP
from litepcie.software import generate_litepcie_software
from misc.boards import *
from misc.soc_zephyr import SoCZephyr
from misc.uptime64 import Uptime64

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

# -------------------------------------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------------------------------------

def camel_to_snake(name):
    """Convert CamelCase to snake_case."""
    name = re.sub(r'(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])', '_', name)
    return name.lower()

def get_board():
    """Discover available board classes."""
    board_classes_local = {}
    for obj_name, obj in globals().items():
        snake_name = camel_to_snake(obj_name)
        if isinstance(obj, type) and issubclass(obj, Board) and obj is not Board:
            board_classes_local[snake_name] = obj
    return board_classes_local

board_classes = get_board()

# -------------------------------------------------------------------------------------------------
# Build
# -------------------------------------------------------------------------------------------------

def log_soc_constants(constants, build_dir):
    """Log SoC constants to file."""
    for key, value in constants.items():
        with open(os.path.join(build_dir, "logs", "soc_constants.log"), "a", encoding="utf-8") as file:
            file.write(f"{key}: {value}\n")

def add_optional_interfaces(soc, board, args):
    """Add optional interfaces based on board capabilities for Zephyr."""
    try:
        if "spisdcard" in board.soc_capabilities:
            try:
                soc.add_spi_sdcard()
            except Exception as e:
                log.warning(f"Could not add SPI SDCard: {e}")
        
        if "sdcard" in board.soc_capabilities:
            try:
                soc.add_sdcard()
            except Exception as e:
                log.warning(f"Could not add SDCard: {e}")
        
        # Add Zephyr-specific peripherals
        if hasattr(soc, 'configure_zephyr_peripherals'):
            try:
                soc.configure_zephyr_peripherals()
            except Exception as e:
                log.warning(f"Could not configure Zephyr peripherals: {e}")
    
    except Exception as e:
        log.error(f"Error adding optional interfaces: {e}")
        log.info("Continuing with basic SoC configuration")

def setup_soc(board, args):
    """Setup SoC and board parameters for Zephyr."""
    soc_kwargs = Board.soc_kwargs.copy()
    if args.with_wishbone_memory:
        soc_kwargs["l2_size"] = max(soc_kwargs.get("l2_size", 0), 2048)
    else:
        args.with_wishbone_memory = soc_kwargs.get("l2_size", 0) != 0
    if "usb_host" in board.soc_capabilities:
        args.with_coherent_dma = True
    VexRiscvSMP.args_read(args)
    if args.device is not None:
        soc_kwargs["device"] = args.device
    if args.variant is not None:
        soc_kwargs["variant"] = args.variant
    if args.toolchain is not None:
        soc_kwargs["toolchain"] = args.toolchain
    soc_kwargs["uart_baudrate"] = int(args.uart_baudrate)
    
    # Zephyr-specific configuration
    if "crossover" in board.soc_capabilities:
        soc_kwargs["uart_name"] = "crossover"
    if "usb_fifo" in board.soc_capabilities:
        soc_kwargs["uart_name"] = "usb_fifo"
    if "usb_acm" in board.soc_capabilities:
        soc_kwargs["uart_name"] = "usb_acm"
    
    # Disable LED chaser for Zephyr (we'll use GPIO control instead)
    soc_kwargs["with_led_chaser"] = False
    
    if "ethernet" in board.soc_capabilities:
        soc_kwargs["with_ethernet"] = True
    if "pcie" in board.soc_capabilities:
        soc_kwargs["with_pcie"] = True
    if "spiflash" in board.soc_capabilities:
        soc_kwargs["with_spi_flash"] = True
    if "sata" in board.soc_capabilities:
        soc_kwargs["with_sata"] = True
    if "video_terminal" in board.soc_capabilities:
        soc_kwargs["with_video_terminal"] = True
    if "framebuffer" in board.soc_capabilities:
        soc_kwargs["with_video_framebuffer"] = True
    if "usb_host" in board.soc_capabilities:
        soc_kwargs["with_usb_host"] = True
    if "ps_ddr" in board.soc_capabilities:
        soc_kwargs["with_ps_ddr"] = True
    
    soc = SoCZephyr(board.soc_cls, **soc_kwargs)
    
    # Add uptime counter for Zephyr timing
    soc.submodules.uptime0 = Uptime64()
    soc.add_csr("uptime0") 
    
    board.platform = soc.platform
    for key, value in board.soc_constants.items():
        soc.add_constant(key, value)
    
    identifier = {
        "sipeed_tang_nano_20k": "Sipeed Tang Nano 20K Zephyr SoC by Fabian Alvarez (SantaCRC)"
    }
    soc.constants['CONFIG_IDENTIFIER'] = identifier["sipeed_tang_nano_20k"]
    return soc

def build_and_generate(soc, board, board_name, args):
    """Build SoC, generate Zephyr device tree, board configs, and docs."""
    build_dir = os.path.join("build", board_name)
    os.makedirs(os.path.join(build_dir, "logs"), exist_ok=True)
    log_soc_constants(soc.constants, build_dir)
    builder = Builder(
        soc,
        output_dir=build_dir,
        bios_console="lite",
        csr_json=os.path.join(build_dir, "csr.json"),
        csr_csv=os.path.join(build_dir, "csr.csv")
    )
    builder.build(run=args.build, build_name=board_name)
    
    # Generate Zephyr-specific files instead of Linux DTS
    soc.generate_zephyr_dts(board_name)
    soc.generate_zephyr_config(board_name)
    
    # Generate PCIe driver if needed
    if "pcie" in soc.constants.get('CONFIG_IDENTIFIER', ''):
        generate_litepcie_software(soc, os.path.join(builder.output_dir, "driver"))
    
    # Load/flash bitstream
    if args.load:
        board.load(filename=builder.get_bitstream_filename(mode="sram"))
    if args.flash:
        board.flash(filename=builder.get_bitstream_filename(mode="flash"))
    
    # Generate documentation
    if args.doc:
        soc.generate_doc(board_name)

def main():
    """Main entry point for bitstream generation and board programming for Zephyr."""
    description = (
        "Zephyr RTOS on Tang Nano 20K by SantaCRC\n"
        "Build and deploy Zephyr-compatible SoC bitstreams\n\n"
    )
    parser = argparse.ArgumentParser(
        description=description,
        formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--device", default=None, help="FPGA device.")
    parser.add_argument("--variant", default=None, help="FPGA board variant.")
    parser.add_argument("--toolchain", default=None, help="Toolchain used to build.")
    parser.add_argument("--uart-baudrate", default=115.2e3, type=float, help="UART baudrate for Zephyr console.")
    parser.add_argument("--build", action="store_true", help="Build bitstream.")
    parser.add_argument("--load", action="store_true", help="Load bitstream (to SRAM).")
    parser.add_argument("--flash", action="store_true", help="Flash bitstream/images (to Flash).")
    parser.add_argument("--doc", action="store_true", help="Build documentation.")
    parser.add_argument("--spi-data-width", default=8, type=int, help="SPI data width (max bits per xfer).")
    parser.add_argument("--spi-clk-freq", default=1_000_000, type=int, help="SPI clock frequency.")
    VexRiscvSMP.args_fill(parser)
    args = parser.parse_args()
    board_name = "sipeed_tang_nano_20k"
    board_key = camel_to_snake(board_name)
    if board_key not in board_classes:
        print(f"ERROR: Board '{board_key}' not found. Available boards: {list(board_classes.keys())}")
        sys.exit(1)
    board = board_classes[board_key]()
    soc = setup_soc(board, args)
    add_optional_interfaces(soc, board, args)
    build_and_generate(soc, board, board_name, args)

if __name__ == "__main__":
    main()
