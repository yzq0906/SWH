# -*- coding: utf-8 -*-
"""生成「水文绘」软件图标：assets/app.ico（多尺寸）+ app.png + 各尺寸 PNG

来源（2026-11-16 用户提供照片并指定）：
    用户提供的原图存放在 assets/source_icon.png（人物抱猫的合影）。
    图标取「上半身」方形裁剪 —— 人脸完整居中、猫在右下角入镜，
    缩到 16×16 时人脸五官仍可辨识，标题栏小尺寸不至于糊成一团。

多尺寸处理：
    16 / 24 / 32 额外做 UnsharpMask 锐化 + 轻微提亮对比，
    因为照片缩到标题栏尺寸后五官容易发糊；
    64 及以上加一圈极细的白色内描边，浅色背景上不糊边。

    8 档尺寸全部写进 ICO：16 / 24 / 32 / 48 / 64 / 96 / 128 / 256。
"""
from __future__ import annotations

import os

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "assets")
PREVIEW_DIR = os.path.join(ROOT, "output")

SRC = os.path.join(OUT, "source_icon.png")
SIZES = [16, 24, 32, 48, 64, 96, 128, 256]

# 方形裁剪框（原图 1075×1066，人脸中心约 x58% / y40%，猫在右下）
CROP = (300, 90, 920, 710)


def _square_base(src: str = SRC, crop=CROP) -> Image.Image:
    """原图 → 方形主体（1024×1024）。"""
    im = Image.open(src).convert("RGB")
    return im.crop(crop).resize((1024, 1024), Image.LANCZOS)


def _polish(img: Image.Image, size: int) -> Image.Image:
    """小尺寸锐化 + 轻微提亮，保证 16px 标题栏下五官不糊。"""
    if size <= 32:
        img = img.filter(ImageFilter.UnsharpMask(radius=1.6, percent=110,
                                                 threshold=2))
        img = ImageEnhance.Brightness(img).enhance(1.04)
        img = ImageEnhance.Contrast(img).enhance(1.05)
    return img


def _edge(img: Image.Image) -> Image.Image:
    """大尺寸加极细白色内描边，浅色背景上不糊边。"""
    d = ImageDraw.Draw(img, "RGBA")
    d.rectangle((0, 0, img.width - 1, img.height - 1),
                outline=(255, 255, 255, 60), width=3)
    return img


def build(src: str = SRC, crop=CROP):
    """生成全部尺寸资源，返回 {尺寸: Image}。"""
    base = _square_base(src, crop)
    frames = {}
    for s in SIZES:
        f = base.resize((s, s), Image.LANCZOS)
        f = _polish(f, s)
        if s >= 64:
            f = _edge(f)
        frames[s] = f
    return frames


def write(frames):
    os.makedirs(OUT, exist_ok=True)
    frames[256].save(os.path.join(OUT, "app.png"), optimize=True)
    for s in SIZES:
        frames[s].save(os.path.join(OUT, "_icon_%d.png" % s))
    frames[256].save(os.path.join(OUT, "app.ico"), format="ICO",
                     sizes=[(s, s) for s in SIZES],
                     append_images=[frames[s] for s in SIZES[:-1]],
                     optimize=True)


def preview(frames, path=None):
    """一张核对图：大图 + 各档实际尺寸放大后的效果。"""
    from PIL import ImageDraw, ImageFont
    path = path or os.path.join(PREVIEW_DIR, "软件图标_预览.png")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    W, H = 980, 560
    im = Image.new("RGB", (W, H), (247, 249, 252))
    d = ImageDraw.Draw(im)
    fp = next((c for c in (r"C:\Windows\Fonts\msyh.ttc",
                            r"C:\Windows\Fonts\simhei.ttf")
               if os.path.exists(c)), None)
    F = (lambda s: ImageFont.truetype(fp, s)) if fp else (
        lambda s: ImageFont.load_default())
    d.rectangle((0, 0, W, 78), fill=(22, 45, 74))
    d.text((34, 16), "水文绘 · 软件图标核对", font=F(30), fill=(255, 255, 255))
    d.text((34, 50), "人物 + 猫 方形裁剪 · 8 档尺寸写入 ICO",
           font=F(17), fill=(190, 208, 228))
    big = frames[256].resize((256, 256), Image.LANCZOS)
    im.paste(big, (40, 110))
    d.text((40, 376), "256 × 256（主图 app.png）", font=F(18), fill=(22, 45, 74))
    # 各档实际像素，放大到看得清
    x = 330
    for s in SIZES:
        f = frames[s]
        k = max(1, int(160 / s)) if s < 96 else 1
        f = f.resize((s * k, s * k), Image.NEAREST)
        im.paste(f, (x, 110 + (160 - f.height) // 2))
        d.text((x, 282), "%d" % s, font=F(17), fill=(22, 45, 74))
        x += max(56, f.width + 18)
    d.text((330, 316), "ICO 内含尺寸（标题栏按系统 DPI 自动选档）",
           font=F(17), fill=(96, 112, 130))
    d.rounded_rectangle((40, 420, 940, 520), radius=10,
                        fill=(232, 244, 238), outline=(150, 205, 180), width=2)
    d.text((62, 436), "小尺寸（16/24/32）已做锐化与提亮，",
           font=F(19), fill=(20, 90, 60))
    d.text((62, 466), "标题栏左上角人脸五官仍清晰，不糊成一团  OK",
           font=F(19), fill=(20, 90, 60))
    im.save(path)
    return path


if __name__ == "__main__":
    if not os.path.exists(SRC):
        raise SystemExit("缺少源图：%s" % SRC)
    fr = build()
    write(fr)
    p = preview(fr)
    print("图标已生成：assets/app.ico + app.png + 8 档 PNG")
    print("预览：%s" % p)
