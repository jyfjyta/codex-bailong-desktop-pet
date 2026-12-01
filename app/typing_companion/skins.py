"""Typing Companion skin registry, import validation, and customizable trigger expression presets."""
from __future__ import annotations

import json
import re
import shutil
import uuid
from pathlib import Path

BUILTIN_SKIN_ID = 'bailong'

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
_GEOM_KEYS = ('body_size', 'eye_center_norm', 'shoulder_l_norm', 'shoulder_r_norm', 'paw_l', 'paw_r')
_SLUG_RE = re.compile(r'[^0-9A-Za-z._\-\u4e00-\u9fff]+')


def normalize_trigger_expressions(raw: object) -> dict[str, str]:
    """Return a validated trigger-to-expression mapping merged with defaults."""
    out = dict(DEFAULT_TRIGGER_EXPRESSIONS)
    if not isinstance(raw, dict):
        return out
    for key, _, default, allow_random in TRIGGER_SPECS:
        val = raw.get(key)
        allowed = _ALLOWED_CLICK_CODES if allow_random else _ALLOWED_EXPR_CODES
        if isinstance(val, str) and val in allowed:
            out[key] = val
        else:
            out[key] = default
    return out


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
    """Ensure the custom skins directory and a concise design guide exist."""
    target = skins_dir() if root is None else Path(root)
    target.mkdir(parents=True, exist_ok=True)
    guide = target / '皮肤制作说明.txt'
    if not guide.exists():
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
            '只需在本目录新建一个子文件夹（或在 设置 -> 打字 -> 导入打字形象… 选择文件夹），',
            '放入透明背景 PNG 图片（建议 512x512）即可自动识别并切换。',
            '',
            '【必备文件（至少提供其一）】',
            '  - bongo_body_idle.png        待机与默认敲键盘身体立绘',
            '',
            '【可选表情立绘（缺省时自动复用 bongo_body_idle.png，不会叠出白龙五官）】',
            '  - bongo_body_blink.png       眨眼 / 闭眼',
            '  - bongo_body_happy.png       开心笑眼',
            '  - bongo_body_wink.png        俏皮眨眼',
            '  - bongo_body_angry.png       奶凶生气',
            '  - bongo_body_flustered.png   委屈 / 震惊',
            '  - bongo_body_smug.png        得意偷笑',
            '  - bongo_body_starry.png      星星眼',
            '  - bongo_body_sleepy.png      困倦打盹',
            '  - bongo_body_shy.png         害羞捂脸 / 输密码防窥',
            '  - bongo_drag_lifted.png      拖拽提起立绘',
            '  - bongo_paw_l.png / bongo_paw_r.png  左右爪子（缺省沿用内置白龙爪）',
            '  - bongo_sclera.png / bongo_irises.png / bongo_eye_frame.png / bongo_collar_front.png',
            '    眼珠随鼠标转动分层图（仅当你要做实时视线追踪时才需要提供）',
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
    """List built-in Bailong plus any valid custom skins under typing-skins/."""
    builtin_dir = builtin_assets_dir()
    builtin_meta = _extract_geom_meta(_read_skin_meta(builtin_dir))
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
    root = skins_dir(state_dir)
    if not root.is_dir() or root.is_symlink():
        return entries
    seen_ids = {BUILTIN_SKIN_ID}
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
        entries.append(
            {
                'id': skin_id,
                'name': str(raw_meta.get('name') or skin_id)[:48],
                'author': str(raw_meta.get('author') or '')[:48],
                'description': str(raw_meta.get('description') or '')[:160],
                'builtin': False,
                'dir': folder,
                'meta': _extract_geom_meta(raw_meta),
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
    if not cleaned or cleaned in ('.', '..', BUILTIN_SKIN_ID) or cleaned.startswith('import-'):
        cleaned = 'custom-skin'
    candidate = cleaned
    idx = 2
    while (root / candidate).exists():
        candidate = f'{cleaned[:40]}-{idx}'
        idx += 1
    return candidate


def import_skin(source: str | Path, state_dir: Path | None = None) -> dict:
    """Validate and copy a custom typing skin directory into typing-skins/."""
    src = Path(source)
    if not src.exists() or src.is_symlink() or not src.is_dir():
        raise ValueError('所选路径不是有效文件夹')
    found_sprites: list[tuple[str, Path]] = []
    for name in SKIN_SPRITE_NAMES:
        p = src / f'{name}.png'
        if p.is_symlink():
            raise ValueError(f'形象素材不支持符号链接：{p.name}')
        if p.is_file():
            found_sprites.append((name, p))
    if not found_sprites:
        raise ValueError('目录中未找到识别的打字立绘（至少需包含 bongo_body_idle.png 等约定的 PNG 文件）')

    meta = _read_skin_meta(src)
    skin_name = str(meta.get('name') or src.name)[:48].strip() or src.name[:48]
    dest_root = ensure_skins_guide(skins_dir(state_dir))
    slug = _safe_skin_slug(meta.get('id') or src.name, dest_root)
    stage = dest_root / f'import-{uuid.uuid4().hex}'
    stage.mkdir(parents=True, exist_ok=True)
    target = dest_root / slug
    try:
        for name, sp in found_sprites:
            shutil.copy2(sp, stage / f'{name}.png')
        skin_meta = dict(meta) if isinstance(meta, dict) else {}
        skin_meta.setdefault('name', skin_name)
        (stage / 'skin.json').write_text(json.dumps(skin_meta, ensure_ascii=False, indent=2), encoding='utf-8')
        meta_file = src / 'meta.json'
        if meta_file.is_file() and not meta_file.is_symlink():
            shutil.copy2(meta_file, stage / 'meta.json')
        stage.replace(target)
    finally:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)
    return resolve_skin(slug, state_dir=state_dir)


__all__ = [
    'BUILTIN_SKIN_ID',
    'CLICK_EXPRESSION_CHOICES',
    'DEFAULT_TRIGGER_EXPRESSIONS',
    'EXPRESSION_CHOICES',
    'SKIN_SPRITE_NAMES',
    'TRIGGER_SPECS',
    'builtin_assets_dir',
    'ensure_skins_guide',
    'import_skin',
    'list_skins',
    'normalize_trigger_expressions',
    'resolve_skin',
    'skins_dir',
]
