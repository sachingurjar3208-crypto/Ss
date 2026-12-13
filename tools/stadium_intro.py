"""Pre-made stadium intro GIFs for ranked matches (stadium_gifs/*.gif).
Run once on a PC: `python tools/stadium_intro.py` (all) or `python tools/stadium_intro.py 0` (one).
The bot only sends the saved files, it never draws them.
One premium stadium intro GIF (800x225, ~4.5 s).
Lights flick on one by one -> camera eases in -> a six flies into the crowd ->
name panel slides in with a shine -> fireworks + crowd wave -> fade to loop."""
import math, random, os
import numpy as np, cv2
from PIL import Image, ImageDraw, ImageFont, ImageFilter

FD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..") + "/"
def F(n, s): return ImageFont.truetype(FD + n, s)

OW, OH = 800, 225          # output
SW, SH = 880, 248          # scene (extra room for camera zoom)
import sys, os, subprocess
FPS, N = 20, 92
# venue (exact data.VENUES name), big line, small line, city, pitch, accent, sky top, sky bottom, tier tint
STADIUMS = [
    ("Wankhede Stadium", "WANKHEDE", "STADIUM", "MUMBAI  •  INDIA", "BATTING", (64, 160, 255), (4, 8, 26), (22, 40, 92), (26, 36, 70)),
    ("Eden Gardens", "EDEN", "GARDENS", "KOLKATA  •  INDIA", "MEDIUM PACE", (170, 110, 255), (14, 6, 30), (70, 34, 90), (44, 30, 70)),
    ("M. Chinnaswamy Stadium", "CHINNASWAMY", "STADIUM", "BENGALURU  •  INDIA", "BATTING", (255, 70, 70), (20, 4, 8), (90, 18, 30), (64, 24, 34)),
    ("Narendra Modi Stadium", "NARENDRA MODI", "STADIUM", "AHMEDABAD  •  INDIA", "BATTING", (40, 200, 255), (4, 10, 30), (16, 62, 110), (24, 44, 80)),
    ("Melbourne Cricket Ground", "MELBOURNE", "CRICKET GROUND", "MELBOURNE  •  AUSTRALIA", "PACER", (255, 205, 50), (6, 14, 30), (34, 62, 100), (30, 44, 66)),
    ("Sydney Cricket Ground", "SYDNEY", "CRICKET GROUND", "SYDNEY  •  AUSTRALIA", "SPINNER", (255, 140, 50), (30, 30, 70), (200, 110, 80), (70, 56, 80)),
    ("Adelaide Oval", "ADELAIDE", "OVAL", "ADELAIDE  •  AUSTRALIA", "BATTING", (255, 110, 150), (40, 20, 60), (220, 110, 90), (76, 50, 76)),
    ("Lord's Cricket Ground", "LORD'S", "CRICKET GROUND", "LONDON  •  ENGLAND", "PACER", (220, 40, 70), (12, 18, 40), (70, 90, 140), (40, 46, 70)),
    ("Edgbaston", "EDGBASTON", "STADIUM", "BIRMINGHAM  •  ENGLAND", "PACER", (80, 220, 200), (6, 18, 26), (24, 70, 90), (24, 50, 60)),
    ("Old Trafford", "OLD TRAFFORD", "CRICKET GROUND", "MANCHESTER  •  ENGLAND", "MEDIUM PACE", (240, 60, 60), (10, 10, 24), (50, 40, 80), (40, 34, 60)),
    ("Newlands", "NEWLANDS", "CRICKET GROUND", "CAPE TOWN  •  SOUTH AFRICA", "PACER", (60, 210, 120), (8, 20, 30), (40, 90, 110), (30, 54, 60)),
    ("Gaddafi Stadium", "GADDAFI", "STADIUM", "LAHORE  •  PAKISTAN", "BATTING", (60, 220, 110), (4, 18, 12), (20, 70, 50), (22, 50, 40)),
    ("Sharjah Cricket Stadium", "SHARJAH", "CRICKET STADIUM", "SHARJAH  •  UAE", "SPINNER", (255, 180, 60), (14, 10, 30), (80, 46, 34), (60, 44, 40)),
    ("Dubai International Stadium", "DUBAI", "INTERNATIONAL STADIUM", "DUBAI  •  UAE", "SPINNER", (255, 215, 120), (8, 6, 24), (60, 40, 80), (50, 40, 64)),
    ("R. Premadasa Stadium", "R. PREMADASA", "STADIUM", "COLOMBO  •  SRI LANKA", "SPINNER", (80, 140, 255), (6, 10, 34), (40, 44, 120), (30, 36, 80)),
]
IDX = int(sys.argv[1]) if len(sys.argv) > 1 else -1
if IDX < 0:   # build all, one process each
    for i in range(len(STADIUMS)):
        subprocess.run([sys.executable, __file__, str(i)], check=True)
    sys.exit()
VENUE, NAME1, NAME2, CITY, TYPE, ACC, SKY_T, SKY_B, TINT = STADIUMS[IDX]
TYPE = TYPE + " PITCH"
rng = random.Random(7 + IDX)
GOLD = (255, 196, 60)
HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "..", "stadium_gifs")
def slug(v): return "".join(c if c.isalnum() else "_" for c in v.lower()).strip("_").replace("__", "_")

def ease(t): t = max(0, min(1, t)); return 1 - (1 - t) ** 3
def lerp(a, b, t): return a + (b - a) * t

# ---------------- static scene layers (numpy float32 0..1) ----------------
def grad(top, bot, w, h):
    t = np.linspace(0, 1, h)[:, None, None]
    return (np.array(top) * (1 - t) + np.array(bot) * t).repeat(w, 1) / 255.0

sky = grad(SKY_T, SKY_B, SW, SH).astype(np.float32)
for _ in range(90):
    x, y = rng.randrange(SW), rng.randrange(0, 120)
    sky[y, x] = min(1, rng.uniform(.5, 1))

cx, base = 560, 236
bowl = Image.new("RGBA", (SW, SH), (0, 0, 0, 0)); bd = ImageDraw.Draw(bowl)
crowd = Image.new("RGBA", (SW, SH), (0, 0, 0, 0)); cd = ImageDraw.Draw(crowd)
tiers = ((420, 150), (378, 118), (336, 88))
cols = [(255, 255, 255), ACC, ACC, (255, 210, 80), (255, 90, 90), (120, 230, 140)]
for i, (rx, ry) in enumerate(tiers):
    c = tuple(int(v * (1 + .3 * i)) for v in TINT)
    bd.ellipse((cx - rx, base - ry, cx + rx, base + ry), fill=c + (255,))
    bd.arc((cx - rx, base - ry, cx + rx, base + ry), 180, 360, fill=tuple(min(255, int(v * .5 + 110)) for v in ACC) + (255,), width=2)
    for _ in range(1500):
        a = rng.uniform(math.pi, 2 * math.pi); rr = rng.uniform(.84, .985)
        x = cx + math.cos(a) * rx * rr; y = base + math.sin(a) * ry * rr
        if y < base - 14:
            v = rng.randrange(70, 190)
            col = rng.choice(cols) if rng.random() < .22 else (v, v, int(v * 1.1))
            cd.rectangle((x, y, x + 1, y + 1), fill=col + (255,))
# roof ring
bd.arc((cx - 432, base - 160, cx + 432, base + 160), 190, 350, fill=(150, 175, 230, 255), width=4)
# ground + pitch
gd = Image.new("RGBA", (SW, SH), (0, 0, 0, 0)); g = ImageDraw.Draw(gd)
g.ellipse((cx - 330, base - 64, cx + 330, base + 64), fill=(28, 120, 52, 255))
for k in range(8):  # mowing stripes
    x0 = cx - 330 + k * 82
    g.polygon([(x0, base + 70), (x0 + 41, base + 70), (x0 + 60, base - 70), (x0 + 19, base - 70)], fill=(36, 140, 62, 255) if k % 2 else (28, 120, 52, 255))
mask = Image.new("L", (SW, SH), 0); ImageDraw.Draw(mask).ellipse((cx - 330, base - 64, cx + 330, base + 64), fill=255)
gd.putalpha(Image.fromarray(np.minimum(np.array(gd.split()[3]), np.array(mask))))
g = ImageDraw.Draw(gd)
g.polygon([(cx - 12, base - 46), (cx + 12, base - 46), (cx + 20, base + 20), (cx - 20, base + 20)], fill=(205, 180, 120, 255))
g.ellipse((cx - 330, base - 64, cx + 330, base + 64), outline=(240, 240, 240, 200), width=1)

def to_np(im): a = np.asarray(im).astype(np.float32) / 255; return a[..., :3], a[..., 3:4]
bowl_rgb, bowl_a = to_np(bowl); crowd_rgb, crowd_a = to_np(crowd); gd_rgb, gd_a = to_np(gd)

# floodlight towers
TOWERS = [(150, 30), (330, 10), (790, 10), (970, 30)]
TOWERS = [(x * SW // 1000 + 40, y + 14) for x, y in TOWERS]
ON_AT = [3, 7, 11, 15]
tower_lay = Image.new("RGBA", (SW, SH), (0, 0, 0, 0)); td = ImageDraw.Draw(tower_lay)
for x, y in TOWERS:
    td.line((x, y + 10, x, base - 60), fill=(40, 50, 75, 255), width=3)
    td.rectangle((x - 13, y - 2, x + 13, y + 10), fill=(60, 70, 100, 255))
tw_rgb, tw_a = to_np(tower_lay)

def glow_layer(x, y):
    im = Image.new("L", (SW // 2, SH // 2), 0); d = ImageDraw.Draw(im)
    d.ellipse((x // 2 - 10, y // 2 - 7, x // 2 + 10, y // 2 + 7), fill=255)
    big = im.filter(ImageFilter.GaussianBlur(14))
    core = im.filter(ImageFilter.GaussianBlur(3))
    g = np.maximum(np.asarray(big, np.float32) / 255 * 2.2, np.asarray(core, np.float32) / 255)
    g = cv2.resize(np.clip(g, 0, 1.5), (SW, SH))
    # beam cone to ground
    cone = Image.new("L", (SW, SH), 0)
    ImageDraw.Draw(cone).polygon([(x - 6, y + 4), (x + 6, y + 4), (cx + (x - cx) * .25 + 120, base), (cx + (x - cx) * .25 - 120, base)], fill=60)
    cone = np.asarray(cone.filter(ImageFilter.GaussianBlur(10)), np.float32) / 255
    return g[..., None], cone[..., None]
GLOWS = [glow_layer(x, y) for x, y in TOWERS]
LIGHT = np.array([1.0, .95, .85], np.float32)

# six-ball path (scene coords)
def ball_pos(t):  # t 0..1
    x = lerp(cx, cx + 300, t); y = base - 20 - math.sin(t * math.pi * .92) * 190
    return x, y
B0, B1 = 24, 38
LAND = ball_pos(1.0)

# fireworks
def make_fw(f0, x, y, col):
    parts = [(rng.uniform(0, 2 * math.pi), rng.uniform(.6, 1)) for _ in range(70)]
    return dict(f0=f0, x=x, y=y, col=col, parts=parts)
FWS = [make_fw(38, 520, 58, ACC), make_fw(45, 760, 46, GOLD),
       make_fw(52, 640, 34, (255, 80, 130)), make_fw(60, 830, 64, (140, 255, 150)),
       make_fw(67, 460, 44, (255, 255, 255)), make_fw(73, 700, 56, ACC)]

flash_pts = [(cx + math.cos(a) * 380 * r, base + math.sin(a) * 120 * r)
             for a, r in ((rng.uniform(math.pi * 1.05, math.pi * 1.95), rng.uniform(.8, 1)) for _ in range(160))]

xs = np.arange(SW, dtype=np.float32)[None, :, None]

def scene(f):
    on = [ease((f - t) / 2) * (0.35 if (f - t) in (1,) else 1) if f >= t else 0 for t in ON_AT]
    lit = sum(on) / 4
    amb = .28 + .72 * lit
    img = sky * (.55 + .45 * lit)
    img = img * (1 - bowl_a) + bowl_rgb * amb * bowl_a
    # mexican wave from frame 44
    wave = 0
    if f >= 44:
        wx = (f - 44) * 26 - 120
        wave = np.exp(-((xs - wx) / 60) ** 2) * .9
    cb = amb * (.75 + wave) + (wave * .25)
    img = img * (1 - crowd_a) + np.clip(crowd_rgb * cb, 0, 1) * crowd_a
    img = img * (1 - gd_a) + gd_rgb * (.35 + .75 * lit) * gd_a
    img = img * (1 - tw_a) + tw_rgb * tw_a
    for o, (gl, cone) in zip(on, GLOWS):
        if o:
            img = img + (gl * o) * LIGHT + cone * o * .55 * LIGHT
    # dynamic PIL layer: flashes, ball, fireworks
    lay = Image.new("RGBA", (SW, SH), (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
    if lit > .9:
        r2 = random.Random(f * 13)
        n = 5 if f < 38 else 12
        for _ in range(n):
            x, y = r2.choice(flash_pts)
            d.ellipse((x - 2, y - 2, x + 2, y + 2), fill=(255, 255, 255, 255))
    if B0 <= f <= B1:
        t = (f - B0) / (B1 - B0)
        for k in range(9):
            tt = max(0, t - k * .025); x, y = ball_pos(tt)
            r = 5.5 - k * .45; a = int(255 * (1 - k / 9))
            d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 120 + k * 10, 90, a) if k else (230, 40, 40, 255))
    if B1 < f <= B1 + 8:  # impact burst in crowd
        k = (f - B1) / 8; x, y = LAND; R = 8 + k * 40
        d.ellipse((x - R, y - R * .6, x + R, y + R * .6), outline=(255, 220, 120, int(255 * (1 - k))), width=3)
    for fw in FWS:
        k = f - fw["f0"]
        if -6 <= k < 0:  # rising rocket
            y = fw["y"] + (-k) * 22
            d.line((fw["x"], y, fw["x"], y + 14), fill=fw["col"] + (220,), width=2)
        elif 0 <= k < 16:
            p = ease(k / 12); a = int(255 * max(0, 1 - k / 16))
            for ang, sp in fw["parts"]:
                R = 80 * sp * p; R2 = 80 * sp * ease(max(0, k - 2) / 12)
                x = fw["x"] + math.cos(ang) * R; y = fw["y"] + math.sin(ang) * R + k * k * .14
                x2 = fw["x"] + math.cos(ang) * R2; y2 = fw["y"] + math.sin(ang) * R2 + max(0, k - 2) ** 2 * .14
                d.line((x2, y2, x, y), fill=fw["col"] + (a // 2,), width=2)
                d.ellipse((x - 2.2, y - 2.2, x + 2.2, y + 2.2), fill=(255, 255, 255, a) if k < 3 else fw["col"] + (a,))
    small = lay.resize((SW // 2, SH // 2)).filter(ImageFilter.GaussianBlur(4)).resize((SW, SH))
    la = np.asarray(lay, np.float32) / 255; sa = np.asarray(small, np.float32) / 255
    img = img * (1 - la[..., 3:]) + la[..., :3] * la[..., 3:] + sa[..., :3] * sa[..., 3:] * 1.4
    # fireworks also light the sky a bit
    for fw in FWS:
        k = f - fw["f0"]
        if 0 <= k < 6:
            img = img + (np.array(fw["col"], np.float32) / 255) * .12 * (1 - k / 6)
    return np.clip(img, 0, 1)

def camera(img, f):
    z = lerp(1.10, 1.0, ease(f / 50))  # slow ease-in move
    cw, ch = SW / z * (OW / SW) * (SW / OW), SH / z
    cw = OW * (SW / OW) / z * (OW / SW) * (SW / OW)
    w, h = int(OW * 1.1 / z), int(OH * 1.1 / z)
    x0 = int((SW - w) * lerp(.75, .5, ease(f / 50))); y0 = int((SH - h) * .5)
    crop = img[y0:y0 + h, x0:x0 + w]
    return cv2.resize(crop, (OW, OH), interpolation=cv2.INTER_AREA)

_fit = {}
def fit(fn, text, size, maxw):
    k = (fn, text)
    if k not in _fit:
        while size > 14 and F(fn, size).getlength(text) > maxw: size -= 2
        _fit[k] = F(fn, size)
    return _fit[k]

# ---------------- name panel (output coords, PIL) ----------------
def panel(f):
    lay = Image.new("RGBA", (OW, OH), (0, 0, 0, 0))
    p = ease((f - 16) / 10)
    if p <= 0: return lay
    pw = 330; x0 = int(-pw + p * pw)
    sh = Image.new("RGBA", (OW, OH), (0, 0, 0, 0)); sd = ImageDraw.Draw(sh)
    sd.polygon([(x0, 0), (x0 + pw, 0), (x0 + pw - 50, OH), (x0, OH)], fill=(4, 8, 22, 215))
    lay = Image.alpha_composite(lay, sh); d = ImageDraw.Draw(lay)
    d.line((x0 + pw, 0, x0 + pw - 50, OH), fill=ACC + (255,), width=3)
    # title
    tp = ease((f - 22) / 8)
    if tp > 0:
        tx = x0 + 26 + int((1 - tp) * -40); a = int(255 * tp)
        d.text((tx, 52), NAME1, font=fit("label.ttf" if "'" in NAME1 else "display_bold.ttf", NAME1, 54, 262), fill=(255, 255, 255, a), anchor="lm")
        d.text((tx + 2, 96), NAME2, font=fit("label.ttf", NAME2, 28, 250), fill=ACC + (a,), anchor="lm")
    lp = ease((f - 28) / 8)
    if lp > 0:
        d.rectangle((x0 + 28, 118, x0 + 28 + int(230 * lp), 121), fill=GOLD + (255,))
    cp = ease((f - 32) / 6)
    if cp > 0:
        d.text((x0 + 28, 144), CITY, font=F("label.ttf", 20), fill=(200, 215, 240, int(255 * cp)), anchor="lm")
    bp = ease((f - 36) / 5)
    if bp > 0:
        fb = F("label.ttf", 17); tw = d.textlength(TYPE, font=fb)
        s = .6 + .4 * bp; bw, bh = (tw + 24) * s, 26 * s; bx, by = x0 + 28, 182 - bh / 2
        d.rounded_rectangle((bx, by, bx + bw, by + bh), radius=int(bh / 2), fill=GOLD + (int(255 * bp),))
        if bp > .9:
            d.text((bx + 12, 182), TYPE, font=fb, fill=(12, 12, 18, 255), anchor="lm")
    # shine sweeps across title
    for s0 in (42, 72):
        k = (f - s0) / 9
        if 0 <= k <= 1:
            sx = x0 + int(lerp(-60, pw + 40, k))
            sh = Image.new("L", (OW, OH), 0)
            ImageDraw.Draw(sh).polygon([(sx, 20), (sx + 22, 20), (sx - 8, 130), (sx - 30, 130)], fill=150)
            sh = sh.filter(ImageFilter.GaussianBlur(5))
            txt = np.asarray(lay.split()[3], np.float32) * (np.asarray(lay)[..., 0] > 200)
            m = np.asarray(sh, np.float32) / 255 * (txt / 255)
            arr = np.asarray(lay).astype(np.float32)
            arr[..., :3] = arr[..., :3] * (1 - m[..., None]) + np.array(GOLD) * m[..., None]
            lay = Image.fromarray(arr.astype(np.uint8), "RGBA")
    return lay

OUT_N, OUT_MS = 69, 66          # 15 fps, ~4.5 s
frames = []
for j in range(OUT_N):
    f = round(j * (N - 1) / (OUT_N - 1))
    sc = camera(scene(f), f)
    im = Image.fromarray((sc * 255).astype(np.uint8)).convert("RGBA")
    im = Image.alpha_composite(im, panel(f)).convert("RGB")
    if f >= N - 8:
        fade = 1 - (f - (N - 8)) / 8 * .85
        im = Image.fromarray((np.asarray(im, np.float32) * fade).astype(np.uint8))
    frames.append(im)
os.makedirs(OUT_DIR, exist_ok=True)
out = os.path.join(OUT_DIR, slug(VENUE) + ".gif")
pal = [fr.quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG) for fr in frames]
durs = [OUT_MS] * OUT_N; durs[-1] = 400
pal[0].save(out, save_all=True, append_images=pal[1:], duration=durs, loop=0, disposal=1)
GS = os.environ.get("GIFSICLE", "gifsicle")
try:   # optional: shrink the file (gifsicle not needed by the bot)
    subprocess.run([GS, "-O3", "--lossy=70", "-b", out], check=True)
except Exception as e:
    print("gifsicle skipped:", e)
print(VENUE, "->", out, os.path.getsize(out) // 1024, "KB")
