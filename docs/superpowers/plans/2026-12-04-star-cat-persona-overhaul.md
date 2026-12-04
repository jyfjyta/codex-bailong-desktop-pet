# Gemini 星语猫娘（`star_cat`）人格、灵动猫眼与互动重塑实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为内置打字伴侣皮肤 `star_cat` 构建数据驱动的 `skin.json` `persona` 人格引擎、猫娘专属交互与「单击喵一下」音画效果、独立鼠标穿透漫画小气泡，并重绘 11 张星语猫娘立绘（含去死鱼眼的灵动猫眼待机与重新像素校准的五向眼动分层）。

**Architecture:** 在 `skins.py` 定义可校验、零回归回退的 `persona` 协议并配合 `desktop_core.py` 的 `tc_trigger_overrides` 实现皮肤级默认触发；在 `renderer.py` 内扩展纯逻辑猫娘互动状态机（猫耳热区、两段摸头、6 秒三戳 / 1.2 秒挠耳哈气、单击 `喵~` 弹跳与粒子、猫娘空闲小剧场、动态隐私罩与主题粒子）并通过事件队列解耦；在新建的 `speech_bubble.py` 实现独立轻量化漫画小气泡并由 `controller.py` / `desktop.py` / `pet.py` 接入音效与门控仲裁；最后分批生成并像素对齐全部 11 张 `star_cat` 资产与五向眼动分层并输出 16 态总览验收图。

**Tech Stack:** Python 3.12、PySide6 (`QPainter`, `QWidget`, `QTimer`, `QT_QPA_PLATFORM=offscreen`)、Pillow 12、`wave`/`math`（合成原创 `meow.wav`）、`image-generator` 子代理、`unittest`。

**Spec:** `docs/superpowers/specs/2026-12-04-star-cat-persona-design.md`

## Global Constraints

- 白龙娘（`bailong`）的立绘、默认触发映射、交互手感与隐私文案（`隐私保护 · 白龙已闭眼`）保持 100% 不变。
- 不新增超越现有 10 槽位的表情枚举，不修改既有「双击查额度」「三击隐藏桌宠」快捷键逻辑，不破坏 `CompactBubble` 既有布局与测试。
- 独立漫画小气泡必须设为 `WindowTransparentForInput` 鼠标穿透、`WindowDoesNotAcceptFocus` 不抢焦点，并在 `privacy_mode=True`、`bubble=False`、`commentary=False` 或桌宠隐藏时严格静默。
- 全部 10 张桌面猫娘立绘严格锁定 512×512 透明 PNG、`#3a2d4a` 线稿、画面左眼粉洋红 `#e05b98` / 右眼琥珀金 `#f0b338`、右侧四芒星发夹、`9.65°` 底部斜切与 `bongo_collar_front.png` 重合。
- `star_cat/meow.wav` 为纯数学合成原创轻柔猫叫音效，无第三方版权风险；兼容 macOS 与 Windows。
- `AGENTS.md` 发版约束：本计划聚焦代码与资产落地验收，暂不自动发版；严禁提交个人签名证书 SHA-1。

## Review Focus

1. **老配置文件迁移与皮肤切换保护**：用户已有 `settings.json` 中存有旧的完整 `tc_trigger_expressions`（含 `backspace_spam: "angry"`），切换到 `star_cat` 时需正确识别“未手动改过的默认值”从而自动生效为 `flustered`，同时对用户确实改过的值（如曾手动把 `click` 改为 `happy` 或 `none`）绝不覆盖。
2. **快速连击与三击隐藏隔离**：`on_pet_click()` 中 6 秒三戳触发哈气仅统计真正进入单击回调的事件；若用户把 `click` 触发器显式设为 `none`，单击不得弹出 `喵~` 粒子、猫叫音效、哈气或气泡。
3. **隐私模式即时静默与切肤清理**：开启 `privacy_mode`、隐藏桌宠或切回无台词皮肤（如 `bailong`）时，正在显示的 `CompanionSpeechBubble` 必须立即隐藏，且切换皮肤时清零 `ear_energy` / `_head_stage` / `click_timestamps`。
4. **独立漫画小气泡防裁切与避让**：无论桌宠在屏幕最顶端、贴边探头（左/右/上/下）、或与 `CompactBubble` 紧贴相邻，小气泡都必须自动避让 `CompactBubble` 矩形并钳制在屏幕 `availableGeometry()` 内。
5. **自定义皮肤向后兼容与畸形 `persona` 容错**：导入不含 `persona` 的普通皮肤或含非法类型/超长字符串/越界 `ear_zones` 的 `skin.json` 时，必须安全归一化不抛异常，且非 `bailong` 自定义皮肤未填 `privacy_text` 时显示 `隐私保护 · 已闭眼遮挡` 而非误称“白龙”。

---

## File Structure

- `app/typing_companion/skins.py` — 新增 `DEFAULT_SKIN_PERSONA`、`normalize_skin_persona()`、`effective_trigger_expressions()`、`resolve_skin_sound()`，并在 `list_skins()` / `_extract_geom_meta()` / `import_skin()` 中透传与保留 `persona`。
- `app/desktop_core.py` — 在 `DEFAULTS` 与 `normalized()` 中新增 `tc_trigger_overrides` 及老配置迁移逻辑。
- `app/desktop_settings.py` — 切换皮肤时按当前皮肤刷新触发器下拉显示，仅把用户显式改动的触发键记入 `tc_trigger_overrides`；恢复默认时清空 `tc_trigger_overrides`。
- `app/typing_companion/renderer.py` — 加载 `self.persona`，新增猫耳热区（`ear`）、`on_ear_stroke()`（含 >1.2s 炸毛哈气）、两段式傲娇摸头（`smug` -> `happy`）、单击「喵一下」弹跳 + `meow` 粒子 + 6 秒三戳哈气、挠下巴呼噜、拎后颈事件、退格瀑布泪粒子、猫娘空闲小剧场（`ear_flick` / `derp_stare`）、动态隐私罩文字、`meow`/`hiss`/`note`/`tear` 粒子渲染及 `drain_persona_events()`。
- `app/typing_companion/speech_bubble.py` — 新建独立轻量化鼠标穿透漫画小气泡 `CompanionSpeechBubble(QWidget)`，支持智能避让 `CompactBubble`、屏幕边缘钳制、贴边探头方向适配与拖拽跟随。
- `app/typing_companion/controller.py` — 持有 `CompanionSpeechBubble`，按有效触发器（`effective_trigger_expressions`）同步渲染器，消费 `drain_persona_events()` 并执行静默门控、去重冷却与气泡展示，提供 `resolve_click_sound_path()` 与 `maybe_speak_idle_talk()`。
- `app/pet.py` & `app/desktop.py` — `Pet.play_click_sound(sound_path=None)` 支持播放皮肤专属 WAV；`DesktopPet` 在单击、悬停光标（含 `ear`）、窗口移动/隐藏/贴边、AI 完成/报错与 `self_talk` 处接入 `controller`。
- `app/typing_companion/assets/skins/star_cat/*` — 合成 `meow.wav`，重绘 11 张猫娘立绘 + 重新像素校准 `bongo_sclera.png` / `bongo_irises.png` / `bongo_eye_frame.png`，写入完整 `persona` 与 30+ 傲娇短句至 `skin.json`。
- `test_typing_companion.py` — 覆盖上述全部接口、状态机、门控、迁移、粒子、音效解析与容错边界的单元测试。

---

### Task 1: `skin.json` `persona` 协议、归一化与皮肤级默认触发（`tc_trigger_overrides`）

**Files:**
- Modify: `app/typing_companion/skins.py:80-170,220-310,600-684`
- Modify: `app/desktop_core.py:10-25,75-82`
- Modify: `app/desktop_settings.py:235-250,490-515,575-600,690-745`
- Test: `test_typing_companion.py`

**Interfaces:**
- Produces (`app/typing_companion/skins.py`):
  - `normalize_skin_persona(raw: object, skin_id: str = BUILTIN_SKIN_ID) -> dict`
  - `effective_trigger_expressions(persona: dict | None, overrides: dict | None = None) -> dict[str, str]`
  - `resolve_skin_sound(skin_dir: Path | None, persona: dict | None) -> Path | None`
  - `list_skins()` / `resolve_skin()` 返回的 `meta['persona']` 始终为归一化字典。
- Produces (`app/desktop_core.py`):
  - `DEFAULTS['tc_trigger_overrides'] = {}`
  - `normalized(raw)` 迁移旧配置：缺失 `tc_trigger_overrides` 时，仅把 `tc_trigger_expressions` 中与 `DEFAULT_TRIGGER_EXPRESSIONS` 不同的键写入 `tc_trigger_overrides`。

- [ ] **Step 1: 在 `test_typing_companion.py` 编写失败单测**

```python
def test_persona_normalization_and_defaults_fallback(self):
    from typing_companion.skins import normalize_skin_persona, effective_trigger_expressions
    bailong_p = normalize_skin_persona(None, skin_id='bailong')
    self.assertEqual(bailong_p['style'], 'default')
    self.assertEqual(bailong_p['privacy_text'], '隐私保护 · 白龙已闭眼')
    self.assertEqual(bailong_p['ear_zones'], [])

    custom_p = normalize_skin_persona({'style': 'unknown', 'ear_zones': [{'cx': 9, 'cy': -1, 'r': 5}, 'bad'], 'lines': {'click': [123, 'x' * 120]}}, skin_id='my_cat')
    self.assertEqual(custom_p['style'], 'default')
    self.assertEqual(custom_p['privacy_text'], '隐私保护 · 已闭眼遮挡')
    self.assertEqual(custom_p['ear_zones'], [])
    self.assertEqual(len(custom_p['lines']['click'][0]), 80)

    cat_p = normalize_skin_persona({'style': 'tsundere_cat', 'default_triggers': {'backspace_spam': 'flustered'}}, skin_id='star_cat')
    eff_default = effective_trigger_expressions(cat_p, overrides={})
    self.assertEqual(eff_default['backspace_spam'], 'flustered')
    eff_user = effective_trigger_expressions(cat_p, overrides={'backspace_spam': 'smug'})
    self.assertEqual(eff_user['backspace_spam'], 'smug')

def test_legacy_settings_trigger_override_migration(self):
    from desktop_core import normalized
    legacy = normalized({'tc_trigger_expressions': {'backspace_spam': 'angry', 'click': 'happy'}})
    self.assertEqual(legacy['tc_trigger_overrides'], {'click': 'happy'})
    explicit = normalized({'tc_trigger_overrides': {'backspace_spam': 'angry'}})
    self.assertEqual(explicit['tc_trigger_overrides'], {'backspace_spam': 'angry'})
```

- [ ] **Step 2: 运行新增测试确认失败**

Run: `PYTHONPATH=app QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest test_typing_companion.TypingCompanionTests.test_persona_normalization_and_defaults_fallback test_typing_companion.TypingCompanionTests.test_legacy_settings_trigger_override_migration -v`
Expected: FAIL (`ImportError: cannot import name 'normalize_skin_persona'`).

- [ ] **Step 3: 实现 `skins.py` 的 `persona` 归一化、触发器合并、安全音效路径解析，并透传至 `list_skins()` / `import_skin()`**

在 `app/typing_companion/skins.py` 实现：
- `normalize_skin_persona(raw: object, skin_id: str = BUILTIN_SKIN_ID) -> dict`：按 Spec §5.1 校验 `style`（`'default' | 'tsundere_cat'`）、`display_name`、`privacy_text`（白龙默认 `'隐私保护 · 白龙已闭眼'`，其他皮肤默认 `'隐私保护 · 已闭眼遮挡'`，限 24 字）、`click_sound`（单段安全文件名，禁止 `..` 或路径分隔符）、`default_triggers`、`ear_zones`（最多 4 项，`0<=cx<=1`、`0<=cy<=1`、`0.02<=r<=0.25`）、`particles`（`meow_text`/`hiss_text`/`purr_symbol`/`spark_symbol`/`tear_symbol`）、`lines`（每类最多 40 条、每条裁剪至 80 字）。
- `effective_trigger_expressions(persona: dict | None, overrides: dict | None = None) -> dict[str, str]`：合并 `DEFAULT_TRIGGER_EXPRESSIONS` ← `persona['default_triggers']` ← 经校验的 `overrides`。
- `resolve_skin_sound(skin_dir: Path | None, persona: dict | None) -> Path | None`：仅当 `click_sound` 为单段合法文件名且位于 `skin_dir` 内部（非符号链接）时返回其 `Path`。
- 在 `list_skins()` 中始终填充 `meta['persona'] = normalize_skin_persona(raw_meta.get('persona'), skin_id=skin_id)`；更新 `__all__` 导出。

- [ ] **Step 4: 更新 `desktop_core.py` 与 `desktop_settings.py` 支持 `tc_trigger_overrides`**

- `app/desktop_core.py`：`DEFAULTS` 新增 `tc_trigger_overrides={}`；在 `normalized(raw)` 中校验 `tc_trigger_overrides`（仅允许合法触发键与合法表达式值），当旧配置缺少 `tc_trigger_overrides` 时，自动将 `tc_trigger_expressions` 中不等于 `DEFAULT_TRIGGER_EXPRESSIONS` 的键提取进 `tc_trigger_overrides`。
- `app/desktop_settings.py`：
  - 在 `fill()` 与 `_on_tc_skin_changed()` 中按当前选中皮肤的 `persona` + `tc_trigger_overrides` 刷新 `tc_trigger_combos` 下拉值；
  - 修改任一触发器下拉框时，把改动键记录进草稿的 `tc_trigger_overrides` 并同步更新 `tc_trigger_expressions`；
  - 在 `defaults()` 中重置打字页时清空 `tc_trigger_overrides`（设为 `{}`）。

- [ ] **Step 5: 运行测试确认通过并提交**

Run: `PYTHONPATH=app QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest test_typing_companion -v`
Expected: PASS (0 failures, 0 errors).

```bash
git add app/typing_companion/skins.py app/desktop_core.py app/desktop_settings.py test_typing_companion.py
git commit -m "feat(typing-companion): add skin.json persona schema and skin-aware trigger defaults"
```

---

### Task 2: 猫娘专属互动状态机、猫耳热区、单击「喵一下」与主题粒子

**Files:**
- Modify: `app/typing_companion/renderer.py:144-285,355-535,660-785,925-990,1135-1335,1455-1575,1610-1660,2320-2436`
- Test: `test_typing_companion.py`

**Interfaces:**
- Consumes: `normalize_skin_persona`, `effective_trigger_expressions` from `app/typing_companion/skins.py`.
- Produces (`TypingCompanionRenderer`):
  - `self.persona: dict`（在 `set_skin()` 时加载，并清零 `ear_energy` / `_head_stage` / `click_timestamps` / `_persona_events`）
  - `set_trigger_expressions(mapping: dict | None) -> None`（保持原签名向后兼容，由调用方传入 `effective_trigger_expressions(...)` 的结果）
  - `hover_zone(...) -> str` 扩展返回值包含 `'ear'`（优先于 `'head'`）
  - `on_ear_stroke(dx: float, dy: float, now: float) -> bool`
  - `drain_persona_events() -> list[str]`（弹出并清空自上次消费以来产生的事件键列表，如 `'click'`, `'poke_hiss'`, `'ear_touch'`, `'head_tsundere'`, `'head_purr'`, `'chin_scratch'`, `'drag_lifted'`, `'backspace_spam'`）
  - `FxParticle.kind` 新增 `'meow'`, `'hiss'`, `'note'`, `'tear'`。

- [ ] **Step 1: 在 `test_typing_companion.py` 编写覆盖全部猫娘交互与白龙防回归的失败单测**

```python
def test_tsundere_cat_ear_zone_two_stage_headpat_click_meow_and_hiss(self):
    # 1) ear_zones priority over head & sustained >1.2s ear stroke -> angry + hiss particle + poke_hiss
    # 2) two-stage headpat: pet_energy ~0.35 -> smug + head_tsundere; pet_energy >= 0.65 -> happy + note + head_purr
    # 3) click meow on clicks 1 & 2 (meow particle + 'click' event), 3rd click within 6s -> angry + hiss particle + 'poke_hiss'
    # 4) click trigger='none' suppresses meow/hiss/events completely
    # 5) Bailong default skin keeps single-stage headpat, no ear zone, privacy_text='隐私保护 · 白龙已闭眼'
```

（在编写测试时写入完整断言：精确校验 `hover_zone == 'ear'`、`choose_expression`、`particles` 中的 `kind in ('meow', 'hiss', 'note', 'tear')`、`drain_persona_events()`、切肤清零状态、以及 `paint()` 渲染新粒子与动态隐私罩无异常。）

- [ ] **Step 2: 运行测试确认失败**

Run: `PYTHONPATH=app QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest test_typing_companion.TypingCompanionTests.test_tsundere_cat_ear_zone_two_stage_headpat_click_meow_and_hiss -v`
Expected: FAIL (`AttributeError: 'TypingCompanionRenderer' object has no attribute 'on_ear_stroke'`).

- [ ] **Step 3: 在 `app/typing_companion/renderer.py` 实现猫娘交互与渲染增强**

- 在 `__init__()` / `_load_geometry_meta()` / `set_skin()` 加载 `self.persona = normalize_skin_persona(..., skin_id=self.skin_id)`，初始化 `self.ear_energy = 0.0`、`self._ear_stroke_started_at = -100.0`、`self._ear_last_stroke_at = -100.0`、`self._head_stage = 0`、`self._persona_events: list[str] = []`；在 `set_skin()` 与 `reset_transient()` 中清零瞬态状态。
- 实现 `_ear_zone_centers_logical() -> list[tuple[float, float, float]]`，在 `hit_test()` 与 `hover_zone()` 中当非贴边且非隐私模式时优先检测 `'ear'`。
- 实现 `on_ear_stroke(dx, dy, now)`：累积 `ear_energy`，对 `pet_lean_spring` 施轻幅高频反向微抖，短时触发 `smug` 并入队 `'ear_touch'`；若连续挠耳（间隔 `<= 0.45s`）累计持续 `>= 1.2s`，调用 `_trigger_cat_hiss(now)` 清零 `ear_energy`。
- 实现 `_trigger_cat_hiss(now, duration=2.8)`：触发 `angry`、施加颤抖冲量、在脸侧生成 `'hiss'` 粒子、入队 `'poke_hiss'`。
- 升级 `on_pet_click(now)`：若 `trigger_expressions['click'] == 'none'` 直接返回 `'none'`；当 `persona['style'] == 'tsundere_cat'` 时，维护 6.0s 窗口内 `self.click_timestamps`：第 1/2 次按配置触发表情 + 弹性弹跳（`bob_spring.kick(-11.0)`, `squash_spring.kick(-2.2)`）+ 生成 `'meow'` 粒子 + 入队 `'click'`；第 3 次清空窗口并调用 `_trigger_cat_hiss(now)`。
- 升级 `choose_expression(now)` 与 `on_head_stroke()` / `on_cheek_stroke()` / `step()`：猫娘模式下实现两段摸头（`0.22 < pet_energy < 0.62` -> `smug` + `'head_tsundere'`；`>= 0.62` -> 配置表情 + `'note'`/`'heart'` + `'head_purr'`；衰减至 `<= 0.12` 重置 `_head_stage = 0`）；`on_cheek_stroke` 跨阈值入队 `'chin_scratch'` + `'note'` 粒子；`set_dragging(True)` 初次拎起（非贴边）入队 `'drag_lifted'`；7 次退格入队 `'backspace_spam'`；`trigger_flustered()` 猫娘模式附带 `'tear'` 粒子；`_step_idle_vignettes()` 猫娘模式新增 `ear_flick` 与 `derp_stare`。
- 更新 `_draw_privacy_shield_local()` 使用 `self.persona['privacy_text']` 并按 `QFontMetricsF` 自适应胶囊宽度；更新 `_draw_particles()` 绘制 `'meow'`（描边漫画字 `喵~`）、`'hiss'`（描边漫画字 `哈!`）、`'note'`（`♪`）、`'tear'`（手绘水蓝泪滴）及 `persona['particles']['spark_symbol']`；在 `is_animating_fast()` 纳入 `self.ear_energy > 0.05`。

- [ ] **Step 4: 运行单测确认全部通过并提交**

Run: `PYTHONPATH=app QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest test_typing_companion -v`
Expected: PASS.

```bash
git add app/typing_companion/renderer.py test_typing_companion.py
git commit -m "feat(typing-companion): add tsundere catgirl ear/headpat/click-meow/hiss interactions and themed particles"
```

---

### Task 3: 独立漫画小气泡（`CompanionSpeechBubble`）、合成 `meow.wav` 与控制器/桌面集成

**Files:**
- Create: `app/typing_companion/speech_bubble.py`
- Create: `app/typing_companion/assets/skins/star_cat/meow.wav`
- Modify: `app/typing_companion/controller.py:40-265,350-450`
- Modify: `app/pet.py:228-246`
- Modify: `app/desktop.py:412-420,520-535,605-645,725-745,835-855,980-1005`
- Test: `test_typing_companion.py`

**Interfaces:**
- Consumes: `TypingCompanionRenderer.drain_persona_events()`, `TypingCompanionRenderer.on_ear_stroke()`, `effective_trigger_expressions()`, `resolve_skin_sound()`.
- Produces (`app/typing_companion/speech_bubble.py`):
  - `class CompanionSpeechBubble(QWidget)`:
    - `show_line(text: str, anchor_rect: QRect, avoid_rect: QRect | None, screen_rect: QRect, duration_ms: int = 3400, peek_edge: str = 'none', on_top: bool = True) -> None`
    - `reposition(anchor_rect: QRect, avoid_rect: QRect | None, screen_rect: QRect, peek_edge: str = 'none') -> None`
    - `dismiss() -> None`
- Produces (`app/typing_companion/controller.py`):
  - `resolve_click_sound_path() -> Path | None`
  - `maybe_speak_idle_talk() -> bool`
  - `reposition_speech_bubble() -> None`
  - `hide_speech_bubble() -> None`

- [ ] **Step 1: 在 `test_typing_companion.py` 编写小气泡门控、避让定位、静默清理与猫叫音效解析单测**

```python
def test_companion_speech_bubble_gating_avoidance_and_privacy_hide(self):
    # 1) Window flags include WindowTransparentForInput and WindowDoesNotAcceptFocus
    # 2) Positioning avoids overlapping avoid_rect (CompactBubble) and clamps inside screen_rect on all 4 edges + peek modes
    # 3) Controller suppresses speech when privacy_mode=True, bubble=False, commentary=False, or bailong (empty lines)
    # 4) Entering privacy_mode or switching skin to bailong immediately hides visible speech bubble
    # 5) Cooldown (3.5s normal, 2.0s poke_hiss override, no consecutive duplicate line) & meow sound resolution
```

- [ ] **Step 2: 运行新增测试确认失败**

Run: `PYTHONPATH=app QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest test_typing_companion.TypingCompanionTests.test_companion_speech_bubble_gating_avoidance_and_privacy_hide -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'typing_companion.speech_bubble'`).

- [ ] **Step 3: 实现 `app/typing_companion/speech_bubble.py` 并生成原创轻柔猫叫 `app/typing_companion/assets/skins/star_cat/meow.wav`**

- `CompanionSpeechBubble(QWidget)`：
  - 标志：`FramelessWindowHint | Tool | WindowDoesNotAcceptFocus | WindowTransparentForInput | NoDropShadowWindowHint`（macOS 下尝试 `mac_native.overlay`），开启 `WA_TranslucentBackground` 与 `WA_ShowWithoutActivating`；
  - `paintEvent`：绘制柔白微紫圆角气泡（`#fcfaff`、`1.8px` `#3a2d4a` 描边、指向锚点的小三角尾尖、左上角淡紫 `✦` 点缀与居中自动换行文本，最大文本宽 196px）；
  - `show_line(...)` / `reposition(...)`：计算首选位置（坐姿在头顶上方，贴边探头朝屏幕内侧），若与可见 `avoid_rect`（`CompactBubble`）相交则依次尝试另一侧/上方更高处/下方，最终钳制进 `screen_rect`；自动定时 `dismiss()`。
- 使用 Python 标准库 `wave` + `math` 合成轻柔萌系小猫“喵~”短音效（22050Hz 16-bit mono, ~260ms, 柔和平滑基频上扬再微降 `640Hz -> 920Hz -> 580Hz` + 谐波与柔和淡入淡出包络，无刺耳爆音）并写入 `app/typing_companion/assets/skins/star_cat/meow.wav`。

- [ ] **Step 4: 集成到 `controller.py`、`pet.py`、`desktop.py`**

- `app/pet.py`：`play_click_sound(self, sound_path=None)` 支持可选 `Path` 参数（仅在文件存在时播放该 WAV，否则回退 `app/sounds/click.wav`）。
- `app/typing_companion/controller.py`：
  - 持有 `self.speech_bubble = CompanionSpeechBubble()`，在 `stop()` / `pause()` / 切肤 / `_on_privacy_changed(True)` 时立即 `hide_speech_bubble()`；
  - `apply_options(settings)` 使用 `effective_trigger_expressions(skin['meta'].get('persona'), settings.get('tc_trigger_overrides'))` 配置渲染器；
  - 在 `on_local_hover()` 处理 `zone == 'ear'` 调用 `renderer.on_ear_stroke(dx, dy, now)` 并消费 `drain_persona_events()`；在 `on_single_click()` / `set_dragging()` / `_drain_and_step()` / `on_codex_activity()`（`complete` / `error`）消费事件并经由 `_maybe_speak_persona(event_key, now)` 门控弹窗（检查 `privacy_mode`、`bubble`、`commentary`、桌宠可见性、冷却与去重）；
  - 提供 `resolve_click_sound_path()`（非隐私、且 `click` 触发器不为 `none` 时返回 `resolve_skin_sound(...)`）、`maybe_speak_idle_talk()`（给 `desktop.py` `self_talk` 使用）与 `reposition_speech_bubble()`。
- `app/desktop.py`：
  - `single_click()`：打字伴侣模式下，若 `sound=True` 且 `click` 触发不为 `none`，调用 `self.play_click_sound(tc.resolve_click_sound_path())`；
  - `mouseMoveEvent()`：悬停 `zone in ('ear', 'head', 'cheek')` 显示 `OpenHandCursor`；拖拽移动窗口时同步调用 `tc.reposition_speech_bubble()`；
  - `_move_frame()`：`self_talk` 触发时，若处于打字伴侣模式且 `self.settings['talk_lines'] == DEFAULTS['talk_lines']` 且 `tc.maybe_speak_idle_talk()` 返回 `True`，则由独立漫画小气泡展示猫娘闲聊而不被 `mini` 态吞掉；
  - 隐藏/退出/关闭打字伴侣时同步 `hide_speech_bubble()`。

- [ ] **Step 5: 运行测试确认通过并提交**

Run: `PYTHONPATH=app QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest test_typing_companion app.test_desktop app.test_pet -v`
Expected: PASS.

```bash
git add app/typing_companion/speech_bubble.py app/typing_companion/controller.py app/pet.py app/desktop.py app/typing_companion/assets/skins/star_cat/meow.wav test_typing_companion.py
git commit -m "feat(typing-companion): add click-through comic speech bubble, click meow sound, and persona dialogue gating"
```

---

### Task 4: 重绘灵动猫眼待机图 + 重新像素校准眼动三层 + 补齐其余 5 套表情并实装全部 11 张 `star_cat` 资产与 `skin.json`

**Files:**
- Modify: `app/typing_companion/assets/skins/star_cat/skin.json`
- Replace: `app/typing_companion/assets/skins/star_cat/bongo_body_idle.png`
- Replace: `app/typing_companion/assets/skins/star_cat/bongo_sclera.png`
- Replace: `app/typing_companion/assets/skins/star_cat/bongo_irises.png`
- Replace: `app/typing_companion/assets/skins/star_cat/bongo_eye_frame.png`
- Replace: `app/typing_companion/assets/skins/star_cat/bongo_body_blink.png`
- Replace: `app/typing_companion/assets/skins/star_cat/bongo_body_happy.png`
- Replace: `app/typing_companion/assets/skins/star_cat/bongo_body_wink.png`
- Replace: `app/typing_companion/assets/skins/star_cat/bongo_body_angry.png`
- Replace: `app/typing_companion/assets/skins/star_cat/bongo_body_sleepy.png`
- Replace: `app/typing_companion/assets/skins/star_cat/bongo_body_starry.png`
- Replace: `app/typing_companion/assets/skins/star_cat/bongo_body_smug.png`
- Replace: `app/typing_companion/assets/skins/star_cat/bongo_body_flustered.png`
- Replace: `app/typing_companion/assets/skins/star_cat/bongo_body_shy.png`
- Replace: `app/typing_companion/assets/skins/star_cat/bongo_drag_lifted.png`

**Interfaces:**
- Consumes: Task 1 的 `skin.json` `persona` 协议、已通过效果图验收的 5 张原图（`angry`/`flustered`/`smug`/`happy`/`drag_lifted`）。
- Produces: 完整的 19 文件 `star_cat` 内置皮肤包（11 张新精绘 PNG + 3 张像素校准新眼动分层 + 已有 `bongo_collar_front.png` / `bongo_paw_l.png` / `bongo_paw_r.png` + `meow.wav` + 完整 `skin.json`）。

- [ ] **Step 1: 分两批调用 `image-generator` 生成新版灵动猫眼待机图与其余 5 张表情**

  - **Batch A（3 张）**：
    1. `bongo_body_idle`（**去死鱼眼**：保持 V6 糯米团子头身、发饰、领口与 `9.65°` 底切完全不变，改为柔和微翘的灵动猫眼上眼睫 + 明亮粉金异色果冻大瞳 + 柔和可爱微扬 `:3` 小猫嘴，参考图 3/5）；
    2. `bongo_body_wink`（一耳略歪、单眼紧眯成 `>`、另一眼保留清晰异色瞳高光、`:3` 小猫嘴微露小虎牙/粉舌尖）；
    3. `bongo_body_starry`（双耳精神竖起、双眸内闪烁多面体四芒星炫彩高光 + 期待猫猫笑 + 脸侧四芒星微光）。
  - **Batch B（3 张）**：
    4. `bongo_body_sleepy`（半垂懒洋洋猫耳 + 半睁迷糊失焦异色瞳 + 微张呆萌小圆嘴“降智哈基米发呆感” + 轻柔 `Zzz`）；
    5. `bongo_body_shy`（耳尖泛红向内微折 + 藏青金边星袖双爪举在眼前掩面、从指缝害羞偷瞄 + 强烈脸红）；
    6. `bongo_body_blink`（柔顺微放平猫耳 + 柔美闭眼睫毛 + 轻轻上扬的 `:3` 小猫嘴）。

- [ ] **Step 2: 逐张肉眼审阅新生成的 6 张原图**

用 `read_file` 逐一检查异色瞳左右顺序（左粉右金）、无双层杂乱眼线、无多余手臂/文字、V6 头身比例与 `9.65°` 底切吻合；若有明显瑕疵仅重绘有问题的单张。

- [ ] **Step 3: 抠图、对齐全部 11 张资产并从新版 `bongo_body_idle.png` 像素级切出新眼动三层**

在 `scratch/` 编写一次性处理脚本完成：
- 对全部 10 张桌面表情执行纯白背景抠除、与既有 V6 `bongo_collar_front.png` 亚像素对齐校验（确保领口/底切线零错位）、保存 512×512 RGBA PNG；
- 对 `bongo_drag_lifted.png` 居中缩放适配 512×512 透明画布；
- 精确测量新版 `bongo_body_idle.png` 左右眼窝轮廓，生成干净无残影的 `bongo_sclera.png`、`bongo_irises.png`、`bongo_eye_frame.png`，并输出 **5 向眼动特写图**（中/左/右/上/下）肉眼检查无割裂、无漂移。

- [ ] **Step 4: 写入完整 `star_cat/skin.json`（含 `persona` 与 30+ 傲娇短句）**

按 Spec §5.1 写入 `style: "tsundere_cat"`、`privacy_text: "隐私保护 · 本喵没偷看！"`、`click_sound: "meow.wav"`、`default_triggers: {"backspace_spam": "flustered"}`、实测 `ear_zones`、粒子配置及全部 11 类事件傲娇短句池（每类 3–6 条、共 ~40 条，呼应 ZipZipPipe Gemini 星语猫娘“本喵、夸夸翘尾、哈气、降智自嘲、才不是担心你”人设）。

- [ ] **Step 5: 提交全部 `star_cat` 资产与 `skin.json`**

```bash
git add app/typing_companion/assets/skins/star_cat/
git commit -m "art(star_cat): redraw lively catgirl idle, 5-dir gaze layers, 9 persona expressions and scruff-lifted sprite"
```

---

### Task 5: 16 态总览视觉验收 + 全量 13 套件回归测试

**Files:**
- Artifact: `<artifactDir>/star_cat_v7_persona_full_verify.png`
- Test: 全部 13 套单元测试

- [ ] **Step 1: 渲染 16 态 + 5 向眼动 + 隐私保护条 + 漫画小气泡全量视觉校验图并肉眼审阅**

在 `scratch/` 运行渲染脚本输出 `<artifactDir>/star_cat_v7_persona_full_verify.png`（4×4 网格：待机中/左/右/上、眨眼、开心虎牙+`♪`、俏皮 Wink、飞机耳哈气+`哈!`、降智打盹、四芒星眼、傲娇 `:3`、垂耳瀑布泪+`💧`、隐私捂眼+`隐私保护 · 本喵没偷看！`、拎后颈炸毛大猫尾、底边/右边探头、以及独立漫画小气泡与单击 `喵~` 效果），用 `read_file` 严格逐格核查零瑕疵。

- [ ] **Step 2: 运行全量 13 套件回归测试**

Run:
```bash
cd /Users/apple/Public/develop/组件开发/桌宠/codex-bailong-desktop-pet-1.0.1-mac.1 && PYTHONPATH=app QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest \
  test_pet_store test_typing_companion test_windows_adaptation test_antigravity_linkage test_release_version \
  app.test_shortcuts_startup app.test_app_updates app.test_desktop app.test_pet \
  app.test_animation_quality app.test_decoder_runtime app.test_sustained_player app.test_loop_cache -v
```
Expected: 全部 PASS，0 failures，0 errors。

- [ ] **Step 3: 核验工作区干净且无个人签名证书泄露**

Run: `git status --short && (git grep -n "<PERSONAL_CERT_SHA1>" || echo "CLEAN_NO_CERT_SHA1")`
Expected: 仅含预期改动文件，`CLEAN_NO_CERT_SHA1`。
