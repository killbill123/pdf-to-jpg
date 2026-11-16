"""Draws the app icon (app.ico). Run automatically by the GitHub build."""
from PIL import Image, ImageDraw, ImageFont


def font(size):
    for name in ("arialbd.ttf", "segoeuib.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default()


def centered(d, box, text, f, fill):
    l, t, r, b = d.textbbox((0, 0), text, font=f)
    x = box[0] + (box[2] - box[0] - (r - l)) / 2 - l
    y = box[1] + (box[3] - box[1] - (b - t)) / 2 - t
    d.text((x, y), text, font=f, fill=fill)


S = 256
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((8, 8, S - 8, S - 8), radius=44, fill=(225, 165, 44, 255))       # golden yellow tile
d.rounded_rectangle((8, 136, S - 8, S - 8), radius=44, fill=(193, 103, 28, 255))     # burnt orange lower half
d.rectangle((8, 136, S - 8, 176), fill=(193, 103, 28, 255))
d.rectangle((8, 128, S - 8, 138), fill=(255, 255, 255, 255))                         # divider
centered(d, (8, 8, S - 8, 128), "PDF", font(84), "white")
centered(d, (8, 138, S - 8, S - 8), "JPG", font(84), "white")

img.save("app.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("app.ico written")
