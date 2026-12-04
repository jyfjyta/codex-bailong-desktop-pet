# Gemini 星语猫娘（`star_cat`）角色人格、专属表情与互动重塑设计方案

- **日期**：2026-12-04
- **范围**：内置打字伴侣皮肤 `star_cat`（ZipZipPipe 原设 Gemini 星语猫娘 / “哈基米”）的 **灵动猫猫眼待机图与五向眼动分层重切 + 9 套动态表情与拎起立绘重绘**、数据驱动皮肤人格配置（`skin.json` `persona`）、猫娘专属交互与「单击喵一下」音画反馈、粒子特效、独立轻量化漫画小气泡与傲娇短句接入。
- **状态**：已获用户确认并补充两项最终要求（待机去死鱼眼改灵动猫眼、单击增加「喵一下」效果），转入实施计划（`docs/superpowers/plans/2026-12-04-star-cat-persona-overhaul.md`）。

---

## 1. 意图与背景（Intent & Why）

当前 `v1.0.4` 已完成 `star_cat` 的 V6 糯米团子基础骨架、五向眼动分层与三瓣馒头猫爪，用户已认可待机外观（`bongo_body_idle.png`）。但现阶段的 9 套动态表情、拎起立绘与所有交互行为仍沿用白龙娘（淡定、慵懒、温柔龙娘）的模板，甚至隐私保护罩仍写死 `隐私保护 · 白龙已闭眼`。

结合画师 **ZipZipPipe** 原设 Gemini 猫娘（用户提供的 5 张参考图）、`lmy414/ai-chan-sheets` 表情差分及 `Monokumakuki/Antigravity-Star-Suite` 社区语料，星语猫娘的核心人格是：
- **傲娇自称「本喵」**：嘴硬心软、极爱听夸夸，一被夸尾巴就翘上天（`被你这么一夸，本喵的尾巴都要翘上天啦！` / `再夸一句也不是不行……`）。
- **奶凶炸毛哈气**：被惹急、屡次逗戳、长时间乱揪耳朵或遇到报错时不是温和鼓嘴，而是**飞机耳/炸毛竖耳 + 露小虎牙张嘴「哈！」+ 尾巴炸毛**。
- **娇气委屈瀑布泪**：受委屈或狂按退格时变成**垂耳 + 眯眼水蓝瀑布泪柱 + 委屈波浪嘴**（呼应“我的脑袋都用来想你了，你竟然说我笨”名场面）。
- **天然呆间歇“降智”反差萌**：发呆/打盹时像突然掉线的哈基米小猫，与平时的聪明傲气形成反差。
- **猫耳是情绪核心**：耳朵随情绪做出竖耳、外展、飞机耳、垂耳、耳尖泛红微折等姿态变化。

本次改造的目标，是让切换到 `star_cat` 时从**视觉表情、触控手感、粒子反馈到小气泡短句**都成为独立完整的“星语猫娘”，同时**完全不破坏白龙娘的既有体验**，并把人格能力沉淀成通用的 `skin.json` 扩展协议。

---

## 2. 目标、非目标与反目标（Goals, Non-Goals, Anti-Goals）

### 目标（Goals）
1. **数据驱动的皮肤人格协议（`skin.json` `persona`）**：定义可校验、可回退的 `persona` 字段，涵盖人格风格、隐私罩文案、猫耳热区、皮肤默认触发偏好、粒子主题与按事件分类的短句台词池；未配置时 100% 回退到白龙默认行为。
2. **重绘 11 张猫娘灵魂美术资产 + 重切眼动三层**：保留 V6 已核准的糯米团子头身骨架、`bongo_collar_front.png` 和三瓣馒头猫爪，按 Gemini 星语猫娘性格重绘 **灵动猫猫眼待机图（`bongo_body_idle.png`，去掉白龙式平直死鱼眼）并重新像素级切出五向眼动三层（`bongo_sclera.png` / `bongo_irises.png` / `bongo_eye_frame.png`）**，同时彻底重绘其余 **9 套动态表情** 与 **`bongo_drag_lifted.png`**。
3. **猫娘专属互动状态机**（仅在 `persona.style == "tsundere_cat"` 激活）：
   - **单击「喵一下」效果**：单次轻点触发弹性一跳 + 弹出漫画风格 **`喵~`** 粒子 + 播放轻柔原创合成小猫 **`meow.wav`**（遵循静音与隐私开关）+ 弹出猫娘傲娇回应小气泡；
   - **猫耳热区（`ear`）**：轻摸/悬停触发微抖与傲娇脸红抗议（`ear_touch`）；**持续挠耳超过 1.2 秒**惹毛触发飞机耳「哈！」（`poke_hiss`）；
   - **两段式傲娇摸头**：刚摸头先傲娇偷笑（`smug` + `head_tsundere`），持续顺毛达阈值才软化成满足呼噜（`happy` + `♪` 音符 + `head_purr`）；
   - **屡次逗戳惹毛「哈气！」**：保留现有「双击查额度 + 三击隐藏」不冲突，**6.0 秒内累计单击逗她 3 次**即触发飞机耳露虎牙「哈！」（`angry` + `哈!` 粒子 + 轻颤 + `poke_hiss`）；
   - **挠下巴呼噜（`cheek`）**：触发 `>ω<` 撒娇（`wink`）+ 爱心/`♪` 音符 + `chin_scratch`；
   - **拎后颈拖拽挣扎**：奶凶飞机耳抱键盘 + 炸毛大猫尾立绘 + 抗议小气泡（`drag_lifted`）；
   - **狂按退格 7 次**：对未手动改过退格触发的用户，星语猫娘默认触发**垂耳瀑布泪（`flustered` + `tear` 粒子 + `backspace_spam`）**（白龙仍保持 `angry`）；
   - **猫娘空闲小剧场**：偶发猫耳轻抖（`ear_flick`）与降智放空发呆（`derp_stare`）。
4. **独立轻量级漫画小气泡（`CompanionSpeechBubble`）**：悬浮在猫娘头顶/耳侧、完全鼠标穿透（不挡点击/拖拽/桌面操作）、自动避开 `CompactBubble` 状态卡片、支持拖拽拎起跟随，在 `mini` 胶囊模式与活跃 AI 会话下也能清晰展示猫娘短句，并严格遵守 `bubble`、`commentary`、`self_talk`、`talk_quiet` 与 `privacy_mode` 开关。
5. **专属隐私罩与主题粒子**：隐私模式自动显示 `隐私保护 · 本喵没偷看！`；新增 `哈!`（`hiss`）、`♪`（`note`）、`💧`（`tear`）与四芒星 `✦` 粒子。
6. **完整回归与视觉验收**：补充自动化单元测试与 16 态视觉校验图。

### 非目标（Non-Goals）
- 不修改白龙娘（`bailong`）的任何立绘、默认触发映射、隐私文案（仍为 `隐私保护 · 白龙已闭眼`）或交互手感。
- 不修改已获用户确认的 `star_cat` V6 糯米团子头身轮廓、衣领遮罩（`bongo_collar_front.png`）与三瓣馒头猫爪图片。
- 不新增超越现有 10 槽位的额外表情枚举，不让设置页「互动触发」下拉列表膨胀。
- 不修改现有「双击查额度」「三击隐藏桌宠」快捷键逻辑，不破坏 `CompactBubble` 状态栏/会话列表/配额卡布局与测试。
- 不引入第三方版权音频或在线依赖（`star_cat/meow.wav` 为纯数学合成原创轻柔猫叫音效，无任何外部授权风险）。

### 反目标（Anti-Goals）
- **不能骚扰专注工作**：在 `bubble=False`、`commentary=False`、`privacy_mode=True`、桌宠隐藏或贴边休眠时，绝不弹出互动小气泡；被动闲聊（`self_talk`）在 `talk_quiet=True` 且 AI 正在执行任务时严格静默。
- **不能阻挡鼠标操作**：独立漫画小气泡必须设为 `WindowTransparentForInput` 鼠标穿透，且不抢焦点（`WindowDoesNotAcceptFocus`）。
- **不能破坏角色对齐与一致性**：重绘后的 9 套表情必须与 `bongo_body_idle.png` 保持同一 512×512 头部锚点、脸型、肩颈与 `9.65°` 桌面底切线（仅允许猫耳随情绪折/垂/炸毛，禁止整头缩放漂移或遮挡衣领）。
- **不能覆盖用户自定义设定**：用户手动修改过的 `tc_trigger_expressions` 或 `talk_lines` 一律优先保留。

---

## 3. 约束条件（Constraints）

- **美术与几何硬约束**：
  - 9 套表情为 `512×512` 透明 PNG，线稿统一 `#3a2d4a`，异色瞳严格锁定 **画面左侧（角色右眼）粉洋红 `#e05b98`、画面右侧（角色左眼）琥珀金 `#f0b338`**，四芒星发夹与蝴蝶结固定在画面右侧，藏青星空露肩领口与 `bongo_collar_front.png` 像素级重合。
  - `bongo_drag_lifted.png` 为 `512×512` 透明 PNG，全身 Q 版被拎后颈姿态，头顶居中留出后颈悬挂锚点。
- **代码与跨平台约束**：
  - 兼容 macOS 与 Windows，支持 `QT_QPA_PLATFORM=offscreen` 无头测试。
  - 无 `persona` 字段的老皮肤与自定义导入皮肤完全向后兼容；自定义目录的 `skin.json` 若含合法 `persona` 则保留生效。
- **发版纪律约束（`AGENTS.md`）**：
  - 仅在用户验收完视觉与交互并要求发版时，递增版本号至 `1.0.5` 并同步 `.github/workflows/release-build.yml`；严禁提交个人签名证书 SHA-1。

---

## 4. 方案选型记录（Approaches）

在讨论阶段对比了三种架构方案，并经独立可行性审查确认了两项关键交互决议：
1. **架构选型 — 方案 A（用户已选定）**：数据驱动的 `skin.json` `persona` 配置 + 保持 1:1 表情槽位（相较硬编码特判的方案 B 更易扩展且白龙零耦合，相较扩充至 12–13 槽位的方案 C 更克制、设置页不臃肿）。
2. **短句展示载体 — 选项 1A（用户已选定）**：独立轻量化漫画小气泡（`CompanionSpeechBubble`），解决用户默认 `mini` 胶囊态、活跃会话列表及拖拽隐藏状态下 `CompactBubble` 吞掉短句的问题，且零改动 `CompactBubble` 既有逻辑。
3. **哈气手势防冲突 — 选项 2A（用户已选定）**：保留「双击查额度 + 三击隐藏」不破坏肌肉记忆；改为 **6.0 秒内累计单击 3 次** 或 **持续挠猫耳 > 1.2 秒** 触发飞机耳「哈！」。

### 我方补充定夺的技术细节（Builder Calls，请审阅确认）
- **皮肤级默认触发（`persona.default_triggers`）**：在 `desktop_core.py` 新增轻量字段 `tc_trigger_overrides`（仅记录用户显式改过的触发键，对老配置文件中等于默认值的键视为未自定义），这样切换到 `star_cat` 时 `backspace_spam` 自动生效为 `flustered`（垂耳瀑布泪），切回白龙自动保持 `angry`；一旦用户在设置里改过某项触发，永久以用户设置为准。
- **美术参考源与生成管线**：直接以本次对话已留存的 5 张用户参考图 + `ai-chan-sheets` 表情参考 + V6 `bongo_body_idle.png` 作为锚点，通过本环境 `image-generator` 子代理进行 img2img 精绘，再用确定性 PIL 抠图/色键与 V6 坐标对齐脚本输出全部 10 张 512×512 透明 PNG，并生成 16 态总览校验图供你肉眼验收。

---

## 5. 详细设计（Detailed Design）

### 5.1 `skin.json` `persona` 数据结构与归一化（`app/typing_companion/skins.py`）

在 `skin.json` 新增可选顶层对象 `persona`，通过 `normalize_skin_persona(raw, skin_id=...)` 归一化后随 `resolve_skin()` 的 `meta['persona']` 透传给渲染器与控制器。

```json
{
  "id": "star_cat",
  "name": "星空猫娘（内置）",
  "author": "Bailong",
  "description": "Gemini 星语猫娘 · 傲娇爱夸夸、飞机耳哈气与猫耳互动",
  "body_size": 512,
  "persona": {
    "style": "tsundere_cat",
    "display_name": "本喵",
    "privacy_text": "隐私保护 · 本喵没偷看！",
    "click_sound": "meow.wav",
    "default_triggers": {
      "backspace_spam": "flustered"
    },
    "ear_zones": [
      { "cx": 0.290, "cy": 0.172, "r": 0.088 },
      { "cx": 0.776, "cy": 0.199, "r": 0.088 }
    ],
    "particles": {
      "meow_text": "喵~",
      "hiss_text": "哈!",
      "purr_symbol": "♪",
      "spark_symbol": "✦",
      "tear_symbol": "💧"
    },
    "lines": {
      "click": ["..."],
      "poke_hiss": ["..."],
      "ear_touch": ["..."],
      "head_tsundere": ["..."],
      "head_purr": ["..."],
      "chin_scratch": ["..."],
      "drag_lifted": ["..."],
      "backspace_spam": ["..."],
      "ai_complete": ["..."],
      "ai_error": ["..."],
      "idle_talk": ["..."]
    }
  }
}
```

**归一化与默认值规则**：
- `style`：仅允许 `'default'` 或 `'tsundere_cat'`，未知值回退 `'default'`。
- `privacy_text`：非空字符串（裁剪至 24 字以内）；`skin_id == 'bailong'` 缺省 `'隐私保护 · 白龙已闭眼'`，其他皮肤缺省 `'隐私保护 · 已闭眼遮挡'`。
- `default_triggers`：仅保留合法的触发键与合法表达式代码，合并时只填补**未被用户显式覆写**的键。
- `ear_zones`：最多 4 个 `{cx, cy, r}` 归一化圆（`cx/cy ∈ [0, 1]`, `r ∈ [0.02, 0.25]`）；`style == 'default'` 时默认空列表。
- `lines`：每个事件键限制最多 40 条短句，每条裁剪至 80 字以内；非法类型忽略。
- `import_skin()` 导入目录时若源 `skin.json` 含 `persona`，原样校验并保留。

### 5.2 10 张猫娘专属美术资产规格与参考源（`app/typing_companion/assets/skins/star_cat/`）

**参考锚点路径**（本机已就位）：
- 轮廓与骨架锚点：`app/typing_companion/assets/skins/star_cat/bongo_body_idle.png`、`bongo_collar_front.png`
- 用户参考图 1（委屈瀑布泪）：`/Users/apple/.gemini/antigravity/brain/c3e84c92-aa49-4cd2-b75f-d8778d42b893/.user_uploaded/media_1796174441773_f9b80a2c.jpg`
- 用户参考图 2（炸毛哈气露虎牙）：`/Users/apple/.gemini/antigravity/brain/c3e84c92-aa49-4cd2-b75f-d8778d42b893/.user_uploaded/media_1796174444449_eeae3af4.jpg`
- 用户参考图 3（`>ω<` 露虎牙撒娇）：`/Users/apple/.gemini/antigravity/brain/c3e84c92-aa49-4cd2-b75f-d8778d42b893/.user_uploaded/media_1796174445751_04988fcd.jpg`
- 用户参考图 4（三视图全身服设与大猫尾）：`/Users/apple/.gemini/antigravity/brain/c3e84c92-aa49-4cd2-b75f-d8778d42b893/.user_uploaded/media_1796174447043_3ff9b801.jpg`
- 用户参考图 5（傲娇 `:3` 夸夸翘尾巴）：`/Users/apple/.gemini/antigravity/brain/c3e84c92-aa49-4cd2-b75f-d8778d42b893/.user_uploaded/media_1796174448084_8abdf132.jpg`
- 社区表情差分参考：`/Users/apple/.gemini/antigravity/brain/c3e84c92-aa49-4cd2-b75f-d8778d42b893/scratch/gemini_expr_sheet.jpg`

**生成与对齐管线**：分批调用 `image-generator` 子代理（每次传入 V6 `bongo_body_idle.png` + 对应参考图作为风格/表情参考）→ 使用 PIL 脚本自动去纯白底、按 V6 头宽与底切线精确对齐、校验 `bongo_collar_front.png` 贴合度 → 渲染 16 态总览图肉眼复核。

| 槽位文件 | 情绪定位 | 猫耳姿态 | 五官与猫娘特色细节 | 参考锚点 |
|---|---|---|---|---|
| `bongo_body_idle.png` (+ 重切 `sclera`/`irises`/`eye_frame`) | 灵动猫猫待机 | 精神自然竖起 | **去掉平直死鱼眼横杠**，改为明亮微翘的灵动猫猫大眼（柔和上扬眼尾睫毛、粉金异色果冻高光瞳）+ 轻柔可爱小猫嘴 `:3` | 参考图 3 / 5 + V6 骨架 |
| `bongo_body_blink.png` | 自然眨眼 / 轻睡 | 柔和微放平 | 弯柔闭眼睫毛 + 轻轻上扬的 `:3` 小猫嘴 | V6 柔化 |
| `bongo_body_happy.png` | 顺毛满足 / 大笑 | 竖耳微微外展显雀跃 | 弯月笑眼 + 粉嫩腮红 + 张口露出**一颗可爱小虎牙**的 `>ω<` 开心猫笑 | 参考图 3 |
| `bongo_body_wink.png` | 挠下巴撒娇 / 俏皮 | 一耳略歪增加俏皮感 | 单眼紧眯成 `>`，另一眼保留清晰异色瞳高光 + 小猫嘴 `:3` 带一点小虎牙或小粉舌尖 | 参考图 3 / 5 |
| `bongo_body_angry.png` | 惹毛哈气 / AI 报错 | **压低飞机耳 + 耳毛微炸** | 锐利猫瞳微缩（左粉右金）+ 倒八字眉 + 张嘴露**双颗小虎牙「哈！」** + 额侧红青筋 💢 与白气蒸汽 | 参考图 2 |
| `bongo_body_flustered.png` | 委屈控诉 / 退格崩态 | **双耳委屈向下垂** | 眯紧委屈泪眼 + 两条 Q 版**水蓝色瀑布泪柱** + 颤抖波浪委屈嘴 + 小汗滴 | 参考图 1 |
| `bongo_body_smug.png` | 傲娇得意 / 等夸夸 | **双耳得意竖直微翘** | 半眯自信挑眉异色瞳 + 标志性 **`:3` 傲娇猫猫偷笑嘴** + 脸颊微微得意红晕 | 参考图 5 |
| `bongo_body_starry.png` | AI 完成 / 星星眼期待 | 双耳精神竖起 | 双眸闪烁**多面体四芒星炫彩高光**（粉/金双色基底）+ 期待张嘴猫笑 + 脸侧微光四芒星 | Gemini 四角星 |
| `bongo_body_sleepy.png` | 犯困 / 天然呆“降智” | 半垂懒洋洋猫耳 | 半睁迷糊失焦异色瞳 + 呆萌微张小圆嘴（“脑袋离线中”的哈基米发呆感）+ 轻柔 `Zzz` | 哈基米降智梗 |
| `bongo_body_shy.png` | 隐私模式 / 害羞捂眼 | **耳尖泛红向内微折** | 藏青金边星袖双爪举在眼前掩面，**从指缝偷偷露出一点泛红眼角** + 强烈脸红斜线 | 隐私“没偷看” |
| `bongo_drag_lifted.png` | 拖拽拎后颈 | **飞机耳炸毛** | 512×512 全身 Q 版被拎后颈悬空，紧抱迷你紫白键盘，**露小虎牙奶凶抗议**，身后**蓝紫粉渐层蓬松大猫尾炸毛翘起** | 参考图 2 / 4 |

> **未改动资产**：`bongo_collar_front.png`、`bongo_paw_l.png`、`bongo_paw_r.png` 保持 V6 核准版本不变；`bongo_sclera.png` / `bongo_irises.png` / `bongo_eye_frame.png` 根据新版灵动猫眼 `bongo_body_idle.png` 重新像素级校准切出。

### 5.3 猫娘专属互动状态机与视觉特效（`app/typing_companion/renderer.py`）

新增 `self.persona: dict`（在 `set_skin()` 时加载）、`self.ear_energy`、`self._ear_stroke_started_at`、`self._head_stage`（`0` 静态 / `1` 傲娇段 / `2` 呼噜段）以及纯内存事件列表 `self._persona_events: list[str]`（供 `controller.py` 通过 `drain_persona_events()` 消费）。

1. **猫耳热区（`hover_zone` & `hit_test` & `on_ear_stroke`）**：
   - 当 `persona['ear_zones']` 非空且未处于侧边探头/隐私模式时，将每个 `{cx, cy, r}` 映射到逻辑坐标 `(CHAR_ORIGIN_X + shift_spring.x + cx * CHAR_DRAW_W, CHAR_ORIGIN_Y + bob + cy * CHAR_DRAW_H)`，在 `hit_test()` 与 `hover_zone()` 中**优先于 `'head'` 检测**，命中返回 `'ear'`。
   - `on_ear_stroke(dx, dy, now)`：
     - 累积 `ear_energy`（0..1）并对 `pet_lean_spring` 施加高频轻微反方向抖动（模拟猫耳敏感微颤），触发短时 `smug`（脸颊微红）并发射 `'ear_touch'` 事件；
     - 追踪连续摸耳时长：若在 0.45s 间隙内持续挠耳累计超过 **`1.2s`**，直接进入**炸毛哈气**（调用 `_trigger_cat_hiss(now)`：切 `angry` 2.6s + 机身颤抖 + `hiss` 粒子 `"哈!"` + 清零 `ear_energy` + 发射 `'poke_hiss'` 事件）。
   - `desktop.py` 在 `zone in ('ear', 'head', 'cheek')` 时显示 `OpenHandCursor`。

2. **两段式傲娇摸头（`on_head_stroke` & `choose_expression`）**：
   - `persona.style == 'default'`（白龙）：保持现有逻辑不变。
   - `persona.style == 'tsundere_cat'`（星语猫娘）：
     - 若 `trigger_expressions['head_stroke'] == 'none'`，不触发表情。
     - `0.22 < pet_energy < 0.62`（**傲娇段**）：返回 `'smug'`；首次跨入该段时发射 `'head_tsundere'` 事件。
     - `pet_energy >= 0.62`（**软化呼噜段**）：返回配置的 `head_stroke` 表情（默认 `'happy'`），间歇生成 `'note'`（`♪`）与 `'heart'` 粒子；首次跨入该段时发射 `'head_purr'` 事件。
     - 当 `pet_energy` 回落到 `<= 0.12` 时重置 `_head_stage = 0`。

3. **单击「喵一下」与屡次逗戳惹毛「哈气！」（`on_pet_click`）**：
   - 保持 `desktop.py` 现有「双击查额度」与「三击隐藏桌宠」完全不变；
   - 在 `on_pet_click(now)` 中（仅单击通过防抖后进入）：
     - 若 `trigger_expressions['click'] == 'none'`，直接返回 `'none'`；
     - 当 `persona.style == 'tsundere_cat'` 时，维护最近 **`6.0s`** 窗口内的有效单击时间戳（`self.click_timestamps`）：
       - 第 1、2 次：照常按配置触发随机表情 + 轻快弹性一跳（`bob_spring.kick(-11.0)`、`squash_spring.kick(-2.2)`）+ 在耳颊旁生成漫画风 **`喵~`** 粒子（`kind='meow'`）+ 播放皮肤专属轻柔猫叫 `meow.wav`（遵循 `sound` 与隐私开关）+ 发射 `'click'` 事件弹傲娇回应小气泡；
       - **达到第 3 次时**：清空窗口，调用 `_trigger_cat_hiss(now)`（强制 `angry` 2.8s + `angry_shiver` + 生成 `'hiss'` 粒子 `"哈!"` + 发射 `'poke_hiss'` 事件）。

4. **挠下巴呼噜（`on_cheek_stroke`）**：
   - 猫娘模式下跨过 `cheek_energy > 0.22` 阈值时发射 `'chin_scratch'` 事件，并伴随 `'note'`（`♪`）与 `'heart'` 粒子。

5. **拎后颈拖拽 & 退格瀑布泪 & 猫娘空闲小剧场**：
   - `set_dragging(True)` 从非拖拽转为拖拽（且非贴边探头）时，猫娘模式发射 `'drag_lifted'` 事件。
   - 7 次退格触发 `backspace_spam` 时，猫娘模式发射 `'backspace_spam'` 事件；且在 `trigger_flustered()` 时，猫娘模式额外生成 1–2 个 `'tear'` 水蓝泪滴粒子。
   - `_step_idle_vignettes()` 在猫娘模式下新增 `ear_flick`（0.55s 轻量左右微抖）与 `derp_stare`（1.8s 切换到 `sleepy` 放空发呆）。

6. **动态隐私保护罩与主题粒子**：
   - `_draw_privacy_shield_local()` 使用 `self.persona['privacy_text']`，根据 `QFontMetricsF.horizontalAdvance` 自适应徽章宽度（上限不超出键盘边框）。
   - `_draw_particles()` 新增 `'meow'`（带 `#3a2d4a` 描边与柔粉/淡紫填充的漫画字 `喵~`）、`'hiss'`（带 `#3a2d4a` 描边与白底衬影的玫红漫画字 `哈!`）、`'note'`（蓝紫音符 `♪`）、`'tear'`（水蓝泪滴）渲染；`'spark'` 使用 `persona['particles']['spark_symbol']`。

### 5.4 独立轻量化漫画小气泡（`app/typing_companion/speech_bubble.py`）与门控仲裁

新增独立轻量化窗口组件 `CompanionSpeechBubble(QWidget)`，由 `TypingCompanionController` 持有与驱动，**完全独立于 `CompactBubble`**。

- **外观与交互特性**：
  - 标志性漫话圆角胶囊（柔白微紫背景 `#fcfaff` + `1.6px` `#3a2d4a` 深紫描边 + 指向猫娘方向的小三角尖角 + 淡紫星点装饰），支持短句自动换行（最大宽 ~210px，1–2 行）。
  - 窗口标志：`FramelessWindowHint | Tool | WindowDoesNotAcceptFocus | WindowTransparentForInput`（并随 `pet.settings['on_top']` 同步 `WindowStaysOnTopHint`），macOS 下复用与 `Pet` 一致的无聚焦浮层行为，**绝不拦截鼠标点击/拖拽或抢夺键盘焦点**。
  - 轻量渐显（140ms）与自动淡出（3.2s–4.2s），支持随桌宠窗口移动实时贴位（拖拽拎起时能跟着猫娘一起晃！）。
- **智能避让定位**：
  - 默认锚定在猫娘头顶右上/左上侧（耳畔上方）；若检测到 `pet.bubble`（状态卡片/迷你胶囊）当前可见且矩形重叠，自动翻转到另一侧或下方/更上方避让，并钳制在当前屏幕 `availableGeometry()` 之内；在贴边探头（`peek_edge != 'none'`）时朝屏幕内侧展开。
- **硬性静默与门控规则（`controller.py`）**：
  - 满足以下任一条件立即静默（且若已显示则立刻隐藏）：
    1. `renderer.privacy_mode` 为 `True`；
    2. `pet.settings.get('bubble', True)` 为 `False`；
    3. `pet.settings.get('commentary', True)` 为 `False`；
    4. `pet` 不可见或 `_desktop_hidden` 为 `True`；
    5. 当前皮肤的 `persona['lines'].get(event_key)` 为空。
  - **冷却与去重**：
    - `ear_touch` / `head_tsundere` / `head_purr` / `chin_scratch` / `drag_lifted` / `backspace_spam`：共享 3.5s 全局最小间隔（同事件连续两次不重复同一句）；
    - `poke_hiss`：2.0s 冷却且可立即顶替普通气泡；
    - `click`：2.2s 冷却；
    - `ai_complete` / `ai_error`：高优先立即展示（3.8s–4.5s），且在 `desktop.py` `on_activity()` 仍保持原有系统通知与状态卡逻辑不破坏。
  - **空闲自言自语（`self_talk`）**：
    - 当 `typing_companion=True`、`self_talk=True` 且 `settings['talk_lines'] == DEFAULTS['talk_lines']`（用户未手动改写默认台词）且激活皮肤提供 `persona['lines']['idle_talk']` 时，在 `desktop.py` `_move_frame()` 遵循现有 `talk_min`/`talk_max`/`talk_quiet`/`busy` 条件，通过 `CompanionSpeechBubble` 展示一条猫娘傲娇闲聊（不再被 `mini` 模式吞掉）；白龙或用户自定义 `talk_lines` 走原链路不变。

### 5.5 皮肤级默认触发处理（`app/desktop_core.py`, `app/desktop_settings.py`, `app/typing_companion/controller.py`）

- `desktop_core.py` 的 `DEFAULTS` 新增 `tc_trigger_overrides: {}`（字典，仅记录用户主动修改并保存的触发器键，如 `{"backspace_spam": "angry"}`）。
- 兼容迁移：加载老 `settings.json` 时，若缺少 `tc_trigger_overrides`，自动把 `tc_trigger_expressions` 中**不等于** `DEFAULT_TRIGGER_EXPRESSIONS` 的键记入 `tc_trigger_overrides`（保留老用户的真实自定义），等于全局默认值的键视为“随皮肤默认”。
- 运行时解析有效触发映射：`effective_trigger_expressions(skin_persona, saved_overrides)` = `DEFAULT_TRIGGER_EXPRESSIONS` ← 叠加 `skin_persona['default_triggers']` ← 叠加 `saved_overrides`。
- 设置页「打字 → 互动触发」在切换皮肤时刷新下拉框显示当前皮肤的有效触发值；仅当用户在下拉框中改动某一项并点击保存时，才把该键写入 `tc_trigger_overrides`；点击“恢复默认”时清空 `tc_trigger_overrides`。

---

## 6. 留给实施者的裁量范围（What's Left to the Builder）

以下细节无需再次请示用户，由实施者在构建与验证中合理定夺：
- `image-generator` 生成 10 张猫娘资产时的具体 Prompt 微调与重绘迭代次数，以及与 V6 `bongo_body_idle.png` 的亚像素裁剪对齐脚本参数。
- 25–35 条星语猫娘中文短句的具体措辞润色（保持“本喵傲娇、爱听夸夸、嘴硬心软、轻松玩梗不冒犯用户”的口吻，覆盖 `click` / `poke_hiss` / `ear_touch` / `head_tsundere` / `head_purr` / `chin_scratch` / `drag_lifted` / `backspace_spam` / `ai_complete` / `ai_error` / `idle_talk` 全部 11 类事件）。
- `ear_energy` 衰减速率、微抖幅度系数及 `hiss` / `note` / `tear` 粒子的具体像素尺寸与飘动速度。
- 单元测试的用例拆分方式（追加至 `test_typing_companion.py`，确保全量 123+ 测试 0 失败）。
