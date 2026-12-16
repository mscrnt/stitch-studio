"""Draws the barcode pictures that the tests decode: python scripts/barcode_fixtures.py

The bars are drawn from the published EAN/UPC digit patterns and not by the library that
reads them. Some are then treated like a hurried photo: turned, shaded, blurred, noisy.
The numbers are standard documentation examples and belong to no real stash.
"""
import random
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

FOLDER = Path(__file__).resolve().parents[1] / "app/frontend/tests/barcodes"
ODD = ("0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011", "0110111", "0001011")
EVEN = tuple("".join("10"[int(bit)] for bit in code)[::-1] for code in ODD)
RIGHT = tuple("".join("10"[int(bit)] for bit in code) for code in ODD)
EAN13 = ("OOOOOO", "OOEOEE", "OOEEOE", "OOEEEO", "OEOOEE", "OEEOOE", "OEEEOO", "OEOEOE", "OEOEEO", "OEEOEO")
UPCE = ("EEEOOO", "EEOEOO", "EEOOEO", "EEOOOE", "EOEEOO", "EOOEEO", "EOOOEE", "EOEOEO", "EOEOOE", "EOOEOE")


def modules(kind: str, digits: str) -> str:
    number = [int(digit) for digit in digits]
    if kind == "upca":
        return modules("ean13", "0" + digits)
    if kind == "ean13":
        left = "".join((ODD if side == "O" else EVEN)[digit] for side, digit in zip(EAN13[number[0]], number[1:7]))
        return "101" + left + "01010" + "".join(RIGHT[digit] for digit in number[7:]) + "101"
    if kind == "ean8":
        return "101" + "".join(ODD[digit] for digit in number[:4]) + "01010" + "".join(RIGHT[digit] for digit in number[4:]) + "101"
    sides = UPCE[number[7]] if number[0] == 0 else UPCE[number[7]].translate(str.maketrans("OE", "EO"))
    return "101" + "".join((ODD if side == "O" else EVEN)[digit] for side, digit in zip(sides, number[1:7])) + "010101"


def label(kind: str, digits: str, module: int = 3, height: int = 150) -> Image.Image:
    bars = modules(kind, digits)
    image = Image.new("L", ((len(bars) + 22) * module, height + 34), 255)
    draw = ImageDraw.Draw(image)
    for place, bar in enumerate(bars):
        if bar == "1":
            draw.rectangle([(11 + place) * module, 8, (12 + place) * module - 1, height], fill=0)
    draw.text((11 * module, height + 6), digits, fill=0)
    return image


def scene(*labels, size=(1280, 720), angle=0.0, blur=0.0, noise=0, shade=0, seed=1) -> Image.Image:
    """Labels on a patterned background, as a camera could see them."""
    random.seed(seed)
    image = Image.new("L", size, 150)
    draw = ImageDraw.Draw(image)
    for _ in range(70):   # something like knitted fabric around the label
        x, y = random.randrange(size[0]), random.randrange(size[1])
        draw.ellipse([x, y, x + random.randrange(20, 90), y + random.randrange(10, 50)], fill=random.randrange(90, 210))
    for item, (x, y) in labels:
        image.paste(item, (x, y))
    if angle:
        image = image.rotate(angle, Image.Resampling.BICUBIC, expand=True, fillcolor=150)
    if shade:
        slope = Image.linear_gradient("L").resize(image.size).point(lambda value: value * shade // 255)
        image = ImageChops.subtract(image, slope)
    if blur:
        image = image.filter(ImageFilter.GaussianBlur(blur))
    if noise:
        image = ImageChops.add(image, Image.effect_noise(image.size, noise), 1, -128)
    return image


def main():
    FOLDER.mkdir(parents=True, exist_ok=True)
    upca, ean13 = label("upca", "036000291452"), label("ean13", "4006381333931")
    pictures = {
        "upca-036000291452.png": upca, "ean13-4006381333931.png": ean13,
        "ean13-0012345678905.png": label("ean13", "0012345678905"),
        "ean8-96385074.png": label("ean8", "96385074"), "upce-04252614.png": label("upce", "04252614"),
        "photo-tilted-036000291452.jpg": scene((upca, (420, 260)), angle=13, blur=0.8, noise=14, shade=90),
        "photo-sideways-4006381333931.jpg": scene((ean13, (420, 260)), angle=94, blur=0.6, noise=10, shade=60),
        "photo-upside-down-96385074.jpg": scene((label("ean8", "96385074"), (500, 260)), angle=180, blur=0.6, noise=10),
        "two-036000291452-4006381333931.jpg": scene((upca, (120, 120)), (ean13, (760, 420)), noise=8),
        "wrong-check-digit.png": label("ean13", "4006381333932"),
        "unreadable.jpg": scene((upca, (420, 260)), blur=9),
        "no-barcode.jpg": scene(noise=8),
    }
    for name, image in pictures.items():
        image.save(FOLDER / name, **({"quality": 40} if name.endswith(".jpg") else {"optimize": True}))
        print(name, image.size, (FOLDER / name).stat().st_size)


if __name__ == "__main__":
    main()
