# Zephyr on Tang Nano 20K

This project provides a Zephyr RTOS-compatible SoC built with LiteX for the Sipeed Tang Nano 20K FPGA development board.

## Features

### Hardware Support
- **FPGA**: Gowin GW2AR-LV18QN88C8/I7 on Sipeed Tang Nano 20K
- **CPU**: VexRiscv RISC-V 32-bit processor with Zephyr optimizations
- **Memory**: 256MB DDR3 SDRAM + 32KB SRAM
- **Storage**: SPI Flash support for bitstream and application storage

### Peripherals for Zephyr
- **GPIO**: 6 standard LEDs with GPIO control
- **PWM**: RGB LED with 3-channel PWM for color mixing
- **Buttons**: 2 user buttons with interrupt support
- **UART**: Console and shell interface (115200 baud)
- **SPI**: Master interface for sensor communication
- **I2C**: Master interface for device communication
- **Timer**: High-resolution timer for Zephyr scheduling
- **SD Card**: File system support via SPI interface

### Zephyr Integration
- Device tree support for all peripherals
- Interrupt-driven GPIO for buttons
- PWM subsystem for LED control
- Console and shell over UART
- Timer driver for kernel scheduling
- SPI and I2C device drivers

## Quick Start

### Prerequisites
- Python 3.8+ with LiteX framework installed
- Gowin EDA tools for synthesis and place & route
- OpenOCD for programming (optional)
- Zephyr RTOS SDK

### Building the Bitstream

1. Clone this repository:
```bash
git clone https://github.com/DitsoLabs/zephyr-vexriscv.git
cd zephyr-vexriscv
```

2. Install dependencies:
```bash
pip install -r requirements.txt
```

3. Build the SoC bitstream:
```bash
python3 bitstream_generator.py --toolchain gowin --build
```

4. Load to FPGA SRAM (temporary):
```bash
python3 bitstream_generator.py --toolchain gowin --build --load
```

5. Flash to FPGA Flash (permanent):
```bash
python3 bitstream_generator.py --toolchain gowin --build --flash
```

### Building Zephyr Applications

1. Set up Zephyr development environment:
```bash
west init zephyr-workspace
cd zephyr-workspace
west update
```

2. Copy the generated device tree files:
```bash
cp build/sipeed_tang_nano_20k/zephyr/*.dts* $ZEPHYR_BASE/boards/riscv/sipeed_tang_nano_20k/
```

3. Build a Zephyr application:
```bash
west build -b sipeed_tang_nano_20k samples/basic/blinky
```

## Peripheral Usage in Zephyr

### GPIO LEDs
```c
#include <zephyr/drivers/gpio.h>

#define LED0_NODE DT_ALIAS(led0)
static const struct gpio_dt_spec led = GPIO_DT_SPEC_GET(LED0_NODE, gpios);

// Initialize
gpio_pin_configure_dt(&led, GPIO_OUTPUT_ACTIVE);

// Toggle LED
gpio_pin_toggle_dt(&led);
```

### PWM RGB LED
```c
#include <zephyr/drivers/pwm.h>

#define PWM_LED0_NODE DT_ALIAS(red_pwm_led)
static const struct pwm_dt_spec pwm_led = PWM_DT_SPEC_GET(PWM_LED0_NODE);

// Set red LED to 50% brightness
pwm_set_dt(&pwm_led, PWM_USEC(20), PWM_USEC(10));
```

### Button Interrupts
```c
#include <zephyr/drivers/gpio.h>

#define SW0_NODE DT_ALIAS(sw0)
static const struct gpio_dt_spec button = GPIO_DT_SPEC_GET_OR(SW0_NODE, gpios, {0});
static struct gpio_callback button_cb_data;

void button_pressed(const struct device *dev, struct gpio_callback *cb, uint32_t pins)
{
    printk("Button pressed at %u\n", k_cycle_get_32());
}

// Initialize
gpio_pin_configure_dt(&button, GPIO_INPUT);
gpio_pin_interrupt_configure_dt(&button, GPIO_INT_EDGE_TO_ACTIVE);
gpio_init_callback(&button_cb_data, button_pressed, BIT(button.pin));
gpio_add_callback(button.port, &button_cb_data);
```

### SPI Communication
```c
#include <zephyr/drivers/spi.h>

const struct device *spi_dev = DEVICE_DT_GET(DT_NODELABEL(spi0));
struct spi_config spi_cfg = {
    .frequency = 1000000,
    .operation = SPI_WORD_SET(8) | SPI_TRANSFER_MSB,
    .slave = 0,
};

uint8_t tx_data = 0x42;
uint8_t rx_data;
struct spi_buf tx_buf = {.buf = &tx_data, .len = 1};
struct spi_buf rx_buf = {.buf = &rx_data, .len = 1};
struct spi_buf_set tx_bufs = {.buffers = &tx_buf, .count = 1};
struct spi_buf_set rx_bufs = {.buffers = &rx_buf, .count = 1};

spi_transceive(spi_dev, &spi_cfg, &tx_bufs, &rx_bufs);
```

## Hardware Reset

The SoC includes a hardware reset button (btn[0]) that will reset the entire system back to the BIOS. This is useful for development and debugging.

## Performance

- **Clock Frequency**: 50 MHz system clock
- **Memory Bandwidth**: ~400 MB/s DDR3 access
- **IRQ Latency**: <10 cycles for GPIO interrupts
- **Timer Resolution**: 1/50MHz = 20ns

## Debugging

### Serial Console
Connect to UART pins:
- TX: Pin 69 (to host RX)
- RX: Pin 68 (to host TX)
- Baud: 115200, 8N1

### OpenOCD
```bash
openocd -f interface/ftdi/sipeed-jtag.cfg -f board/sipeed_tang_nano_20k.cfg
```

### GDB
```bash
riscv32-unknown-elf-gdb build/zephyr/zephyr.elf
(gdb) target remote localhost:3333
```

## File Structure

```
├── bitstream_generator.py    # Main build script for Zephyr SoC
├── misc/
│   ├── soc_zephyr.py        # Zephyr SoC class with peripherals
│   ├── boards.py            # Board definitions for Zephyr
│   ├── uptime64.py          # 64-bit uptime counter
│   └── targets/
│       └── sipeed_tang_nano_20k.py  # Tang Nano 20K platform
├── build/
│   └── sipeed_tang_nano_20k/
│       ├── gateware/        # Generated Verilog and bitstreams
│       ├── software/        # BIOS and firmware
│       └── zephyr/          # Zephyr device tree files
└── examples/                # Zephyr example applications
```

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Test with Zephyr applications
5. Submit a pull request

## License

This project is licensed under the BSD-2-Clause License. See LICENSE file for details.

## Acknowledgments

- LiteX framework by Enjoy-Digital
- VexRiscv CPU by SpinalHDL
- Zephyr RTOS project
- Sipeed for the Tang Nano 20K hardware
