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
            """Generate Zephyr-specific device tree content."""
            csr_base = soc_json.get("csr_base", 0xe0000000)
            clk_freq = soc_json.get("constants", {}).get("config_clock_frequency", 48000000)
            
            return f"""
/dts-v1/;

#include <dt-bindings/gpio/gpio.h>

/ {{
    #address-cells = <1>;
    #size-cells = <1>;
    compatible = "litex,vexriscv";
    model = "Sipeed Tang Nano 20K - Zephyr SoC";

    chosen {{
        zephyr,sram = &ram0;
        zephyr,console = &uart0;
        zephyr,shell-uart = &uart0;
    }};

    cpus {{
        #address-cells = <1>;
        #size-cells = <0>;
        timebase-frequency = <{clk_freq}>;

        cpu@0 {{
            device_type = "cpu";
            compatible = "riscv";
            riscv,isa = "rv32ima";
            reg = <0>;
            clock-frequency = <{clk_freq}>;
            status = "okay";
            
            interrupt-controller {{
                #interrupt-cells = <1>;
                interrupt-controller;
                compatible = "riscv,cpu-intc";
            }};
        }};
    }};

    memory@40000000 {{
        device_type = "memory";
        reg = <0x40000000 0x10000000>;
    }};

    ram0: memory@10000000 {{
        device_type = "memory";
        compatible = "mmio-sram";
        reg = <0x10000000 0x2000>;
    }};

    soc {{
        #address-cells = <1>;
        #size-cells = <1>;
        compatible = "simple-bus";
        ranges;

        uart0: serial@{csr_base + 0x1800:08x} {{
            compatible = "litex,uart";
            reg = <{csr_base + 0x1800:08x} 0x18>;
            status = "okay";
        }};

        timer0: timer@{csr_base + 0x2800:08x} {{
            compatible = "litex,timer";
            reg = <{csr_base + 0x2800:08x} 0x40>;
            status = "okay";
        }};

        zephyr_leds: gpio@{csr_base + 0x3000:08x} {{
            compatible = "litex,gpio";
            reg = <{csr_base + 0x3000:08x} 0x4>;
            gpio-controller;
            #gpio-cells = <2>;
            ngpios = <6>;
            status = "okay";
        }};

        zephyr_buttons: gpio@{csr_base + 0x3800:08x} {{
            compatible = "litex,gpio";
            reg = <{csr_base + 0x3800:08x} 0x4>;
            gpio-controller;
            #gpio-cells = <2>;
            ngpios = <2>;
            status = "okay";
        }};
    }};

    leds {{
        compatible = "gpio-leds";
        led0: led_0 {{
            gpios = <&zephyr_leds 0 GPIO_ACTIVE_LOW>;
            label = "LED0";
        }};
        led1: led_1 {{
            gpios = <&zephyr_leds 1 GPIO_ACTIVE_LOW>;
            label = "LED1";
        }};
        led2: led_2 {{
            gpios = <&zephyr_leds 2 GPIO_ACTIVE_LOW>;
            label = "LED2";
        }};
        led3: led_3 {{
            gpios = <&zephyr_leds 3 GPIO_ACTIVE_LOW>;
            label = "LED3";
        }};
        led4: led_4 {{
            gpios = <&zephyr_leds 4 GPIO_ACTIVE_LOW>;
            label = "LED4";
        }};
        led5: led_5 {{
            gpios = <&zephyr_leds 5 GPIO_ACTIVE_LOW>;
            label = "LED5";
        }};
    }};

    buttons {{
        compatible = "gpio-keys";
        button0: button_0 {{
            gpios = <&zephyr_buttons 0 GPIO_ACTIVE_LOW>;
            label = "User Button 0";
        }};
        button1: button_1 {{
            gpios = <&zephyr_buttons 1 GPIO_ACTIVE_LOW>;
            label = "User Button 1";
        }};
    }};

    aliases {{
        led0 = &led0;
        led1 = &led1;
        led2 = &led2;
        led3 = &led3;
        led4 = &led4;
        led5 = &led5;
        sw0 = &button0;
        sw1 = &button1;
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
            
            # Generate Kconfig.board
            kconfig_content = f"""
# SPDX-License-Identifier: Apache-2.0

config BOARD_{board_name.upper()}
    bool "{board_name.replace('_', ' ').title()}"
    depends on SOC_RISCV32_LITEX_VEXRISCV
    select BOARD_HAS_GPIO
    select BOARD_HAS_UART
    select BOARD_HAS_TIMER
"""
            
            with open(os.path.join(zephyr_dir, "Kconfig.board"), "w") as f:
                f.write(kconfig_content)
            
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
