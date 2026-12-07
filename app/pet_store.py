"""Online pet pack store backed by hunmer/aboutme-pets WebP spritesheets."""
from __future__ import annotations

import http.client
import json
import os
import shutil
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from bundled_tls import build_https_opener, is_transient_network_error
from desktop_core import atomic_json
from desktop_services import validate_character
from platform_paths import data_dir

STORE_REPO = 'hunmer/aboutme-pets'
RAW_BASE = f'https://raw.githubusercontent.com/{STORE_REPO}/main/'
CATALOG_URL = f'{RAW_BASE}pets.json'
STORE_TIMEOUT = 15
DOWNLOAD_TIMEOUT = 60
DOWNLOAD_RETRIES = 4
RETRY_BACKOFF_BASE = 0.5
ALLOWED_STORE_HOSTS = frozenset({'raw.githubusercontent.com', 'objects.githubusercontent.com', 'github.com'})
MAX_MANIFEST_ANIMATIONS = 500
CORE_LIMIT = 24
CORE_PRIORITY_CATEGORIES = ('待机', '点击回应', '工作状态', '移动', '拖拽', '转向', '余额', '情绪反应', '日常起居')

DEFAULT_CATALOG: tuple[dict, ...] = (
    {
        'id': 'dsh-pet',
        'name': '蓝毛小女仆',
        'description': '内置 WebP 精灵图桌宠，101 个透明动作，可按需下载扩展动作。',
        'cover': 'pets/dsh/avatar.webp',
        'manifest': 'pets/dsh/manifest.json',
        'actions': 'pets/dsh/actions.json',
    },
    {
        'id': 'dsh1-pet',
        'name': '蓝毛小女仆·新动作包',
        'description': '2026-11 第二批动作，166 个透明 WebP 精灵图，9 个分类（日常起居、吃喝、运动健身、才艺表演、手工节日、工作职业、娱乐休闲、情绪反应、换装造型）。',
        'cover': 'pets/dsh1/avatar.webp',
        'manifest': 'pets/dsh1/manifest.json',
        'actions': 'pets/dsh1/actions.json',
    },
    {
        'id': 'gpt-pet',
        'name': 'GPT 动作包',
        'description': '2026-11 GPT 生成第二批次，92 个透明 WebP 精灵图动作（待机、点击回应、吃喝、节日、工作状态、余额、碎碎念等）。',
        'cover': 'pets/gpt/avatar.webp',
        'manifest': 'pets/gpt/manifest.json',
        'actions': 'pets/gpt/actions.json',
    },
    {
        'id': 'claude-pet',
        'name': 'Claude 动作包',
        'description': '2026-11 Claude 生成批次，166 个透明 WebP 精灵图动作（待机、点击回应、玩耍、吃喝、节日、手工、乐器、工作状态等）。',
        'cover': 'pets/claude/avatar.webp',
        'manifest': 'pets/claude/manifest.json',
        'actions': 'pets/claude/actions.json',
    },
    {
        'id': 'gemini-pet',
        'name': 'Gemini 动作包',
        'description': '2026-11 Gemini 生成批次（猫耳娘版），100 个透明 WebP 精灵图动作（待机、点击回应、玩耍、吃喝、节日、工作状态等）。',
        'cover': 'pets/gemini/avatar.webp',
        'manifest': 'pets/gemini/manifest.json',
        'actions': 'pets/gemini/actions.json',
    },
    {
        'id': 'qwen-pet',
        'name': 'Qwen 动作包',
        'description': '2026-11 Qwen 生成批次，106 个透明 WebP 精灵图动作（待机、情绪、玩耍、才艺、吃喝、时节、工作状态、余额、碎碎念等）。',
        'cover': 'pets/qwen/avatar.webp',
        'manifest': 'pets/qwen/manifest.json',
        'actions': 'pets/qwen/actions.json',
    },
    {
        'id': 'glm-pet',
        'name': 'GLM 动作包',
        'description': '2026-11 GLM 生成批次（蓝狐耳娘版），97 个透明 WebP 精灵图动作，含 AAC 音频（待机、点击回应、玩耍、才艺、吃喝、时节、礼仪、余额、工作状态等）。',
        'cover': 'pets/glm/avatar.webp',
        'manifest': 'pets/glm/manifest.json',
        'actions': 'pets/glm/actions.json',
    },
    {
        'id': 'grok-pet',
        'name': 'Grok 动作包',
        'description': '2026-11 Grok 生成批次（金发小魔女版），106 个透明 WebP 精灵图动作，含 AAC 音频（待机、点击回应、玩耍、才艺、吃喝、时节、余额、碎碎念、工作状态等）。',
        'cover': 'pets/grok/avatar.webp',
        'manifest': 'pets/grok/manifest.json',
        'actions': 'pets/grok/actions.json',
    },
    {
        'id': 'kimi-pet',
        'name': 'Kimi 动作包',
        'description': '2026-11 Kimi 生成批次（星芒小女仆版），105 个透明 WebP 精灵图动作，全部含 AAC 音频（待机、点击回应、玩耍、才艺、吃喝、时节、余额、碎碎念、工作状态等）。',
        'cover': 'pets/kimi/avatar.webp',
        'manifest': 'pets/kimi/manifest.json',
        'actions': 'pets/kimi/actions.json',
    },
)


def allowed_store_redirect(url: str) -> bool:
    """Permit redirects only to trusted HTTPS GitHub/raw asset hosts."""
    parsed = urllib.parse.urlparse(str(url or ''))
    return parsed.scheme == 'https' and (parsed.hostname or '').lower() in ALLOWED_STORE_HOSTS


class StoreRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Validate every redirect hop against ALLOWED_STORE_HOSTS."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        if not allowed_store_redirect(resolved):
            raise ValueError(f'不允许的重定向地址：{resolved}')
        return super().redirect_request(req, fp, code, msg, headers, resolved)


def open_store_url(url: str, timeout: int = STORE_TIMEOUT):
    """Open an HTTPS asset/catalog URL from allowed GitHub raw hosts."""
    if not allowed_store_redirect(url):
        raise ValueError(f'不受信任的商店地址：{url}')
    opener = build_https_opener(StoreRedirectHandler())
    request = urllib.request.Request(url, headers={'User-Agent': 'bailong-pet-store/1.0'})
    return opener.open(request, timeout=timeout)


def _wait_backoff(attempt: int, cancel: threading.Event | None = None) -> None:
    delay = RETRY_BACKOFF_BASE * (2 ** max(0, attempt - 1))
    if delay <= 0:
        if cancel is not None and cancel.is_set():
            raise InterruptedError('下载已取消')
        return
    if cancel is not None:
        if cancel.wait(delay):
            raise InterruptedError('下载已取消')
    else:
        time.sleep(delay)


def _download_json(
    url: str,
    timeout: int = STORE_TIMEOUT,
    *,
    retries: int = DOWNLOAD_RETRIES,
    cancel: threading.Event | None = None,
) -> dict | list:
    attempts = max(1, int(retries))
    for attempt in range(1, attempts + 1):
        if cancel is not None and cancel.is_set():
            raise InterruptedError('下载已取消')
        try:
            with open_store_url(url, timeout=timeout) as response:
                return json.loads(response.read().decode('utf-8-sig'))
        except Exception as exc:
            if cancel is not None and cancel.is_set():
                raise InterruptedError('下载已取消') from exc
            if is_transient_network_error(exc) and attempt < attempts:
                _wait_backoff(attempt, cancel)
                continue
            raise


def _download_file(
    url: str,
    dest: Path,
    *,
    cancel: threading.Event | None = None,
    timeout: int = DOWNLOAD_TIMEOUT,
    retries: int = DOWNLOAD_RETRIES,
) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + '.part')
    attempts = max(1, int(retries))
    for attempt in range(1, attempts + 1):
        if cancel is not None and cancel.is_set():
            raise InterruptedError('下载已取消')
        try:
            with open_store_url(url, timeout=timeout) as response, part.open('wb') as handle:
                raw_len = response.headers.get('Content-Length') if getattr(response, 'headers', None) else None
                expected_len = int(raw_len) if raw_len and str(raw_len).strip().isdigit() else 0
                written = 0
                while True:
                    if cancel is not None and cancel.is_set():
                        raise InterruptedError('下载已取消')
                    chunk = response.read(65536)
                    if not chunk:
                        break
                    handle.write(chunk)
                    written += len(chunk)
                if expected_len > 0 and written < expected_len:
                    raise http.client.IncompleteRead(b'', expected_len - written)
            os.replace(part, dest)
            return dest
        except InterruptedError:
            if part.exists():
                try:
                    part.unlink()
                except OSError:
                    pass
            raise
        except Exception as exc:
            if part.exists():
                try:
                    part.unlink()
                except OSError:
                    pass
            if cancel is not None and cancel.is_set():
                raise InterruptedError('下载已取消') from exc
            if is_transient_network_error(exc) and attempt < attempts:
                _wait_backoff(attempt, cancel)
                continue
            raise


def store_cache_dir(state_dir: Path | None = None) -> Path:
    root = Path(state_dir) if state_dir is not None else data_dir()
    target = root / 'pet-store'
    target.mkdir(parents=True, exist_ok=True)
    return target


def characters_root(state_dir: Path | None = None) -> Path:
    root = Path(state_dir) if state_dir is not None else data_dir()
    target = root / 'characters'
    target.mkdir(parents=True, exist_ok=True)
    return target


def character_key_for_pet(pet_id: str) -> str:
    cleaned = ''.join(ch if ch.isalnum() or ch in '-_' else '-' for ch in str(pet_id or '').strip()).strip('-_')
    if not cleaned:
        raise ValueError('无效的角色 ID')
    return cleaned if cleaned.startswith('aboutme-') else f'aboutme-{cleaned}'


def _resolve_repo_url(base_url: str, rel_or_url: str) -> str:
    raw = str(rel_or_url or '').strip()
    if not raw:
        raise ValueError('缺少资源路径')
    if raw.startswith('https://'):
        return raw
    clean = raw.lstrip('/')
    base = base_url if base_url.endswith('/') else f'{base_url}/'
    # Paths in pets.json like "pets/dsh/manifest.json" are repo-root relative;
    # paths in manifest/actions like "spritesheet/foo.webp" are pack-dir relative.
    if clean.startswith('pets/'):
        return f'{RAW_BASE}{urllib.parse.quote(clean, safe="/")}'
    return urllib.parse.urljoin(base, urllib.parse.quote(clean, safe='/'))


def load_cached_catalog(state_dir: Path | None = None, *, fallback_default: bool = False) -> list[dict]:
    cache_file = store_cache_dir(state_dir) / 'catalog.json'
    if not cache_file.exists():
        return [dict(item) for item in DEFAULT_CATALOG] if fallback_default else []
    try:
        raw = json.loads(cache_file.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return [dict(item) for item in DEFAULT_CATALOG] if fallback_default else []
    pets = raw.get('pets') if isinstance(raw, dict) else raw
    parsed = [dict(item) for item in pets if isinstance(item, dict) and item.get('id')] if isinstance(pets, list) else []
    if parsed:
        return parsed
    return [dict(item) for item in DEFAULT_CATALOG] if fallback_default else []


def fetch_catalog(state_dir: Path | None = None, *, timeout: int = STORE_TIMEOUT) -> list[dict]:
    """Fetch pets.json from aboutme-pets, normalize entries, and cache locally."""
    data = _download_json(CATALOG_URL, timeout=timeout)
    raw_pets = data.get('pets') if isinstance(data, dict) else data
    if not isinstance(raw_pets, list):
        raise ValueError('角色商店目录格式无效')
    pets = [dict(item) for item in raw_pets if isinstance(item, dict) and item.get('id')]
    if not pets:
        raise ValueError('角色商店目录为空')
    atomic_json(store_cache_dir(state_dir) / 'catalog.json', {'schemaVersion': 1, 'pets': pets})
    return pets


def _merge_animations(manifest_doc: dict, actions_doc: dict | None) -> list[dict]:
    merged: list[dict] = []
    seen: set[str] = set()
    for src_doc in (manifest_doc, actions_doc or {}):
        for anim in src_doc.get('animations') or []:
            if not isinstance(anim, dict):
                continue
            anim_id = str(anim.get('id') or anim.get('name') or '').strip()
            sources = anim.get('sources') or {}
            sheet = anim.get('spritesheet')
            if not anim_id or not isinstance(sources, dict) or not sources.get('webp') or not isinstance(sheet, dict):
                continue
            if anim_id in seen:
                continue
            seen.add(anim_id)
            merged.append(dict(anim))
    return merged


def fetch_pet_definitions(
    pet_entry: dict,
    *,
    timeout: int = STORE_TIMEOUT,
    cancel: threading.Event | None = None,
) -> dict:
    """Fetch manifest.json and actions.json for one pet from aboutme-pets."""
    pet_id = str(pet_entry.get('id') or '').strip()
    manifest_rel = str(pet_entry.get('manifest') or f'pets/{pet_id}/manifest.json')
    manifest_url = _resolve_repo_url(RAW_BASE, manifest_rel)
    manifest_base = manifest_url.rsplit('/', 1)[0] + '/'
    manifest_doc = _download_json(manifest_url, timeout=timeout, cancel=cancel)
    if not isinstance(manifest_doc, dict):
        raise ValueError('角色基础定义格式无效')

    actions_doc: dict | None = None
    actions_rel = pet_entry.get('actions')
    if actions_rel:
        actions_url = _resolve_repo_url(RAW_BASE, str(actions_rel))
        loaded = _download_json(actions_url, timeout=timeout, cancel=cancel)
        if isinstance(loaded, dict):
            actions_doc = loaded

    manifest_anims = _merge_animations(manifest_doc, None)
    all_anims = _merge_animations(manifest_doc, actions_doc)
    if not all_anims:
        raise ValueError('该角色未包含可用的 WebP 精灵表动画')

    return {
        'pet': dict(pet_entry),
        'baseUrl': manifest_base,
        'idleAnimationId': manifest_doc.get('idleAnimationId') or all_anims[0]['id'],
        'manifestAnimations': manifest_anims,
        'allAnimations': all_anims,
        'metadata': manifest_doc.get('metadata') or {},
    }


def select_pet_animations(definitions: dict, tier: str = 'core') -> list[dict]:
    """Select either core interactive animations or the full action list (<=500)."""
    all_anims: list[dict] = list(definitions.get('allAnimations') or [])
    if tier == 'full':
        return all_anims[:MAX_MANIFEST_ANIMATIONS]
    if tier != 'core':
        raise ValueError(f'未知下载档位：{tier}')

    manifest_anims: list[dict] = list(definitions.get('manifestAnimations') or [])
    idle_id = str(definitions.get('idleAnimationId') or '')
    selected: list[dict] = []
    seen: set[str] = set()

    def add(anim: dict):
        aid = str(anim.get('id') or '')
        if aid and aid not in seen and len(selected) < CORE_LIMIT:
            seen.add(aid)
            selected.append(anim)

    # Always include the designated idle animation and base manifest animations first.
    for anim in all_anims:
        if anim.get('id') == idle_id:
            add(anim)
            break
    for anim in manifest_anims:
        add(anim)

    # Top up from actions.json using high-value interactive categories so every pet
    # has click/move/work/idle variety without downloading hundreds of megabytes upfront.
    for category in CORE_PRIORITY_CATEGORIES:
        per_cat = 0
        for anim in all_anims:
            if anim.get('category') == category:
                before = len(selected)
                add(anim)
                if len(selected) > before:
                    per_cat += 1
                if per_cat >= 4 or len(selected) >= CORE_LIMIT:
                    break
        if len(selected) >= CORE_LIMIT:
            break

    for anim in all_anims:
        if len(selected) >= min(len(all_anims), 12):
            break
        add(anim)

    return selected


def _to_bailong_item(anim: dict, rel_file: str) -> dict:
    sheet = dict(anim.get('spritesheet') or {})
    fw = int(sheet.get('frameWidth') or 640)
    fh = int(sheet.get('frameHeight') or 360)
    cols = int(sheet.get('columns') or sheet.get('cols') or 8)
    count = int(sheet.get('frameCount') or 1)
    fps = float(sheet.get('fps') or 12)
    rows = int(sheet.get('rows') or max(1, (count + cols - 1) // cols))
    duration_ms = max(50, min(60000, round((count / max(0.5, fps)) * 1000)))
    sheet_meta: dict[str, object] = {
        'frameWidth': fw,
        'frameHeight': fh,
        'columns': cols,
        'rows': rows,
        'frameCount': count,
        'fps': fps,
    }
    if fw >= fh * 1.5:
        sheet_meta['cropWidth'] = min(fw, round(fh * 1.1))
    if anim.get('facing'):
        sheet_meta['facing'] = anim['facing']
        if anim.get('facing') == 'left' and str(anim.get('category') or '').strip() != '文字':
            sheet_meta['flipX'] = True
    return {
        'id': str(anim.get('id') or Path(rel_file).stem),
        'name': str(anim.get('name') or anim.get('id') or Path(rel_file).stem),
        'category': str(anim.get('category') or ''),
        'file': rel_file,
        'durationMs': duration_ms,
        'spritesheet': sheet_meta,
    }


def build_bailong_manifest(pet_entry: dict, animations: list[dict], *, idle_id: str | None = None, tier: str = 'core') -> dict:
    """Convert selected aboutme-pets animations into a Bailong-compatible 素材清单.json."""
    if not animations:
        raise ValueError('至少需要一段动画才能生成角色清单')

    items: list[dict] = []
    for anim in animations[:MAX_MANIFEST_ANIMATIONS]:
        webp_rel = str((anim.get('sources') or {}).get('webp') or '').strip().lstrip('/')
        if not webp_rel:
            continue
        items.append((anim, _to_bailong_item(anim, webp_rel)))
    if not items:
        raise ValueError('未找到有效的 WebP 动画项')

    primary_idle = next((bi for a, bi in items if a.get('id') == idle_id), None)
    if primary_idle is None:
        primary_idle = next((bi for a, bi in items if a.get('category') == '待机'), items[0][1])

    additional_idle: list[dict] = []
    move_anims: list[dict] = []
    turn_anims: list[dict] = []
    click_anims: list[dict] = []
    work_anims: list[dict] = []
    variants: list[dict] = []
    drag_anim: dict | None = None
    landing_anim: dict | None = None
    quota_anim: dict | None = None

    for anim, bi in items:
        if bi['id'] == primary_idle['id']:
            continue
        cat = str(anim.get('category') or '').strip()
        aid = str(anim.get('id') or '')
        if cat == '拖拽' and drag_anim is None:
            drag_anim = bi
        elif ('落地' in aid or cat == 'landing') and landing_anim is None:
            landing_anim = bi
        elif cat == '余额' and quota_anim is None:
            quota_anim = bi
        elif cat in ('待机', '日常起居'):
            additional_idle.append(bi)
        elif cat == '移动':
            move_anims.append(bi)
        elif cat == '转向':
            turn_anims.append(bi)
        elif cat in ('点击回应', '情绪反应'):
            click_anims.append(bi)
        elif cat in ('工作状态', '工作职业'):
            work_anims.append(bi)
        else:
            variants.append(bi)

    manifest: dict[str, object] = {
        'character': str(pet_entry.get('name') or pet_entry.get('id') or 'Online Pet'),
        'source': {
            'store': STORE_REPO,
            'petId': str(pet_entry.get('id') or ''),
            'tier': tier,
            'count': len(items),
        },
        'idle': primary_idle,
        'additionalIdleAnimations': additional_idle,
        'variants': variants,
        'clickAnimations': click_anims,
        'moveAnimations': move_anims,
        'turnAnimations': turn_anims,
        'workAnimations': work_anims,
    }
    if drag_anim is not None:
        manifest['dragAnimation'] = drag_anim
    if landing_anim is not None:
        manifest['landingAnimation'] = landing_anim
    if quota_anim is not None:
        manifest['quotaAnimation'] = quota_anim
    return manifest


def download_pet_pack(
    pet_entry: dict,
    *,
    tier: str = 'core',
    state_dir: Path | None = None,
    cancel: threading.Event | None = None,
    progress=None,
    timeout: int = DOWNLOAD_TIMEOUT,
) -> dict:
    """Download a pet pack (core or full) into characters/aboutme-<id> cleanly."""
    pet_id = str(pet_entry.get('id') or '').strip()
    key = character_key_for_pet(pet_id)
    target = characters_root(state_dir) / key
    definitions = fetch_pet_definitions(pet_entry, timeout=min(timeout, STORE_TIMEOUT), cancel=cancel)
    selected = select_pet_animations(definitions, tier=tier)
    base_url = str(definitions['baseUrl'])

    manifest = build_bailong_manifest(
        pet_entry,
        selected,
        idle_id=str(definitions.get('idleAnimationId') or ''),
        tier=tier,
    )

    stage = characters_root(state_dir) / f'.stage-{key}'
    stage.mkdir(parents=True, exist_ok=True)
    for leftover in stage.rglob('*.part'):
        try:
            leftover.unlink()
        except OSError:
            pass

    # Reuse already-downloaded sheets from stage (resume after transient failure)
    # or target (when upgrading core -> full).
    items_to_fetch = list(selected)
    total = len(items_to_fetch)
    committed = False
    try:
        for idx, anim in enumerate(items_to_fetch, 1):
            if cancel is not None and cancel.is_set():
                raise InterruptedError('下载已取消')
            rel_path = str((anim.get('sources') or {}).get('webp') or '').strip().lstrip('/')
            if not rel_path:
                continue
            existing = target / rel_path
            dest = stage / rel_path
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.is_file() and dest.stat().st_size > 0:
                pass
            elif existing.is_file() and existing.stat().st_size > 0:
                shutil.copy2(existing, dest)
            else:
                asset_url = _resolve_repo_url(base_url, rel_path)
                _download_file(asset_url, dest, cancel=cancel, timeout=timeout)
            if progress is not None:
                progress(idx, total, str(anim.get('name') or anim.get('id') or rel_path))

        atomic_json(stage / '素材清单.json', manifest)
        atomic_json(
            stage / '.store-meta.json',
            {
                'store': STORE_REPO,
                'petId': pet_id,
                'key': key,
                'name': str(pet_entry.get('name') or pet_id),
                'tier': tier,
                'installedCount': len(items_to_fetch),
                'totalAvailable': len(definitions.get('allAnimations') or []),
            },
        )
        validate_character(stage)

        backup = characters_root(state_dir) / f'.backup-{key}'
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
        try:
            if target.exists():
                target.replace(backup)
            stage.replace(target)
            committed = True
            if backup.exists():
                shutil.rmtree(backup, ignore_errors=True)
        except Exception:
            if not target.exists() and backup.exists():
                backup.replace(target)
            raise
    finally:
        if stage.exists():
            for leftover in stage.rglob('*.part'):
                try:
                    leftover.unlink()
                except OSError:
                    pass
            if committed:
                shutil.rmtree(stage, ignore_errors=True)

    return {
        'key': key,
        'path': str(target),
        'name': str(pet_entry.get('name') or pet_id),
        'tier': tier,
        'count': len(items_to_fetch),
    }


def installed_store_status(state_dir: Path | None = None) -> dict[str, dict]:
    """Return installed metadata keyed by upstream petId for downloaded store packs."""
    root = characters_root(state_dir)
    result: dict[str, dict] = {}
    if not root.is_dir():
        return result
    for folder in root.iterdir():
        if not folder.is_dir() or not folder.name.startswith('aboutme-'):
            continue
        meta_file = folder / '.store-meta.json'
        if not meta_file.is_file():
            continue
        try:
            meta = json.loads(meta_file.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            continue
        pet_id = str(meta.get('petId') or '').strip()
        if pet_id:
            result[pet_id] = dict(meta)
    return result


def remove_pet_pack(pet_id: str, state_dir: Path | None = None) -> bool:
    """Safely delete an installed aboutme-<pet_id> character directory."""
    root = characters_root(state_dir).resolve()
    key = character_key_for_pet(pet_id)
    target = (root / key).resolve()
    if target.parent != root or not target.name.startswith('aboutme-'):
        raise ValueError('无效的商店角色目录')
    stage = (root / f'.stage-{key}').resolve()
    if stage.parent == root and stage.exists():
        shutil.rmtree(stage, ignore_errors=True)
    if not target.exists():
        return False
    shutil.rmtree(target)
    return True
