# sanskrit-spiral-mantra（skill 备份）

备份日期：2026-12-09

本目录是 WorkBuddy 用户级 skill `sanskrit-spiral-mantra` 的完整备份，包含：

- `SKILL.md`：skill 说明、五个必踩的坑、交付前校验
- `scripts/build_spiral.py`：通用生成器（docx → 纯 path 螺旋咒轮 SVG）
- `references/gotchas.md`：详细原理与排错记录

当前版本要点：

- 图片梵字矢量化弃用 vtracer，改用 `cv2.findContours(RETR_CCOMP)` + `fill-rule="evenodd"`，避免孔洞被填成黑团。
- 圈距 `≈2πb`；便携打印取 `b=5.0`（净空≈5.4px，b 下限 4.7）。
- 文字与图片字按**墨迹边缘**等距排布：`--even-spacing --visual-gap 8 --danda-extra 3`；竖条 danda 后额外 +3px。

恢复方式：把本目录复制到 `~/.workbuddy/skills/sanskrit-spiral-mantra/`。
