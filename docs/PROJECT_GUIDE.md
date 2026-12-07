# 小白龙桌宠二开增强版 · 项目开发与运维文档

> 本文档面向二次开发、美术皮肤制作、测试回归与日常迭代维护；原项目与授权边界详见根目录 [NOTICE.md](../NOTICE.md)，日常功能介绍见 [README.md](../README.md)。

---

## 1. 项目定位与来源边界

本仓库（`jyfjyta/codex-bailong-desktop-pet`）是基于 **[Wunsch2048/codex-bailong-desktop-pet](https://github.com/Wunsch2048/codex-bailong-desktop-pet)**（演进自 **[jingh12312-rgb/bailong-desktop-pet](https://github.com/jingh12312-rgb/bailong-desktop-pet)**）以及 **[Kki1ds/codex-bailong-desktop-pet](https://github.com/Kki1ds/codex-bailong-desktop-pet)** macOS 移植版持续二开的跨平台增强分支（macOS Apple Silicon + Windows 10/11 x64）。

| 资源类型 | 固定上游/仓库边界 | 源码常量位置 |
| --- | --- | --- |
| 应用自更新源 | `jyfjyta/codex-bailong-desktop-pet` | `app/app_updates.py` (`REPOSITORY`) |
| 经典白龙动画包下载源 | `Wunsch2048/codex-bailong-desktop-pet` | `app/app_updates.py` (`MATERIAL_REPOSITORY`) |
| 在线宠物商店素材库 | `hunmer/aboutme-pets` | `app/pet_store.py` (`STORE_REPO`) |

---

## 2. 仓库目录与核心模块架构

```text
codex-bailong-desktop-pet-1.0.1-mac.1/
├── app/
│   ├── enhanced.py                 # 增强版主入口（整合桌面宠物、双源状态联动、打字伴侣、更新器）
│   ├── version.py                  # 当前应用版本号（第三段满十进位，例如 1.0.8 -> 1.0.9 -> 1.1.0）
│   ├── desktop.py / desktop_core.py / desktop_settings.py / desktop_services.py
│   │                               # 主窗口画布、配置持久化、角色视觉高度与动画清单服务
│   ├── compact_bubble.py / quick_actions.py / quota_summary.py
│   │                               # 状态胶囊、展开卡片、快捷操作与四项额度概览
│   ├── antigravity_adapter.py      # Antigravity 桌面端适配（Hooks / brain 会话分析 / agy CLI 额度）
│   ├── pet_store.py / pet_store_ui.py
│   │                               # 在线宠物商店下载、按白龙标准高度对齐与管理界面
│   ├── app_updates.py / program_updates.py / program_update_apply.py
│   │                               # 应用内更新检查、SHA-256 校验与事务安装
│   ├── bundled_tls.py              # macOS 冻结包随包 TLS 根证书（certifi）与系统代理回退 + Windows OpenSSL 自检
│   ├── mac_input_hook.py / privacy_guard.py
│   │                               # macOS CGEventTap 全局键鼠同步与密码框防窥检测（被动只读、不落盘）
│   └── typing_companion/           # Live2D Q版机械键盘打字伴侣子系统
│       ├── __init__.py             # 皮肤注册表与控制器导出
│       ├── layout.py               # 280x236 逻辑画布、+9.65° 倾斜 65% 机械键盘与鼠标投影布局
│       ├── renderer.py             # 分层渲染、Spring 弹簧物理、5 向视线追踪与交互表情触发器
│       ├── controller.py           # 窗口事件桥接、键鼠事件节流与输入统计驱动
│       ├── skins.py                # 内置皮肤识别、自定义文件夹导入、触发表情 presets 与 AI 提示词模板
│       ├── speech_bubble.py        # 伴侣气泡（按人设边界开关，如 star_cat 不使用气泡）
│       └── assets/
│           ├── bongo_body_*.png / bongo_sclera.png / bongo_irises.png / bongo_eye_frame.png ...
│           └── skins/star_cat/     # 内置第二皮肤「星语猫娘（Gemini 娘）」
├── build_macos.py                  # macOS .app 与 .dmg 构建脚本（支持 --cards-only / --dmg / --sign / --release-version）
├── build_windows.py                # Windows x64 冻结包与 ZIP 构建脚本
├── tools/
│   ├── check_program_bootstrap.py  # 冻结/引导依赖与导入完整性自检
│   └── pyinstaller_keep_files.py   # PyInstaller 安全包装脚本（拒绝越界递归删除）
├── docs/                           # 开发文档与说明（含本文档 PROJECT_GUIDE.md）
└── .github/workflows/
    ├── checks.yml                  # push / PR 双端编译与核心单元测试门禁
    └── release-build.yml           # 手动 workflow_dispatch 双端发版流水线
```

---

## 3. Live2D 打字伴侣与皮肤资产规范

打字伴侣逻辑画布尺寸固定为 `280 × 236`（`app/typing_companion/layout.py` 中的 `COMPANION_W`、`COMPANION_H`），桌面端默认缩放与主宠白龙可视尺寸一致，书桌沿 `+9.65°`（右下倾斜）裁切以无缝衔接倾斜 65% 机械键盘。

### 3.1 内置皮肤

- **`bailong`（原版白龙）**：资源直接位于 `app/typing_companion/assets/`。
- **`star_cat`（星语猫娘 / Gemini 娘）**：资源位于 `app/typing_companion/assets/skins/star_cat/`，在 `v1.0.9` 中采用 **方案 A（星糖软萌版）** 全套 `1024×1024` 纯手绘重绘并降采样至 `512×512`。

### 3.2 `512×512` 透明 PNG 分层标准

| 文件名 | 用途说明 | 关键制作约束 |
| --- | --- | --- |
| `bongo_body_idle.png` | 静态待机立绘 | 底部按 `y = 313 + 0.1695 * x`（512px 口径 `+9.65°`）斜切，无键盘、无手臂、无白边杂点 |
| `bongo_body_blink.png` / `wink.png` / `starry.png` / `smug.png` / `happy.png` / `sleepy.png` | 正立耳切换表情 | 外轮廓、下颌曲线、刘海与领口与 `idle` **0px 像素级锁定**，切态不变形不跳动 |
| `bongo_body_angry.png` / `flustered.png` | 飞机耳 / 垂耳表情 | 替换顶部耳区时完整擦除原立耳残留，脸颊/下颌/领口与发饰仍锁定母版 |
| `bongo_body_shy.png` | 密码防窥捂眼表情 | 渲染器在 `shy` 态自动隐藏机械臂，直接展示含星辰袖口的双手手绘遮脸姿态 |
| `bongo_sclera.png` / `bongo_irises.png` / `bongo_eye_frame.png` | 5 向实时视线追踪三层 | 从母版原画无损分离；居中合成与 `idle` 眼眶 MAE `< 3.0`，支持最大 `±5.8px / ±3.8px` 平滑偏转且无黑洞/漏边 |
| `bongo_collar_front.png` | 前置领口遮罩（Layer 4） | 覆盖肩关节之上（保留下颌、胸前领口与两侧前发缕，左右肩窝精确留空供手臂自然穿出） |
| `bongo_paw_l.png` / `bongo_paw_r.png` | 独立鼠标抓握与敲键手臂 | 由肩关节弹簧动力学驱动旋转、按压与抬爪动作 |
| `bongo_drag_lifted.png` | 拎起摆荡立绘 | 拖拽悬空时展示 |
| `skin.json` | 皮肤元数据与交互人格 | 如 `star_cat` 配置 `"style": "tsundere_cat"`、`"privacy_text": "隐私保护 · 本喵没偷看！"`、`ear_zones` 及 `meow_text` 等 |

### 3.3 人设与商店角色视觉标准

- **`star_cat` 交互边界**：保持 **零对话气泡**（不加载闲聊语音泡）、**零点击音效**（不回退白龙音效），仅在 `angry` 态于耳侧弹出带描边的 Comic `喵~` 字效。
- **在线宠物商店视觉对齐**：新下载角色自动采样真实非透明身高与头顶留白，与主宠白龙保持一致的视觉高度与面板间距。

---

## 4. 双 AI 数据源与网络 / TLS 兼容设计

1. **Codex + Antigravity 双源联动**：
   - 支持读取本地 Codex / Antigravity 会话状态并安装官方 Hooks；
   - 额度同步优先通过 `agy usage --json` 与静默 `--settings` `statusLine` 探测获取 **Gemini** 与 **Claude & GPT** 四项额度窗口及重置倒计时，同时兼容 `elviscjn-cjn/antigravity-context-viewer`。
   - 登录认证优先应用内图形化浏览器完成，避免弹出多余命令行黑窗。
2. **macOS 冻结包 TLS 与代理兼容（`app/bundled_tls.py`）**：
   - 修复了早期 macOS PyInstaller 打包版运行期找不到 `/Library/Frameworks/Python.framework/.../cert.pem` 导致无法访问 GitHub 更新与宠物商店的问题。
   - `build_macos.py` 打包时收集 `certifi` 数据包（含 `cacert.pem`）；运行期 `ensure_ca_bundle()`、`default_ssl_context()` 与 `build_https_opener()` 按「环境变量 `SSL_CERT_FILE` → OpenSSL 默认路径 → `certifi.where()` → macOS 系统 PEM 候选路径」顺序自动定位根证书，并在未显式配置代理或仅设置 `NO_PROXY` 时补充合并 macOS `_scproxy` 系统网络代理。

---

## 5. 协作分工边界与日常迭代流程

> **重要协作边界约定**：在日常开发维护中，AI 助手**仅负责编写/提交代码（`git commit` / `git push`）以及直接构建安装新版到本机 `/Applications/小白龙.app`**。除非用户明确要求公开发版，**不主动触发 GitHub Actions Release 发布流水线，也不通过线上自动更新来验证改动**。

### 5.1 版本号与发版模板同步

- 每次代码变更并形成新迭代版本时：
  1. 递增 `app/version.py` 的 `VERSION`（第三段满十进位：`1.0.8` → `1.0.9` → `1.1.0`）；
  2. 同步更新 `.github/workflows/release-build.yml` 中的默认 `tag`、`release_version` 与 `release-notes.md` 当期说明，保证后续需要人工触发双端 Release 时可直接一键产出 5 件套。

### 5.2 Git 工作区与提交纪律

- 提交前始终使用 `git status --short` 核对变更范围；若工作区同时存在其他尚未收尾的实验性改动（例如本地 WIP 适配草稿），必须**显式按文件路径精确 `git add`**，不得使用 `git add -A` 误将无关文件合入提交。
- **严禁**将个人本地代码签名证书 SHA-1、个人姓名、用户配置目录、会话日志或打包缓存（`build/`、`release/`）提交到 Git 仓库。

### 5.3 构建与更新本机 `/Applications/小白龙.app`（Apple Development 签名流程）

为避免每次更新后 macOS 重新索要 **输入监控（Input Monitoring / TCC）** 权限或导致快捷键监听失效，本地构建优先动态选用本机钥匙串中稳定的 `Apple Development` 证书签名，并从干净的 `git archive HEAD` 快照导出构建（避免工作区未提交调试文件混入安装包）：

```bash
REPO="/Users/apple/Public/develop/组件开发/桌宠/codex-bailong-desktop-pet-1.0.1-mac.1"
VER=$(sed -n "s/VERSION *= *['\"]\([^'\"]*\)['\"]/\1/p" "$REPO/app/version.py")
STAMP=$(date +%Y%m%d-%H%M%S)
STAGE="/tmp/bailong-clean-build-${VER}-${STAMP}"

# 1. 从已提交的 HEAD 导出干净源码并确认版本号与证书
mkdir -p "$STAGE"
git -C "$REPO" archive HEAD | tar -x -C "$STAGE"
SIGN_ID=$(security find-identity -v -p codesigning | awk -F'"' '/Apple Development:/{print $2; exit}')
test -n "$SIGN_ID"

# 2. 使用仓库 .venv 打包仅卡片版 .app（内置 certifi TLS 与全部打字伴侣皮肤）
(cd "$STAGE" && "$REPO/.venv/bin/python" build_macos.py --cards-only --release-version "$VER" --sign "$SIGN_ID")
NEW_APP=$(echo "$STAGE"/release/macos-*/小白龙.app)

# 3. 校验签名与随包 CA 证书
codesign --verify --deep --strict --verbose=2 "$NEW_APP"
find "$NEW_APP" -name 'cacert.pem' | grep -q 'cacert.pem'
defaults read "$NEW_APP/Contents/Info.plist" CFBundleShortVersionString

# 4. 替换本机 /Applications/小白龙.app 并维护 LaunchServices 与废纸篓清理（不使用 rm -rf）
pkill -x "小白龙" || true
sleep 1
LSREG="/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"
"$LSREG" -u "$NEW_APP"
TRASH_OLD="$HOME/.Trash/bailong-old-${STAMP}"
TRASH_BUILD="$HOME/.Trash/bailong-build-${VER}-${STAMP}"
mkdir -p "$TRASH_OLD" "$TRASH_BUILD"
[ -d "/Applications/小白龙.app" ] && mv "/Applications/小白龙.app" "$TRASH_OLD/小白龙.app"
ditto "$NEW_APP" "/Applications/小白龙.app"
mv "$STAGE" "$TRASH_BUILD/"
"$LSREG" -f "/Applications/小白龙.app"

# 5. 最终唯一性校验与启动
codesign --verify --deep --strict /Applications/小白龙.app
mdfind "kMDItemFSName == '小白龙.app'"
open -a /Applications/小白龙.app
```

---

## 6. 自动化测试与质量门禁

在 `codex-bailong-desktop-pet-1.0.1-mac.1` 根目录使用仓库虚拟环境 `.venv/bin/python` 运行（与 `.github/workflows/checks.yml` 对齐）：

```bash
# 1. 全量字节码编译检查
.venv/bin/python -m compileall -q app tools build_macos.py

# 2. macOS 离线无界面核心回归测试（含打字伴侣、宠物商店、TLS/更新器与 Antigravity 联动）
QT_QPA_PLATFORM=offscreen PYTHONPATH=app .venv/bin/python -m unittest \
  test_macos_codex test_live_unix test_mac_platform_services test_mac_full_screen \
  test_antigravity_linkage test_typing_companion test_windows_adaptation \
  test_pet_store test_app_updates test_release_version app.test_shortcuts_startup

# 3. 引导与依赖完整性自检（仅 Windows 门禁使用，依赖 .NET C# 编译器 `csc.exe`）
QT_QPA_PLATFORM=offscreen PYTHONPATH=app .venv/bin/python tools/check_program_bootstrap.py
```

---

## 7. 版本演进速查（`v1.0.3` → `v1.1.2`）

| 版本 | 核心更新内容 |
| --- | --- |
| `v1.0.3` | 接入打字伴侣皮肤与多表情触发配置、Inline Provider UI 与独立分支更新器 |
| `v1.0.4` | 上线在线宠物商店（`pet_store`）、初版内置 `star_cat` 皮肤、自定义皮肤导入与四边吸附贴边 |
| `v1.0.5` | 强化 `star_cat` 人设、修复 Antigravity 额度解析与图形化浏览器登录、兼容 Context Meter |
| `v1.0.6` | 在线商店角色按原版白龙标准做可视身高与面板间距像素级对齐 |
| `v1.0.7` | 提亮 `star_cat` 异色瞳、移除对话气泡与点击语音、保持仅生气触发 `喵~` 字效 |
| `v1.0.8` | 随包内置 `certifi` TLS 根证书与 macOS `_scproxy` 系统代理回退，修复 GitHub 更新与商店连接 |
| `v1.0.9` | **方案 A** 全套 10 表情 100% 纯手绘重制 `star_cat`（0% 脸型位移 + 5 向原画眼眸分离）与本文档 `docs/PROJECT_GUIDE.md` 上线 |
| `v1.1.0` | 修复 `star_cat` `bongo_collar_front.png` 顶边偏高及透明边界混黑导致的嘴部横线瑕疵 |
| `v1.1.1` | 启用 OpenSSL `OP_IGNORE_UNEXPECTED_EOF` 兼容，为角色商店、经典白龙动画包与应用更新增加自动重试与断点续传 |
| `v1.1.2` | 恢复 `star_cat` 炸毛飞机耳双虎牙+噗气云生气态（`angry`），修复 `wink` 左眼上方残影重影睫毛 |
