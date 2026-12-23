"""Draws the logo files in assets/ (needs Pillow; only for changing the design, the results are in the repository).

    python tools/make_brand.py

The mark is a road sign: a shoe whose sole is the bridge, with the lane marking on it.
Yellow like a road marking, dark like asphalt.
"""

import os

from PIL import Image, ImageDraw, ImageFont

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets")
ASPHALT, YELLOW, CHALK, GREY = "#24282d", "#ffc21a", "#f1efe8", "#a9afb5"
UNIT = 64  # the mark is designed on a 64 x 64 grid
SUPER = 8  # supersampling for smooth edges
LOGO_SIZES = (48, 72, 96, 144)  # the desktop app takes the one that fits the screen's scaling
ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
# The shoe as an SVG path of absolute M, L and C commands; the arch under the sole is the bridge.
SHOE = (
    "M13 10 L34 10 L34 20 C34 27 40 29 47 31 C55 33 59 38 59 45 L59 54 L45 54 "
    "C45 47 39 43 32 43 C25 43 19 47 19 54 L8 54 L8 44 C8 36 13 30 13 20 Z"
)
DASHES = ((13, 21), (28, 36), (43, 51))  # x ranges of the road marking on the sole
DASH_Y = (35.5, 38.5)


def outline(path, steps=24):
    """Points of the path, its curves divided into straight pieces."""
    tokens = path.replace("Z", "").split()
    points: list[tuple[float, float]] = []
    while tokens:
        command, x = tokens[0][0], tokens[0][1:]
        n = 3 if command == "C" else 1
        values = [float(v) for v in (x, *tokens[1 : 2 * n])]
        del tokens[: 2 * n]
        new = list(zip(values[::2], values[1::2]))
        if command != "C":
            points += new
            continue
        curve = [points[-1], *new]
        for i in range(1, steps + 1):
            u = i / steps
            weights = ((1 - u) ** 3, 3 * u * (1 - u) ** 2, 3 * u * u * (1 - u), u**3)
            points.append(
                (sum(w * q[0] for w, q in zip(weights, curve)), sum(w * q[1] for w, q in zip(weights, curve)))
            )
    return points


def draw_mark(size):
    s = size * SUPER / UNIT
    img = Image.new("RGBA", (size * SUPER, size * SUPER), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, UNIT * s, UNIT * s), radius=13 * s, fill=YELLOW)
    d.polygon([(x * s, y * s) for x, y in outline(SHOE)], fill=ASPHALT)
    for x0, x1 in DASHES:
        d.rectangle((x0 * s, DASH_Y[0] * s, x1 * s, DASH_Y[1] * s), fill=YELLOW)
    return img.resize((size, size), Image.LANCZOS)


def svg_mark():
    y0, y1 = DASH_Y
    dashes = "".join(f"M{a} {y0}H{b}V{y1}H{a}Z" for a, b in DASHES)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" role="img" aria-label="KAT Bridge">'
        f'<rect width="64" height="64" rx="13" fill="{YELLOW}"/>'
        f'<path fill="{ASPHALT}" d="{SHOE}"/><path fill="{YELLOW}" d="{dashes}"/></svg>\n'
    )


def font(size, bold=False):
    f = ImageFont.truetype("bahnschrift.ttf", size)  # DIN, the lettering of road signs; part of Windows
    f.set_variation_by_name("Bold" if bold else "Regular")
    return f


def draw_banner(width=1280, height=400):
    img = Image.new("RGB", (width, height), ASPHALT)
    d = ImageDraw.Draw(img)
    mark = draw_mark(200)
    img.paste(mark, (80, 70), mark)
    d.text((330, 62), "KAT Bridge", font=font(112, True), fill=CHALK)
    d.text((334, 196), "Your steps in any game", font=font(50), fill=YELLOW)
    d.text((336, 274), "Unofficial bridge from the KAT Walk C2 to gamepad, vJoy and OpenXR", font=font(26), fill=GREY)
    for x in range(-40, width, 130):
        d.polygon([(x + 12, 344), (x + 92, 344), (x + 80, 360), (x, 360)], fill=YELLOW)
    return img


def main():
    os.makedirs(ASSETS, exist_ok=True)
    with open(os.path.join(ASSETS, "logo.svg"), "w", encoding="utf-8", newline="\n") as f:
        f.write(svg_mark())
    for n in LOGO_SIZES:
        draw_mark(n).save(os.path.join(ASSETS, f"logo-{n}.png"), optimize=True)
    marks = [draw_mark(n) for n in ICON_SIZES]
    marks[-1].save(os.path.join(ASSETS, "katbridge.ico"), sizes=[m.size for m in marks], append_images=marks[:-1])
    draw_banner().save(os.path.join(ASSETS, "banner.png"), optimize=True)


if __name__ == "__main__":
    main()
