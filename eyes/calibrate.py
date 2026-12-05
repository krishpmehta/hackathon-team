"""Show a calibration pattern on one or both eyes.

    python3 calibrate.py                       # both eyes, values from config.json
    python3 calibrate.py --eye left --cx 64 --cy 78 --r 58 --rot 180 --save
    python3 calibrate.py --sim pattern.png     # no hardware: write a preview image

The red outline is the configured eye opening. Colour bars read R, G, B, W from
left to right; if red and blue are swapped, set "bgr": true for that eye.
"""
import argparse
import json

from PIL import Image, ImageDraw, ImageFont

import st7735


def pattern(name, cfg):
    w, h = st7735.size(cfg)
    img = Image.new("RGB", (w, h), "black")
    d = ImageDraw.Draw(img)
    mx, my = w // 2, h // 2
    for r in range(8, max(w, h), 8):
        d.ellipse((mx - r, my - r, mx + r, my + r), outline=(60, 60, 60) if r % 32 else (130, 130, 130))
    d.line((mx, 0, mx, h), fill="white")
    d.line((0, my, w, my), fill="white")
    cx, cy = cfg["center"]
    r = cfg["radius"]
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(255, 40, 40), width=2)
    d.line((cx - 5, cy, cx + 5, cy), fill=(255, 40, 40))
    d.line((cx, cy - 5, cx, cy + 5), fill=(255, 40, 40))
    bar = w // 4
    for i, colour in enumerate(((255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255))):
        d.rectangle((i * bar, h - 10, (i + 1) * bar - 1, h - 1), fill=colour)
    font = ImageFont.load_default()
    d.text((2, 1), f"{name.upper()} SPI{cfg['bus']}", fill="yellow", font=font)
    d.text((2, 12), f"rot {cfg.get('rotation', 0)}  TOP", fill="yellow", font=font)
    d.text((2, h - 24), "INNER" if cfg["inner"] == "left" else "", fill="cyan", font=font)
    d.text((w - 34, h - 24), "INNER" if cfg["inner"] == "right" else "", fill="cyan", font=font)
    d.rectangle((0, 0, w - 1, h - 1), outline=(255, 0, 255))
    return img


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--eye", choices=("left", "right"))
    ap.add_argument("--cx", type=int)
    ap.add_argument("--cy", type=int)
    ap.add_argument("--r", type=int)
    ap.add_argument("--rot", type=int, choices=(0, 90, 180, 270))
    ap.add_argument("--offset", type=int, nargs=2)
    ap.add_argument("--bgr", choices=("on", "off"))
    ap.add_argument("--save", action="store_true", help="write the adjusted values to config.json")
    ap.add_argument("--sim", metavar="PNG", help="write a preview instead of driving the displays")
    a = ap.parse_args()

    config = st7735.load_config()
    names = [a.eye] if a.eye else list(config["eyes"])
    for name in names:
        cfg = config["eyes"][name]
        if a.cx is not None or a.cy is not None:
            cfg["center"] = [a.cx if a.cx is not None else cfg["center"][0],
                             a.cy if a.cy is not None else cfg["center"][1]]
        for key, value in (("radius", a.r), ("rotation", a.rot), ("offset", a.offset)):
            if value is not None:
                cfg[key] = value
        if a.bgr:
            cfg["bgr"] = a.bgr == "on"

    images = {name: pattern(name, config["eyes"][name]) for name in names}
    if a.sim:
        sheet = Image.new("RGB", (sum(i.width + 8 for i in images.values()), max(i.height for i in images.values())))
        x = 0
        for img in images.values():
            sheet.paste(img, (x, 0))
            x += img.width + 8
        sheet.save(a.sim)
    else:
        for name, img in images.items():
            display = st7735.Display(config["eyes"][name])
            display.show_image(img)
            display.close()
            print(f"{name}: pattern shown", json.dumps({k: config['eyes'][name][k] for k in
                                                        ('center', 'radius', 'rotation', 'offset', 'bgr')}))
    if a.save:
        st7735.CONFIG.write_text(json.dumps(config, indent=2) + "\n")
        print("Saved", st7735.CONFIG)


if __name__ == "__main__":
    main()
