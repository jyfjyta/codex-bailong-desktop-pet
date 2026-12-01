"""Unit & visual integration tests for Bailong Typing Companion v7 (dynamic KuroCat-style arms + compact BongoCat tilt)."""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile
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


if __name__ == '__main__':
    unittest.main()
