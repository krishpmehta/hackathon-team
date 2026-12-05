# Raspberry Pi 5 eye displays

The robot uses two Joy-IT RB-TFT1.8 displays. Each is a 1.8-inch, 128 × 160 TFT with an ST7735R controller and 3.3 V power and logic. The left eye uses SPI0 and the right eye uses SPI1. [Joy-IT specifications and manual](https://www.joy-it.net/en/products/RB-TFT1.8)

## Header orientation

The tables use **physical pin numbers** on the Pi’s 40-pin header. Pin 1 is at the end farthest from the USB ports, on the row nearer the middle of the board. Odd pins run along that inner row. Even pins run along the outer edge. [Raspberry Pi GPIO pinout](https://pinout.xyz/pinout/pin29_gpio5/)

## Left eye on SPI0

| Display pin | Pi physical pin | Pi function |
| --- | ---: | --- |
| VCC | 1 | 3.3 V |
| GND | 6 | GND |
| SCL | 23 | GPIO11 (SPI0 SCLK) |
| SDA | 19 | GPIO10 (SPI0 MOSI) |
| CS | 24 | GPIO8 (SPI0 CE0) |
| DC | 18 | GPIO24 |
| RES | 22 | GPIO25 |

The project wiring assigns **DC to GPIO24** and **RES to GPIO25**. The vendor’s single-display example assigns those two signals the other way around. Use the project assignments when configuring the display driver.

## Right eye on SPI1

| Display pin | Pi physical pin | Pi function |
| --- | ---: | --- |
| VCC | 17 | 3.3 V |
| GND | 9 | GND |
| SCL | 40 | GPIO21 (SPI1 SCLK) |
| SDA | 38 | GPIO20 (SPI1 MOSI) |
| CS | 12 | GPIO18 (SPI1 CE0) |
| DC | 16 | GPIO23 |
| RES | 13 | GPIO27 |

On both displays, use the TFT **CS pin next to RES**. Leave the four separate SD-card pins (**CS**, **MOSI**, **SCLK**, and **MISO**) unconnected.

The animation software, calibration and event protocol are in [eyes/README.md](../eyes/README.md).

## Demo in under a minute

| Moment | What the robot does |
| --- | --- |
| Greets you | When you walk up, it perks up, looks at you, and waves. |
| Follows you | As you move around, its head keeps you in view. |
| Gets angry at your phone | When you pick up your phone, it shakes its head, crosses its arms, leans back, and shows an angry face. |
| Enjoys a pat | When you tap it, it nods, wiggles, and shows a happy face. |

Neck tracking is the core of the demo. If time runs short, prioritize a working neck and the animated face.
