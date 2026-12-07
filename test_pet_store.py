"""Unit tests for hunmer/aboutme-pets store, WebP spritesheet playback, and Star-Suite skin import."""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parent
APP_DIR = ROOT / 'app'
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import pet_store
from desktop_services import validate_character
from stream_player import StreamPlayer


class FakeResponse:
    def __init__(self, data: bytes):
        self._data = data
        self._pos = 0

    def read(self, n: int = -1) -> bytes:
        if n < 0:
            chunk = self._data[self._pos:]
            self._pos = len(self._data)
            return chunk
        chunk = self._data[self._pos:self._pos + n]
        self._pos += len(chunk)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _make_grid_webp(path: Path, fw: int = 64, fh: int = 36, cols: int = 4, count: int = 6) -> bytes:
    rows = (count + cols - 1) // cols
    sheet = Image.new('RGBA', (fw * cols, fh * rows), (0, 0, 0, 0))
    for i in range(count):
        c = i % cols
        r = i // cols
        cell = Image.new('RGBA', (fw, fh), (20 + i * 35, 90, 220 - i * 25, 255))
        sheet.paste(cell, (c * fw, r * fh))
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path, 'WEBP', lossless=True)
    return path.read_bytes()


class SpritesheetAndStoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_stream_player_decodes_and_resizes_grid_spritesheet(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            sheet_path = tmp / 'demo.webp'
            _make_grid_webp(sheet_path, fw=64, fh=36, cols=3, count=5)
            spec = {
                'frameWidth': 64,
                'frameHeight': 36,
                'columns': 3,
                'rows': 2,
                'frameCount': 5,
                'fps': 40,
            }
            self.assertNotEqual(
                StreamPlayer.cache_key(sheet_path, 96),
                StreamPlayer.cache_key(sheet_path, 96, spritesheet=spec),
            )
            player = StreamPlayer()
            try:
                first_pm = player.start(sheet_path, 96, duration=1.0, cache_loop=True, spritesheet=spec)
                self.assertEqual((first_pm.width(), first_pm.height()), (96, 96))
                img = first_pm.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
                # 64x36 fit into 96x96 -> 96x54 bottom-aligned: top row transparent, bottom pixel opaque
                self.assertEqual(QColor.fromRgba(img.pixel(48, 5)).alpha(), 0)
                self.assertEqual(QColor.fromRgba(img.pixel(48, 90)).alpha(), 255)

                seen_frames = [player.frame_index]
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline and not player.ended:
                    time.sleep(0.03)
                    pm, ended = player.advance(96)
                    if pm is not None:
                        seen_frames.append(player.frame_index)
                    if ended:
                        break
                self.assertTrue(player.ended, f'expected end, error={player.error}')
                self.assertIsNone(player.error)
                self.assertEqual(seen_frames[-1], 4)

                # Resize preserves spritesheet spec cleanly
                resized = player.start(sheet_path, 64, duration=1.0, start_frame=2, spritesheet=spec)
                self.assertEqual((resized.width(), resized.height()), (64, 64))
                pm2 = player.resize(80)
                self.assertIsNotNone(pm2)
                self.assertEqual((pm2.width(), pm2.height()), (80, 80))
            finally:
                player.close()

    def test_validate_character_accepts_spritesheet_and_rejects_out_of_bounds(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            _make_grid_webp(root / 'spritesheet' / 'idle.webp', fw=64, fh=36, cols=4, count=6)
            manifest = {
                'character': 'Demo Sheet',
                'idle': {
                    'id': 'idle',
                    'name': '待机',
                    'file': 'spritesheet/idle.webp',
                    'durationMs': 500,
                    'spritesheet': {
                        'frameWidth': 64,
                        'frameHeight': 36,
                        'columns': 4,
                        'rows': 2,
                        'frameCount': 6,
                        'fps': 12,
                    },
                },
            }
            (root / '素材清单.json').write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf-8')
            loaded = validate_character(root)
            self.assertEqual(loaded['character'], 'Demo Sheet')

            # Out-of-bounds cell count should fail validation
            manifest['idle']['spritesheet']['frameCount'] = 99
            (root / '素材清单.json').write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf-8')
            with self.assertRaises(ValueError):
                validate_character(root)

    def test_store_catalog_selection_download_and_incremental_upgrade(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            sheet_idle = _make_grid_webp(tmp / 'src' / 'idle.webp', fw=64, fh=36, cols=2, count=2)
            sheet_click = _make_grid_webp(tmp / 'src' / 'click.webp', fw=64, fh=36, cols=2, count=2)
            sheet_play = _make_grid_webp(tmp / 'src' / 'play.webp', fw=64, fh=36, cols=2, count=2)

            routes = {
                pet_store.CATALOG_URL: json.dumps({
                    'schemaVersion': 1,
                    'pets': [{
                        'id': 'gpt-pet',
                        'name': 'GPT 动作包',
                        'description': 'Test pet',
                        'manifest': 'pets/gpt/manifest.json',
                        'actions': 'pets/gpt/actions.json',
                    }],
                }).encode('utf-8'),
                f'{pet_store.RAW_BASE}pets/gpt/manifest.json': json.dumps({
                    'schemaVersion': 1,
                    'id': 'gpt-pet',
                    'name': 'GPT 动作包',
                    'idleAnimationId': 'idle_a',
                    'animations': [
                        {
                            'id': 'idle_a',
                            'name': '待机呼吸',
                            'category': '待机',
                            'sources': {'webp': 'spritesheet/idle.webp'},
                            'spritesheet': {'frameWidth': 64, 'frameHeight': 36, 'columns': 2, 'rows': 1, 'frameCount': 2, 'fps': 12},
                        },
                    ],
                }).encode('utf-8'),
                f'{pet_store.RAW_BASE}pets/gpt/actions.json': json.dumps({
                    'schemaVersion': 1,
                    'petId': 'gpt-pet',
                    'animations': [
                        {
                            'id': 'click_hi',
                            'name': '打招呼',
                            'category': '点击回应',
                            'sources': {'webp': 'spritesheet/click.webp'},
                            'spritesheet': {'frameWidth': 64, 'frameHeight': 36, 'columns': 2, 'rows': 1, 'frameCount': 2, 'fps': 12},
                        },
                        {
                            'id': 'play_ball',
                            'name': '抛球',
                            'category': '玩耍',
                            'sources': {'webp': 'spritesheet/play.webp'},
                            'spritesheet': {'frameWidth': 64, 'frameHeight': 36, 'columns': 2, 'rows': 1, 'frameCount': 2, 'fps': 12},
                        },
                    ],
                }).encode('utf-8'),
                f'{pet_store.RAW_BASE}pets/gpt/spritesheet/idle.webp': sheet_idle,
                f'{pet_store.RAW_BASE}pets/gpt/spritesheet/click.webp': sheet_click,
                f'{pet_store.RAW_BASE}pets/gpt/spritesheet/play.webp': sheet_play,
            }
            requested_urls: list[str] = []

            def fake_open(url: str, timeout: int = 15):
                requested_urls.append(url)
                return FakeResponse(routes[url])

            state_dir = tmp / 'state'
            self.assertEqual(pet_store.load_cached_catalog(state_dir=state_dir), [])
            self.assertEqual(len(pet_store.load_cached_catalog(state_dir=state_dir, fallback_default=True)), 9)
            with patch.object(pet_store, 'open_store_url', side_effect=fake_open):
                pets = pet_store.fetch_catalog(state_dir=state_dir)
                self.assertEqual(len(pets), 1)
                self.assertEqual(len(pet_store.load_cached_catalog(state_dir=state_dir)), 1)

                # Core tier downloads and validates
                requested_urls.clear()
                res_core = pet_store.download_pet_pack(pets[0], tier='core', state_dir=state_dir)
                self.assertEqual(res_core['key'], 'aboutme-gpt-pet')
                self.assertTrue((state_dir / 'characters' / 'aboutme-gpt-pet' / '素材清单.json').is_file())
                status = pet_store.installed_store_status(state_dir=state_dir)
                self.assertEqual(status['gpt-pet']['tier'], 'core')

                # Remove 'play.webp' from core manifest manually to test incremental upgrade skipping already downloaded files
                # Wait: because total <= 12, core took all 3; verify full upgrade reuses existing files without re-downloading!
                requested_urls.clear()
                res_full = pet_store.download_pet_pack(pets[0], tier='full', state_dir=state_dir)
                self.assertEqual(res_full['tier'], 'full')
                webp_fetches = [u for u in requested_urls if u.endswith('.webp')]
                self.assertEqual(webp_fetches, [])

    def test_select_core_caps_to_limit(self) -> None:
        anims = []
        for idx in range(80):
            cat = '移动' if idx < 15 else ('工作状态' if idx < 30 else '玩耍')
            anims.append({
                'id': f'act_{idx}',
                'name': f'动作{idx}',
                'category': cat,
                'sources': {'webp': f'spritesheet/a{idx}.webp'},
                'spritesheet': {'frameWidth': 640, 'frameHeight': 360, 'columns': 8, 'rows': 1, 'frameCount': 8, 'fps': 12},
            })
        defs = {
            'idleAnimationId': 'act_0',
            'manifestAnimations': anims[:2],
            'allAnimations': anims,
        }
        core = pet_store.select_pet_animations(defs, tier='core')
        self.assertLessEqual(len(core), pet_store.CORE_LIMIT)
        self.assertEqual(core[0]['id'], 'act_0')
        full = pet_store.select_pet_animations(defs, tier='full')
        self.assertEqual(len(full), 80)

    def test_allowed_store_redirect_security(self) -> None:
        self.assertTrue(pet_store.allowed_store_redirect('https://raw.githubusercontent.com/hunmer/aboutme-pets/main/pets.json'))
        self.assertFalse(pet_store.allowed_store_redirect('http://raw.githubusercontent.com/hunmer/aboutme-pets/main/pets.json'))
        self.assertFalse(pet_store.allowed_store_redirect('https://evil.example.com/pets.json'))

    def test_crop_width_flip_x_and_resize_preserve_seven_tuple(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            # Draw asymmetric marker on left side inside center 396x360 region of a 640x360 cell
            sheet = Image.new('RGBA', (640, 360), (0, 0, 0, 0))
            marker = Image.new('RGBA', (60, 200), (255, 60, 120, 255))
            # Place on left half inside centered 396px window (x = 122 + 30 = 152)
            sheet.paste(marker, (152, 140))
            path = tmp / 'asym.webp'
            sheet.save(path, 'WEBP', lossless=True)

            spec = {
                'frameWidth': 640,
                'frameHeight': 360,
                'columns': 1,
                'rows': 1,
                'frameCount': 1,
                'fps': 12,
                'cropWidth': 396,
                'flipX': True,
            }
            player = StreamPlayer()
            try:
                pm = player.start(path, 220, duration=1.0, spritesheet=spec)
                img = pm.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
                # FlipX moves marker from left half to right half; cropWidth=396 scales height close to ~200px
                self.assertEqual(QColor.fromRgba(img.pixel(35, 160)).alpha(), 0)
                self.assertEqual(QColor.fromRgba(img.pixel(185, 160)).alpha(), 255)
                # Resize must keep 7-tuple (cropWidth & flipX) intact
                pm_resized = player.resize(110)
                self.assertIsNotNone(pm_resized)
                img2 = pm_resized.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
                self.assertEqual(QColor.fromRgba(img2.pixel(18, 80)).alpha(), 0)
                self.assertEqual(QColor.fromRgba(img2.pixel(92, 80)).alpha(), 255)
            finally:
                player.close()

    def test_item_normalization_remove_pack_and_ui_panel(self) -> None:
        from PySide6.QtWidgets import QMessageBox
        from choice_controls import ChoiceCombo
        from desktop import DesktopPet
        from pet_store_ui import BUILTIN_BAILONG_ID, PetStorePanel

        left_item = pet_store._to_bailong_item(
            {
                'id': 'walk_l',
                'name': 'Left Walk',
                'category': '移动',
                'facing': 'left',
                'spritesheet': {'frameWidth': 640, 'frameHeight': 360, 'columns': 8, 'rows': 15, 'frameCount': 120, 'fps': 12},
            },
            'spritesheet/walk_l.webp',
        )
        self.assertEqual(left_item['spritesheet']['cropWidth'], 396)
        self.assertTrue(left_item['spritesheet']['flipX'])

        text_item = pet_store._to_bailong_item(
            {
                'id': 'txt_hi',
                'name': 'Text Banner',
                'category': '文字',
                'facing': 'left',
                'spritesheet': {'frameWidth': 640, 'frameHeight': 360, 'columns': 8, 'rows': 1, 'frameCount': 8, 'fps': 12},
            },
            'spritesheet/txt_hi.webp',
        )
        self.assertNotIn('flipX', text_item['spritesheet'])

        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            # Install a fake store pack and unrelated custom folder
            unrelated = tmp / 'characters' / 'custom-local'
            unrelated.mkdir(parents=True)
            (unrelated / 'keep.txt').write_text('keep', encoding='utf-8')

            pack = tmp / 'characters' / 'aboutme-dsh-pet'
            pack.mkdir(parents=True)
            _make_grid_webp(pack / 'idle.webp', fw=64, fh=36, cols=1, count=1)
            (pack / '素材清单.json').write_text(json.dumps({
                'character': '蓝毛小女仆',
                'idle': {
                    'id': 'idle',
                    'name': '待机',
                    'file': 'idle.webp',
                    'durationMs': 500,
                    'spritesheet': {'frameWidth': 64, 'frameHeight': 36, 'columns': 1, 'rows': 1, 'frameCount': 1, 'fps': 12},
                },
            }, ensure_ascii=False), encoding='utf-8')
            (pack / '.store-meta.json').write_text(json.dumps({'petId': 'dsh-pet', 'tier': 'core', 'installedCount': 1, 'totalAvailable': 101}), encoding='utf-8')
            (pack / '素材清单.json').write_text(json.dumps({
                'character': '蓝毛小女仆',
                'source': {'store': 'hunmer/aboutme-pets', 'petId': 'dsh-pet'},
                'idle': {
                    'id': 'idle',
                    'name': '待机',
                    'file': 'idle.webp',
                    'durationMs': 500,
                    'spritesheet': {'frameWidth': 64, 'frameHeight': 36, 'columns': 1, 'rows': 1, 'frameCount': 1, 'fps': 12},
                },
            }, ensure_ascii=False), encoding='utf-8')

            patches = [
                patch('enhanced.CONFIG', tmp / 'settings.json'),
                patch('enhanced.STATE_DIR', tmp),
                patch('desktop.CONFIG', tmp / 'settings.json'),
                patch('desktop.STATE_DIR', tmp),
            ]
            for pt in patches:
                pt.start()
            try:
                pet = DesktopPet(monitor=False)
                panel = PetStorePanel(pet, state_dir=tmp)
                self.assertIsInstance(panel.pet_combo, ChoiceCombo)
                # 1 built-in classic Bailong entry + 9 online store pets
                self.assertEqual(panel.pet_combo.count(), 10)
                self.assertEqual(panel.pet_combo.itemData(0), BUILTIN_BAILONG_ID)
                self.assertTrue(panel.builtin_container.isVisibleTo(panel))
                self.assertFalse(panel.store_container.isVisibleTo(panel))

                idx = panel.pet_combo.findData('dsh-pet')
                self.assertEqual(idx, 1)
                panel.pet_combo.setCurrentIndex(idx)
                self.assertFalse(panel.builtin_container.isVisibleTo(panel))
                self.assertTrue(panel.store_container.isVisibleTo(panel))
                self.assertTrue(panel.pet_combo.itemText(idx).startswith('✓ '))
                self.assertTrue(panel.switch_btn.isEnabled())
                self.assertTrue(panel.remove_btn.isEnabled())

                # Dropdown remains enabled while a download is running
                with patch.object(panel, '_busy', return_value=True):
                    panel._update_selected_info()
                    self.assertTrue(panel.pet_combo.isEnabled())
                    self.assertFalse(panel.core_btn.isEnabled())
                panel._update_selected_info()

                # Switching to store character auto-calibrates base size to match Bailong visual height
                panel._switch_selected()
                self.assertEqual(pet.settings['character'], 'aboutme-dsh-pet')
                self.assertFalse(pet.settings['typing_companion'])
                self.assertGreater(pet._character_base_size(), 256)
                self.assertEqual((pet.width(), pet.height()), (pet._character_base_size(), pet._character_base_size()))

                panel._switch_to_typing_companion()
                self.assertEqual(pet.settings['character'], 'builtin')
                self.assertTrue(pet.settings['typing_companion'])

                # Switch back to store pet, then remove with Yes confirmation -> auto-restores builtin typing companion
                panel._switch_selected()
                with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
                    panel._remove_selected()
                self.assertFalse(pack.exists())
                self.assertTrue(unrelated.exists())
                self.assertEqual(pet.settings['character'], 'builtin')
                self.assertTrue(pet.settings['typing_companion'])
                self.assertFalse(panel.pet_combo.itemText(idx).startswith('✓ '))

                # Embedded SettingsDialog page 4 exposes material_panel via pet_store_panel
                pet.open_settings()
                s = pet.settings_dialog
                s.build_page(4)
                self.assertIs(s.material_panel, s.pet_store_panel.material_panel)
                panel.shutdown()
                pet.close()
            finally:
                for pt in reversed(patches):
                    pt.stop()

    def test_store_characters_match_bailong_visual_height_and_panel_gap(self) -> None:
        from PySide6.QtWidgets import QApplication
        from desktop import DesktopPet
        qt_app = QApplication.instance() or QApplication([])

        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            chars = tmp / 'characters'

            # 1) Bailong gold-standard frame (256x256, opaque y = 21..238 -> 8.2%..93.0%)
            bailong_dir = chars / 'bailong-ref'
            bailong_dir.mkdir(parents=True)
            b_img = Image.new('RGBA', (256, 256), (0, 0, 0, 0))
            b_img.paste(Image.new('RGBA', (224, 217), (240, 230, 255, 255)), (16, 21))
            b_img.save(bailong_dir / 'idle.webp', 'WEBP', lossless=True)
            (bailong_dir / '素材清单.json').write_text(json.dumps({
                'character': '白龙标准',
                'idle': {'id': 'idle', 'name': '待机', 'file': 'idle.webp', 'durationMs': 1000},
                'variants': [],
            }, ensure_ascii=False), encoding='utf-8')

            # 2) Gemini-like aboutme-pets spritesheet (640x360, cropWidth=396, raw bbox y=22..323)
            gem_dir = chars / 'aboutme-gemini-sim'
            gem_dir.mkdir(parents=True)
            g_img = Image.new('RGBA', (640, 360), (0, 0, 0, 0))
            g_img.paste(Image.new('RGBA', (228, 301), (180, 130, 255, 255)), (206, 22))
            g_img.save(gem_dir / 'idle.webp', 'WEBP', lossless=True)
            (gem_dir / '素材清单.json').write_text(json.dumps({
                'character': 'Gemini 模拟',
                'source': {'store': 'hunmer/aboutme-pets', 'petId': 'gemini-pet'},
                'idle': {
                    'id': 'idle', 'name': '待机', 'file': 'idle.webp', 'durationMs': 1000,
                    'spritesheet': {'frameWidth': 640, 'frameHeight': 360, 'columns': 1, 'rows': 1, 'frameCount': 1, 'fps': 12, 'cropWidth': 396, 'flipX': True},
                },
                'variants': [],
            }, ensure_ascii=False), encoding='utf-8')

            # 3) Claude-like aboutme-pets spritesheet (640x360, cropWidth=396, raw bbox y=40..321)
            cld_dir = chars / 'aboutme-claude-sim'
            cld_dir.mkdir(parents=True)
            c_img = Image.new('RGBA', (640, 360), (0, 0, 0, 0))
            c_img.paste(Image.new('RGBA', (238, 281), (255, 190, 140, 255)), (206, 40))
            c_img.save(cld_dir / 'idle.webp', 'WEBP', lossless=True)
            (cld_dir / '素材清单.json').write_text(json.dumps({
                'character': 'Claude 模拟',
                'source': {'store': 'hunmer/aboutme-pets', 'petId': 'claude-pet'},
                'idle': {
                    'id': 'idle', 'name': '待机', 'file': 'idle.webp', 'durationMs': 1000,
                    'spritesheet': {'frameWidth': 640, 'frameHeight': 360, 'columns': 1, 'rows': 1, 'frameCount': 1, 'fps': 12, 'cropWidth': 396, 'flipX': True},
                },
                'variants': [],
            }, ensure_ascii=False), encoding='utf-8')

            patches = [
                patch('enhanced.CONFIG', tmp / 'settings.json'),
                patch('enhanced.STATE_DIR', tmp),
                patch('desktop.CONFIG', tmp / 'settings.json'),
                patch('desktop.STATE_DIR', tmp),
            ]
            for pt in patches:
                pt.start()
            try:
                pet = DesktopPet(monitor=False)
                try:
                    results = {}
                    for key in ('bailong-ref', 'aboutme-gemini-sim', 'aboutme-claude-sim'):
                        pet.switch_character(key)
                        pet.apply_settings({'scale': 0.8, 'typing_companion': False, 'bubble': True, 'panel_detached': False})
                        pet.move(300, 350)
                        pet.bubble.redraw()
                        pet.position_bubble()
                        qt_app.processEvents()
                        top_f, bot_f = pet._character_visual_metrics()
                        vis_h = (bot_f - top_f) * pet.height()
                        head_y = pet.frameGeometry().top() + top_f * pet.height()
                        panel_gap = head_y - (pet.bubble.geometry().bottom() + 1)
                        results[key] = (pet._character_base_size(), vis_h, panel_gap)

                    b_base, b_vis_h, b_gap = results['bailong-ref']
                    self.assertEqual(b_base, 256)
                    for key in ('aboutme-gemini-sim', 'aboutme-claude-sim'):
                        _, vis_h, gap = results[key]
                        self.assertAlmostEqual(vis_h, b_vis_h, delta=3.0, msg=f'{key} visual height {vis_h:.1f} != Bailong {b_vis_h:.1f}')
                        self.assertAlmostEqual(gap, b_gap, delta=3.0, msg=f'{key} panel gap {gap:.1f} != Bailong {b_gap:.1f}')
                finally:
                    pet.close()
                    qt_app.processEvents()
            finally:
                for pt in reversed(patches):
                    pt.stop()


    def test_transient_ssl_eof_retries_and_succeeds(self) -> None:
        import ssl
        import urllib.error

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = Path(tmp_dir)
            sheet_idle = _make_grid_webp(tmp / 'src' / 'idle.webp', fw=64, fh=36, cols=2, count=2)
            routes = {
                pet_store.CATALOG_URL: json.dumps({
                    'schemaVersion': 1,
                    'pets': [{
                        'id': 'qwen-pet',
                        'name': 'Qwen 动作包',
                        'manifest': 'pets/qwen/manifest.json',
                    }],
                }).encode('utf-8'),
                f'{pet_store.RAW_BASE}pets/qwen/manifest.json': json.dumps({
                    'schemaVersion': 1,
                    'id': 'qwen-pet',
                    'name': 'Qwen 动作包',
                    'idleAnimationId': 'idle_a',
                    'animations': [{
                        'id': 'idle_a',
                        'name': '待机',
                        'category': '待机',
                        'sources': {'webp': 'spritesheet/idle.webp'},
                        'spritesheet': {'frameWidth': 64, 'frameHeight': 36, 'columns': 2, 'rows': 1, 'frameCount': 2, 'fps': 12},
                    }],
                }).encode('utf-8'),
                f'{pet_store.RAW_BASE}pets/qwen/spritesheet/idle.webp': sheet_idle,
            }
            counts: dict[str, int] = {}

            def flaky_open(url: str, timeout: int = 15):
                counts[url] = counts.get(url, 0) + 1
                if counts[url] <= 2:
                    raise urllib.error.URLError(ssl.SSLEOFError(8, 'EOF occurred in violation of protocol'))
                return FakeResponse(routes[url])

            state_dir = tmp / 'state'
            with patch.object(pet_store, 'RETRY_BACKOFF_BASE', 0.0), \
                 patch.object(pet_store, 'open_store_url', side_effect=flaky_open):
                pets = pet_store.fetch_catalog(state_dir=state_dir)
                self.assertEqual(len(pets), 1)
                self.assertEqual(counts[pet_store.CATALOG_URL], 3)

                res = pet_store.download_pet_pack(pets[0], tier='core', state_dir=state_dir)
                self.assertEqual(res['key'], 'aboutme-qwen-pet')
                self.assertEqual(counts[f'{pet_store.RAW_BASE}pets/qwen/spritesheet/idle.webp'], 3)
                self.assertTrue((state_dir / 'characters' / 'aboutme-qwen-pet' / '素材清单.json').is_file())

    def test_download_pet_pack_resumes_from_stage_after_failure(self) -> None:
        import ssl
        import urllib.error

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = Path(tmp_dir)
            sheet_idle = _make_grid_webp(tmp / 'src' / 'idle.webp', fw=64, fh=36, cols=2, count=2)
            sheet_click = _make_grid_webp(tmp / 'src' / 'click.webp', fw=64, fh=36, cols=2, count=2)
            pet_entry = {
                'id': 'qwen-pet',
                'name': 'Qwen 动作包',
                'manifest': 'pets/qwen/manifest.json',
            }
            routes = {
                f'{pet_store.RAW_BASE}pets/qwen/manifest.json': json.dumps({
                    'schemaVersion': 1,
                    'id': 'qwen-pet',
                    'name': 'Qwen 动作包',
                    'idleAnimationId': 'idle_a',
                    'animations': [
                        {
                            'id': 'idle_a',
                            'name': '待机',
                            'category': '待机',
                            'sources': {'webp': 'spritesheet/idle.webp'},
                            'spritesheet': {'frameWidth': 64, 'frameHeight': 36, 'columns': 2, 'rows': 1, 'frameCount': 2, 'fps': 12},
                        },
                        {
                            'id': 'click_hi',
                            'name': '招手',
                            'category': '点击回应',
                            'sources': {'webp': 'spritesheet/click.webp'},
                            'spritesheet': {'frameWidth': 64, 'frameHeight': 36, 'columns': 2, 'rows': 1, 'frameCount': 2, 'fps': 12},
                        },
                    ],
                }).encode('utf-8'),
                f'{pet_store.RAW_BASE}pets/qwen/spritesheet/idle.webp': sheet_idle,
                f'{pet_store.RAW_BASE}pets/qwen/spritesheet/click.webp': sheet_click,
            }
            fail_click = True
            fetches: list[str] = []

            def open_with_fail(url: str, timeout: int = 15):
                fetches.append(url)
                if fail_click and url.endswith('click.webp'):
                    raise urllib.error.URLError(ssl.SSLEOFError(8, 'EOF occurred in violation of protocol'))
                return FakeResponse(routes[url])

            state_dir = tmp / 'state'
            with patch.object(pet_store, 'RETRY_BACKOFF_BASE', 0.0), \
                 patch.object(pet_store, 'open_store_url', side_effect=open_with_fail):
                with self.assertRaises(urllib.error.URLError):
                    pet_store.download_pet_pack(pet_entry, tier='core', state_dir=state_dir)

                stage_dir = state_dir / 'characters' / '.stage-aboutme-qwen-pet'
                self.assertTrue((stage_dir / 'spritesheet' / 'idle.webp').is_file())

                fail_click = False
                fetches.clear()
                res = pet_store.download_pet_pack(pet_entry, tier='core', state_dir=state_dir)
                self.assertEqual(res['key'], 'aboutme-qwen-pet')
                self.assertNotIn(f'{pet_store.RAW_BASE}pets/qwen/spritesheet/idle.webp', fetches)
                self.assertIn(f'{pet_store.RAW_BASE}pets/qwen/spritesheet/click.webp', fetches)
                self.assertFalse(stage_dir.exists())
                self.assertTrue((state_dir / 'characters' / 'aboutme-qwen-pet' / '素材清单.json').is_file())

    def test_cert_verification_error_does_not_retry(self) -> None:
        import ssl
        import urllib.error

        calls = 0

        def bad_cert(url: str, timeout: int = 15):
            nonlocal calls
            calls += 1
            raise urllib.error.URLError(ssl.SSLCertVerificationError(1, 'certificate verify failed'))

        with patch.object(pet_store, 'RETRY_BACKOFF_BASE', 0.0), \
             patch.object(pet_store, 'open_store_url', side_effect=bad_cert):
            with self.assertRaises(urllib.error.URLError):
                pet_store._download_json(pet_store.CATALOG_URL)
        self.assertEqual(calls, 1)


if __name__ == '__main__':
    unittest.main()
