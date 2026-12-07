"""Unit & visual integration tests for Bailong Typing Companion v7 (dynamic KuroCat-style arms + compact BongoCat tilt)."""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'app'))

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu

from desktop_core import DEFAULTS, normalized
from mac_input_hook import MACOS_KEYCODE_TO_VK, _KeyDeduplicator, hid_usage_to_vk
from typing_companion.layout import COMPANION_H, COMPANION_W, PerspectiveDeck
from typing_companion.renderer import TypingCompanionRenderer


class TypingCompanionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_defaults_and_normalization(self) -> None:
        self.assertIs(DEFAULTS['typing_companion'], True)
        self.assertIs(DEFAULTS['tc_key_bubbles'], True)
        self.assertIs(DEFAULTS['tc_privacy_guard'], True)
        self.assertIs(DEFAULTS['tc_codex_autotype'], True)
        cfg = normalized({'typing_companion': False, 'tc_key_bubbles': 'bad'})
        self.assertIs(cfg['typing_companion'], False)
        self.assertIs(cfg['tc_key_bubbles'], True)

    def test_compact_tilted_180_keyboard_and_keycodes(self) -> None:
        self.assertEqual((COMPANION_W, COMPANION_H), (280, 236))
        deck = PerspectiveDeck()
        self.assertGreaterEqual(len(deck.keys), 60)

        self.assertLess(deck.keys['space'].local_center.y(), deck.keys['1'].local_center.y())
        self.assertGreater(deck.keys['esc'].local_center.x(), deck.KB_LOCAL_CX + 45.0)
        self.assertGreater(deck.keys['esc'].local_center.y(), deck.keys['space'].local_center.y() + 25.0)
        self.assertLess(deck.keys['j'].local_center.x(), deck.KB_LOCAL_CX)
        self.assertGreater(deck.keys['f'].local_center.x(), deck.KB_LOCAL_CX)

        for kc in (0x00, 0x0E, 0x31, 0x24, 0x33, 0x35, 0x38, 0x37, 0x7B, 0x7E):
            vk = MACOS_KEYCODE_TO_VK.get(kc)
            self.assertIsNotNone(vk)
            self.assertIsNotNone(deck.resolve_vk(vk))

        for usage in (0x04, 0x08, 0x28, 0x2A, 0x2C, 0xE1, 0xE3, 0x50, 0x52):
            vk = hid_usage_to_vk(usage)
            self.assertIsNotNone(vk)
            self.assertIsNotNone(deck.resolve_vk(vk))

        dedup = _KeyDeduplicator()
        self.assertIs(dedup.on_down(0x45, src=0, repeat=False), False)
        self.assertIsNone(dedup.on_down(0x45, src=1, repeat=False))
        self.assertTrue(dedup.on_up(0x45))
        self.assertFalse(dedup.on_up(0x45))

    def test_v7_live_per_key_paw_tracking_mouse_glide_and_expressions(self) -> None:
        r = TypingCompanionRenderer()
        sprites = r.ensure_sprites()
        for key in TypingCompanionRenderer.SPRITE_NAMES:
            self.assertFalse(sprites[key].isNull(), f'missing v7 sprite {key}')

        # 1) Mouse gliding visibly moves left_paw 180°-mirrored across mouse pad (facing user: top-left -> bottom-right!)
        r.reset_transient(1.0)
        r.on_mouse_move(0.10, 0.20, 1.0)
        r.on_cursor_vector(-300.0, -150.0, 1.0)
        for i in range(25):
            r.step(1.0 + (i + 1) * 0.016, 0.016)
        lx_topleft, ly_topleft = r.left_paw.x, r.left_paw.y
        r.on_mouse_move(0.95, 0.85, 1.6)
        for i in range(25):
            r.step(1.6 + (i + 1) * 0.016, 0.016)
        self.assertGreater(lx_topleft - r.left_paw.x, 10.0)
        self.assertGreater(ly_topleft - r.left_paw.y, 4.0)

        # 2) Pressing keys moves paws directly onto the REAL key regions (Enter & Esc) while face stays calm!
        t2 = 2.5
        r.on_key_down(0x0D, t2)         # Enter (left-middle keyboard zone)
        r.on_key_down(0x1B, t2 + 0.01)  # Esc (bottom-right keyboard corner)
        for i in range(18):
            r.step(t2 + 0.01 + (i + 1) * 0.016, 0.016)
        self.assertEqual(r.choose_expression(t2 + 0.30), 'idle')
        self.assertEqual(r.left_paw.mode, 'poke')
        self.assertEqual(r.right_paw.mode, 'poke')
        enter_c = r.deck.keys['enter'].center
        esc_c = r.deck.keys['esc'].center
        self.assertLess(math.hypot(r.left_paw.x - enter_c.x(), r.left_paw.y - enter_c.y()), 6.0)
        self.assertLess(math.hypot(r.right_paw.x - esc_c.x(), r.right_paw.y - esc_c.y()), 8.0)

        # 3) Full KuroCat interactive expression suite: headpat -> happy (B), click -> random pool (no immediate repeat),
        #    Codex complete -> starry, Backspace spam -> angry (💢), idle 40s -> sleepy,
        #    typing >= 20 keys + pause stays calm idle (NO auto smug!), privacy -> shy!
        r.reset_transient(4.0)
        r.on_head_stroke(30.0, 0.0, 4.02)
        self.assertEqual(r.choose_expression(4.05), 'happy')

        r.reset_transient(5.0)
        click_pool = {'flustered', 'wink', 'smug', 'happy', 'starry'}
        seen_clicks = set()
        prev_click = None
        for idx in range(40):
            t_c = 5.02 + idx * 0.04
            got = r.on_pet_click(t_c)
            self.assertIn(got, click_pool)
            self.assertNotEqual(got, prev_click)
            self.assertEqual(r.choose_expression(t_c + 0.01), got)
            seen_clicks.add(got)
            prev_click = got
        self.assertEqual(seen_clicks, click_pool)

        r.reset_transient(7.0)
        r.trigger_celebrate(7.02, 2.5)
        self.assertEqual(r.choose_expression(7.20), 'starry')

        r.reset_transient(8.0)
        for i in range(7):
            r.on_key_down(0x08, 8.0 + i * 0.12)
        self.assertEqual(r.choose_expression(8.90), 'angry')

        # Sustained fast typing must stay calm idle (never auto starry/happy), and after 0.9s pause -> 50% angry
        from unittest.mock import patch
        r.reset_transient(10.0)
        r.next_blink_at = 999.0
        for i in range(40):
            t_k = 10.0 + i * 0.08
            r.on_key_down(0x44, t_k)
            r.on_key_up(0x44, t_k + 0.03)
            r.step(t_k + 0.04, 0.04)
        self.assertEqual(r.choose_expression(13.25), 'idle')
        with patch('typing_companion.renderer.random.random', return_value=0.25):
            r.step(14.2, 0.016)
        self.assertEqual(r.choose_expression(14.2), 'angry')

        r.reset_transient(15.0)
        r.next_blink_at = 999.0
        for i in range(19):
            t_k = 15.0 + i * 0.05
            r.on_key_down(0x44, t_k)
            r.on_key_up(0x44, t_k + 0.02)
        with patch('typing_companion.renderer.random.random', return_value=0.75):
            r.step(17.0, 0.016)
        self.assertEqual(r.choose_expression(17.0), 'idle')

        r.reset_transient(14.0)
        r.next_blink_at = 999.0
        r.step(55.0, 0.016)
        self.assertEqual(r.choose_expression(55.0), 'sleepy')

        # 4) Privacy guard clears keys/bubbles and switches to shy
        r.set_privacy_mode(True, 60.0)
        self.assertEqual(r.choose_expression(60.1), 'shy')
        self.assertEqual(len(r.pressed_keys), 0)
        self.assertEqual(len(r.bubbles), 0)

        # 5) P0+P1 KuroCat-inspired drag lift, dangling paws, dual-axis shake -> dizzy, landing dust, cross-fade & idle vignettes
        r.set_privacy_mode(False, 70.0)
        r.reset_transient(70.0)
        r.next_blink_at = 999.0
        r.set_dragging(True, 70.05)
        for i in range(15):
            t_d = 70.05 + (i + 1) * 0.016
            r.update_drag_velocity(1.8 if i % 4 < 2 else -1.8, 0.0, t_d)
            r.step(t_d, 0.016)
        self.assertGreater(r.drag_amount, 0.4)
        self.assertEqual(r.left_paw.mode, 'dangle')
        self.assertEqual(r.right_paw.mode, 'dangle')

        # 3 rapid X-axis reversals trigger dizzy with orbiting stars!
        t_sh = 70.5
        for vel in (1.6, -1.6, 1.6, -1.6):
            t_sh += 0.14
            r.update_drag_velocity(vel, 0.0, t_sh)
            r.step(t_sh, 0.016)
        self.assertTrue(r.is_dizzy(t_sh + 0.05))
        self.assertGreater(r.dizzy_amount, 0.05)

        # Release drag -> landing squash + 2 dust particles at bottom desk corners
        r.set_dragging(False, t_sh + 0.1)
        dust_pts = [pt for pt in r.particles if pt.kind == 'dust']
        self.assertGreaterEqual(len(dust_pts), 2)
        self.assertTrue(all(pt.y >= 165.0 for pt in dust_pts))
        # Sitting-body transform must keep lift_y == 0 and rot_deg within ±3° so cropped bottom edge never exposes
        lift_y, rot_deg, _, _, pivot_y = r._body_transform_params(t_sh + 0.12)
        self.assertEqual(lift_y, 0.0)
        self.assertLessEqual(abs(rot_deg), 3.0)
        self.assertEqual(pivot_y, r.deck.DESK_PIVOT_Y)
        self.assertEqual(r.choose_expression(t_sh + 0.12), 'angry')

        # Cheek stroke -> wink + progressive blush; fast pointer -> curious; idle 28s -> doze_nod vignette
        r.reset_transient(80.0)
        r.next_blink_at = 999.0
        r.on_cheek_stroke(28.0, 0.0, 80.05)
        r.step(80.10, 0.05)
        self.assertEqual(r.choose_expression(80.10), 'wink')
        self.assertGreater(r.blush_amount, 0.05)

        r.reset_transient(90.0)
        r.next_blink_at = 999.0
        for i, nx in enumerate((0.1, 0.45, 0.85, 0.25)):
            r.on_mouse_move(nx, 0.5, 91.0 + i * 0.04)
        r.step(91.2, 0.05)
        self.assertGreater(r.curious_amount, 0.1)

        # Doze nod vignette triggers around 26-38s idle, then 4-tier pacing drops to sleep at >100s
        r.reset_transient(100.0)
        r.next_blink_at = 999.0
        r.step(127.0, 0.016)
        self.assertIsNotNone(r._idle_act)
        self.assertEqual(r._idle_act['kind'], 'doze_nod')
        self.assertEqual(r.choose_expression(127.5), 'sleepy')
        r.step(129.2, 0.016)
        self.assertTrue(r._doze_jolt_fired)

        # Paint smoke test across angry, flustered, dizzy, drag, and screen-edge wall-peek states
        img = QImage(COMPANION_W * 2, COMPANION_H * 2, QImage.Format.Format_ARGB32)
        p = QPainter(img)
        r.trigger_dizzy(130.0, 2.0)
        r.step(130.1, 0.016)
        r.paint(p, QRectF(0, 0, COMPANION_W * 2, COMPANION_H * 2), 2.0, 130.1)

        # Screen-edge wall-peek (KuroCat-style): preview -> lock left -> hover pop-out -> lock right -> release
        r.reset_transient(140.0)
        r.next_blink_at = 999.0
        r.set_dragging(True, 140.05)
        r.set_peek_preview('left', 140.10)
        for i in range(25):
            r.step(140.10 + (i + 1) * 0.016, 0.016)
        self.assertGreater(r.peek_amount, 0.75)
        self.assertEqual(r.choose_expression(140.55), 'idle')
        r.set_peek_edge('left', 140.55)
        r.set_dragging(False, 140.55, land_fx=False)
        r.set_peek_hovered(True)
        for i in range(25):
            r.step(140.55 + (i + 1) * 0.016, 0.016)
        self.assertTrue(r.is_peeking())
        self.assertGreater(r.peek_hover, 0.70)
        self.assertTrue(r.hit_test(40.0, 118.0, COMPANION_W, COMPANION_H))
        self.assertFalse(r.hit_test(230.0, 118.0, COMPANION_W, COMPANION_H))
        r.paint(p, QRectF(0, 0, COMPANION_W * 2, COMPANION_H * 2), 2.0, 141.0)

        r.set_peek_edge('right', 141.10)
        for i in range(25):
            r.step(141.10 + (i + 1) * 0.016, 0.016)
        self.assertTrue(r.hit_test(240.0, 118.0, COMPANION_W, COMPANION_H))
        self.assertFalse(r.hit_test(40.0, 118.0, COMPANION_W, COMPANION_H))
        r.paint(p, QRectF(0, 0, COMPANION_W * 2, COMPANION_H * 2), 2.0, 141.55)

        r.set_peek_edge('none', 141.60)
        for i in range(40):
            r.step(141.60 + (i + 1) * 0.016, 0.016)
        self.assertFalse(r.is_peeking())
        p.end()

        preview_out = os.environ.get('TC_PREVIEW_OUT')
        if preview_out:
            self._save_showcase(Path(preview_out))

    def _save_showcase(self, path: Path) -> None:
        scale = 2
        pw, ph = COMPANION_W * scale, COMPANION_H * scale
        sheet = QImage(pw * 4, ph * 2, QImage.Format.Format_RGBA8888)
        sheet.fill(QColor('#f3effa'))
        p = QPainter(sheet)

        def _render_cell(col: int, row: int, setup_fn, t_end: float) -> None:
            r = TypingCompanionRenderer()
            r.reset_transient(1.0)
            r.next_blink_at = 999.0
            setup_fn(r)
            r.paint(p, QRectF(pw * col, ph * row, pw, ph), 1.0, t_end)

        # Row 0: (0) Happy B (headpat) | (1) Wink D (click) | (2) Angry (4x poke) | (3) Sleepy (idle Zzz)
        def _happy(r: TypingCompanionRenderer) -> None:
            r.on_head_stroke(36.0, 0.0, 1.02)
            r.trigger_happy(1.04, 2.5)
            for i in range(14):
                r.step(1.04 + (i + 1) * 0.016, 0.016)

        def _wink(r: TypingCompanionRenderer) -> None:
            r.on_pet_click(1.04)
            for i in range(14):
                r.step(1.04 + (i + 1) * 0.016, 0.016)

        def _angry(r: TypingCompanionRenderer) -> None:
            r.trigger_angry(1.04, 2.8)
            r.on_key_down(0x0D, 1.06)
            for i in range(14):
                r.step(1.06 + (i + 1) * 0.016, 0.016)

        def _sleepy(r: TypingCompanionRenderer) -> None:
            r.step(46.0, 0.016)
            for i in range(12):
                r.step(46.0 + (i + 1) * 0.016, 0.016)

        # Row 1: (0) Starry (Codex complete) | (1) Smug (typing burst done) | (2) Flustered (Backspace spam) | (3) Shy (password guard)
        def _starry(r: TypingCompanionRenderer) -> None:
            r.trigger_celebrate(1.04, 2.6)
            for i in range(14):
                r.step(1.04 + (i + 1) * 0.016, 0.016)

        def _smug(r: TypingCompanionRenderer) -> None:
            r.trigger_smug(1.04, 2.4)
            r.on_key_down(0x44, 1.06)
            for i in range(14):
                r.step(1.06 + (i + 1) * 0.016, 0.016)

        def _flustered(r: TypingCompanionRenderer) -> None:
            r.trigger_flustered(1.04, 2.4)
            r.on_key_down(0x08, 1.06)
            for i in range(14):
                r.step(1.06 + (i + 1) * 0.016, 0.016)

        def _shy(r: TypingCompanionRenderer) -> None:
            r.set_privacy_mode(True, 1.04)
            r.on_privacy_pulse(1.06)
            for i in range(12):
                r.step(1.06 + (i + 1) * 0.016, 0.016)

        _render_cell(0, 0, _happy, 1.30)
        _render_cell(1, 0, _wink, 1.30)
        _render_cell(2, 0, _angry, 1.30)
        _render_cell(3, 0, _sleepy, 46.25)
        _render_cell(0, 1, _starry, 1.30)
        _render_cell(1, 1, _smug, 1.30)
        _render_cell(2, 1, _flustered, 1.30)
        _render_cell(3, 1, _shy, 1.28)

        p.end()
        path.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(str(path))

    def test_desktop_pet_menu_and_dock_position_preservation(self) -> None:
        from desktop import DesktopPet

        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            patches = [
                patch('enhanced.CONFIG', tmp / 'settings.json'),
                patch('enhanced.STATE_DIR', tmp),
                patch('desktop.CONFIG', tmp / 'settings.json'),
                patch('desktop.STATE_DIR', tmp),
                patch('desktop_settings.autostart_enabled', return_value=False),
            ]
            for pt in patches:
                pt.start()
            try:
                pet = DesktopPet(monitor=False)
                pet.show()

                root_menu = QMenu()
                pet.build_menu(root_menu, tray=False)
                names = [a.objectName() for a in root_menu.actions() if a.objectName()]
                self.assertIn('command_typing_companion', names)
                self.assertEqual(names.index('command_typing_companion'), names.index('command_walk') + 1)

                # Default fresh launch starts directly in Typing Companion mode!
                self.assertTrue(pet.is_typing_companion())
                pet.apply_settings({'typing_companion': False, 'scale': 0.8})
                screen = QApplication.primaryScreen()
                phys = screen.geometry()
                parked_x = phys.right() - pet.width() - 11
                parked_y = phys.bottom() - pet.height() + 16
                pet.move(parked_x, parked_y)

                pet.apply_settings({'typing_companion': True})
                self.assertTrue(pet.is_typing_companion())
                self.assertEqual((pet.width(), pet.height()), (round(COMPANION_W * 0.8), round(COMPANION_H * 0.8)))
                self.assertLessEqual(pet.geometry().right(), phys.right())
                self.assertEqual(pet.geometry().bottom() + 1, parked_y + round(256 * 0.8))

                pet.apply_settings({'typing_companion': False})
                self.assertFalse(pet.is_typing_companion())
                self.assertEqual((pet.x(), pet.y()), (parked_x, parked_y))

                pet.close()
            finally:
                for pt in reversed(patches):
                    pt.stop()

    def test_typing_skin_import_fallback_and_trigger_customization(self) -> None:
        from PIL import Image
        from desktop import DesktopPet
        from desktop_core import DEFAULTS
        from typing_companion.renderer import TypingCompanionRenderer
        from typing_companion.skins import import_skin, list_skins, resolve_skin

        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            src_skin = tmp / 'custom_src'
            src_skin.mkdir()
            # Create a tiny valid custom idle sprite ONLY (partial pack)
            Image.new('RGBA', (64, 64), (10, 200, 120, 255)).save(str(src_skin / 'bongo_body_idle.png'))
            (src_skin / 'skin.json').write_text(
                json.dumps({'name': '测试青龙娘', 'author': 'qa', 'body_size': 256}, ensure_ascii=False),
                encoding='utf-8',
            )
            imported = import_skin(src_skin, state_dir=tmp)
            self.assertFalse(imported['builtin'])
            self.assertEqual(imported['name'], '测试青龙娘')
            self.assertEqual([s['id'] for s in list_skins(state_dir=tmp)][0], 'bailong')
            self.assertEqual(resolve_skin(imported['id'], state_dir=tmp)['name'], '测试青龙娘')

            renderer = TypingCompanionRenderer()
            self.assertTrue(renderer.set_skin(imported['id'], imported['dir'], imported['meta']))
            raw = renderer._ensure_raw_images()
            self.assertFalse(raw['bongo_body_idle'].isNull())
            # Partial custom pack falls back to custom idle, NOT Bailong's face or split eye layers
            self.assertEqual(raw['bongo_body_happy'].size().width(), 64)
            self.assertTrue(raw['bongo_irises'].isNull())
            self.assertFalse(raw['bongo_paw_l'].isNull())

            # Trigger expression customization works across triggers
            renderer.set_trigger_expressions({
                **DEFAULTS['tc_trigger_expressions'],
                'click': 'starry',
                'head_stroke': 'none',
                'backspace_spam': 'happy',
                'burst_pause': 'wink',
            })
            now = 200.0
            self.assertEqual(renderer.on_pet_click(now), 'starry')
            self.assertEqual(renderer.choose_expression(now + 0.1), 'starry')
            renderer.on_pet_click(now)  # clears starry cleanly too
            renderer.pet_energy = 0.8
            # head_stroke set to 'none' -> does NOT trigger happy when petted
            self.assertNotEqual(renderer.choose_expression(now + 3.0), 'happy')
            # backspace spam triggers customized 'happy' instead of default 'angry'
            for k in range(7):
                renderer.on_key_down(0x08, now + 4.0 + k * 0.05)
            self.assertEqual(renderer.choose_expression(now + 4.5), 'happy')

            # Settings UI 「打字」 page exposes skins + triggers and applies cleanly
            patches = [
                patch('enhanced.CONFIG', tmp / 'settings.json'),
                patch('enhanced.STATE_DIR', tmp),
                patch('desktop.CONFIG', tmp / 'settings.json'),
                patch('desktop.STATE_DIR', tmp),
                patch('desktop_settings.autostart_enabled', return_value=False),
                patch('codex_startup.enabled', return_value=False),
                patch('typing_companion.skins.skins_dir', return_value=tmp / 'typing-skins'),
            ]
            for pt in patches:
                pt.start()
            try:
                pet = DesktopPet(monitor=False)
                pet.open_settings()
                self.app.processEvents()
                s = pet.settings_dialog
                s.build_page(2)
                self.app.processEvents()
                self.assertEqual(s.tabs.tabText(2), '打字')
                skin_idx = s.tc_skin_combo.findData(imported['id'])
                self.assertGreater(skin_idx, 0)
                s.tc_skin_combo.setCurrentIndex(skin_idx)
                bs_combo = s.tc_trigger_combos['backspace_spam']
                bs_combo.setCurrentIndex(bs_combo.findData('smug'))
                self.app.processEvents()
                s.apply()
                self.app.processEvents()
                self.assertEqual(pet.settings['tc_skin'], imported['id'])
                self.assertEqual(pet.settings['tc_trigger_expressions']['backspace_spam'], 'smug')
                self.assertEqual(pet.typing_companion.renderer.skin_id, imported['id'])
                self.assertEqual(pet.typing_companion.renderer.trigger_expressions['backspace_spam'], 'smug')
                pet.close()
            finally:
                for pt in reversed(patches):
                    pt.stop()

    def test_import_antigravity_star_suite_and_switch_store_character(self) -> None:
        from PIL import Image
        from desktop import DesktopPet
        from typing_companion.skins import import_skin

        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            src = tmp / 'Antigravity-Star-Suite'
            frames = src / 'frames'
            frames.mkdir(parents=True)
            (src / 'manifest.json').write_text(json.dumps({
                'id': 'gemini-star-v1',
                'name': 'Gemini Star',
                'author': 'Community',
                'frames': {
                    'idle': 'frames/idle.png',
                    'blink': 'frames/blink.png',
                    'proud': 'frames/proud-v3.png',
                    'sad': 'frames/sad-v3.png',
                },
            }), encoding='utf-8')
            for fname, color in (
                ('idle.png', (120, 130, 245, 255)),
                ('blink.png', (130, 140, 245, 255)),
                ('proud-v3.png', (245, 160, 220, 255)),
                ('sad-v3.png', (110, 120, 200, 255)),
            ):
                canvas = Image.new('RGBA', (686, 573), (0, 0, 0, 0))
                patch_box = Image.new('RGBA', (400, 400), color)
                canvas.paste(patch_box, (143, 80))
                canvas.save(frames / fname, 'PNG')

            skin = import_skin(src, state_dir=tmp)
            self.assertEqual(skin['id'], 'gemini-star-v1')
            skin_dir = Path(skin['dir'])
            for expected in (
                'bongo_body_idle.png',
                'bongo_body_blink.png',
                'bongo_body_happy.png',
                'bongo_body_smug.png',
                'bongo_body_starry.png',
                'bongo_body_flustered.png',
                'bongo_body_sleepy.png',
            ):
                p = skin_dir / expected
                self.assertTrue(p.is_file(), f'missing {expected}')
                with Image.open(p) as out:
                    self.assertEqual(out.size, (512, 512))
                    # Bottom-aligned: row 510 should contain opaque pixels
                    self.assertGreater(out.getpixel((256, 510))[3], 0)

            # Switching to an online store / custom character auto-disables typing companion overlay
            char_dir = tmp / 'characters' / 'aboutme-gpt-pet'
            char_dir.mkdir(parents=True)
            img = Image.new('RGBA', (64, 36), (120, 180, 255, 255))
            sheet = char_dir / 'idle.webp'
            img.save(sheet, 'WEBP', lossless=True)
            (char_dir / '素材清单.json').write_text(json.dumps({
                'character': 'GPT 动作包',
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
                self.assertTrue(pet.settings['typing_companion'])
                pet.switch_character('aboutme-gpt-pet')
                self.assertFalse(pet.settings['typing_companion'])
                self.assertTrue(pet.settings['character_visible'])
                pet.close()
            finally:
                for pt in reversed(patches):
                    pt.stop()

    def test_mouse_mirror_toggle_and_four_edge_snap_switches(self) -> None:
        from PySide6.QtCore import QRect
        from desktop import DesktopPet

        self.assertIs(DEFAULTS['tc_mouse_mirror'], True)
        self.assertIs(DEFAULTS['tc_edge_snap_lr'], True)
        self.assertIs(DEFAULTS['tc_edge_snap_tb'], False)

        # Renderer mouse mirror vs direct follow produce opposite delta relative to center
        r = TypingCompanionRenderer()
        r.on_mouse_move(0.0, 0.0, 1.0)
        r.mouse_mirror = True
        mx_mir, my_mir = r._mouse_local_pos()
        r.mouse_mirror = False
        mx_dir, my_dir = r._mouse_local_pos()
        self.assertGreater(mx_mir, r.deck.MOUSE_LOCAL_X)
        self.assertLess(mx_dir, r.deck.MOUSE_LOCAL_X)
        self.assertGreater(my_mir, r.deck.MOUSE_LOCAL_Y)
        self.assertLess(my_dir, r.deck.MOUSE_LOCAL_Y)

        # Render & hit-test 'top' and 'bottom' edge peeks cleanly
        img = QImage(COMPANION_W * 2, COMPANION_H * 2, QImage.Format.Format_RGBA8888)
        p = QPainter(img)
        for edge_name, hit_pt, miss_pt in (
            ('top', (COMPANION_W * 0.5, 24.0), (COMPANION_W * 0.5, COMPANION_H - 20.0)),
            ('bottom', (COMPANION_W * 0.5, COMPANION_H - 24.0), (COMPANION_W * 0.5, 20.0)),
        ):
            r.reset_transient(10.0)
            r.set_peek_edge(edge_name, 10.1)
            for i in range(25):
                r.step(10.1 + (i + 1) * 0.016, 0.016)
            self.assertEqual(r.peek_edge, edge_name)
            self.assertTrue(r.hit_test(hit_pt[0], hit_pt[1], COMPANION_W, COMPANION_H))
            self.assertFalse(r.hit_test(miss_pt[0], miss_pt[1], COMPANION_W, COMPANION_H))
            r.paint(p, QRectF(0, 0, COMPANION_W * 2, COMPANION_H * 2), 2.0, 10.6)
        p.end()

        # Settings UI switches + DesktopPet 4-combination edge gating + axis disable auto-release
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            patches = [
                patch('enhanced.CONFIG', tmp / 'settings.json'),
                patch('enhanced.STATE_DIR', tmp),
                patch('desktop.CONFIG', tmp / 'settings.json'),
                patch('desktop.STATE_DIR', tmp),
                patch('desktop_settings.autostart_enabled', return_value=False),
                patch('codex_startup.enabled', return_value=False),
            ]
            for pt in patches:
                pt.start()
            try:
                pet = DesktopPet(monitor=False)
                # Simulate macOS 25px menu bar + 80px Dock reservation inside a 1440x900 screen
                fake_avail = QRect(0, 25, 1440, 795)

                class _FakeScreen:
                    def name(self):
                        return 'FakeScreen'

                    def geometry(self):
                        return QRect(0, 0, 1440, 900)

                    def availableGeometry(self):
                        return fake_avail

                with patch('desktop.QApplication.screenAt', return_value=_FakeScreen()), \
                     patch('desktop.QApplication.screens', return_value=[_FakeScreen()]):
                    # Left edge enabled, top disabled -> detects 'left' at left border, 'none' at top border
                    pet.move(0, 300)
                    self.assertEqual(pet._outer_screen_edge()[0], 'left')
                    pet.move(500, 25)
                    self.assertEqual(pet._outer_screen_edge()[0], 'none')

                    # Enable TB only, disable LR
                    pet.apply_settings({'tc_edge_snap_lr': False, 'tc_edge_snap_tb': True})
                    pet.move(0, 300)
                    self.assertEqual(pet._outer_screen_edge()[0], 'none')
                    pet.move(500, 25)
                    edge_top, snap_top = pet._outer_screen_edge()
                    self.assertEqual(edge_top, 'top')
                    self.assertEqual(snap_top.top(), 25)

                    # Dock top (y + h - 1 == 819) must NOT trigger bottom snap early; physical bottom (899) must!
                    pet.move(500, fake_avail.bottom() - pet.height() + 1)
                    self.assertEqual(pet._outer_screen_edge()[0], 'none')
                    pet.move(500, 900 - pet.height())
                    edge_bot, snap_bot = pet._outer_screen_edge()
                    self.assertEqual(edge_bot, 'bottom')
                    self.assertEqual(snap_bot.bottom(), 899)

                    # Bubble / status capsule tightly hugs the peeking head on bottom & top edges
                    tc = pet.ensure_typing_companion()
                    sy = pet.height() / 236.0
                    pet.move(500, snap_bot.bottom() - pet.height() + 1)
                    tc.set_peek_edge('bottom')
                    pet.bubble.show()
                    pet.position_bubble()
                    expected_bot_bubble_bottom = pet.frameGeometry().bottom() - round(98 * sy) - 8
                    self.assertLessEqual(abs(pet.bubble.geometry().bottom() - expected_bot_bubble_bottom), 6)

                    pet.move(500, snap_top.top())
                    tc.set_peek_edge('top')
                    pet.position_bubble()
                    expected_top_bubble_top = pet.frameGeometry().top() + round(98 * sy) + 8
                    self.assertLessEqual(abs(pet.bubble.geometry().top() - expected_top_bubble_top), 6)
                    tc.set_peek_edge('none')

                    # Enable BOTH LR and TB simultaneously
                    pet.apply_settings({'tc_edge_snap_lr': True, 'tc_edge_snap_tb': True})
                    pet.move(0, 300)
                    self.assertEqual(pet._outer_screen_edge()[0], 'left')
                    pet.move(500, 25)
                    self.assertEqual(pet._outer_screen_edge()[0], 'top')

                    # Active TB peek releases immediately when tc_edge_snap_tb is turned off
                    tc.set_peek_edge('top')
                    self.assertEqual(tc.get_peek_edge(), 'top')
                    pet.apply_settings({'tc_edge_snap_tb': False})
                    self.assertEqual(tc.get_peek_edge(), 'none')

                    # Disable BOTH -> never snaps on any edge
                    pet.apply_settings({'tc_edge_snap_lr': False, 'tc_edge_snap_tb': False})
                    pet.move(0, 300)
                    self.assertEqual(pet._outer_screen_edge()[0], 'none')
                    pet.move(500, 25)
                    self.assertEqual(pet._outer_screen_edge()[0], 'none')

                # SettingsDialog 「打字」 page exposes all 3 switches and persists cleanly
                pet.open_settings()
                self.app.processEvents()
                s = pet.settings_dialog
                s.build_page(2)
                s.fields['tc_mouse_mirror'].setChecked(False)
                s.fields['tc_edge_snap_lr'].setChecked(True)
                s.fields['tc_edge_snap_tb'].setChecked(True)
                self.app.processEvents()
                s.apply()
                self.app.processEvents()
                self.assertIs(pet.settings['tc_mouse_mirror'], False)
                self.assertIs(pet.settings['tc_edge_snap_lr'], True)
                self.assertIs(pet.settings['tc_edge_snap_tb'], True)
                self.assertIs(pet.ensure_typing_companion().renderer.mouse_mirror, False)
                pet.close()
            finally:
                for pt in reversed(patches):
                    pt.stop()

    def test_star_cat_builtin_and_custom_single_image_folder_import(self) -> None:
        from PIL import Image, ImageDraw
        from PySide6.QtWidgets import QPushButton
        from desktop import DesktopPet
        from typing_companion.skins import (
            BUILTIN_SKIN_ID,
            STAR_CAT_SKIN_ID,
            STYLE_PROMPT_TEMPLATE,
            import_skin,
            import_skin_image,
            list_skins,
            remove_skin,
            resolve_skin,
        )

        # 1. Built-in star_cat appears with builtin=True, loads all sprites + gaze layers, renders cleanly
        skins = list_skins()
        ids = [s['id'] for s in skins]
        self.assertIn(BUILTIN_SKIN_ID, ids)
        self.assertIn(STAR_CAT_SKIN_ID, ids)
        star_cat = resolve_skin(STAR_CAT_SKIN_ID)
        self.assertTrue(star_cat['builtin'])
        r = TypingCompanionRenderer()
        self.assertTrue(r.set_skin(STAR_CAT_SKIN_ID, star_cat['dir'], star_cat.get('meta')))
        img = QImage(COMPANION_W * 2, COMPANION_H * 2, QImage.Format.Format_RGBA8888)
        p = QPainter(img)
        for expr in (None, 'happy', 'wink', 'angry', 'starry'):
            r.reset_transient(10.0)
            if expr:
                r.trigger_manual_expression(expr, 10.0, 4.0)
            r.paint(p, QRectF(0, 0, COMPANION_W * 2, COMPANION_H * 2), 2.0, 10.2)
        p.end()
        self.assertGreater(len(STYLE_PROMPT_TEMPLATE), 80)

        # 2. Single-image import (solid white JPG -> auto alpha matting & 512x512 alignment) + friendly folder + remove_skin
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            jpg_path = tmp / 'my-neko.jpg'
            im = Image.new('RGB', (600, 600), (255, 255, 255))
            d = ImageDraw.Draw(im)
            d.ellipse([140, 100, 460, 440], fill=(160, 140, 230))
            im.save(jpg_path, 'JPEG')

            imported = import_skin_image(jpg_path, state_dir=tmp)
            self.assertFalse(imported['builtin'])
            idle_out = imported['dir'] / 'bongo_body_idle.png'
            self.assertTrue(idle_out.is_file())
            with Image.open(idle_out) as out_im:
                self.assertEqual(out_im.size, (512, 512))
                self.assertEqual(out_im.convert('RGBA').getpixel((0, 0))[3], 0)

            # Friendly-named folder import (idle.jpg, happy.png, lifted.png)
            friendly = tmp / 'friendly-pack'
            friendly.mkdir()
            im.save(friendly / 'idle.jpg', 'JPEG')
            im.save(friendly / 'happy.png', 'PNG')
            im.save(friendly / 'lifted.png', 'PNG')
            imported_dir = import_skin(friendly, state_dir=tmp)
            self.assertTrue((imported_dir['dir'] / 'bongo_body_idle.png').is_file())
            self.assertTrue((imported_dir['dir'] / 'bongo_body_happy.png').is_file())
            self.assertTrue((imported_dir['dir'] / 'bongo_drag_lifted.png').is_file())

            # Deletion succeeds on custom skin and refuses built-ins
            remove_skin(imported['id'], state_dir=tmp)
            self.assertNotIn(imported['id'], [s['id'] for s in list_skins(state_dir=tmp)])
            with self.assertRaises(ValueError):
                remove_skin(STAR_CAT_SKIN_ID, state_dir=tmp)

            # SettingsDialog page 2 exposes new buttons and delete enable state
            patches = [
                patch('enhanced.CONFIG', tmp / 'settings.json'),
                patch('enhanced.STATE_DIR', tmp),
                patch('desktop.CONFIG', tmp / 'settings.json'),
                patch('desktop.STATE_DIR', tmp),
                patch('platform_paths.data_dir', return_value=tmp),
                patch('desktop_settings.autostart_enabled', return_value=False),
                patch('codex_startup.enabled', return_value=False),
            ]
            for pt in patches:
                pt.start()
            try:
                pet = DesktopPet(monitor=False)
                pet.open_settings()
                self.app.processEvents()
                s = pet.settings_dialog
                s.build_page(2)
                for obj_name in ('import_tc_skin_image', 'import_tc_skin', 'copy_tc_prompt', 'remove_tc_skin'):
                    self.assertIsNotNone(s.findChild(QPushButton, obj_name))
                # Built-in selected -> remove button disabled; custom selected -> enabled!
                self.assertFalse(s.remove_tc_skin_btn.isEnabled())
                idx_custom = s.tc_skin_combo.findData(imported_dir['id'])
                self.assertGreaterEqual(idx_custom, 0)
                s.tc_skin_combo.setCurrentIndex(idx_custom)
                self.app.processEvents()
                self.assertTrue(s.remove_tc_skin_btn.isEnabled())
                s.copy_typing_prompt()
                self.assertIn('复制', s.status.text())
                pet.close()
            finally:
                for pt in reversed(patches):
                    pt.stop()

    def test_persona_normalization_and_defaults_fallback(self):
        from typing_companion.skins import (
            effective_trigger_expressions,
            normalize_skin_persona,
            resolve_skin_sound,
        )

        bailong_p = normalize_skin_persona(None, skin_id='bailong')
        self.assertEqual(bailong_p['style'], 'default')
        self.assertEqual(bailong_p['privacy_text'], '隐私保护 · 白龙已闭眼')
        self.assertEqual(bailong_p['ear_zones'], [])

        custom_p = normalize_skin_persona(
            {
                'style': 'unknown',
                'click_sound': '../escape.wav',
                'ear_zones': [{'cx': 9, 'cy': -1, 'r': 5}, 'bad'],
                'lines': {'click': [123, 'x' * 120]},
            },
            skin_id='my_cat',
        )
        self.assertEqual(custom_p['style'], 'default')
        self.assertEqual(custom_p['privacy_text'], '隐私保护 · 已闭眼遮挡')
        self.assertEqual(custom_p['click_sound'], '')
        self.assertEqual(custom_p['ear_zones'], [])
        self.assertEqual(len(custom_p['lines']['click'][0]), 80)

        cat_p = normalize_skin_persona(
            {
                'style': 'tsundere_cat',
                'privacy_text': '隐私保护 · 本喵没偷看！',
                'click_sound': 'meow.wav',
                'default_triggers': {'backspace_spam': 'flustered'},
                'ear_zones': [{'cx': 0.29, 'cy': 0.17, 'r': 0.088}],
            },
            skin_id='star_cat',
        )
        self.assertEqual(cat_p['style'], 'tsundere_cat')
        self.assertEqual(cat_p['privacy_text'], '隐私保护 · 本喵没偷看！')
        self.assertEqual(len(cat_p['ear_zones']), 1)
        eff_default = effective_trigger_expressions(cat_p, overrides={})
        self.assertEqual(eff_default['backspace_spam'], 'flustered')
        eff_user = effective_trigger_expressions(cat_p, overrides={'backspace_spam': 'smug'})
        self.assertEqual(eff_user['backspace_spam'], 'smug')

        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            (d / 'meow.wav').write_bytes(b'RIFF0000WAVE')
            self.assertEqual(resolve_skin_sound(d, cat_p), (d / 'meow.wav').resolve())
            self.assertIsNone(resolve_skin_sound(d, {'click_sound': '../meow.wav'}))
            self.assertIsNone(resolve_skin_sound(d, {'click_sound': 'missing.wav'}))

    def test_legacy_settings_trigger_override_migration(self):
        from desktop_core import normalized

        legacy = normalized({'tc_trigger_expressions': {'backspace_spam': 'angry', 'click': 'happy'}})
        self.assertEqual(legacy['tc_trigger_overrides'], {'click': 'happy'})
        explicit = normalized({'tc_trigger_overrides': {'backspace_spam': 'angry'}})
        self.assertEqual(explicit['tc_trigger_overrides'], {'backspace_spam': 'angry'})
        bad = normalized({'tc_trigger_overrides': {'backspace_spam': 'invalid', 'nope': 'happy'}})
        self.assertEqual(bad['tc_trigger_overrides'], {})

    def test_tsundere_cat_ear_zone_two_stage_headpat_click_meow_and_hiss(self):
        from typing_companion.skins import resolve_skin

        star_cat = resolve_skin('star_cat')
        cat_meta = {
            'body_size': 512,
            'persona': {
                'style': 'tsundere_cat',
                'display_name': '本喵',
                'privacy_text': '隐私保护 · 本喵没偷看！',
                'ear_zones': [
                    {'cx': 0.290, 'cy': 0.172, 'r': 0.088},
                    {'cx': 0.776, 'cy': 0.199, 'r': 0.088},
                ],
                'default_triggers': {'backspace_spam': 'flustered'},
            },
        }
        r = TypingCompanionRenderer()
        r.set_skin('star_cat', star_cat['dir'], cat_meta)
        r.reset_transient(10.0)

        # 1) Ear zone priority over head & sustained >1.2s ear stroke -> angry + meow particle + poke_hiss
        ear_lx = r.CHAR_ORIGIN_X + 0.290 * r.CHAR_DRAW_W
        ear_ly = r.CHAR_ORIGIN_Y + 0.172 * r.CHAR_DRAW_H
        self.assertEqual(r.hover_zone(ear_lx, ear_ly, COMPANION_W, COMPANION_H), 'ear')
        self.assertTrue(r.hit_test(ear_lx, ear_ly, COMPANION_W, COMPANION_H))
        r.on_ear_stroke(6.0, 2.0, 10.1)
        self.assertIn('ear_touch', r.drain_persona_events())
        # Keep stroking ear cleanly across >1.2s
        for step_i in range(1, 7):
            r.on_ear_stroke(5.0, 1.0, 10.1 + step_i * 0.25)
        self.assertEqual(r.choose_expression(11.7), 'angry')
        self.assertIn('poke_hiss', r.drain_persona_events())
        self.assertTrue(any(pt.kind == 'meow' for pt in r.particles))
        self.assertFalse(any(pt.kind == 'hiss' for pt in r.particles))

        # 2) Two-stage tsundere headpat: 0.22 < pet_energy < 0.62 -> smug + head_tsundere; >= 0.62 -> happy + note + head_purr
        r.reset_transient(20.0)
        r.drain_persona_events()
        r.on_head_stroke(35.0, 0.0, 20.1)
        self.assertEqual(r.choose_expression(20.1), 'smug')
        self.assertIn('head_tsundere', r.drain_persona_events())
        r.on_head_stroke(40.0, 0.0, 20.2)
        self.assertEqual(r.choose_expression(20.2), 'happy')
        self.assertIn('head_purr', r.drain_persona_events())
        self.assertTrue(any(pt.kind == 'note' for pt in r.particles))

        # 3) Angry-only meow: non-angry clicks (e.g. wink) do NOT emit meow; 3rd click within 6s escalates to angry + meow
        r.reset_transient(30.0)
        r.set_trigger_expressions({'click': 'wink'})
        r.drain_persona_events()
        r.on_pet_click(30.1)
        self.assertEqual(r.choose_expression(30.2), 'wink')
        self.assertFalse(any(pt.kind == 'meow' for pt in r.particles))
        self.assertIn('click', r.drain_persona_events())
        r.particles.clear()
        r.on_pet_click(31.5)
        self.assertEqual(r.choose_expression(31.6), 'wink')
        self.assertFalse(any(pt.kind == 'meow' for pt in r.particles))
        self.assertIn('click', r.drain_persona_events())
        r.particles.clear()
        r.on_pet_click(33.0)
        self.assertEqual(r.choose_expression(33.1), 'angry')
        self.assertTrue(any(pt.kind == 'meow' for pt in r.particles))
        self.assertFalse(any(pt.kind == 'hiss' for pt in r.particles))
        self.assertIn('poke_hiss', r.drain_persona_events())

        # Default star_cat click='angry' immediately triggers angry + meow particle; manual angry preview also spawns meow
        r.reset_transient(35.0)
        r.set_trigger_expressions({'click': 'angry'})
        r.on_pet_click(35.1)
        self.assertEqual(r.choose_expression(35.2), 'angry')
        self.assertTrue(any(pt.kind == 'meow' for pt in r.particles))
        r.particles.clear()
        r.trigger_manual_expression('angry', 36.0, 6.0)
        self.assertTrue(any(pt.kind == 'meow' for pt in r.particles))

        # 4) Click trigger='none' suppresses meow/hiss/events completely
        r.reset_transient(40.0)
        r.set_trigger_expressions({'click': 'none'})
        r.drain_persona_events()
        for t in (40.1, 41.0, 42.0):
            self.assertEqual(r.on_pet_click(t), 'none')
        self.assertEqual(r.particles, [])
        self.assertEqual(r.drain_persona_events(), [])

        # 5) Flustered spawns tear particle ONLY (never meow); drag lift emits drag_lifted; paint renders cleanly
        r.reset_transient(50.0)
        r.drain_persona_events()
        r.trigger_flustered(50.1, 2.5)
        self.assertTrue(any(pt.kind == 'tear' for pt in r.particles))
        self.assertFalse(any(pt.kind == 'meow' for pt in r.particles))
        r.set_dragging(True, 50.2)
        self.assertIn('drag_lifted', r.drain_persona_events())
        r.set_dragging(False, 50.5)
        r.set_privacy_mode(True, 51.0)
        img = QImage(COMPANION_W * 2, COMPANION_H * 2, QImage.Format.Format_RGBA8888)
        p = QPainter(img)
        r.paint(p, QRectF(0, 0, COMPANION_W * 2, COMPANION_H * 2), 2.0, 51.1)
        r.set_privacy_mode(False, 51.2)
        r._spawn_particle('meow', 120.0, 70.0)
        r._spawn_particle('hiss', 60.0, 70.0)
        r._spawn_particle('note', 180.0, 70.0)
        r._spawn_particle('tear', 200.0, 80.0)
        r.paint(p, QRectF(0, 0, COMPANION_W * 2, COMPANION_H * 2), 2.0, 51.3)
        p.end()

        # 6) Switching back to Bailong clears transient cat state and preserves Bailong behavior
        r.set_skin('bailong', None)
        self.assertEqual(r.persona['style'], 'default')
        self.assertEqual(r.persona['privacy_text'], '隐私保护 · 白龙已闭眼')
        self.assertEqual(r.ear_energy, 0.0)
        self.assertEqual(r.drain_persona_events(), [])
        self.assertNotEqual(r.hover_zone(ear_lx, ear_ly, COMPANION_W, COMPANION_H), 'ear')
        r.on_head_stroke(35.0, 0.0, 60.1)
        self.assertEqual(r.choose_expression(60.1), 'happy')

    def test_companion_speech_bubble_gating_avoidance_and_privacy_hide(self):
        from PySide6.QtCore import QRect, Qt
        from PySide6.QtWidgets import QWidget
        from typing_companion.controller import TypingCompanionController
        from typing_companion.speech_bubble import CompanionSpeechBubble

        # 1) SpeechBubble flags: click-through & no-focus, plus avoidance and screen clamping
        sb = CompanionSpeechBubble()
        self.assertTrue(bool(sb.windowFlags() & Qt.WindowType.WindowTransparentForInput))
        self.assertTrue(bool(sb.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus))

        screen = QRect(0, 0, 1440, 900)
        anchor = QRect(1100, 620, 280, 218)
        avoid = QRect(1120, 560, 220, 54)
        sb.show_line('哈！别再戳本喵啦！', anchor, avoid, screen, duration_ms=3400, peek_edge='none')
        self.assertTrue(sb.isVisible())
        self.assertTrue(screen.contains(sb.geometry()))
        self.assertFalse(sb.geometry().intersects(avoid))
        # Peek edges keep bubble cleanly inside screen
        for edge, a_rect in (
            ('left', QRect(0, 320, 280, 218)),
            ('right', QRect(1160, 320, 280, 218)),
            ('top', QRect(500, 0, 280, 218)),
            ('bottom', QRect(500, 682, 280, 218)),
        ):
            sb.reposition(a_rect, None, screen, peek_edge=edge)
            self.assertTrue(screen.contains(sb.geometry()), f'peek {edge} clamped inside screen')
        sb.dismiss()
        self.assertFalse(sb.isVisible())
        sb.close()

        # 2) Controller gating, cooldown, non-repeat, immediate hide on privacy & skin switch, meow sound
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            fake_skin = tmp / 'typing-skins' / 'cat_test'
            fake_skin.mkdir(parents=True)
            (fake_skin / 'meow.wav').write_bytes(b'RIFF0000WAVE')
            cat_persona = {
                'style': 'tsundere_cat',
                'privacy_text': '隐私保护 · 本喵没偷看！',
                'click_sound': 'meow.wav',
                'default_triggers': {'backspace_spam': 'flustered'},
                'lines': {
                    'click': ['喵~ 句1', '喵~ 句2'],
                    'poke_hiss': ['哈！别再戳啦！'],
                    'ear_touch': ['别摸耳朵！'],
                    'idle_talk': ['才不是特意陪你的！'],
                },
            }
            fake_pet = QWidget()
            fake_pet.setGeometry(400, 300, 280, 218)
            fake_pet.show()
            fake_pet.settings = {
                'bubble': True,
                'commentary': True,
                'on_top': True,
                'tc_key_bubbles': True,
                'tc_privacy_guard': True,
                'tc_mouse_mirror': True,
                'tc_skin': 'bailong',
                'tc_trigger_expressions': {},
                'tc_trigger_overrides': {},
            }
            fake_pet._desktop_hidden = False
            fake_pet.bubble = None

            ctrl = TypingCompanionController(fake_pet)
            ctrl.active = True
            ctrl.renderer.set_skin('cat_test', fake_skin, {'body_size': 512, 'persona': cat_persona})
            self.assertEqual(ctrl.resolve_click_sound_path(), (fake_skin / 'meow.wav').resolve())

            # Click speaks line 1, cooldown blocks normal spam within 2s, poke_hiss overrides immediately
            self.assertTrue(ctrl._maybe_speak_persona('click', now=100.0))
            self.assertTrue(ctrl.speech_bubble.isVisible())
            first_line = ctrl.speech_bubble.current_text
            self.assertFalse(ctrl._maybe_speak_persona('ear_touch', now=100.5))
            self.assertTrue(ctrl._maybe_speak_persona('poke_hiss', now=102.2))
            self.assertEqual(ctrl.speech_bubble.current_text, '哈！别再戳啦！')
            # Second click after cooldown picks non-duplicate line
            self.assertTrue(ctrl._maybe_speak_persona('click', now=106.0))
            self.assertNotEqual(ctrl.speech_bubble.current_text, first_line)

            # Entering privacy mode immediately hides bubble and blocks sound/speech
            ctrl._on_privacy_changed(True)
            self.assertFalse(ctrl.speech_bubble.isVisible())
            self.assertIsNone(ctrl.resolve_click_sound_path())
            self.assertFalse(ctrl._maybe_speak_persona('click', now=120.0))
            ctrl._on_privacy_changed(False)

            # bubble=False or commentary=False suppresses speech
            fake_pet.settings['bubble'] = False
            self.assertFalse(ctrl._maybe_speak_persona('click', now=130.0))
            fake_pet.settings['bubble'] = True
            fake_pet.settings['commentary'] = False
            self.assertFalse(ctrl._maybe_speak_persona('click', now=135.0))
            fake_pet.settings['commentary'] = True

            # Idle talk speaks via comic bubble
            self.assertTrue(ctrl.maybe_speak_idle_talk(now=145.0))
            self.assertEqual(ctrl.speech_bubble.current_text, '才不是特意陪你的！')

            # Switching back to bailong immediately hides bubble
            ctrl.apply_options(dict(fake_pet.settings, tc_skin='bailong'))
            self.assertFalse(ctrl.speech_bubble.isVisible())
            self.assertIsNone(ctrl.resolve_click_sound_path())
            ctrl.stop()
            fake_pet.close()

    def test_review_fixes_single_click_sound_cache_stability_and_top_avoidance(self):
        from PySide6.QtCore import QRect
        from desktop import DesktopPet
        from typing_companion.speech_bubble import CompanionSpeechBubble
        import pet as pet_mod

        # 1) Top-edge placement must not overlap the cat's head/ears when side room exists
        sb = CompanionSpeechBubble()
        screen = QRect(0, 25, 1440, 875)
        top_anchor = QRect(600, 25, 280, 218)
        below_card = QRect(620, 248, 220, 60)
        sb.show_line('喵~ 才不是在等你！', top_anchor, below_card, screen, duration_ms=3400, peek_edge='none')
        self.assertTrue(screen.contains(sb.geometry()))
        self.assertFalse(sb.geometry().intersects(below_card))
        # Must move beside the head instead of clamping over the center forehead
        head_core = QRect(top_anchor.left() + 70, top_anchor.top() + 10, 140, 120)
        self.assertFalse(sb.geometry().intersects(head_core), f'bubble {sb.geometry()} overlapped head {head_core}')
        # Top-peek with avoid_rect below peeking head must pick side of avoid_rect rather than sitting on peeking head
        peek_avoid = QRect(620, 118, 220, 54)
        sb.reposition(top_anchor, peek_avoid, screen, peek_edge='top')
        self.assertTrue(screen.contains(sb.geometry()))
        self.assertFalse(sb.geometry().intersects(peek_avoid))
        self.assertFalse(sb.geometry().intersects(QRect(top_anchor.center().x() - 45, top_anchor.top(), 90, 95)))
        sb.dismiss()
        sb.close()

        # 2) End-to-end DesktopPet.single_click(), meow.wav playback, cache stability, privacy silence & position_bubble sync
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            patches = [
                patch('enhanced.CONFIG', tmp / 'settings.json'),
                patch('enhanced.STATE_DIR', tmp),
                patch('desktop.CONFIG', tmp / 'settings.json'),
                patch('desktop.STATE_DIR', tmp),
                patch('platform_paths.data_dir', return_value=tmp),
                patch('desktop_settings.autostart_enabled', return_value=False),
                patch('codex_startup.enabled', return_value=False),
            ]
            for pt in patches:
                pt.start()
            try:
                pet = DesktopPet(monitor=False)
                pet.show()
                pet.apply_settings({'typing_companion': True, 'tc_skin': 'star_cat', 'sound': True, 'bubble': True, 'commentary': True})
                tc = pet.ensure_typing_companion()
                tc.active = True
                # Real on-disk star_cat persona: angry-only visual '喵~', NO speech bubble lines, NO click audio
                self.assertEqual(tc.renderer.persona['style'], 'tsundere_cat')
                self.assertEqual(tc.renderer.persona['click_sound'], '')
                self.assertEqual(tc.renderer.persona['lines'], {})
                self.assertIsNone(tc.resolve_click_sound_path())
                self.assertEqual(tc.renderer.trigger_expressions['click'], 'angry')
                self.assertEqual(tc.renderer.trigger_expressions['backspace_spam'], 'flustered')

                played: list = []
                with patch.object(pet_mod.Pet, 'play_click_sound', side_effect=lambda sound_path=None: played.append(sound_path)):
                    pet.single_click()
                    # Silent (does NOT play meow.wav or fall back to Bailong click.wav), angry + '喵~' particle, NO floating bubble
                    self.assertEqual(played, [])
                    self.assertEqual(tc.renderer.choose_expression(time.perf_counter()), 'angry')
                    self.assertTrue(any(pt.kind == 'meow' for pt in tc.renderer.particles))
                    self.assertFalse(tc.speech_bubble.isVisible())

                    # Unrelated apply_options must NOT flush sprite cache or clear click_timestamps
                    tc.renderer._scaled_cache['sentinel'] = object()
                    prev_clicks = len(tc.renderer.click_timestamps)
                    tc.apply_options(dict(pet.settings, tc_key_bubbles=False))
                    self.assertIn('sentinel', tc.renderer._scaled_cache)
                    self.assertEqual(len(tc.renderer.click_timestamps), prev_clicks)
                    self.assertFalse(tc.speech_bubble.isVisible())

                    # position_bubble triggers speech bubble reposition sync
                    with patch.object(tc, 'reposition_speech_bubble', wraps=tc.reposition_speech_bubble) as spy_repop:
                        pet.position_bubble()
                        self.assertGreaterEqual(spy_repop.call_count, 1)

                    # Privacy mode silences click sound AND blocks self_talk fallback to Bailong CompactBubble
                    tc._on_privacy_changed(True)
                    played.clear()
                    pet.single_click()
                    self.assertEqual(played, [])
                    pet.settings['self_talk'] = True
                    pet.next_talk = 0.0
                    pet.status_hold = 0.0
                    with patch.object(pet, 'say') as spy_say:
                        pet._move_frame()
                        spy_say.assert_not_called()
                    tc._on_privacy_changed(False)

                    # click='none' silences click sound, particles, and bubble
                    pet.apply_settings({'tc_trigger_overrides': {'click': 'none'}})
                    tc.renderer.particles.clear()
                    played.clear()
                    pet.single_click()
                    self.assertEqual(played, [])
                    self.assertEqual(tc.renderer.particles, [])
                    self.assertFalse(tc.speech_bubble.isVisible())
                pet.close()
            finally:
                for pt in reversed(patches):
                    pt.stop()


if __name__ == '__main__':
    unittest.main()
