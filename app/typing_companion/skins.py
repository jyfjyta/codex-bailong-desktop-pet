"""Typing Companion skin registry, import validation, and customizable trigger expression presets."""
from __future__ import annotations

from collections import deque
import json
import re
import shutil
import uuid
from pathlib import Path

BUILTIN_SKIN_ID = 'bailong'
STAR_CAT_SKIN_ID = 'star_cat'
BUILTIN_SKIN_IDS: tuple[str, ...] = (BUILTIN_SKIN_ID, STAR_CAT_SKIN_ID)

STYLE_PROMPT_TEMPLATE: str = (
    '【白龙同款打字伴侣 · V6 糯米团子风 AI 生图提示词】\n'
    '2D Q版桌宠胸像立绘，1:1 正方画布，纯白无阴影背景（#FFFFFF）。\n'
    '1. 骨架与比例：严格采用极简“扁圆糯米团子”Q版二头身比例（头身留足边距，不要画成特写大头），'
    '面颊肉嘟嘟且微扁宽（高宽比约 0.62:1，无尖下巴），头部下方清楚露出短脖颈、露肩小领口及两侧肩部轮廓。\n'
    '2. 线稿与上色：统一使用 #3a2d4a 深紫色柔和均匀描边与赛璐璐平涂柔光，头发概括为蓬松大块面发簇（少画细碎发丝，确保缩放到桌面尺寸依然清晰锐利）。\n'
    '3. 呆萌表情：厚实平直的深紫半睁上眼线（标志性“呆萌死鱼眼”）压在大而圆的果冻质感亮眸上方 + 粉嫩 `///` 脸颊腮红 + 极小 `-` 平嘴。\n'
    '4. 桌面裁切：仅画胸部以上半身，底部沿着从左往右向下倾斜约 9.65° 的直线干净斜切（斜线下方保持纯白留空，无键盘、无鼠标、无伸出的手臂/手指）。\n'
    '（替换为你的角色设定：例如发色、耳朵/角、头饰、瞳色、衣领颜色。）\n\n'
    '【English Prompt (for Gemini / Nano Banana / Midjourney)】\n'
    '2D chibi BongoCat-style desktop-pet chest-up bust portrait on a pure solid #FFFFFF white background, 1:1 square ratio. '
    'Compact chubby flattened mochi head (~0.62:1 face height-to-width, squishy round cheeks, no pointed chin) with generous canvas margins, '
    'clearly visible short neck and bare-shoulder halter neckline, cleanly clipped along a ~9.65-degree downward-right slanted line at desk level (nothing below the cut line). '
    'Uniform crisp #3a2d4a deep-purple chibi sticker outline, simplified chunky anime hair clumps (no cluttered fine strands), soft cel-shading, '
    'signature deadpan-cute eyes (thick flat horizontal dark-purple upper eyelashes cutting across large glossy jelly irises, soft pink /// blush strokes, tiny flat - mouth). '
    'NO keyboard, NO mouse, NO arms, NO hands, NO text. '
    '[Replace with character details: e.g. lavender-blue wavy hair with twin buns, cat ears, 4-point star clip, pink/amber heterochromia eyes, dark navy starry halter collar.]'
)

_IMAGE_EXTS: tuple[str, ...] = ('.png', '.jpg', '.jpeg', '.webp')
_SHORT_NAME_ALIASES: dict[str, str] = {
    'idle': 'bongo_body_idle',
    'blink': 'bongo_body_blink',
    'happy': 'bongo_body_happy',
    'wink': 'bongo_body_wink',
    'angry': 'bongo_body_angry',
    'sleepy': 'bongo_body_sleepy',
    'starry': 'bongo_body_starry',
    'smug': 'bongo_body_smug',
    'flustered': 'bongo_body_flustered',
    'shy': 'bongo_body_shy',
    'lifted': 'bongo_drag_lifted',
    'drag': 'bongo_drag_lifted',
    'drag_lifted': 'bongo_drag_lifted',
    'paw_l': 'bongo_paw_l',
    'paw_r': 'bongo_paw_r',
}

EXPRESSION_CHOICES: list[tuple[str, str]] = [
    ('happy', '开心笑眼'),
    ('wink', '俏皮眨眼'),
    ('angry', '奶凶生气'),
    ('flustered', '委屈/震惊'),
    ('smug', '得意偷笑'),
    ('starry', '星星眼'),
    ('sleepy', '困倦打盹'),
    ('shy', '害羞捂脸'),
    ('none', '不触发表情'),
]

CLICK_EXPRESSION_CHOICES: list[tuple[str, str]] = [
    ('random', '随机俏皮表情'),
] + EXPRESSION_CHOICES

TRIGGER_SPECS: tuple[tuple[str, str, str, bool], ...] = (
    ('click', '单击桌宠', 'random', True),
    ('head_stroke', '摸头轻抚', 'happy', False),
    ('cheek_stroke', '摸脸 / 下巴', 'wink', False),
    ('backspace_spam', '狂按退格（7次）', 'angry', False),
    ('burst_pause', '连打停顿小爆发（18+键）', 'angry', False),
    ('drag_shake', '拖拽急晃', 'angry', False),
    ('ai_complete', 'AI 任务完成', 'starry', False),
    ('ai_error', 'AI 任务出错', 'angry', False),
)

DEFAULT_TRIGGER_EXPRESSIONS: dict[str, str] = {
    key: default for key, _, default, _ in TRIGGER_SPECS
}

SKIN_SPRITE_NAMES: tuple[str, ...] = (
    'bongo_body_idle',
    'bongo_body_blink',
    'bongo_body_happy',
    'bongo_body_wink',
    'bongo_body_angry',
    'bongo_body_sleepy',
    'bongo_body_starry',
    'bongo_body_smug',
    'bongo_body_flustered',
    'bongo_body_shy',
    'bongo_drag_lifted',
    'bongo_sclera',
    'bongo_irises',
    'bongo_eye_frame',
    'bongo_collar_front',
    'bongo_paw_l',
    'bongo_paw_r',
)

_BODY_SPRITE_NAMES = frozenset(n for n in SKIN_SPRITE_NAMES if n.startswith('bongo_body_') or n == 'bongo_drag_lifted')
_EYE_SPLIT_NAMES = frozenset({'bongo_sclera', 'bongo_irises', 'bongo_eye_frame', 'bongo_collar_front'})
_ALLOWED_EXPR_CODES = frozenset(code for code, _ in EXPRESSION_CHOICES)
_ALLOWED_CLICK_CODES = frozenset(code for code, _ in CLICK_EXPRESSION_CHOICES)
_ALLOWED_PERSONA_STYLES = frozenset({'default', 'tsundere_cat'})
_PERSONA_LINE_KEYS: tuple[str, ...] = (
    'click',
    'poke_hiss',
    'ear_touch',
    'head_tsundere',
    'head_purr',
    'chin_scratch',
    'drag_lifted',
    'backspace_spam',
    'ai_complete',
    'ai_error',
    'idle_talk',
)
_DEFAULT_PARTICLES: dict[str, str] = {
    'meow_text': '喵~',
    'hiss_text': '哈!',
    'purr_symbol': '♪',
    'spark_symbol': '✦',
    'tear_symbol': '💧',
}
_SAFE_SOUND_RE = re.compile(r'^[0-9A-Za-z._\-]{1,64}\.wav$', re.IGNORECASE)
_GEOM_KEYS = ('body_size', 'eye_center_norm', 'shoulder_l_norm', 'shoulder_r_norm', 'paw_l', 'paw_r')
_SLUG_RE = re.compile(r'[^0-9A-Za-z._\-\u4e00-\u9fff]+')


def normalize_trigger_overrides(raw: object) -> dict[str, str]:
    """Return a validated sparse dict containing only explicit trigger overrides."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for key, _, _, allow_random in TRIGGER_SPECS:
        val = raw.get(key)
        allowed = _ALLOWED_CLICK_CODES if allow_random else _ALLOWED_EXPR_CODES
        if isinstance(val, str) and val in allowed:
            out[key] = val
    return out


def normalize_trigger_expressions(raw: object) -> dict[str, str]:
    """Return a validated trigger-to-expression mapping merged with defaults."""
    out = dict(DEFAULT_TRIGGER_EXPRESSIONS)
    out.update(normalize_trigger_overrides(raw))
    return out


def normalize_skin_persona(raw: object, skin_id: str = BUILTIN_SKIN_ID) -> dict:
    """Normalize optional skin.json persona metadata into a safe, bounded dict."""
    sid = str(skin_id or BUILTIN_SKIN_ID).strip() or BUILTIN_SKIN_ID
    default_privacy = '隐私保护 · 白龙已闭眼' if sid == BUILTIN_SKIN_ID else '隐私保护 · 已闭眼遮挡'
    data = raw if isinstance(raw, dict) else {}

    raw_style = data.get('style')
    style = raw_style if isinstance(raw_style, str) and raw_style in _ALLOWED_PERSONA_STYLES else 'default'

    raw_name = data.get('display_name')
    display_name = str(raw_name).strip()[:24] if isinstance(raw_name, str) and raw_name.strip() else (
        '白龙' if sid == BUILTIN_SKIN_ID else ''
    )

    raw_priv = data.get('privacy_text')
    privacy_text = str(raw_priv).strip()[:24] if isinstance(raw_priv, str) and raw_priv.strip() else default_privacy

    raw_sound = data.get('click_sound')
    click_sound = ''
    if isinstance(raw_sound, str):
        cand = raw_sound.strip()
        if cand and '/' not in cand and '\\' not in cand and '..' not in cand and _SAFE_SOUND_RE.match(cand):
            click_sound = cand

    default_triggers = normalize_trigger_overrides(data.get('default_triggers'))

    ear_zones: list[dict[str, float]] = []
    if isinstance(data.get('ear_zones'), list):
        for entry in data['ear_zones']:
            if len(ear_zones) >= 4 or not isinstance(entry, dict):
                continue
            try:
                cx = float(entry['cx'])
                cy = float(entry['cy'])
                r = float(entry['r'])
            except (KeyError, TypeError, ValueError):
                continue
            if 0.0 <= cx <= 1.0 and 0.0 <= cy <= 1.0 and 0.02 <= r <= 0.25:
                ear_zones.append({'cx': cx, 'cy': cy, 'r': r})

    particles = dict(_DEFAULT_PARTICLES)
    if isinstance(data.get('particles'), dict):
        for k, default_val in _DEFAULT_PARTICLES.items():
            v = data['particles'].get(k)
            if isinstance(v, str) and v.strip():
                particles[k] = v.strip()[:8]
            else:
                particles[k] = default_val

    lines: dict[str, list[str]] = {}
    if isinstance(data.get('lines'), dict):
        for key in _PERSONA_LINE_KEYS:
            raw_list = data['lines'].get(key)
            if not isinstance(raw_list, list):
                continue
            cleaned: list[str] = []
            for item in raw_list:
                if len(cleaned) >= 40:
                    break
                if isinstance(item, str):
                    txt = item.strip()[:80]
                    if txt:
                        cleaned.append(txt)
            if cleaned:
                lines[key] = cleaned

    return {
        'style': style,
        'display_name': display_name,
        'privacy_text': privacy_text,
        'click_sound': click_sound,
        'default_triggers': default_triggers,
        'ear_zones': ear_zones,
        'particles': particles,
        'lines': lines,
    }


def effective_trigger_expressions(persona: dict | None, overrides: dict | None = None) -> dict[str, str]:
    """Resolve active trigger map: global defaults <- skin persona defaults <- user explicit overrides."""
    out = dict(DEFAULT_TRIGGER_EXPRESSIONS)
    if isinstance(persona, dict):
        out.update(normalize_trigger_overrides(persona.get('default_triggers')))
    out.update(normalize_trigger_overrides(overrides))
    return out


def resolve_skin_sound(skin_dir: Path | None, persona: dict | None) -> Path | None:
    """Safely resolve a single-segment click_sound WAV inside skin_dir, or None."""
    if skin_dir is None or not isinstance(persona, dict):
        return None
    raw_sound = persona.get('click_sound')
    if not isinstance(raw_sound, str):
        return None
    cand = raw_sound.strip()
    if not cand or '/' in cand or '\\' in cand or '..' in cand or not _SAFE_SOUND_RE.match(cand):
        return None
    base = Path(skin_dir).resolve()
    target = (base / cand)
    try:
        if target.is_symlink() or not target.is_file():
            return None
        if target.resolve().parent != base:
            return None
    except OSError:
        return None
    return target


def builtin_assets_dir() -> Path:
    """Resolve the built-in Bailong Typing Companion asset folder."""
    try:
        from platform_paths import app_root
        candidate = app_root() / 'app' / 'typing_companion' / 'assets'
        if candidate.is_dir():
            return candidate
    except Exception:
        pass
    return Path(__file__).resolve().parent / 'assets'


def skins_dir(state_dir: Path | None = None) -> Path:
    """Return the user-writable directory storing custom typing companion skins."""
    if state_dir is None:
        from platform_paths import data_dir
        state_dir = data_dir()
    return Path(state_dir) / 'typing-skins'


def _read_skin_meta(folder: Path) -> dict:
    for filename in ('skin.json', 'meta.json'):
        p = folder / filename
        if not p.is_file() or p.is_symlink():
            continue
        try:
            data = json.loads(p.read_text(encoding='utf-8'))
            if isinstance(data, dict):
                return data
        except (OSError, ValueError):
            continue
    return {}


def _extract_geom_meta(data: dict) -> dict:
    geom = {}
    for key in _GEOM_KEYS:
        if key in data:
            geom[key] = data[key]
    return geom


def ensure_skins_guide(root: Path | None = None) -> Path:
    """Ensure the custom skins directory and a concise design guide + AI style prompt exist."""
    target = skins_dir() if root is None else Path(root)
    target.mkdir(parents=True, exist_ok=True)
    guide = target / '皮肤制作说明.txt'
    sample = {
        'name': '我的自定义形象',
        'author': '',
        'description': '512x512 透明底 PNG 立绘',
        'body_size': 512,
    }
    lines = [
        '白龙桌宠 · 打字伴侣自定义形象扩展说明',
        '========================================',
        '',
        '支持 3 种零门槛导入方式（设置 -> 打字 -> 打字形象）：',
        '  1. 【导入单图角色…】 直接选 1 张角色正面胸像图（PNG/JPG/WebP，白底会自动抠图并自动对齐键盘）。',
        '  2. 【导入形象文件夹…】 支持完整 `bongo_body_*.png`、简短文件名（`idle/blink/happy/wink/angry/sleepy/starry/smug/flustered/shy/lifted.png|jpg|webp`）或 `Antigravity-Star-Suite` 文件夹。',
        '  3. 也可以直接在本目录新建子文件夹，放入透明背景 PNG（建议 512x512）后点“刷新列表”。',
        '',
        '【必备文件（至少提供其一）】',
        '  - bongo_body_idle.png (或 idle.png / idle.jpg)   待机与默认敲键盘身体立绘',
        '',
        '【可选表情立绘（缺省时自动复用待机图，不会叠出白龙五官）】',
        '  - bongo_body_blink.png / blink.*        眨眼 / 闭眼',
        '  - bongo_body_happy.png / happy.*        开心笑眼',
        '  - bongo_body_wink.png / wink.*          俏皮眨眼',
        '  - bongo_body_angry.png / angry.*        奶凶生气',
        '  - bongo_body_flustered.png / flustered.* 委屈 / 震惊',
        '  - bongo_body_smug.png / smug.*          得意偷笑',
        '  - bongo_body_starry.png / starry.*      星星眼',
        '  - bongo_body_sleepy.png / sleepy.*      困倦打盹',
        '  - bongo_body_shy.png / shy.*            害羞捂脸 / 输密码防窥',
        '  - bongo_drag_lifted.png / lifted.*      拖拽提起立绘',
        '  - bongo_paw_l.png / bongo_paw_r.png     左右爪子（缺省沿用内置白龙爪）',
        '  - bongo_sclera.png / bongo_irises.png / bongo_eye_frame.png',
        '    眼珠随鼠标转动分层图（仅当你要做实时视线追踪时才需要提供）',
        '',
        '【白龙 V6 同款糯米团子风 AI 生图提示词】',
        STYLE_PROMPT_TEMPLATE,
        '',
        '【可选描述文件 skin.json 示例】',
        json.dumps(sample, ensure_ascii=False, indent=2),
        '',
    ]
    try:
        guide.write_text('\n'.join(lines), encoding='utf-8')
    except OSError:
        pass
    return target


def list_skins(state_dir: Path | None = None) -> list[dict]:
    """List built-in skins (Bailong, Star Cat, etc.) plus any valid custom skins under typing-skins/."""
    builtin_dir = builtin_assets_dir()
    builtin_raw = _read_skin_meta(builtin_dir)
    builtin_meta = _extract_geom_meta(builtin_raw)
    builtin_meta['persona'] = normalize_skin_persona(builtin_raw.get('persona'), skin_id=BUILTIN_SKIN_ID)
    entries: list[dict] = [
        {
            'id': BUILTIN_SKIN_ID,
            'name': '白龙娘（内置默认）',
            'author': 'Bailong',
            'description': 'Q 版敲键盘白龙默认形象',
            'builtin': True,
            'dir': builtin_dir,
            'meta': builtin_meta,
        }
    ]
    seen_ids = {BUILTIN_SKIN_ID}

    builtin_skins_root = builtin_dir / 'skins'
    if builtin_skins_root.is_dir() and not builtin_skins_root.is_symlink():
        for folder in sorted(builtin_skins_root.iterdir(), key=lambda p: p.name.casefold()):
            if not folder.is_dir() or folder.is_symlink():
                continue
            skin_id = folder.name
            if skin_id in seen_ids or len(skin_id) > 64:
                continue
            has_sprite = any(
                (folder / f'{name}.png').is_file() and not (folder / f'{name}.png').is_symlink()
                for name in SKIN_SPRITE_NAMES
            )
            if not has_sprite:
                continue
            raw_meta = _read_skin_meta(folder)
            seen_ids.add(skin_id)
            skin_meta = _extract_geom_meta(raw_meta)
            skin_meta['persona'] = normalize_skin_persona(raw_meta.get('persona'), skin_id=skin_id)
            entries.append(
                {
                    'id': skin_id,
                    'name': str(raw_meta.get('name') or skin_id)[:48],
                    'author': str(raw_meta.get('author') or 'Bailong')[:48],
                    'description': str(raw_meta.get('description') or '')[:160],
                    'builtin': True,
                    'dir': folder,
                    'meta': skin_meta,
                }
            )

    root = skins_dir(state_dir)
    if not root.is_dir() or root.is_symlink():
        return entries
    for folder in sorted(root.iterdir(), key=lambda p: p.name.casefold()):
        if not folder.is_dir() or folder.is_symlink():
            continue
        if folder.name.startswith('.') or folder.name.startswith('import-'):
            continue
        skin_id = folder.name
        if skin_id in seen_ids or len(skin_id) > 64:
            continue
        has_sprite = any(
            (folder / f'{name}.png').is_file() and not (folder / f'{name}.png').is_symlink()
            for name in SKIN_SPRITE_NAMES
        )
        raw_meta = _read_skin_meta(folder)
        if not has_sprite and not raw_meta:
            continue
        seen_ids.add(skin_id)
        skin_meta = _extract_geom_meta(raw_meta)
        skin_meta['persona'] = normalize_skin_persona(raw_meta.get('persona'), skin_id=skin_id)
        entries.append(
            {
                'id': skin_id,
                'name': str(raw_meta.get('name') or skin_id)[:48],
                'author': str(raw_meta.get('author') or '')[:48],
                'description': str(raw_meta.get('description') or '')[:160],
                'builtin': False,
                'dir': folder,
                'meta': skin_meta,
            }
        )
    return entries


def resolve_skin(skin_id: str | None, state_dir: Path | None = None) -> dict:
    """Resolve a requested skin id to its descriptor, falling back to built-in Bailong."""
    target = str(skin_id or BUILTIN_SKIN_ID).strip() or BUILTIN_SKIN_ID
    skins = list_skins(state_dir=state_dir)
    for item in skins:
        if item['id'] == target:
            return item
    return skins[0]


def _safe_skin_slug(raw_name: str, root: Path) -> str:
    cleaned = _SLUG_RE.sub('-', str(raw_name or '').strip()).strip('.-')[:48]
    if not cleaned or cleaned in ('.', '..', *BUILTIN_SKIN_IDS) or cleaned.startswith('import-'):
        cleaned = 'custom-skin'
    candidate = cleaned
    idx = 2
    while (root / candidate).exists():
        candidate = f'{cleaned[:40]}-{idx}'
        idx += 1
    return candidate


def _remove_solid_bg_if_opaque(im):
    """Strip solid exterior corner background via border flood-fill when opaque; return (rgba_image, modified)."""
    rgba = im.convert('RGBA')
    w, h = rgba.size
    if w < 4 or h < 4:
        return rgba, False
    px = rgba.load()
    corners = [px[0, 0], px[w - 1, 0], px[0, h - 1], px[w - 1, h - 1]]
    opaque_corners = [c for c in corners if c[3] >= 220]
    if len(opaque_corners) < 3:
        return rgba, False

    bg_r = round(sum(c[0] for c in opaque_corners) / len(opaque_corners))
    bg_g = round(sum(c[1] for c in opaque_corners) / len(opaque_corners))
    bg_b = round(sum(c[2] for c in opaque_corners) / len(opaque_corners))

    def color_dist(c: tuple[int, int, int, int]) -> int:
        return max(abs(c[0] - bg_r), abs(c[1] - bg_g), abs(c[2] - bg_b))

    if sum(1 for c in opaque_corners if color_dist(c) <= 28) < 3:
        return rgba, False

    candidate = rgba.copy()
    cpx = candidate.load()
    visited = bytearray(w * h)
    q: deque[tuple[int, int]] = deque()
    hard_tol = 22
    soft_tol = 46

    def is_bg(c: tuple[int, int, int, int]) -> bool:
        return c[3] >= 40 and color_dist(c) <= soft_tol

    for x in range(w):
        for y in (0, h - 1):
            idx = y * w + x
            if not visited[idx] and is_bg(cpx[x, y]):
                visited[idx] = 1
                q.append((x, y))
    for y in range(h):
        for x in (0, w - 1):
            idx = y * w + x
            if not visited[idx] and is_bg(cpx[x, y]):
                visited[idx] = 1
                q.append((x, y))

    cleared = 0
    while q:
        x, y = q.popleft()
        c = cpx[x, y]
        d = color_dist(c)
        if d <= hard_tol:
            cpx[x, y] = (c[0], c[1], c[2], 0)
            cleared += 1
        else:
            alpha = max(0, min(255, int((d - hard_tol) / max(1, soft_tol - hard_tol) * 210)))
            cpx[x, y] = (c[0], c[1], c[2], alpha)
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if 0 <= nx < w and 0 <= ny < h:
                nidx = ny * w + nx
                if not visited[nidx] and is_bg(cpx[nx, ny]):
                    visited[nidx] = 1
                    q.append((nx, ny))
    if cleared >= w * h * 0.96:
        return rgba, False
    return candidate, True


def _prepare_custom_image(src_path: Path, dest_path: Path, target_name: str, size: int = 512) -> None:
    """Convert any PNG/JPG/WebP sprite cleanly into transparent RGBA aligned to Bailong's desk/paw geometry."""
    from PIL import Image

    with Image.open(src_path) as raw_im:
        if target_name in ('bongo_paw_l', 'bongo_paw_r'):
            target_size = (84, 75) if target_name == 'bongo_paw_l' else (74, 70)
            rgba, removed = _remove_solid_bg_if_opaque(raw_im)
            if not removed and raw_im.size == target_size and src_path.suffix.lower() == '.png':
                shutil.copy2(src_path, dest_path)
                return
            bbox = rgba.getbbox()
            if bbox:
                rgba = rgba.crop(bbox)
            rgba.resize(target_size, Image.Resampling.LANCZOS).save(dest_path, 'PNG')
            return

        rgba, removed = _remove_solid_bg_if_opaque(raw_im)
        # Preserve already-transparent 512x512 PNG sprites verbatim
        if not removed and raw_im.size == (size, size) and src_path.suffix.lower() == '.png':
            shutil.copy2(src_path, dest_path)
            return

        bbox = rgba.getbbox()
        if bbox:
            rgba = rgba.crop(bbox)
        w, h = rgba.size

        if target_name == 'bongo_drag_lifted':
            scale = min(round(size * 0.84) / max(1, w), round(size * 0.90) / max(1, h))
            tw = max(1, min(size, round(w * scale)))
            th = max(1, min(size, round(h * scale)))
            resized = rgba.resize((tw, th), Image.Resampling.LANCZOS)
            canvas = Image.new('RGBA', (size, size), (0, 0, 0, 0))
            canvas.paste(resized, ((size - tw) // 2, size - th - 14))
            canvas.save(dest_path, 'PNG')
            return

        if target_name in _EYE_SPLIT_NAMES:
            resized = rgba.resize((size, size), Image.Resampling.LANCZOS) if (w, h) != (size, size) else rgba
            resized.save(dest_path, 'PNG')
            return

        # Standard bust sprite: fit cleanly to Bailong's ~393px horizontal span & desk baseline
        span_scale = round(size * 0.77) / max(1, w)
        height_cap = round(size * 0.74) / max(1, h)
        scale = min(span_scale, height_cap) if (h / max(1, w)) > 0.95 else span_scale
        tw = max(1, min(size, round(w * scale)))
        th = max(1, min(size, round(h * scale)))
        resized = rgba.resize((tw, th), Image.Resampling.LANCZOS)
        dx = round(size * 0.51) - tw // 2
        # Align bottom center of bust behind 9.65-deg tilted desk edge (~0.706 * size)
        desk_y = round(size * 0.706)
        dy = max(8, desk_y - th) if th <= desk_y else (desk_y - th)
        canvas = Image.new('RGBA', (size, size), (0, 0, 0, 0))
        canvas.alpha_composite(resized, (max(0, min(size - tw, dx)), dy))
        canvas.save(dest_path, 'PNG')


def _fit_star_suite_frame(src_path: Path, dest_path: Path, size: int = 512) -> None:
    """Convert an Antigravity-Star-Suite frame PNG to a 512x512 bottom-aligned bust PNG."""
    from PIL import Image

    with Image.open(src_path) as im:
        rgba = im.convert('RGBA')
        bbox = rgba.getbbox()
        if bbox:
            rgba = rgba.crop(bbox)
        w, h = rgba.size
        scale = min(size / max(1, w), size / max(1, h))
        tw = max(1, min(size, round(w * scale)))
        th = max(1, min(size, round(h * scale)))
        resized = rgba.resize((tw, th), Image.Resampling.LANCZOS)
        canvas = Image.new('RGBA', (size, size), (0, 0, 0, 0))
        canvas.paste(resized, ((size - tw) // 2, size - th))
        canvas.save(dest_path, 'PNG')


def _collect_star_suite_sprites(src: Path) -> tuple[dict[str, Path], dict] | None:
    """Detect an Antigravity-Star-Suite local folder (manifest.json + frames/*.png)."""
    manifest_file = src / 'manifest.json'
    frames_dir = src / 'frames'
    if not manifest_file.is_file() or manifest_file.is_symlink():
        return None
    if not frames_dir.is_dir() or frames_dir.is_symlink():
        return None
    try:
        manifest = json.loads(manifest_file.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None
    if not isinstance(manifest, dict):
        return None

    # Index available PNG files case-insensitively by filename and stem.
    by_name: dict[str, Path] = {}
    for png in sorted(frames_dir.iterdir()):
        if png.is_symlink() or not png.is_file() or png.suffix.lower() != '.png':
            continue
        by_name[png.name.lower()] = png
        by_name[png.stem.lower()] = png
    if not by_name:
        return None

    def pick(*candidates: str) -> Path | None:
        for key in candidates:
            low = str(key).strip().lower()
            if low in by_name:
                return by_name[low]
        for key in candidates:
            low = str(key).strip().lower().removesuffix('.png')
            for stem, p in by_name.items():
                if stem.startswith(low):
                    return p
        return None

    frames_cfg = manifest.get('frames')
    cfg_map: dict[str, str] = {}
    if isinstance(frames_cfg, dict):
        for k, v in frames_cfg.items():
            if isinstance(v, str):
                cfg_map[k.lower()] = Path(v).name
            elif isinstance(v, dict) and v.get('file'):
                cfg_map[k.lower()] = Path(str(v['file'])).name

    mapping: dict[str, Path] = {}
    idle_p = pick(cfg_map.get('idle', ''), 'idle.png', 'idle')
    if idle_p is None:
        return None
    mapping['bongo_body_idle'] = idle_p

    blink_p = pick(cfg_map.get('blink', ''), 'blink.png', 'blink')
    if blink_p is not None:
        mapping['bongo_body_blink'] = blink_p

    proud_p = pick(cfg_map.get('proud', ''), cfg_map.get('happy', ''), 'proud-v3.png', 'proud.png', 'proud', 'happy')
    if proud_p is not None:
        mapping['bongo_body_happy'] = proud_p
        mapping['bongo_body_smug'] = proud_p
        mapping['bongo_body_starry'] = proud_p

    sad_p = pick(cfg_map.get('sad', ''), cfg_map.get('flustered', ''), 'sad-v3.png', 'sad.png', 'sad', 'flustered')
    if sad_p is not None:
        mapping['bongo_body_flustered'] = sad_p
        mapping['bongo_body_sleepy'] = sad_p

    meta = {
        'id': str(manifest.get('id') or src.name),
        'name': str(manifest.get('name') or 'Star Suite (本地导入)')[:48],
        'author': str(manifest.get('author') or 'Local Import')[:48],
        'description': '从本地 Antigravity-Star-Suite 文件夹转换导入',
        'source': 'antigravity-star-suite-local',
    }
    return mapping, meta


def _collect_friendly_sprites(src: Path) -> list[tuple[str, Path]]:
    """Collect sprites matching either canonical bongo_* names or short names (idle.jpg, happy.png, etc.)."""
    by_stem: dict[str, Path] = {}
    fallback_imgs: list[Path] = []
    for p in sorted(src.iterdir(), key=lambda x: x.name.casefold()):
        if p.is_symlink():
            if p.suffix.lower() in _IMAGE_EXTS:
                raise ValueError(f'形象素材不支持符号链接：{p.name}')
            continue
        if not p.is_file() or p.suffix.lower() not in _IMAGE_EXTS:
            continue
        fallback_imgs.append(p)
        stem = p.stem.lower()
        # Prefer .png if duplicate stem exists in multiple formats
        if stem not in by_stem or p.suffix.lower() == '.png':
            by_stem[stem] = p

    found: dict[str, Path] = {}
    for name in SKIN_SPRITE_NAMES:
        if name in by_stem:
            found[name] = by_stem[name]
    for alias, canonical in _SHORT_NAME_ALIASES.items():
        if canonical not in found and alias in by_stem:
            found[canonical] = by_stem[alias]
    if 'bongo_body_idle' not in found and fallback_imgs:
        found['bongo_body_idle'] = fallback_imgs[0]
    return list(found.items())


def import_skin_image(image_path: str | Path, name: str | None = None, state_dir: Path | None = None) -> dict:
    """Import a single PNG/JPG/WebP portrait as a custom typing companion skin (auto matting & alignment)."""
    src = Path(image_path)
    if not src.exists() or src.is_symlink() or not src.is_file():
        raise ValueError('所选文件不存在或不可读取')
    if src.suffix.lower() not in _IMAGE_EXTS:
        raise ValueError('仅支持 PNG / JPG / JPEG / WebP 图片')

    skin_name = str(name or src.stem)[:48].strip() or src.stem[:48] or '自制打字形象'
    dest_root = ensure_skins_guide(skins_dir(state_dir))
    slug = _safe_skin_slug(skin_name, dest_root)
    stage = dest_root / f'import-{uuid.uuid4().hex}'
    stage.mkdir(parents=True, exist_ok=True)
    target = dest_root / slug
    try:
        _prepare_custom_image(src, stage / 'bongo_body_idle.png', 'bongo_body_idle')
        skin_meta = {
            'id': slug,
            'name': skin_name,
            'description': '单图自制导入（自动去背景与键盘对齐）',
            'source': 'single-image-import',
            'body_size': 512,
        }
        (stage / 'skin.json').write_text(json.dumps(skin_meta, ensure_ascii=False, indent=2), encoding='utf-8')
        stage.replace(target)
    finally:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)
    return resolve_skin(slug, state_dir=state_dir)


def import_skin(source: str | Path, state_dir: Path | None = None) -> dict:
    """Validate and import a custom typing skin (single image, friendly folder, bongo_* pack, or Star-Suite)."""
    src = Path(source)
    if not src.exists() or src.is_symlink():
        raise ValueError('所选路径不存在或不支持符号链接')
    if src.is_file():
        return import_skin_image(src, state_dir=state_dir)
    if not src.is_dir():
        raise ValueError('所选路径不是有效图片或文件夹')

    found_sprites = _collect_friendly_sprites(src)
    star_suite = None if (src / 'manifest.json').is_file() and _collect_star_suite_sprites(src) is not None else None
    if (src / 'manifest.json').is_file():
        parsed = _collect_star_suite_sprites(src)
        if parsed is not None:
            star_suite = parsed

    if star_suite is None and not found_sprites:
        raise ValueError('目录中未找到图片或立绘（支持单张图片、idle/happy/wink 等命名图、bongo_body_idle.png 或 Antigravity-Star-Suite）')

    meta = star_suite[1] if star_suite is not None else _read_skin_meta(src)
    skin_name = str(meta.get('name') or src.name)[:48].strip() or src.name[:48]
    dest_root = ensure_skins_guide(skins_dir(state_dir))
    slug = _safe_skin_slug(meta.get('id') or src.name, dest_root)
    stage = dest_root / f'import-{uuid.uuid4().hex}'
    stage.mkdir(parents=True, exist_ok=True)
    target = dest_root / slug
    try:
        if star_suite is not None:
            for target_name, sp in star_suite[0].items():
                _fit_star_suite_frame(sp, stage / f'{target_name}.png')
        else:
            for name, sp in found_sprites:
                if sp.stem.lower() == name and sp.suffix.lower() == '.png':
                    shutil.copy2(sp, stage / f'{name}.png')
                else:
                    _prepare_custom_image(sp, stage / f'{name}.png', name)
        skin_meta = dict(meta) if isinstance(meta, dict) else {}
        skin_meta.setdefault('name', skin_name)
        if 'persona' in skin_meta:
            norm_persona = normalize_skin_persona(skin_meta.get('persona'), skin_id=slug)
            skin_meta['persona'] = norm_persona
            src_snd = resolve_skin_sound(src, norm_persona)
            if src_snd is not None:
                shutil.copy2(src_snd, stage / src_snd.name)
        (stage / 'skin.json').write_text(json.dumps(skin_meta, ensure_ascii=False, indent=2), encoding='utf-8')
        meta_file = src / 'meta.json'
        if meta_file.is_file() and not meta_file.is_symlink():
            shutil.copy2(meta_file, stage / 'meta.json')
        stage.replace(target)
    finally:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)
    return resolve_skin(slug, state_dir=state_dir)


def remove_skin(skin_id: str, state_dir: Path | None = None) -> None:
    """Safely delete a user-imported custom typing skin (refuses built-in skins and path escapes)."""
    sid = str(skin_id or '').strip()
    if not sid or sid in BUILTIN_SKIN_IDS or '/' in sid or '\\' in sid or sid in ('.', '..'):
        raise ValueError('内置默认形象不可删除')
    root = skins_dir(state_dir).resolve()
    target = (root / sid).resolve()
    if target.parent != root or not target.exists() or target.is_symlink() or not target.is_dir():
        raise ValueError('未找到可删除的自定义形象目录')
    shutil.rmtree(target)


__all__ = [
    'BUILTIN_SKIN_ID',
    'BUILTIN_SKIN_IDS',
    'CLICK_EXPRESSION_CHOICES',
    'DEFAULT_TRIGGER_EXPRESSIONS',
    'EXPRESSION_CHOICES',
    'SKIN_SPRITE_NAMES',
    'STAR_CAT_SKIN_ID',
    'STYLE_PROMPT_TEMPLATE',
    'TRIGGER_SPECS',
    'builtin_assets_dir',
    'effective_trigger_expressions',
    'ensure_skins_guide',
    'import_skin',
    'import_skin_image',
    'list_skins',
    'normalize_skin_persona',
    'normalize_trigger_expressions',
    'normalize_trigger_overrides',
    'remove_skin',
    'resolve_skin',
    'resolve_skin_sound',
    'skins_dir',
]
