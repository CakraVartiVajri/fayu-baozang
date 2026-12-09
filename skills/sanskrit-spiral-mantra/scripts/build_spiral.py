# -*- coding: utf-8 -*-
r"""
梵文螺旋咒轮 SVG 生成器（通用版）

把「梵字用特殊字体映射占位字符 + 缺字用内嵌图片」的 docx，排成顺时针、
由内而外的螺旋咒轮，输出 Illustrator 可直接打开的纯矢量 SVG（全是 <path>）。

依赖：python -m pip install lxml fonttools pillow vtracer resvg-py -i <清华源>
运行前：source /e/DevRuntimes/env.sh   （Windows 用 . E:\DevRuntimes\env.ps1）

典型用法：
  python build_spiral.py --docx "D:\\梵语\\孔雀经诸陀罗尼.docx" \
      --assets ./assets --out ./output \
      --font ./assets/siddam_1.1.ttf \
      --mantra-idx 1,4,7,10,13,16 --title-idx 0,3,6,9,12,15

只想预览前 40 个单元：加 --preview 40
"""
import os
import sys
import re
import math
import zipfile
import argparse

from lxml import etree
from fontTools.ttLib import TTFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.boundsPen import BoundsPen
from PIL import Image
import numpy as np
import cv2

try:
    import vtracer
except ImportError:
    vtracer = None  # 新版改用 cv2 轮廓法，vtracer 仅保留作可选

# ---------------------------------------------------------------------------
# 步骤 A：从 docx 提取内嵌图片 + 字体（一次性准备）
# ---------------------------------------------------------------------------
def extract_media(docx_path, assets_dir):
    """把 docx 里的 word/media/* 解包到 assets_dir。"""
    os.makedirs(assets_dir, exist_ok=True)
    z = zipfile.ZipFile(docx_path)
    n = 0
    for name in z.namelist():
        if name.startswith('word/media/'):
            fn = os.path.basename(name)
            if not fn:
                continue
            with open(os.path.join(assets_dir, fn), 'wb') as f:
                f.write(z.read(name))
            n += 1
    return n


def prepare_images(assets_dir, threshold=100, pad=4, force=False):
    """
    把 assets_dir 里的原图二值化去白底，生成：
      clean_<key>.png         黑字、透明底、已裁到字形 bbox
      white_clean_<key>.png   黑字、白底（vtracer 描摹的输入）
    返回处理数量。
    """
    count = 0
    for f in sorted(os.listdir(assets_dir)):
        if not f.lower().endswith(('.png', '.jpg', '.jpeg')):
            continue
        if f.startswith(('clean_', 'white_')):
            continue
        key = os.path.splitext(f)[0]
        clean_path = os.path.join(assets_dir, 'clean_' + key + '.png')
        white_path = os.path.join(assets_dir, 'white_clean_' + key + '.png')
        if os.path.exists(clean_path) and not force:
            continue
        im = Image.open(os.path.join(assets_dir, f)).convert('RGBA')
        arr = np.array(im).astype(float)
        rgb = arr[:, :, :3]
        a = arr[:, :, 3]
        lum = rgb[:, :, 0] * 0.299 + rgb[:, :, 1] * 0.587 + rgb[:, :, 2] * 0.114
        alpha = a / 255.0
        gray = lum * alpha + 255 * (1 - alpha)   # 合成到白底后的灰度
        black = 255 - gray                        # 黑度
        mask = black > threshold
        ys, xs = np.where(mask)
        if len(xs) == 0:
            continue
        y0, y1 = max(0, ys.min() - pad), min(mask.shape[0] - 1, ys.max() + pad)
        x0, x1 = max(0, xs.min() - pad), min(mask.shape[1] - 1, xs.max() + pad)
        crop = mask[y0:y1 + 1, x0:x1 + 1]
        rgba = np.zeros((crop.shape[0], crop.shape[1], 4), dtype=np.uint8)
        rgba[:, :, :3] = 0
        rgba[:, :, 3] = crop.astype(np.uint8) * 255
        Image.fromarray(rgba).save(clean_path)
        bg = Image.new('RGBA', (crop.shape[1], crop.shape[0]), (255, 255, 255, 255))
        bg.alpha_composite(Image.fromarray(rgba))
        bg.convert('RGB').save(white_path)
        count += 1
    return count


# ---------------------------------------------------------------------------
# 步骤 B：解析 docx，得到每段的 (T,ch)/(I,imgfile) 交错单元序列
# ---------------------------------------------------------------------------
def parse_docx(docx_path):
    z = zipfile.ZipFile(docx_path)
    xml = z.read('word/document.xml')
    rels = {r.get('Id'): r.get('Target').split('/')[-1]
            for r in etree.fromstring(z.read('word/_rels/document.xml.rels'))}
    W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
    A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
    R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
    doc = etree.fromstring(xml)
    body = doc.find(W + 'body')
    paras = []
    for el in body:
        if etree.QName(el).localname != 'p':
            continue
        seq = []
        for r in el.iter(W + 'r'):
            for t in r.findall(W + 't'):
                if t.text:
                    for ch in t.text:
                        seq.append(('T', ch))
            for blip in r.iter(A + 'blip'):
                seq.append(('I', rels.get(blip.get(R + 'embed'), '?')))
        paras.append(seq)
    return paras


# ---------------------------------------------------------------------------
# 步骤 C：矢量 path 缓存
# ---------------------------------------------------------------------------
class Vectorizer:
    def __init__(self, font_path, assets_dir):
        self.assets = assets_dir
        font = TTFont(font_path)
        self.glyphset = font.getGlyphSet()
        self.cmap = font.getBestCmap()
        self.hmtx = font['hmtx']
        self.UPM = font['head'].unitsPerEm
        self._g = {}
        self._i = {}

    def glyph_path(self, ch):
        """占位字符 -> (SVG path d, advance/em, bbox中心x, bbox中心y)。字体 y 向上已翻转。"""
        if ch in self._g:
            return self._g[ch]
        gn = self.cmap.get(ord(ch))
        if gn is None:
            self._g[ch] = None
            return None
        pen = SVGPathPen(self.glyphset)
        self.glyphset[gn].draw(TransformPen(pen, (1.0, 0, 0, -1.0, 0, 0)))  # y 翻转
        d = pen.getCommands()
        aw = self.hmtx[gn][0] / self.UPM
        bp = BoundsPen(self.glyphset)
        self.glyphset[gn].draw(bp)
        bx0, by0, bx1, by1 = bp.bounds
        cx = (bx0 + bx1) / 2.0
        cy = -(by0 + by1) / 2.0  # 翻转后取反
        self._g[ch] = (d, aw, cx, cy)
        return self._g[ch]

    def glyph_ink_width(self, ch):
        """字形可见墨迹宽度 / em（BoundsPen bbox），用于等视觉间距排布。
        与 advance 宽度不同：advance 含左右空白，直接用它做间距会让图片字
        （按墨迹宽度算）和文字（按 advance 算）间距不一致。"""
        key = ('ink', ch)
        if key in self._g:
            return self._g[key]
        gn = self.cmap.get(ord(ch))
        if gn is None:
            return 0.0
        bp = BoundsPen(self.glyphset)
        self.glyphset[gn].draw(bp)
        if not bp.bounds:
            return 0.0
        x0, y0, x1, y1 = bp.bounds
        w = (x1 - x0) / self.UPM
        self._g[key] = w
        return w

    def image_path(self, imgfile):
        """缺字图片 -> (SVG path d, w, h)，d 带 evenodd 孔洞。

        关键坑（2026-12-09 修复）：vtracer 的 color 模式把字内部镂空输出成
        白色 path，若只取黑色 path 就会把孔洞填实 —— 兰札体等带封闭环的字
        会变成中央实心黑团。改用 cv2.findContours(RETR_CCOMP) 直接从二值
        mask 提取外轮廓+内孔，生成 evenodd path，孔洞天然正确。
        """
        key = os.path.splitext(imgfile)[0]
        if key in self._i:
            return self._i[key]
        clean = os.path.join(self.assets, 'clean_' + key + '.png')
        if not os.path.exists(clean):
            self._i[key] = None
            return None
        im = Image.open(clean).convert('RGBA')
        w, h = im.size
        mask = (np.array(im)[:, :, 3] > 128).astype(np.uint8) * 255
        contours, hier = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        dparts = []
        if hier is not None:
            for c in contours:
                if abs(cv2.contourArea(c)) < 1.0:
                    continue
                approx = cv2.approxPolyDP(c, 1.0, True).reshape(-1, 2)
                if len(approx) < 3:
                    continue
                seg = "M%d,%d" % (approx[0][0], approx[0][1])
                seg += "".join("L%d,%d" % (p[0], p[1]) for p in approx[1:]) + "Z"
                dparts.append(seg)
        if not dparts:
            self._i[key] = None
            return None
        self._i[key] = (' '.join(dparts), w, h)
        return self._i[key]


# ---------------------------------------------------------------------------
# 步骤 D：螺旋排布
# ---------------------------------------------------------------------------
def build(items, vec, title, out_path, char_h=34.0, gap=3.0,
          r0=30.0, b=9.6, margin=70, preview_limit=None,
          even_spacing=False, visual_gap=8.0, danda_keys=(), danda_extra=0.0):
    if preview_limit:
        items = items[:preview_limit]
    UPM = vec.UPM

    # 收集每个单元的 (kind, val, advance, 墨迹宽度)
    infos = []
    for kind, val in items:
        if kind == 'T':
            gp = vec.glyph_path(val)
            if gp is None:
                continue
            advance = gp[1] * char_h
            ink = vec.glyph_ink_width(val) * char_h
        else:
            ip = vec.image_path(val)
            if ip is None:
                continue
            advance = ip[1] / ip[2] * char_h   # 图片与文字同高，保证串在同一轨道
            ink = advance
        infos.append((kind, val, advance, ink))

    if even_spacing:
        # 等视觉间距：相邻两字的墨迹边缘之间恒为 visual_gap，
        # 不再混用「文字 advance / 图片墨迹宽」两套口径。
        steps = []
        for i, (kind, val, advance, ink) in enumerate(infos):
            if i + 1 < len(infos):
                nink = infos[i + 1][3]
                extra = (danda_extra if kind == 'I' and
                         os.path.splitext(val)[0] in danda_keys else 0.0)
                step = ink / 2 + visual_gap + nink / 2 + extra
            else:
                step = max(advance, char_h * 0.55) + gap
            steps.append((kind, val, step))
    else:
        steps = [(k, v, max(a, char_h * 0.55) + gap) for k, v, a, _ in infos]

    total_len = sum(s[2] for s in steps)
    # 弧长积分 L(θ) ≈ r0*θ + b*θ²/2，反解 θ 估算最大半径
    theta = (-r0 + math.sqrt(r0 * r0 + 2 * b * total_len)) / b
    rmax = r0 + b * theta
    W = H = int(2 * rmax + margin * 2)
    cx = cy = W / 2

    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<title>{title}</title>',
        '<g id="mantra-wheel">',
    ]
    s = 0.0
    placed = 0
    for kind, val, step in steps:
        th = (-r0 + math.sqrt(max(0, r0 * r0 + 2 * b * s))) / b
        r = r0 + b * th
        x = cx + r * math.cos(th)
        y = cy + r * math.sin(th)
        tx = b * math.cos(th) - r * math.sin(th)   # 切线方向
        ty = b * math.sin(th) + r * math.cos(th)
        ang = math.degrees(math.atan2(ty, tx))
        if kind == 'T':
            d, aw, gx, gy = vec.glyph_path(val)
            sc = char_h / UPM
            # 字形几何中心对准轨迹点
            parts.append(f'<g transform="translate({x:.2f},{y:.2f}) rotate({ang:.2f})">'
                         f'<g transform="translate({-gx*sc:.2f},{-gy*sc:.2f}) scale({sc:.5f})">'
                         f'<path d="{d}" fill="#000000"/></g></g>')
        else:
            d, w0, h0 = vec.image_path(val)
            scale = char_h / h0
            parts.append(f'<g transform="translate({x:.2f},{y:.2f}) rotate({ang:.2f})">'
                         f'<g transform="translate({-w0*scale/2:.2f},{-h0*scale/2:.2f}) scale({scale:.4f})">'
                         f'<path d="{d}" fill="#000000" fill-rule="evenodd"/></g></g>')
        s += step
        placed += 1
    parts.append('</g></svg>')
    with open(out_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(parts))
    return out_path, W, H, placed, theta / (2 * math.pi)


def parse_idx(s):
    return [int(x) for x in s.split(',') if x.strip() != '']


def main():
    ap = argparse.ArgumentParser(description='梵文螺旋咒轮 SVG 生成器')
    ap.add_argument('--docx', required=True, help='输入 docx 路径')
    ap.add_argument('--assets', default='./assets', help='图片/字体资产目录')
    ap.add_argument('--out', default='./output', help='SVG 输出目录')
    ap.add_argument('--font', default=None, help='梵文字体 ttf；不填则在 assets 里找 *sidd*/*.ttf')
    ap.add_argument('--mantra-idx', default='1,4,7,10,13,16', help='咒语段索引，逗号分隔')
    ap.add_argument('--title-idx', default='0,3,6,9,12,15', help='标题段索引，逗号分隔')
    ap.add_argument('--char-h', type=float, default=34.0, help='字高 px')
    ap.add_argument('--gap', type=float, default=3.0, help='字间距 px')
    ap.add_argument('--r0', type=float, default=30.0, help='起始半径')
    ap.add_argument('--b', type=float, default=9.6, help='螺旋增长系数（圈距≈2πb）')
    ap.add_argument('--margin', type=int, default=70, help='画布留白')
    ap.add_argument('--even-spacing', action='store_true',
                    help='按墨迹边缘等距排布（文字/图片字距统一）；默认关闭以兼容旧版')
    ap.add_argument('--visual-gap', type=float, default=8.0,
                    help='--even-spacing 时相邻字墨迹边缘间距 px')
    ap.add_argument('--danda-extra', type=float, default=0.0,
                    help='竖条终止符之后额外增加的间距 px')
    ap.add_argument('--preview', type=int, default=0, help='只取前 N 个单元做预览，0=全量')
    ap.add_argument('--no-prepare', action='store_true', help='跳过图片预处理（已生成 clean_*.png 时）')
    args = ap.parse_args()

    assets = os.path.abspath(args.assets)
    outdir = os.path.abspath(args.out)
    os.makedirs(assets, exist_ok=True)
    os.makedirs(outdir, exist_ok=True)

    # 找字体
    font_path = args.font
    if not font_path:
        cands = [os.path.join(assets, f) for f in os.listdir(assets)
                 if f.lower().endswith(('.ttf', '.otf', '.ttc'))]
        if not cands:
            sys.exit('未找到字体，请用 --font 指定梵文字体路径')
        font_path = cands[0]
    if not os.path.exists(font_path):
        sys.exit(f'字体不存在: {font_path}')

    # 准备图片
    n_media = extract_media(args.docx, assets)
    n_prep = 0 if args.no_prepare else prepare_images(assets)
    print(f'提取图片 {n_media} 个，二值化 {n_prep} 个，字体 {os.path.basename(font_path)}')

    paras = parse_docx(args.docx)
    vec = Vectorizer(font_path, assets)
    mantra_idx = parse_idx(args.mantra_idx)
    title_idx = parse_idx(args.title_idx)

    for k, (mi, ti) in enumerate(zip(mantra_idx, title_idx)):
        title = ''.join(v for kk, v in paras[ti] if kk == 'T').replace('/', '_') if ti < len(paras) else f'wheel{k+1}'
        items = paras[mi] if mi < len(paras) else []
        op = os.path.join(outdir, (f'preview_{k+1}.svg' if args.preview else f'wheel_{k+1}.svg'))
        o, W, H, n, tu = build(items, vec, title, op,
                               char_h=args.char_h, gap=args.gap, r0=args.r0, b=args.b,
                               margin=args.margin, preview_limit=args.preview or None,
                               even_spacing=args.even_spacing, visual_gap=args.visual_gap,
                               danda_keys=('image1', 'image10'), danda_extra=args.danda_extra)
        print(f'{os.path.basename(o)}: {title} | {n}单元 | {W}x{H} | {tu:.2f}圈')


if __name__ == '__main__':
    main()
