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
        # Simplified CSR mapping for Zephyr (no reserved locations to avoid conflicts)
        csr_map = {}

        # Minimal interrupt mapping for Zephyr (only essential interrupts)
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
        # CSR mapping optimized for Zephyr
        csr_map = {**getattr(soc_cls, "csr_map", {}), **{
            "ctrl":         0,  # addr: 0xe0000000
            "spi":          4,  # addr: 0xe0002000
            "sdram":        6,  # addr: 0xe0003000
            "uartphy":      7,  # addr: 0xe0003800
            "ddrphy":       8,  # addr: 0xe0004000
            "i2c0":        10,  # addr: 0xe0005000
            "gpio_leds":   11,  # addr: 0xe0005800
            "gpio_rgb":    12,  # addr: 0xe0006000
            "gpio_btns":   13,  # addr: 0xe0006800
            "pwm_rgb_r":   15,  # addr: 0xe0007800
            "pwm_rgb_g":   16,  # addr: 0xe0008000
            "pwm_rgb_b":   17,  # addr: 0xe0008800
            "spiflash":    20,  # addr: 0xe000a000
        }}

        # Interrupt mapping for Zephyr (only essential interrupts)
        interrupt_map = {**getattr(soc_cls, "interrupt_map", {}), **{
            "timer0":       1,
            "uart":         2,
            "spiflash":     8,
        }}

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
            # Clean up conflicting arguments
            kwargs.pop("timer_uptime", None)
            kwargs.pop("csr_data_width", None)
            kwargs.pop("max_sdram_size", None)
            kwargs.pop("cpu_type", None)
            kwargs.pop("cpu_variant", None)
            
            # Initialize with Zephyr-compatible settings
            soc_cls.__init__(self, 
                timer_uptime=True,          # Use built-in timer for Zephyr
                **kwargs
            )
            
            # Apply Zephyr memory map
            if hasattr(soc_cls, 'mem_map'):
                soc_cls.mem_map.update(self.mem_map_zephyr)
            
            # Initialize peripheral attributes
            self.gpio_leds = None
            self.gpio_rgb = None
            self.gpio_btns = None
            self.pwm_rgb_r = None
            self.pwm_rgb_g = None
            self.pwm_rgb_b = None
            self.spi = None
            self.i2c0 = None
            
            # Ensure CPU ISA is set for device tree generation
            if hasattr(self, "cpu") and not hasattr(self.cpu, "isa"):
                self.cpu.isa = "rv32ima"

        def add_leds(self):
            """Add standard LEDs as GPIO outputs for Zephyr control."""
            try:
                # Get all available LEDs from platform
                led_pads = []
                for i in range(6):  # Tang Nano 20K has 6 LEDs
                    try:
                        led_pads.append(self.platform.request("led_n", i))
                    except:
                        break
                
                if led_pads:
                    # Create GPIO output for all LEDs
                    self.gpio_leds = GPIOOut(Cat(*led_pads))
                    self.add_csr("gpio_leds")
                    print(f"✓ Added {len(led_pads)} standard LEDs for Zephyr control")
                else:
                    print("⚠ No standard LEDs found on platform")
                    
            except Exception as e:
                print(f"⚠ Warning: Could not add standard LEDs: {e}")

        def add_rgb_led(self):
            """Add RGB LED with PWM control for Zephyr."""
            try:
                rgb_led_pad = self.platform.request("rgb_led", 0)
                
                # Add RGB LED PWM channels for color mixing
                self.pwm_rgb_r = PWM(rgb_led_pad.r)
                self.pwm_rgb_g = PWM(rgb_led_pad.g)
                self.pwm_rgb_b = PWM(rgb_led_pad.b)
                
                self.add_csr("pwm_rgb_r")
                self.add_csr("pwm_rgb_g") 
                self.add_csr("pwm_rgb_b")
                
                print("✓ Added RGB LED with PWM control for Zephyr")
                
            except Exception as e:
                print(f"⚠ Warning: Could not add RGB LED: {e}")

        def add_buttons(self):
            """Add buttons as GPIO inputs for Zephyr (without IRQ to avoid EventManager issues)."""
            try:
                # Get button pads
                btn_pads = []
                for i in range(2):  # Tang Nano 20K has 2 buttons
                    try:
                        btn_pads.append(self.platform.request("btn", i))
                    except:
                        break
                
                if btn_pads:
                    # Create GPIO input WITHOUT IRQ support to avoid EventManager issues
                    self.gpio_btns = GPIOIn(Cat(*btn_pads))
                    self.add_csr("gpio_btns")
                    print(f"✓ Added {len(btn_pads)} buttons as GPIO inputs for Zephyr")
                else:
                    print("⚠ No buttons found on platform")
                    
            except Exception as e:
                print(f"⚠ Warning: Could not add buttons: {e}")

        def add_reset_button(self):
            """Add hardware reset button functionality."""
            try:
                # Use button 0 as reset button (separate from GPIO buttons)
                reset_btn_pad = self.platform.request("btn", 0)
                
                # Create reset trigger signal (active low button)
                reset_trigger = Signal()
                self.comb += reset_trigger.eq(~reset_btn_pad)
                
                # Debounce counter for clean reset
                reset_counter = Signal(16)
                reset_active = Signal()
                
                # Reset logic: require button held for ~1ms at 50MHz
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
                
                print("✓ Hardware reset button added (btn[0])")
                
            except Exception as e:
                print(f"⚠ Warning: Could not add reset button: {e}")

        def add_spi(self, data_width=8, clk_freq=1_000_000):
            """Add SPI master for Zephyr peripheral access (without IRQ to avoid EventManager issues)."""
            try:
                # Try to use dedicated SPI pins
                spi_pads = self.platform.request("spi")
                self.spi = SPIMaster(spi_pads, data_width, self.clk_freq, clk_freq)
                self.add_csr("spi")
                # Remove IRQ support to avoid EventManager issues
                # self.irq.add("spi")
                print(f"✓ SPI master added ({data_width}-bit, {clk_freq}Hz, no IRQ)")
                
            except Exception as e:
                print(f"⚠ Warning: Could not add SPI: {e}")

        def add_i2c(self):
            """Add I2C master for Zephyr peripheral access (without IRQ to avoid EventManager issues)."""
            try:
                # Try dedicated I2C pins first
                try:
                    i2c_pads = self.platform.request("i2c", 0)
                    self.i2c0 = I2CMaster(i2c_pads)
                except:
                    # Try HDMI I2C pins as fallback
                    hdmi_pads = self.platform.request("hdmi")
                    from migen import Record
                    i2c_record = Record([("sda", 1), ("scl", 1)])
                    self.comb += [
                        i2c_record.sda.eq(hdmi_pads.sda),
                        i2c_record.scl.eq(hdmi_pads.scl),
                    ]
                    self.i2c0 = I2CMaster(i2c_record)
                
                self.add_csr("i2c0")
                # Remove IRQ support to avoid EventManager issues
                # self.irq.add("i2c0")
                print("✓ I2C master added for Zephyr (no IRQ)")
                
            except Exception as e:
                print(f"⚠ Warning: Could not add I2C: {e}")

        def configure_zephyr_peripherals(self, enable_ethernet=False):
            """Configure peripherals for Zephyr compatibility."""
            if enable_ethernet and hasattr(self, 'ethphy'):
                # Configure Ethernet for Zephyr networking stack
                self.add_constant("ZEPHYR_ETHERNET", 1)
                print("✓ Ethernet configured for Zephyr")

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
            clk_freq = soc_json.get("constants", {}).get("config_clock_frequency", 50000000)
            
            return f"""
/dts-v1/;

#include <dt-bindings/gpio/gpio.h>
#include <dt-bindings/interrupt-controller/irq.h>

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

    ram0: memory@01000000 {{
        device_type = "memory";
        compatible = "mmio-sram";
        reg = <0x01000000 0x1000000>;
    }};

    soc {{
        #address-cells = <1>;
        #size-cells = <1>;
        compatible = "simple-bus";
        ranges;

        uart0: serial@{csr_base + 0x1800:08x} {{
            compatible = "litex,uart";
            reg = <{csr_base + 0x1800:08x} 0x18>;
            interrupts = <2>;
            status = "okay";
        }};

        timer0: timer@{csr_base + 0x2800:08x} {{
            compatible = "litex,timer";
            reg = <{csr_base + 0x2800:08x} 0x40>;
            interrupts = <1>;
            status = "okay";
        }};

        gpio_leds: gpio@{csr_base + 0x5800:08x} {{
            compatible = "litex,gpio";
            reg = <{csr_base + 0x5800:08x} 0x4>;
            gpio-controller;
            #gpio-cells = <2>;
            ngpios = <6>;
            status = "okay";
        }};

        gpio_btns: gpio@{csr_base + 0x6800:08x} {{
            compatible = "litex,gpio";
            reg = <{csr_base + 0x6800:08x} 0x4>;
            gpio-controller;
            #gpio-cells = <2>;
            ngpios = <2>;
            status = "okay";
        }};

        pwm_rgb_r: pwm@{csr_base + 0x7800:08x} {{
            compatible = "litex,pwm";
            reg = <{csr_base + 0x7800:08x} 0x20>;
            #pwm-cells = <3>;
            status = "okay";
        }};

        pwm_rgb_g: pwm@{csr_base + 0x8000:08x} {{
            compatible = "litex,pwm";
            reg = <{csr_base + 0x8000:08x} 0x20>;
            #pwm-cells = <3>;
            status = "okay";
        }};

        pwm_rgb_b: pwm@{csr_base + 0x8800:08x} {{
            compatible = "litex,pwm";
            reg = <{csr_base + 0x8800:08x} 0x20>;
            #pwm-cells = <3>;
            status = "okay";
        }};

        spi0: spi@{csr_base + 0x2000:08x} {{
            compatible = "litex,spi";
            reg = <{csr_base + 0x2000:08x} 0x20>;
            #address-cells = <1>;
            #size-cells = <0>;
            status = "okay";
        }};

        i2c0: i2c@{csr_base + 0x5000:08x} {{
            compatible = "litex,i2c";
            reg = <{csr_base + 0x5000:08x} 0x20>;
            #address-cells = <1>;
            #size-cells = <0>;
            clock-frequency = <100000>;
            status = "okay";
        }};
    }};

    leds {{
        compatible = "gpio-leds";
        led0: led_0 {{
            gpios = <&gpio_leds 0 GPIO_ACTIVE_LOW>;
            label = "LED0";
        }};
        led1: led_1 {{
            gpios = <&gpio_leds 1 GPIO_ACTIVE_LOW>;
            label = "LED1";
        }};
        led2: led_2 {{
            gpios = <&gpio_leds 2 GPIO_ACTIVE_LOW>;
            label = "LED2";
        }};
        led3: led_3 {{
            gpios = <&gpio_leds 3 GPIO_ACTIVE_LOW>;
            label = "LED3";
        }};
        led4: led_4 {{
            gpios = <&gpio_leds 4 GPIO_ACTIVE_LOW>;
            label = "LED4";
        }};
        led5: led_5 {{
            gpios = <&gpio_leds 5 GPIO_ACTIVE_LOW>;
            label = "LED5";
        }};
    }};

    rgb_led {{
        compatible = "pwm-leds";
        red_pwm_led: red_pwm_led {{
            pwms = <&pwm_rgb_r 0 20000 0>;
            label = "Red PWM LED";
        }};
        green_pwm_led: green_pwm_led {{
            pwms = <&pwm_rgb_g 0 20000 0>;
            label = "Green PWM LED";
        }};
        blue_pwm_led: blue_pwm_led {{
            pwms = <&pwm_rgb_b 0 20000 0>;
            label = "Blue PWM LED";
        }};
    }};

    buttons {{
        compatible = "gpio-keys";
        button0: button_0 {{
            gpios = <&gpio_btns 0 GPIO_ACTIVE_LOW>;
            label = "User Button 0";
        }};
        button1: button_1 {{
            gpios = <&gpio_btns 1 GPIO_ACTIVE_LOW>;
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
        red-pwm-led = &red_pwm_led;
        green-pwm-led = &green_pwm_led;
        blue-pwm-led = &blue_pwm_led;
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
    select BOARD_HAS_SPI
    select BOARD_HAS_I2C
    select BOARD_HAS_PWM
"""
            
            with open(os.path.join(zephyr_dir, "Kconfig.board"), "w") as f:
                f.write(kconfig_content)
            
            print(f"✓ Generated Zephyr configuration files in {zephyr_dir}")

        def generate_doc(self, board_name):
            """Generate SoC documentation using Sphinx."""
            from litex.soc.doc import generate_docs
            doc_dir = os.path.join("build", board_name, "doc")
            generate_docs(self, doc_dir)
            os.system(f"sphinx-build -M html {doc_dir}/ {doc_dir}/_build")

    return _SoCZephyr(**kwargs)
