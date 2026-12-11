from PIL import Image, ImageDraw, ImageFont, ImageFilter
import math
N = 1024
def gradient(n):
    im = Image.new("RGB", (n, n))
    px = im.load()
    a, b = (124, 58, 237), (236, 72, 153)  # tím -> hồng
    for y in range(n):
        for x in range(n):
            t = (x + y) / (2 * n - 2)
            px[x, y] = tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))
    return im
nen = gradient(N).convert("RGBA")
mask = Image.new("L", (N, N), 0)
ImageDraw.Draw(mask).rounded_rectangle((40, 40, N - 40, N - 40), radius=230, fill=255)
logo = Image.new("RGBA", (N, N), (0, 0, 0, 0))
logo.paste(nen, (0, 0), mask)
d = ImageDraw.Draw(logo)
# khung phim / nút play bo tròn
cx, cy, r = 470, 540, 300
tam = [(cx - r * 0.55, cy - r * 0.85), (cx - r * 0.55, cy + r * 0.85), (cx + r * 0.95, cy)]
bong = Image.new("RGBA", (N, N), (0, 0, 0, 0))
ImageDraw.Draw(bong).polygon([(x + 14, y + 22) for x, y in tam], fill=(60, 10, 80, 120))
logo = Image.alpha_composite(logo, bong.filter(ImageFilter.GaussianBlur(18)))
d = ImageDraw.Draw(logo)
d.polygon(tam, fill=(255, 255, 255, 255))
# lấp lánh 4 cánh (sáng tạo / AI)
def sao(x, y, R, k=0.28, mau=(255, 236, 140, 255)):
    pts = []
    for i in range(8):
        rr = R if i % 2 == 0 else R * k
        g = math.pi / 4 * i - math.pi / 2
        pts.append((x + rr * math.cos(g), y + rr * math.sin(g)))
    d.polygon(pts, fill=mau)
sao(760, 290, 150)
sao(840, 500, 70)
sao(640, 180, 55, mau=(255, 255, 255, 230))
logo.save("web/logo.png")
logo.resize((256, 256), Image.LANCZOS).save("web/favicon.png")
logo.save("build/assets/logo.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
