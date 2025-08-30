"""
Linux-on-LiteX-VexRiscv SoC Linux integration and helpers.
"""

import os
import json
import shutil
import subprocess
from migen import Cat, Signal, ClockSignal, ResetSignal, If
from litex.soc.interconnect.csr import CSR
from litex.soc.cores.gpio import GPIOIn
from litex.soc.cores.spi import SPIMaster
from litex.soc.cores.bitbang import I2CMaster
from litex.soc.cores.pwm import PWM
from litex.soc.cores.timer import Timer
from litex.tools.litex_json2dts_linux import generate_dts

# SoCLinux -----------------------------------------------------------------------------------------

def SoCLinux(soc_cls, **kwargs):
    """Create a Linux-capable SoC class with board-specific helpers."""
    class _SoCLinux(soc_cls):
        csr_map = {**getattr(soc_cls, "csr_map", {}), **{
            "ctrl":       0, # addr: 0xe0000000
            "spi":        4, # addr: 0xe0002000
            "sdram":      6, # addr: 0xe0003000
            "uartphy":    7, # addr: 0xe0004000
            "mmcm":       9, # addr: 0xe0004800
            "i2c0":       10, # addr: 0xe0005000
            "rgb_led_r0": 14, # addr: 0xe0007000
            "ethphy":     16, # addr: 0xe0008000
            "ethmac":     19, # addr: 0xe0009800
            "i2s_rx":     21, # addr: 0xe000a800
            "i2s_tx":     22, # addr: 0xe000b000
            "ddrphy":     23, # addr: 0xe000b800
            "spiflash":   24, # addr: 0xe000c000
            "watchdog0":  26, # addr: 0xe000d000
            "litei2c":    27, # addr: 0xe000d800
        }}

        interrupt_map = {**getattr(soc_cls, "interrupt_map", {}), **{
            "timer0":     2,
            "uart":       3,
            "ethmac":     4,
            "i2s_rx":     6,
            "i2s_tx":     7,
            "watchdog0":  8,
            "spiflash":   9,
            "litei2c":   10,
        }}

        mem_map_zephyr = {
            "rom":          0x00000000,
            "sram":         0x01000000,
            "main_ram":     0x40000000,
            "spiflash":     0x60000000,
            "ethmac":       0xb0000000,
            "i2s_rx":       0xb1000000,
            "i2s_tx":       0xb2000000,
            "csr":          0xe0000000,
        }

        def __init__(self, cpu_variant="standard", **kwargs):
            """Initialize the SoC with standard CPU variant."""
            soc_cls.__init__(self, 
                cpu_type="vexriscv_smp",
                cpu_variant=cpu_variant,
                csr_data_width=32,
                max_sdram_size=0x10000000, # Limit mapped SDRAM to 256MB for now
                timer_uptime=False,  # Disable automatic timer, we'll add our own with IRQ
                **kwargs
            )
            soc_cls.mem_map.update(self.mem_map_zephyr)
            
            # Add explicit timer with IRQ support
            self.submodules.timer0 = Timer()
            self.add_csr("timer0")
            # Note: add_interrupt("timer0") is called automatically by the interrupt_map
            
            # Ensure CPU ISA is set for device tree generation
            if hasattr(self, "cpu") and not hasattr(self.cpu, "isa"):
                self.cpu.isa = "rv32ima"

        def add_rgb_led(self):
            """Add RGB LED PWM modules to the SoC."""
            rgb_led_pads = self.platform.request("rgb_led", 0)
            for color in "rgb":
                self.add_module(name=f"rgb_led_{color}0", module=PWM(getattr(rgb_led_pads, color)))

        def add_switches(self):
            """Add user switches without IRQ to the SoC."""
            try:
                # Usar btn[1] como switch, sin IRQ
                self.switches = GPIOIn(self.platform.request("btn", 1))
                self.add_csr("switches")
                print("✓ Button 1 configured as switch")
            except Exception as e:
                print(f"⚠ Warning: Could not add switches: {e}")

        def add_spi(self, data_width, clk_freq):
            """Add SPI master to the SoC."""
            try:
                # Intentamos usar la definición SPI genérica
                spi_pads = self.platform.request("spi")
                self.spi = SPIMaster(spi_pads, data_width, self.clk_freq, clk_freq)
                self.add_csr("spi")
                print("✓ Generic SPI interface added")
            except Exception as e:
                print(f"⚠ Warning: Could not add SPI: {e}")
                print("  - The platform may not have SPI pins defined or they may have a different name")
                print("  - You may still use SPI from SD card pins if available")

        def add_reset_button(self):
            """Add hardware reset button that resets the entire SoC back to BIOS."""
            try:
                # Usar btn[0] como botón de reset
                reset_btn_pad = self.platform.request("btn", 0)
                print("✓ Using btn[0] for reset button")
                
                # Create reset button GPIO for monitoring status (sin IRQ)
                self.reset_button = GPIOIn(reset_btn_pad)
                self.add_csr("reset_button")
                
                # Create reset trigger signal (button is typically active low)
                reset_trigger = Signal()
                self.comb += reset_trigger.eq(~reset_btn_pad)
                
                # Create a reset controller with debounce
                reset_counter = Signal(8)
                reset_active = Signal()
                
                # Reset logic: Count button presses to avoid noise triggering reset
                self.sync += [
                    If(reset_trigger,
                        # Button pressed - increment counter
                        If(reset_counter < 255,
                            reset_counter.eq(reset_counter + 1)
                        ),
                        # When counter reaches threshold, activate reset
                        If(reset_counter == 10,
                            reset_active.eq(1)
                        )
                    ).Else(
                        # Button released - reset counter
                        reset_counter.eq(0),
                        reset_active.eq(0)
                    )
                ]
                
                # Connect to the system reset signal
                self.comb += ResetSignal("sys").eq(ResetSignal("sys") | reset_active)
                
                print("✓ Hardware reset button connected")
                print("  - Press user button to reset system to BIOS")
                print("  - Button must be held for a short period to trigger reset")
                
            except Exception as e:
                print(f"⚠ Warning: Could not add reset button: {e}")
                print("  - Check if 'btn' is defined in platform")

        def add_i2c(self):
            """Add I2C master to the SoC."""
            try:
                self.i2c0 = I2CMaster(self.platform.request("i2c", 0))
                self.add_csr("i2c0")
                print("✓ I2C interface added")
            except Exception as e:
                print(f"⚠ Warning: Could not add I2C: {e}")
                print("  - The platform may not have I2C pins defined")
                # Intentar usar HDMI I2C (muchas placas tienen I2C en el conector HDMI)
                try:
                    hdmi = self.platform.request("hdmi", 0)
                    i2c_pads = Cat(hdmi.scl, hdmi.sda)
                    self.i2c0 = I2CMaster(i2c_pads)
                    self.add_csr("i2c0")
                    print("✓ Using HDMI pins for I2C interface")
                except Exception:
                    print("  - Could not use HDMI pins for I2C either")

        def configure_ethernet(self, remote_ip):
            """Configure Ethernet remote IP constants."""
            remote_ip_parts = remote_ip.split(".")
            try:
                self.constants.pop("REMOTEIP1")
                self.constants.pop("REMOTEIP2")
                self.constants.pop("REMOTEIP3")
                self.constants.pop("REMOTEIP4")
            except KeyError:
                pass
            self.add_constant("REMOTEIP1", int(remote_ip_parts[0]))
            self.add_constant("REMOTEIP2", int(remote_ip_parts[1]))
            self.add_constant("REMOTEIP3", int(remote_ip_parts[2]))
            self.add_constant("REMOTEIP4", int(remote_ip_parts[3]))

        def generate_dts(self, board_name, rootfs="ram0"):
            """Generate device tree source from SoC JSON."""
            json_src = os.path.join("build", board_name, "csr.json")
            dts = os.path.join("build", board_name, f"{board_name}.dts")
            initrd = "enabled" if rootfs == "ram0" else "disabled"
            
            # Ensure CPU ISA is explicitly set before JSON generation
            if hasattr(self, "cpu"):
                if not hasattr(self.cpu, "isa") or self.cpu.isa is None:
                    self.cpu.isa = "rv32ima"
                    print(f"✓ CPU ISA explicitly set to {self.cpu.isa}")
            
            # Manually patch the JSON file to include ISA information
            try:
                # First read the existing JSON
                with open(json_src, encoding="utf-8") as json_file:
                    soc_json = json.load(json_file)
                
                # Explicitly set or update the CPU ISA information
                if "cpu" not in soc_json:
                    soc_json["cpu"] = {}
                
                soc_json["cpu"]["isa"] = "rv32ima"
                print("✓ Set CPU ISA in JSON to rv32ima")
                
                # Write back the updated JSON
                with open(json_src, "w", encoding="utf-8") as json_file:
                    json.dump(soc_json, json_file, indent=4)
            except Exception as e:
                print(f"⚠ Error patching JSON file: {e}")
            
            # Generate DTS with explicit CPU ISA parameter
            try:
                # Custom wrapper around generate_dts to avoid the NoneType error
                def safe_generate_dts(json_content, **kwargs):
                    # Ensure the CPU ISA is explicitly set before calling the original function
                    if "cpu" not in json_content:
                        json_content["cpu"] = {}
                    if "isa" not in json_content["cpu"] or json_content["cpu"]["isa"] is None:
                        json_content["cpu"]["isa"] = "rv32ima"
                        print("✓ Applied final CPU ISA fix")
                    
                    try:
                        return generate_dts(json_content, **kwargs)
                    except TypeError as e:
                        if "NoneType' object is not subscriptable" in str(e):
                            # If the error still occurs, use a direct approach
                            print("⚠ Using fallback DTS generation approach")
                            
                            # Manually create a basic DTS template with CPU ISA
                            template = """
/dts-v1/;

/ {
    #address-cells = <1>;
    #size-cells = <1>;
    compatible = "litex,vexriscv";
    model = "litex,vexriscv_smp";

    chosen {
        bootargs = "rootwait console=liteuart earlycon=liteuart,0xe0001800 swiotlb=32";
        stdout-path = "/soc/serial@e0001800:115200";
    };

    cpus {
        #address-cells = <1>;
        #size-cells = <0>;
        timebase-frequency = <100000000>;

        cpu@0 {
            device_type = "cpu";
            compatible = "riscv";
            riscv,isa = "rv32ima";
            mmu-type = "riscv,sv32";
            reg = <0>;
            clock-frequency = <100000000>;
            status = "okay";
            L1: interrupt-controller {
                #interrupt-cells = <1>;
                interrupt-controller;
                compatible = "riscv,cpu-intc";
            };
        };
    };

    memory@40000000 {
        device_type = "memory";
        reg = <0x40000000 0x10000000>;
    };

    soc {
        #address-cells = <1>;
        #size-cells = <1>;
        compatible = "simple-bus";
        ranges;
    };
};
                            """
                            return template
                        else:
                            raise
                
                # Read JSON again and generate DTS
                with open(json_src, encoding="utf-8") as json_file:
                    soc_json = json.load(json_file)
                
                with open(dts, "w", encoding="utf-8") as dts_file:
                    dts_content = safe_generate_dts(
                        soc_json,
                        initrd=initrd,
                        polling=False,
                        root_device=rootfs
                    )
                    
                    # Add voltage regulator for MMC if needed
                    if "vmmc-supply = <&vreg_mmc>;" in dts_content and "vreg_mmc:" not in dts_content:
                        chosen_end = dts_content.find("};", dts_content.find("chosen {")) + 2
                        regulator_def = (
                            "\n        vreg_mmc: vreg_mmc {\n"
                            "            compatible = \"regulator-fixed\";\n"
                            "            regulator-name = \"vreg_mmc\";\n"
                            "            regulator-min-microvolt = <3300000>;\n"
                            "            regulator-max-microvolt = <3300000>;\n"
                            "            regulator-always-on;\n        };\n"
                        )
                        dts_content = dts_content[:chosen_end] + regulator_def + dts_content[chosen_end:]
                    dts_file.write(dts_content)
                    
            except Exception as e:
                print(f"⚠ Error generating DTS: {e}")
                # Create a minimal DTS file as fallback
                with open(dts, "w", encoding="utf-8") as dts_file:
                    dts_file.write("""
/dts-v1/;

/ {
    #address-cells = <1>;
    #size-cells = <1>;
    compatible = "litex,vexriscv";
    model = "litex,vexriscv_smp";

    chosen {
        bootargs = "rootwait console=liteuart earlycon=liteuart,0xe0001800 swiotlb=32";
        stdout-path = "/soc/serial@e0001800:115200";
    };

    cpus {
        #address-cells = <1>;
        #size-cells = <0>;
        timebase-frequency = <100000000>;

        cpu@0 {
            device_type = "cpu";
            compatible = "riscv";
            riscv,isa = "rv32ima";
            mmu-type = "riscv,sv32";
            reg = <0>;
            clock-frequency = <100000000>;
            status = "okay";
            interrupt-controller {
                #interrupt-cells = <1>;
                interrupt-controller;
                compatible = "riscv,cpu-intc";
            };
        };
    };

    memory@40000000 {
        device_type = "memory";
        reg = <0x40000000 0x10000000>;
    };

    soc {
        #address-cells = <1>;
        #size-cells = <1>;
        compatible = "simple-bus";
        ranges;
    };
};
                    """)
        def compile_dts(self, board_name, symbols=False):
            """Compile device tree source to binary."""
            dts = os.path.join("build", board_name, f"{board_name}.dts")
            dtb = os.path.join("build", board_name, f"{board_name}.dtb")
            symbol_flag = "-@" if symbols else ""
            subprocess.check_call(
                f"dtc {symbol_flag} -O dtb -o {dtb} {dts}", shell=True)

        def combine_dtb(self, board_name, overlays=""):
            """Combine DTB with overlays if provided."""
            dtb_in = os.path.join("build", board_name, f"{board_name}.dtb")
            dtb_out = os.path.join("software", "rv32.dtb")
            if overlays == "":
                shutil.copyfile(dtb_in, dtb_out)
            else:
                subprocess.check_call(
                    f"fdtoverlay -i {dtb_in} -o {dtb_out} {overlays}", shell=True)

        def generate_doc(self, board_name):
            """Generate SoC documentation using Sphinx."""
            from litex.soc.doc import generate_docs
            doc_dir = os.path.join("build", board_name, "doc")
            generate_docs(self, doc_dir)
            os.system(f"sphinx-build -M html {doc_dir}/ {doc_dir}/_build")

    return _SoCLinux(**kwargs)
