# 螺旋咒轮生成 · 详细排错与原理

## 1. 为什么梵字是「占位汉字」

《孔雀经诸陀罗尼》这类文档里，梵字并非 Unicode 悉昙/天城文字符，而是用一款 special font（本例 `siddam 1.1.ttf`）把普通汉字「重定向」成梵文字形——即 cmap 里 `ord('巧')` 映射到某个梵字 glyph。文档正文读出来是「巧伕由湑…」这样的汉字，但在 siddam 字体下显示成梵字。

**含义**：
- 不能按 Unicode 直觉处理，必须拿到那款字体。
- 处理流程：`cmap[ord(ch)]` → glyph name → fontTools 取轮廓。
- 字体 cmap 覆盖它是好消息（本例 9200 字符，所用字全覆盖），但内嵌图片说明有些字字体里没有，需要单独描摹。

字体可能不在 `C:\Windows\Fonts`， famously 在用户目录：`C:\Users\<用户>\AppData\Local\Microsoft\Windows\Fonts\`。找不到时全盘搜 `*sidd*`。

## 2. 图片梵字矢量化的四层坑（最耗时，最终弃用 vtracer）

反复返工四次，按时间顺序：

| 尝试 | 输入 | 配置 | 结果 |
|------|------|------|------|
| ① | 透明底 PNG（黑字透明底）| vtracer binary | 透明区被描成**全黑实心矩形** |
| ② | 合成白底 PNG | vtracer `clustering='binary'` | 白底被判为前景 → 又是**全黑块** |
| ③ | 合成白底 PNG | binary + 脚本只取第一个 `<path>` | 取到白色背景 path，黑字丢失 → **只剩一个随韵点**（用户反馈「把图的梵字拿走了，留下了点」）|
| ④ | 合成白底 PNG | vtracer color + 只取黑色 path | 黑字回来了，但**字内部镂空（白洞）被填实** → 带封闭环的字（兰札体）变成**中央实心黑团**（用户反馈「把中央描黑了」）|
| ✅ | clean 透明二值图 | **cv2.findContours(RETR_CCOMP) 提取外轮廓+内孔 → evenodd path** | 孔洞天然正确，笔画清晰，无反相/无填实 |

**根本原因（第④层）**：vtracer color 模式把字内部镂空输出成**白色 path**，只合并黑色 path 会把孔洞填死。

**最终正确代码（已内置于 build_spiral.py 的 Vectorizer.image_path）**：
```python
import cv2, numpy as np
mask = (np.array(Image.open(clean).convert('RGBA'))[:, :, 3] > 128).astype(np.uint8) * 255
contours, hier = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
parts = []
for c in contours:
    if abs(cv2.contourArea(c)) < 1.0: continue
    ap = cv2.approxPolyDP(c, 1.0, True).reshape(-1, 2)
    if len(ap) < 3: continue
    parts.append("M%d,%d" % tuple(ap[0]) + "".join("L%d,%d" % tuple(p) for p in ap[1:]) + "Z")
d = ' '.join(parts)
# 输出时必须带 fill-rule="evenodd"，否则孔洞不生效：
# <path d="..." fill="#000000" fill-rule="evenodd"/>
```
依赖：`python -m pip install opencv-python-headless -i <清华源>`。vtracer 已弃用（脚本里保留 try-import 仅为兼容）。

**诊断技巧**：
- 判断图片是不是真字形 vs 实心黑条：数描摹 path 的命令数——纯矩形只有 5 个命令（`M L l Z`），正常梵字 30~190 个。
- 文档里段末的 `image1`（双竖线）、`image10`（单竖线）是**咒语终止符 danda**，本来就是黑条，不要当错误去修。
- 判断孔洞是否丢失：把描摹结果渲染放大，看带封闭环的字内部是否有白色镂空；全黑 = 孔洞被填。

## 3. 关于「字和字中间有点」

用户两次问到点。结论分两类：

- **描摹 bug 产生的假点**：坑1③ 导致黑字丢失、只剩随韵点露出。修复描摹后消失。
- **梵文固有符号**：随韵点（anusvara, ṃ）、止韵（visarga, ḥ）是梵文字母自带的附加符号，本来就是一个/两个小点，**属于咒文内容，不应删除**。删了会改变咒文字形。若用户坚持要去掉，需明确告知这会改变内容。

区分方法：渲染后用连通域分析找孤立小点，反查它对应的单元是文字还是图片、什么字符。若来自 `image17.png` 这类带点字且面积~7px，多为固有符号。

## 4. 螺旋数学

阿基米德螺旋 `r = r0 + bθ`。

- 弧长积分：`L(θ) = ∫√(r² + (dr/dθ)²) dθ`，小 b 时近似 `r0θ + bθ²/2`。
- 反解 θ：`θ = (-r0 + √(r0² + 2b·s)) / b`，用于把累积弧长 s 定位到角度。
- 切线方向：`d/dθ (r cosθ, r sinθ) = (b cosθ - r sinθ, b sinθ + r cosθ)`，旋转角 `atan2(ty, tx)`。本例顺时针。
- 圈距 ≈ `2πb`：`b=6.2` → 39px（太挤）；`b=9.6` → 60px（透气）。
- 径向净空 ≈ `2πb − char_h`：字形/图片都按 `char_h` 同高且中心贴轨道，字体 bbox 实测 ≤1.0em，故相邻圈的字边之间约留 `2πb − char_h` px。`char_h=26` 时 `b=5.0` → 圈距 31.4px、净空 5.4px（近贴但不碰，用户便携打印首选）；`b=4.7` 净空仅 3.5px 已是下限，中心处切线偏角 `atan(b/r)` 会让字宽贡献额外径向投影，再小就会字面相碰。真实名经 6131 字从 `b=9` 改 `b=5` 后画布 3650→2761px、圈数约 31→41，渲染放大确认无重叠。
- 画布边长 `2·rmax + 2·margin`，`rmax = r0 + b·θ_max`。

## 5. 字形/图片中心对齐（用户反馈「把字按原有轨迹贴」）

初版文字用「基线」贴螺旋线、图片用「中心」贴线，两套对齐混用，图片梵字看起来脱离轨道。修正：

- 文字：用 `BoundsPen` 算字形 bbox，`cx=(x0+x1)/2, cy=-(y0+y1)/2`（翻转后 y 取反），缩放后 `translate(-cx*sc, -cy*sc)` 再 `scale(sc)`。
- 图片：`translate(-w0*scale/2, -h0*scale/2)`，`scale=char_h/h0`（与文字同高）。
- 两者外层统一 `translate(x,y) rotate(ang)`，几何中心都落在轨迹点 `(x,y)`。

**进阶：等视觉间距（`build(..., even_spacing=True)`）。**
用户反馈「图片转的字和别的字字间距不统一，竖条和后面的字太近」。根因是旧 step 混用两套口径：文字按 `advance`（含左右空白），图片按墨迹宽度。实测（真实名经 6131 字）：
- 文字→文字墨迹边缘间距中位数 9.34px；
- `image1`/`image10` 竖条→下一字中位数仅 **1.24px**，最小 **−1.39px（字面重叠）**。

正解：新增 `Vectorizer.glyph_ink_width()`（BoundsPen bbox / UPM），把 step 改成相邻两字**墨迹边缘**等距：
```python
step_i = ink_i/2 + visual_gap + ink_{i+1}/2 + danda_extra_if_applicable
```
真实名经取 `visual_gap=8.0`、`danda_extra=3.0`，结果普通相邻对间距恒 8.0px、danda 后恒 11.0px；文字/图片字不再有口径差异，画布也从 2761 略缩到 2703px。CLI 对应 `--even-spacing --visual-gap 8 --danda-extra 3`。注意：`visual_gap` 是**墨迹边缘**间距，不是旧 `gap`（旧 gap 加在 advance 上，视觉上约 9px）。

## 6. 环境备忘

- cairosvg 在本机缺 cairo 系统库不可用；`resvg-py` 可用：`resvg_py.svg_to_bytes(svg_string=..., zoom=...)`。
- 装依赖用 `python -m pip install <pkg> -i https://pypi.tuna.tsinghua.edu.cn/simple`（直接 `pip install` 会装错到 C 盘）。
- vtracer Python API：`vtracer.convert_file(src, dst, config=cfg)`，不是 `convert_image_to_svg_py`。
