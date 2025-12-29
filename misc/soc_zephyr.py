"""
Zephyr-on-LiteX-VexRiscv SoC integration and helpers.
Provides SoC configuration optimized for Zephyr RTOS.
"""

import os
import json
import shutil
import subprocess
from migen import Cat, Signal, ClockSignal, ResetSignal, If
from litex.soc.interconnect.csr import CSR
from litex.soc.cores.gpio import GPIOIn, GPIOOut
from litex.soc.cores.spi import SPIMaster
from litex.soc.cores.bitbang import I2CMaster
from litex.soc.cores.pwm import PWM
from litex.soc.cores.timer import Timer

# SoCZephyr ----------------------------------------------------------------------------------------

def SoCZephyr(soc_cls, **kwargs):
    """Create a Zephyr-capable SoC class with board-specific helpers."""
    
    class _SoCZephyr(soc_cls):
        # Empty CSR and interrupt maps to avoid conflicts
        csr_map = {}
        interrupt_map = {}

        # Memory mapping for Zephyr
        mem_map_zephyr = {
            "rom":          0x00000000,
            "sram":         0x01000000,
            "main_ram":     0x40000000,
            "spiflash":     0x60000000,
            "csr":          0xe0000000,
        }

        def __init__(self, **kwargs):
            """Initialize the SoC with Zephyr-compatible configuration."""
            # Clean up conflicting arguments that might be passed
            conflicting_args = [
                "timer_uptime", "csr_data_width", "max_sdram_size", 
                "cpu_type", "cpu_variant", "with_led_chaser"
            ]
            for arg in conflicting_args:
                kwargs.pop(arg, None)
            
            # Initialize with Zephyr-compatible settings
            soc_cls.__init__(self, 
                timer_uptime=True,          # Use built-in timer for Zephyr
                with_led_chaser=False,      # Disable LED chaser, use GPIO instead
                **kwargs
            )
            
            # Apply Zephyr memory map
            if hasattr(soc_cls, 'mem_map'):
                soc_cls.mem_map.update(self.mem_map_zephyr)
            
            # Initialize peripheral attributes
            self.zephyr_leds = None
            self.zephyr_buttons = None
            self.zephyr_spi = None
            self.zephyr_i2c = None
            
            # Set CPU ISA for Zephyr compatibility
            if hasattr(self, "cpu"):
                if not hasattr(self.cpu, "isa"):
                    self.cpu.isa = "rv32ima"

        def add_zephyr_leds(self):
            """Add LEDs as simple GPIO outputs for Zephyr control."""
            try:
                # Try to get LED pads from platform
                led_pads = []
                for i in range(6):  # Tang Nano 20K has up to 6 LEDs
                    try:
                        led_pad = self.platform.request("led_n", i)
                        led_pads.append(led_pad)
                    except:
                        break
                
                if led_pads:
                    # Create simple GPIO output (no interrupts)
                    self.zephyr_leds = GPIOOut(Cat(*led_pads))
                    self.add_csr("zephyr_leds")
                    print(f"✓ Added {len(led_pads)} LEDs for Zephyr GPIO control")
                else:
                    print("⚠ No LEDs found on platform")
                    
            except Exception as e:
                print(f"⚠ Warning: Could not add LEDs: {e}")

        def add_zephyr_buttons(self):
            """Add buttons as simple GPIO inputs for Zephyr (no interrupts)."""
            try:
                # Try to get button pads from platform
                btn_pads = []
                for i in range(2):  # Tang Nano 20K has 2 buttons
                    try:
                        btn_pad = self.platform.request("btn", i)
                        btn_pads.append(btn_pad)
                    except:
                        break
                
                if btn_pads:
                    # Create simple GPIO input (no interrupts to avoid EventManager issues)
                    self.zephyr_buttons = GPIOIn(Cat(*btn_pads))
                    self.add_csr("zephyr_buttons")
                    print(f"✓ Added {len(btn_pads)} buttons for Zephyr GPIO polling")
                else:
                    print("⚠ No buttons found on platform")
                    
            except Exception as e:
                print(f"⚠ Warning: Could not add buttons: {e}")

        def add_zephyr_reset_button(self):
            """Add hardware reset button for system reset."""
            try:
                # Use first button as reset (if available)
                try:
                    reset_btn = self.platform.request("btn", 0)
                    
                    # Create reset logic with debouncing
                    reset_trigger = Signal()
                    reset_counter = Signal(16)
                    reset_active = Signal()
                    
                    self.comb += reset_trigger.eq(~reset_btn)  # Active low button
                    
                    # Debounce reset - require button held for ~1ms
                    self.sync += [
                        If(reset_trigger,
                            reset_counter.eq(0xFFFF)
                        ).Elif(reset_counter != 0,
                            reset_counter.eq(reset_counter - 1)
                        ),
                        reset_active.eq(reset_counter > 0xF000)
                    ]
                    
                    # Connect to system reset
                    self.comb += ResetSignal("sys", reset_less=True).eq(
                        ResetSignal("sys") | reset_active
                    )
                    
                    print("✓ Hardware reset button added")
                    
                except Exception as inner_e:
                    print(f"⚠ Could not add reset button: {inner_e}")
                    
            except Exception as e:
                print(f"⚠ Warning: Reset button setup failed: {e}")

        def configure_zephyr_peripherals(self):
            """Configure all Zephyr peripherals in the correct order."""
            print("Configuring Zephyr peripherals...")
            
            # Add peripherals in order of importance
            self.add_zephyr_leds()
            self.add_zephyr_buttons()
            self.add_zephyr_reset_button()
            
            print("✓ Zephyr peripheral configuration completed")

        def generate_zephyr_dts(self, board_name):
            """Generate Zephyr device tree source."""
            json_src = os.path.join("build", board_name, "csr.json")
            dts_dir = os.path.join("build", board_name, "zephyr")
            os.makedirs(dts_dir, exist_ok=True)
            
            # Generate main board DTS for Zephyr
            board_dts = os.path.join(dts_dir, f"{board_name}.dts")
            
            try:
                with open(json_src, encoding="utf-8") as json_file:
                    soc_json = json.load(json_file)
                
                # Ensure CPU ISA is set
                if "cpu" not in soc_json:
                    soc_json["cpu"] = {}
                soc_json["cpu"]["isa"] = "rv32ima"
                
                # Generate Zephyr-compatible DTS
                dts_content = self._generate_zephyr_dts_content(soc_json, board_name)
                
                with open(board_dts, "w", encoding="utf-8") as dts_file:
                    dts_file.write(dts_content)
                
                print(f"✓ Generated Zephyr DTS: {board_dts}")
                
                # Also generate device tree overlay for existing Zephyr boards
                overlay_dts = os.path.join(dts_dir, f"{board_name}_overlay.dtso")
                overlay_content = self._generate_zephyr_overlay(soc_json, board_name)
                
                with open(overlay_dts, "w", encoding="utf-8") as overlay_file:
                    overlay_file.write(overlay_content)
                
                print(f"✓ Generated Zephyr overlay: {overlay_dts}")
                
            except Exception as e:
                print(f"⚠ Error generating Zephyr DTS: {e}")

        def _generate_zephyr_dts_content(self, soc_json, board_name):
            """Generate Zephyr DTS by patching a pre-defined template with real CSR addresses."""
            import re
            from pathlib import Path
            
            # Path to the pre-defined template DTS
            template_path = Path("boards/ditsolabs/tang_nano_20k/tang_nano_20k.dts")
            if not template_path.exists():
                print(f"⚠ Template DTS not found at {template_path}, falling back to minimal generation")
                return self._generate_minimal_dts(soc_json, board_name)
            
            print(f"📄 Using template DTS: {template_path}")
            template = template_path.read_text(encoding="utf-8")
            
            # Extract CSR base addresses from csr.json
            csr_bases = soc_json.get("csr_bases", {})
            clk_freq = soc_json.get("constants", {}).get("config_clock_frequency", 48000000)
            
            # Mapping of DTS node prefixes to CSR peripheral names
            # Format: "dts_node_prefix": "csr_name"
            node_to_csr = {
                "uart0": "uart",
                "serial": "uart",
                "timer0": "timer0",
                "leds": "zephyr_leds",
                "intc0": None,  # Interrupt controller - special handling
                "soc_ctrl0": "ctrl",
                "mmc0": None,  # MMC not in current build
            }
            
            patched = template
            
            # Patch each peripheral's addresses
            for node_prefix, csr_name in node_to_csr.items():
                if csr_name and csr_name in csr_bases:
                    new_addr = csr_bases[csr_name]
                    
                    # Pattern 1: Patch unit-address in node definition
                    # e.g., "uart0: serial@f0001000" -> "uart0: serial@e0001800"
                    patched = re.sub(
                        rf'({node_prefix}:\s+\w+@)[0-9a-fA-F]+',
                        rf'\g<1>{new_addr:x}',
                        patched
                    )
                    
                    # Pattern 2: Patch first reg address in multi-reg nodes
                    # This is tricky for nodes with multiple reg entries
                    # For UART: reg = <0xf0001000 0x04 0xf0001004 0x04 ...>
                    # We need to offset each subsequent register
                    
            # Special handling for UART (has 8 registers, each 4 bytes apart)
            if "uart" in csr_bases:
                uart_base = csr_bases["uart"]
                # Build the new reg array for UART (8 registers)
                uart_regs = []
                for i in range(8):
                    uart_regs.append(f"0x{uart_base + i*4:08x} 0x00000004")
                uart_reg_str = "reg = <" + "   /* rxtx */\n\t\t\t       ".join(uart_regs[:1])
                # Actually, let's just patch the base address and keep offsets relative
                # Find the uart block and patch its first address
                patched = re.sub(
                    r'(serial@)[0-9a-fA-F]+',
                    rf'\g<1>{uart_base:x}',
                    patched
                )
                # Patch reg values - replace old base with new base
                old_uart_base = 0xf0001000  # From template
                patched = patched.replace(f"0x{old_uart_base:08x}", f"0x{uart_base:08x}")
                patched = patched.replace(f"0x{old_uart_base+0x04:08x}", f"0x{uart_base+0x04:08x}")
                patched = patched.replace(f"0x{old_uart_base+0x08:08x}", f"0x{uart_base+0x08:08x}")
                patched = patched.replace(f"0x{old_uart_base+0x0c:08x}", f"0x{uart_base+0x0c:08x}")
                patched = patched.replace(f"0x{old_uart_base+0x10:08x}", f"0x{uart_base+0x10:08x}")
                patched = patched.replace(f"0x{old_uart_base+0x14:08x}", f"0x{uart_base+0x14:08x}")
                patched = patched.replace(f"0x{old_uart_base+0x18:08x}", f"0x{uart_base+0x18:08x}")
                patched = patched.replace(f"0x{old_uart_base+0x1c:08x}", f"0x{uart_base+0x1c:08x}")
            
            # Timer0 patching - detailed registers
            if "timer0" in csr_bases:
                timer_base = csr_bases["timer0"]
                old_timer_base = 0xe0000800  # From template
                # Patch unit-address
                patched = re.sub(
                    r'(timer0:\s+timer@)[0-9a-fA-F]+',
                    rf'\g<1>{timer_base:x}',
                    patched
                )
                # Patch each register address (offsets 0x00 to 0x1c for load..ev_enable)
                for offset in [0x00, 0x04, 0x08, 0x0c, 0x10, 0x14, 0x18, 0x1c]:
                    old_addr = old_timer_base + offset
                    new_addr = timer_base + offset
                    patched = patched.replace(f"0x{old_addr:08x}", f"0x{new_addr:08x}")
                
                # Also patch uptime registers (uptime0 CSR)
                if "uptime0" in csr_bases:
                    uptime_base = csr_bases["uptime0"]
                    old_uptime_base = 0xe0000000  # Template default
                    patched = patched.replace(f"0x{old_uptime_base:08x}", f"0x{uptime_base:08x}")
                    patched = patched.replace(f"0x{old_uptime_base+0x04:08x}", f"0x{uptime_base+0x04:08x}")
            
            # LEDs GPIO patching
            if "zephyr_leds" in csr_bases:
                leds_base = csr_bases["zephyr_leds"]
                old_leds_base = 0xf0002800  # From template
                patched = re.sub(
                    r'(leds:\s+gpio@)[0-9a-fA-F]+',
                    rf'\g<1>{leds_base:x}',
                    patched
                )
                patched = patched.replace(f"0x{old_leds_base:08x}", f"0x{leds_base:08x}")
            
            # SOC Controller patching
            if "ctrl" in csr_bases:
                ctrl_base = csr_bases["ctrl"]
                old_ctrl_base = 0xf0000800  # From template
                patched = re.sub(
                    r'(soc_ctrl0:\s+soc_controller@)[0-9a-fA-F]+',
                    rf'\g<1>{ctrl_base:x}',
                    patched
                )
                patched = patched.replace(f"0x{old_ctrl_base:08x}", f"0x{ctrl_base:08x}")
            
            # Update clock frequency if different
            patched = re.sub(
                r'clock-frequency = <\d+>',
                f'clock-frequency = <{clk_freq}>',
                patched
            )
            patched = re.sub(
                r'timebase-frequency = <\d+>',
                f'timebase-frequency = <{clk_freq}>',
                patched
            )
            
            # Update model name
            patched = patched.replace(
                'model = "Tang Nano 20K LiteX SoC with VexRiscV"',
                f'model = "Sipeed Tang Nano 20K - Zephyr SoC"'
            )
            
            # Update compatible string
            patched = patched.replace(
                'compatible = "litex,tang_nano_20k"',
                'compatible = "litex,sipeed_tang_nano_20k"'
            )
            
            print(f"✓ Patched DTS with {len(csr_bases)} peripheral addresses from csr.json")
            return patched
        
        def _generate_minimal_dts(self, soc_json, board_name):
            """Fallback: Generate minimal DTS if template is not available."""
            csr_base = soc_json.get("csr_base", 0xe0000000)
            clk_freq = soc_json.get("constants", {}).get("config_clock_frequency", 48000000)
            
            return f"""
/dts-v1/;

#include <dt-bindings/gpio/gpio.h>

/ {{
    #address-cells = <1>;
    #size-cells = <1>;
    compatible = "litex,vexriscv";
    model = "Sipeed Tang Nano 20K - Zephyr SoC (Minimal)";

    chosen {{
        zephyr,sram = &ram0;
        zephyr,console = &uart0;
    }};

    cpus {{
        #address-cells = <1>;
        #size-cells = <0>;
        cpu@0 {{
            device_type = "cpu";
            compatible = "riscv";
            riscv,isa = "rv32ima";
            reg = <0>;
            clock-frequency = <{clk_freq}>;
        }};
    }};

    ram0: memory@40000000 {{
        device_type = "memory";
        reg = <0x40000000 0x00800000>;
    }};

    soc {{
        #address-cells = <1>;
        #size-cells = <1>;
        compatible = "simple-bus";
        ranges;

        uart0: serial@0x{csr_base + 0x1800:08x} {{
            compatible = "litex,uart";
            reg = <0x{csr_base + 0x1800:08x} 0x100>;
            status = "okay";
        }};
    }};
}};
"""

        def _generate_zephyr_overlay(self, soc_json, board_name):
            """Generate Zephyr device tree overlay."""
            return f"""
/dts-v1/;
/plugin/;

/ {{
    compatible = "litex,vexriscv";
}};

&{{/chosen}} {{
    zephyr,console = &uart0;
    zephyr,shell-uart = &uart0;
}};
"""

        def generate_zephyr_config(self, board_name):
            """Generate Zephyr board configuration files."""
            build_dir = os.path.join("build", board_name)
            zephyr_dir = os.path.join(build_dir, "zephyr")
            os.makedirs(zephyr_dir, exist_ok=True)
            
            # Generate board.cmake
            cmake_content = f"""
# SPDX-License-Identifier: Apache-2.0

board_runner_args(openocd "--config=interface/ftdi/sipeed-jtag.cfg")
board_runner_args(openocd "--config=board/sipeed_tang_nano_20k.cfg")

include(${{ZEPHYR_BASE}}/boards/common/openocd.board.cmake)
"""
            
            with open(os.path.join(zephyr_dir, "board.cmake"), "w") as f:
                f.write(cmake_content)
            
            # Generate Kconfig.<board_name> - augments the auto-generated board symbol
            kconfig_content = f"""# SPDX-License-Identifier: Apache-2.0

config BOARD_{board_name.upper()}
    select SOC_LITEX_VEXRISCV
"""
            
            # Zephyr 4.x uses Kconfig.<board_name> format
            with open(os.path.join(zephyr_dir, f"Kconfig.{board_name}"), "w") as f:
                f.write(kconfig_content)

            # Generate Kconfig.defconfig
            kconfig_defconfig_content = f"""
# SPDX-License-Identifier: Apache-2.0

if BOARD_{board_name.upper()}

config BOARD
    default "{board_name}"

endif # BOARD_{board_name.upper()}
"""
            with open(os.path.join(zephyr_dir, "Kconfig.defconfig"), "w") as f:
                f.write(kconfig_defconfig_content)
            
            print(f"✓ Generated Zephyr configuration files in {zephyr_dir}")

        def generate_doc(self, board_name):
            """Generate SoC documentation using Sphinx."""
            try:
                from litex.soc.doc import generate_docs
                doc_dir = os.path.join("build", board_name, "doc")
                generate_docs(self, doc_dir)
                os.system(f"sphinx-build -M html {doc_dir}/ {doc_dir}/_build")
                print(f"✓ Generated documentation in {doc_dir}")
            except Exception as e:
                print(f"⚠ Warning: Could not generate documentation: {e}")

    return _SoCZephyr(**kwargs)
