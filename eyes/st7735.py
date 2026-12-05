"""Minimal ST7735R driver for the Joy-IT RB-TFT1.8 (128 x 160) on a Raspberry Pi 5."""
import json
import time
from pathlib import Path

from PIL import Image, ImageChops

CONFIG = Path(__file__).with_name("config.json")
NATIVE = (128, 160)
# MADCTL per rotation (Adafruit ST7735R convention). 0x08 selects BGR order.
MADCTL = {0: 0xC0, 90: 0xA0, 180: 0x00, 270: 0x60}

# Lookup tables that build big-endian RGB565 from 8-bit channels in C.
_R_HI = [v & 0xF8 for v in range(256)]
_G_HI = [v >> 5 for v in range(256)]
_G_LO = [(v << 3) & 0xE0 for v in range(256)]
_B_LO = [v >> 3 for v in range(256)]


def load_config(path=CONFIG):
    return json.loads(Path(path).read_text())


def size(cfg):
    """Logical canvas size for an eye's rotation."""
    w, h = NATIVE
    return (h, w) if cfg.get("rotation", 0) in (90, 270) else (w, h)


def rgb565(image):
    """RGB image -> big-endian RGB565 bytes."""
    r, g, b = image.convert("RGB").split()
    hi = ImageChops.add(r.point(_R_HI), g.point(_G_HI))
    lo = ImageChops.add(g.point(_G_LO), b.point(_B_LO))
    return Image.merge("LA", (hi, lo)).tobytes()


_chip = None


def _gpiochip():
    """Open the RP1 GPIO chip; its number differs between Pi 5 kernels."""
    global _chip
    if _chip is None:
        import lgpio
        for n in (0, 4, 1, 2, 3, 5):
            try:
                h = lgpio.gpiochip_open(n)
            except lgpio.error:
                continue
            if "rp1" in lgpio.gpio_get_chip_info(h)[3]:
                _chip = h
                break
            lgpio.gpiochip_close(h)
        else:
            raise RuntimeError("No RP1 GPIO chip found (is this a Raspberry Pi 5?)")
    return _chip


class Display:
    def __init__(self, cfg):
        import lgpio
        import spidev
        self.cfg = cfg
        self.lgpio = lgpio
        self.width, self.height = size(cfg)
        ox, oy = cfg.get("offset", [0, 0])
        self.offset = (oy, ox) if cfg.get("rotation", 0) in (90, 270) else (ox, oy)
        self.chip = _gpiochip()
        for pin in (cfg["dc"], cfg["rst"]):
            lgpio.gpio_claim_output(self.chip, pin, 1)
        self.spi = spidev.SpiDev()
        try:
            self.spi.open(cfg["bus"], cfg.get("device", 0))
        except FileNotFoundError:
            raise RuntimeError(f"/dev/spidev{cfg['bus']}.{cfg.get('device', 0)} missing: enable SPI "
                               "(see eyes/README.md)") from None
        self.spi.mode = 0
        self.spi.max_speed_hz = cfg.get("spi_hz", 24_000_000)
        self.reset()

    def command(self, cmd, data=b""):
        self.lgpio.gpio_write(self.chip, self.cfg["dc"], 0)
        self.spi.writebytes([cmd])
        if data:
            self.lgpio.gpio_write(self.chip, self.cfg["dc"], 1)
            self.spi.writebytes2(bytes(data))

    def reset(self):
        rst = self.cfg["rst"]
        for level, pause in ((1, .01), (0, .02), (1, .15)):
            self.lgpio.gpio_write(self.chip, rst, level)
            time.sleep(pause)
        c = self.command
        c(0x01); time.sleep(.15)                       # SWRESET
        c(0x11); time.sleep(.5)                        # SLPOUT
        c(0xB1, b"\x01\x2C\x2D")                       # frame rate (normal)
        c(0xB2, b"\x01\x2C\x2D")
        c(0xB3, b"\x01\x2C\x2D\x01\x2C\x2D")
        c(0xB4, b"\x07")                               # no inversion of dot clock
        c(0xC0, b"\xA2\x02\x84")                       # power control
        c(0xC1, b"\xC5")
        c(0xC2, b"\x0A\x00")
        c(0xC3, b"\x8A\x2A")
        c(0xC4, b"\x8A\xEE")
        c(0xC5, b"\x0E")
        c(0x21 if self.cfg.get("invert") else 0x20)    # INVON / INVOFF
        madctl = MADCTL[self.cfg.get("rotation", 0)] | (0x08 if self.cfg.get("bgr") else 0)
        c(0x36, bytes([madctl]))
        c(0x3A, b"\x05")                               # 16-bit colour
        c(0xE0, bytes.fromhex("021c07123732292d29252b3900010310"))
        c(0xE1, bytes.fromhex("031d07062e2c292d2e2e373f00000210"))
        c(0x13); time.sleep(.01)                       # NORON
        c(0x29); time.sleep(.1)                        # DISPON
        ox, oy = self.offset
        self.command(0x2A, bytes([0, ox, 0, ox + self.width - 1]))
        self.command(0x2B, bytes([0, oy, 0, oy + self.height - 1]))

    def show(self, data):
        """Push a full frame of big-endian RGB565 bytes."""
        self.command(0x2C, data)

    def show_image(self, image):
        self.show(rgb565(image))

    def close(self):
        self.spi.close()
        for pin in (self.cfg["dc"], self.cfg["rst"]):
            try:
                self.lgpio.gpio_free(self.chip, pin)
            except Exception:
                pass
