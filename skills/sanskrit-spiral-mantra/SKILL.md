---
name: sanskrit-spiral-mantra
description: 把梵文/悉昙/兰札咒语文档（docx 里梵字用特殊字体映射占位字、缺字用内嵌图片）排成顺时针由内而外的螺旋咒轮，输出 Illustrator 可直接打开的纯矢量 SVG。当用户要做「咒轮/螺旋梵字/陀罗尼排成圆形矢量图/梵字转 AI 矢量」时使用。
---

# 梵文螺旋咒轮生成

把 docx 里的梵咒排成顺时针、由内而外的螺旋咒轮 SVG。核心难点不是螺旋数学，而是两件事：

1. **梵字不是真 Unicode**——文档用 special font（如 `siddam 1.1.ttf`）把「占位汉字」映射成梵文字形，字体缺的字则用内嵌图片代替。必须从字体提取轮廓 + 把图片描摹，才能得到真正矢量。
2. **图片描摹极易出错**——vtracer 配置不对会让梵字变成黑块、只剩一个点、或字内部镂空被填实成黑团（用户反复纠正过四次）。最终方案：**弃用 vtracer，改用 cv2.findContours + evenodd**（见坑1）。

产出的 SVG 全是 `<path>`，无 `<image>` / `<text>` / 字体依赖，Illustrator「文件→打开」即可，再另存 `.ai`。

## 何时使用

- 用户要「螺旋纹咒轮」「咒轮」「把梵字按螺旋从内到外排列」。
- 用户有梵文/悉昙/兰札/陀罗尼的 docx，想转成 AI 能识别的矢量图。
- 文档里梵字依赖特殊字体、且夹杂缺字图片。

## 快速流程

```bash
source /e/DevRuntimes/env.sh   # Windows: . E:\DevRuntimes\env.ps1
python <skill>/scripts/build_spiral.py \
  --docx "D:\梵语\孔雀经诸陀罗尼.docx" \
  --assets ./assets --out ./output \
  --font ./assets/siddam_1.1.ttf \
  --mantra-idx 1,4,7,10,13,16 --title-idx 0,3,6,9,12,15
```

脚本自动完成：解包 docx 图片 → 二值化去底（`clean_*.png`）→ 提取字体字形轮廓 → cv2 轮廓法矢量化图片（带孔洞）→ 螺旋排布 → 每段一个 SVG。

先 `--preview 40` 只出前 40 单元验证外观，再全量生成。参数都可在命令行调：`--char-h` 字高、`--gap` 字距、`--r0` 起始半径、`--b` 螺旋增长系数（圈距≈2πb）、`--margin` 留白。

## 关键决策

| 事项 | 做法 |
|------|------|
| 梵字来源 | 占位汉字 → `cmap[ord(ch)]` 找字形 → fontTools `SVGPathPen` + `TransformPen(1,0,0,-1,0,0)` 提取轮廓并翻转 y（字体 y 向上，SVG y 向下）|
| 缺字图片 | PIL 二值化去白底得 `clean_*.png`（透明底黑字）→ `cv2.findContours(RETR_CCOMP)` 提取外轮廓+内孔 → 生成 **evenodd path**（输出必须带 `fill-rule="evenodd"`）。**不要用 vtracer**：color 模式把孔洞输成白 path，只取黑 path 会把字内部填实成黑团 |
| 排布 | 阿基米德螺旋 `r=r0+bθ`；弧长积分 `s=r0θ+bθ²/2` 反解 θ 定位；旋转角 `atan2(dy/dθ, dx/dθ)` 沿切线 |
| 对齐 | 文字字形 bbox 中心 与 图片 path 中心 `(w/2,h/2)` **都对准同一轨迹点**；图片与文字同高同间距 |
| SVG→PNG 预览 | 用 `resvg-py` 的 `svg_to_bytes(svg_string=, zoom=)`；**cairosvg 本机缺 cairo 库不可用** |

## 五个必踩的坑

**坑1：图片描摹反相 / 只剩一个点 / 中央填黑。**
vtracer 一路踩下来：透明底用 binary → 透明区变实心黑块；合成白底用 binary → 白底判成前景又是黑块；只取第一个 path → 取到白色背景，黑字丢失只剩一个随韵点；color + 只取黑 path → 黑字回来但**字内部镂空被填实成黑团**（兰札体等带封闭环的字全中招，用户反馈「把中央描黑了」）。**最终正解：弃用 vtracer，用 `cv2.findContours(mask, RETR_CCOMP, CHAIN_APPROX_SIMPLE)` 从二值 mask 提取轮廓+内孔，生成 evenodd path**（见脚本 `Vectorizer.image_path`）。另：段末的 `image1` 双竖线 / `image10` 单竖线是咒语终止符 danda，本来就是黑条，不要当错误修。

**坑2：文字和图片没串在同一条轨道。**
文字按「基线」贴线、图片按「中心」贴线，两套对齐混用会让图片梵字散在轨道外。正解：用 `BoundsPen` 算字形 bbox 中心 `cx=(x0+x1)/2, cy=-(y0+y1)/2`，和图片中心一起对准轨迹点。

**坑3：canvas 留白 / 圈距。**
圈距≈2πb，径向净空≈`2πb − char_h`（字高按 char_h 统一，字形 bbox 实测 ≤1.0em）。b 取值按用户偏好：4.8~5.0 圈几乎贴在一起（净空 4~5px，适合打印随身携带）、6~7 紧凑、9 略紧凑、9.6 透气、13 很疏。默认 9.6；真实名经 6131 字原用 b=9（圈距 56px），用户要求再紧凑后改为 b=5.0（圈距 31.4px、净空约 5.4px；等距排布后画布 2703px），已渲染确认不重叠。**b 不要低于 4.7**，否则净空 <3px，中心区域切线偏角会吃掉余量导致字面相碰。画布边长 `2*rmax + 2*margin`。

**坑4：文字用 advance、图片用墨迹宽 → 间距不统一；竖条 danda 后特别挤。**
旧版 step：`文字 = advance + gap`、`图片 = 图片墨迹宽 + gap`，两套口径混用。实测文字相邻墨迹边缘中位间距 9.34px，图片相邻 1.30~18px 波动，而 `image1`/`image10` 竖条后的边缘间距中位数只有 **1.24px、甚至负值（重叠）**。正解：加 `build(..., even_spacing=True, visual_gap=8.0, danda_keys=('image1','image10'), danda_extra=3.0)`，step 改为 `ink_i/2 + visual_gap + ink_{i+1}/2 + extra`，即**相邻字墨迹边缘恒等距**；danda 之后额外 +3px。实测所有普通相邻对间距恒为 8.0px、danda 后恒为 11.0px。墨迹宽用 `Vectorizer.glyph_ink_width()`（BoundsPen bbox），不能用 advance（含左右空白）。

详细原理与排错见 `references/gotchas.md`。

## 前置条件

- 梵文字体文件（如 `siddam 1.1.ttf`）；先确认字体 cmap 覆盖文档用到的占位字。
- 依赖：`python -m pip install lxml fonttools pillow opencv-python-headless resvg-py -i https://pypi.tuna.tsinghua.edu.cn/simple`（vtracer 已弃用，无需安装）
- 代码与运行都在 E 盘（用户约定）；`source /e/DevRuntimes/env.sh`。

## 交付前校验

- 每段 SVG 是合法 XML；无空 `<path>`；无 `<image>` / `<text>`。
- 渲染 PNG 目视确认：图片梵字完整（不是点/黑块）、串在轨道上、圈距合适。
- 若字里看到小圆点（随韵点 anusvara 等），那是梵文字母固有符号，属咒文内容，**不要删**（除非用户明确要求）。

## 后期按截图标记插入分隔符

用户在渲染图上用红笔/箭头标位置说「这里加个双竖条分隔符」时：
1. 用 PIL 读截图（**不要 `cv2.imread` 中文路径**），把红色标记像素抹白；
2. SIFT + BFMatcher(0.7) + RANSAC 求截图→预览 PNG 的 homography，把标记中心映射到预览坐标；
3. 按 `build()` 的 step 公式复算所有单元中心，取距目标最近的两个单元，在它们之间插入 `('I','image1.png')`（双竖条 danda）；
4. 先备份旧 SVG/PNG，再重生成并放大核对。项目脚本已支持 `build_one.py --insert-danda-after <序号>`。
5. **若用户随后给了一版新 docx，先用 `difflib.SequenceMatcher` diff 新旧 `parse_sequence` 序列**：手工插入的分隔符可能已被用户写回文档，此时不要重复传 `--insert-danda-after`。
6. **用户说「依旧重做覆盖」且路径未变时，不要假定源 docx 还是同一份**：先 `stat` 对比 docx 与上次 SVG 的 mtime。若 docx 更新过（本次就晚 8 分钟），按新内容重解包到**全新资产目录**（如 `assets_v4`），再 diff 序列确认增删；不要复用旧资产目录，以免混入已删除的图片。

## Source

从实践和反思提炼，用户明确要求固化为 skill。
- 项目脚本：`E:\WorkBuddyProjects\mantra-spiral\build_spiral.py`
- 输入实例：`D:\梵语\孔雀经诸陀罗尼.docx`（6 段）
- 提取日期：2026-12-09
