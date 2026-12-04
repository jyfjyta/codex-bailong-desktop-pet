"""Unit & UI integration tests for Codex <-> Antigravity Desktop dual-provider linkage."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'app'))

from PySide6.QtWidgets import QApplication, QToolButton

APP = QApplication.instance() or QApplication([])

import antigravity_adapter as ag
from desktop_core import DEFAULTS, normalized
from quota_summary_data import today_tokens
from token_calendar import usage_series


def _iso_now(offset_sec: float = 0.0) -> str:
    return datetime.fromtimestamp(time.time() + offset_sec, timezone.utc).isoformat().replace('+00:00', 'Z')


class AntigravityAdapterTests(unittest.TestCase):
    def test_defaults_and_normalization_include_linkage_provider(self):
        self.assertEqual(DEFAULTS['linkage_provider'], 'codex')
        self.assertEqual(DEFAULTS['antigravity_quota_bucket'], 'gemini')
        self.assertEqual(normalized({'linkage_provider': 'antigravity'})['linkage_provider'], 'antigravity')
        self.assertEqual(normalized({'linkage_provider': 'unknown'})['linkage_provider'], 'codex')
        self.assertEqual(normalized({'antigravity_quota_bucket': '3p'})['antigravity_quota_bucket'], '3p')
        self.assertEqual(normalized({'antigravity_quota_bucket': 'bad'})['antigravity_quota_bucket'], 'gemini')

    def test_transcript_tail_parses_user_tool_done_error_and_429(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'ag'
            tf = root / 'brain' / 'conv-abc123' / '.system_generated' / 'logs' / 'transcript.jsonl'
            tf.parent.mkdir(parents=True, exist_ok=True)
            tf.write_text('', encoding='utf-8')
            hooks_file = Path(tmp) / 'events.jsonl'

            tail = ag.AntigravityTail(home=root, hooks_file=hooks_file, complete_settle_seconds=0.0)
            self.assertEqual(tail.poll(), [])  # seed empty

            lines = [
                json.dumps({
                    'step_index': 1,
                    'type': 'USER_INPUT',
                    'status': 'DONE',
                    'created_at': _iso_now(-2),
                    'content': '<USER_REQUEST>\n帮我重构桌宠联动模块\n</USER_REQUEST>',
                }),
                json.dumps({
                    'step_index': 2,
                    'type': 'PLANNER_RESPONSE',
                    'status': 'RUNNING',
                    'created_at': _iso_now(-1),
                    'tool_calls': [{'name': 'edit_file'}],
                }),
                json.dumps({
                    'step_index': 3,
                    'type': 'PLANNER_RESPONSE',
                    'status': 'DONE',
                    'created_at': _iso_now(),
                    'model': 'MODEL_PLACEHOLDER_M37',
                    'input_tokens': 1200,
                    'cache_read_tokens': 3800,
                    'output_tokens': 500,
                }),
            ]
            with tf.open('a', encoding='utf-8') as f:
                f.write('\n'.join(lines) + '\n')

            events = tail.poll()
            kinds = [e['kind'] for e in events]
            self.assertIn('status', kinds)
            self.assertIn('complete', kinds)
            comp = next(e for e in events if e['kind'] == 'complete')
            self.assertIn('重构桌宠联动模块', comp['title'])

            # Append an error and a 429 cooldown line
            extra = [
                json.dumps({
                    'step_index': 4,
                    'type': 'PLANNER_RESPONSE',
                    'status': 'ERROR',
                    'created_at': _iso_now(),
                }),
                json.dumps({
                    'step_index': 5,
                    'type': 'SYSTEM_NOTICE',
                    'created_at': _iso_now(),
                    'content': 'HTTP 429: Your quota will reset after 1h30m0s.',
                }),
            ]
            with tf.open('a', encoding='utf-8') as f:
                f.write('\n'.join(extra) + '\n')

            events2 = tail.poll()
            self.assertTrue(any(e['kind'] == 'error' for e in events2))
            q_ev = next((e for e in events2 if e['kind'] == 'quota'), None)
            self.assertIsNotNone(q_ev)
            self.assertEqual(q_ev['windows'][0]['name'], '配额冷却')
            self.assertEqual(q_ev['windows'][0]['remaining'], 0.0)
            self.assertGreater(q_ev['windows'][0]['resetsAt'], time.time() + 5000)

    def test_hooks_file_emits_realtime_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'ag'
            (root / 'brain').mkdir(parents=True, exist_ok=True)
            hooks_file = Path(tmp) / 'antigravity-events.jsonl'
            tail = ag.AntigravityTail(home=root, hooks_file=hooks_file, complete_settle_seconds=0.0)
            tail.poll()  # seed

            recs = [
                {'ts': time.time(), 'event': 'SessionStart', 'conversation_id': 'c-1', 'tool_name': ''},
                {'ts': time.time(), 'event': 'PreToolUse', 'conversation_id': 'c-1', 'tool_name': 'run_command'},
                {'ts': time.time(), 'event': 'Stop', 'conversation_id': 'c-1', 'tool_name': ''},
            ]
            hooks_file.write_text('\n'.join(json.dumps(r) for r in recs) + '\n', encoding='utf-8')
            events = tail.poll()
            states = [e.get('state') for e in events if e['kind'] == 'status']
            self.assertIn('thinking', states)
            self.assertIn('working', states)
            self.assertTrue(any(e['kind'] == 'complete' for e in events))

    def test_token_index_aggregates_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'ag'
            tf = root / 'brain' / 'conv-tok' / '.system_generated' / 'logs' / 'transcript.jsonl'
            tf.parent.mkdir(parents=True, exist_ok=True)
            now = time.time()
            lines = [
                json.dumps({'step_index': 1, 'type': 'USER_INPUT', 'created_at': _iso_now(-10), 'content': 'hi'}),
                json.dumps({
                    'step_index': 2,
                    'type': 'PLANNER_RESPONSE',
                    'status': 'DONE',
                    'created_at': _iso_now(-5),
                    'model': 'gemini-3-pro',
                    'input_tokens': 1000,
                    'cache_read_tokens': 4000,
                    'output_tokens': 500,
                }),
            ]
            tf.write_text('\n'.join(lines) + '\n', encoding='utf-8')
            idx = ag.AntigravityTokenIndex(Path(tmp) / 'ag-tokens.sqlite3', home=root)
            snap1 = idx.poll(now=now)
            snap2 = idx.poll(now=now)

            self.assertEqual(snap1['total'], 5500)
            self.assertEqual(snap2['total'], 5500)
            self.assertEqual(snap1['source'], '本机 Antigravity 会话日志')
            today = today_tokens(snap1, now=now)
            self.assertTrue(today['known'])
            self.assertIn('Antigravity', today['description'])
            series = usage_series(snap1, 'day', now=now)
            self.assertTrue(series['available'])
            self.assertEqual(series['total'], 5500)

    def test_configure_hooks_safely_merges_and_cleans_user_hooks(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / 'hooks.json'
            existing_user_hook = {'type': 'command', 'command': 'echo user-hook-kept'}
            cfg.write_text(json.dumps({'hooks': {'Stop': [existing_user_hook]}}), encoding='utf-8')
            with patch.dict(os.environ, {'BAILONG_ANTIGRAVITY_HOOKS_CONFIG': str(cfg), 'LOCALAPPDATA': tmp}):
                with patch('antigravity_adapter.data_dir', return_value=Path(tmp)):
                    self.assertFalse(ag.hooks_installed(cfg))
                    ag.configure_hooks(True, cfg)
                    self.assertTrue(ag.hooks_installed(cfg))
                    saved = json.loads(cfg.read_text(encoding='utf-8'))
                    self.assertIn(existing_user_hook, saved['hooks']['Stop'])
                    self.assertGreater(len(saved['hooks']['Stop']), 1)

                    ag.configure_hooks(False, cfg)
                    self.assertFalse(ag.hooks_installed(cfg))
                    cleaned = json.loads(cfg.read_text(encoding='utf-8'))
                    self.assertEqual(cleaned['hooks']['Stop'], [existing_user_hook])

    def test_read_antigravity_quota_statusline_and_desktop_fallback(self):
        from quota_summary_data import quota_items
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'ag'
            (root / 'brain').mkdir(parents=True, exist_ok=True)
            sl = Path(tmp) / 'antigravity-statusline.json'
            with patch.dict(os.environ, {'AG_METER_STATE_DIR': str(Path(tmp) / 'no-cm')}, clear=False), \
                 patch('antigravity_adapter.statusline_snapshot_path', return_value=sl), \
                 patch('antigravity_adapter.find_agy_cli', return_value=None):
                windows, _, code = ag.read_antigravity_quota(root)
                self.assertEqual(windows, [])
                self.assertEqual(code, 'ag_desktop_only')

                sl.write_text(json.dumps({
                    'plan_tier': 'pro',
                    'quota': {
                        'gemini-5h': {'remaining_fraction': 0.54, 'reset_in_seconds': 3600},
                        'gemini-weekly': {'remaining_fraction': 0.77, 'reset_in_seconds': 86400},
                        '3p-5h': {'remaining_fraction': 1, 'reset_time': '1970-01-01T00:00:00Z', 'reset_in_seconds': 0},
                        '3p-weekly': {'remaining_fraction': 0.563, 'reset_in_seconds': 500000},
                    },
                }), encoding='utf-8')
                windows2, source2, code2 = ag.read_antigravity_quota(root, bucket='gemini')
                self.assertEqual(code2, 'ok')
                self.assertEqual([w['remaining'] for w in windows2], [54.0, 77.0])

                # 3p-5h epoch-0 full unused window must NOT be treated as expired!
                windows3p, _, code3p = ag.read_antigravity_quota(root, bucket='3p')
                self.assertEqual(code3p, 'ok')
                self.assertEqual(windows3p[0]['remaining'], 100.0)
                self.assertIsNone(windows3p[0]['resetsAt'])
                self.assertTrue(windows3p[0].get('full_unused'))
                items3p = quota_items(windows3p)
                self.assertEqual(items3p[0]['display'], '100%')
                self.assertEqual(items3p[0]['reset_text'], '满额 · 随时可用')
                self.assertFalse(items3p[0]['expired'])

                groups = ag.read_antigravity_all_groups()
                self.assertEqual(set(groups.keys()), {'gemini', '3p'})

    def test_intermediate_stop_and_background_running_never_emit_false_complete(self):
        from status_indicator import StatusIndicator
        from conversation_roster import ConversationRoster

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'ag'
            tf = root / 'brain' / 'conv-live' / '.system_generated' / 'logs' / 'transcript.jsonl'
            tf.parent.mkdir(parents=True, exist_ok=True)
            tf.write_text('', encoding='utf-8')
            # Register a subagent that must be ignored
            sub_meta = root / 'brain' / 'conv-live' / '.system_generated' / 'subagents' / 'sub-999.json'
            sub_meta.parent.mkdir(parents=True, exist_ok=True)
            sub_meta.write_text('{}', encoding='utf-8')
            sub_tf = root / 'brain' / 'sub-999' / '.system_generated' / 'logs' / 'transcript.jsonl'
            sub_tf.parent.mkdir(parents=True, exist_ok=True)
            sub_tf.write_text('', encoding='utf-8')

            hooks_file = Path(tmp) / 'antigravity-events.jsonl'
            tail = ag.AntigravityTail(home=root, hooks_file=hooks_file, complete_settle_seconds=0.12)
            tail.poll()  # seed

            # 1) Background GENERIC step is RUNNING, then interim PLANNER_RESPONSE(DONE, tools=[]) arrives -> must NOT complete!
            with tf.open('a', encoding='utf-8') as f:
                f.write('\n'.join([
                    json.dumps({'step_index': 1, 'type': 'USER_INPUT', 'status': 'DONE', 'created_at': _iso_now(-3), 'content': '打包并发布'}),
                    json.dumps({'step_index': 2, 'type': 'GENERIC', 'status': 'RUNNING', 'created_at': _iso_now(-2), 'content': 'building...'}),
                    json.dumps({'step_index': 3, 'type': 'PLANNER_RESPONSE', 'status': 'DONE', 'created_at': _iso_now(-1), 'content': '正在上传中...'}),
                ]) + '\n')
            ev1 = tail.poll()
            self.assertFalse(any(e['kind'] == 'complete' for e in ev1))
            self.assertEqual(ev1[-1]['state'], 'working')

            # 2) Background task finishes via SYSTEM_MESSAGE (Antigravity's real protocol: no second GENERIC DONE!)
            #    then Stop hook fires + PreInvocation resumes within settle window -> NO false complete!
            with tf.open('a', encoding='utf-8') as f:
                f.write(json.dumps({
                    'step_index': 4,
                    'type': 'SYSTEM_MESSAGE',
                    'status': 'DONE',
                    'created_at': _iso_now(),
                    'content': 'Task id "conv-live/task-2" finished with result: OK',
                }) + '\n')
            ev_sys = tail.poll()
            self.assertNotIn('2', tail.running_steps.get('conv-live', set()))
            self.assertEqual(ev_sys[-1]['state'], 'thinking')
            with hooks_file.open('a', encoding='utf-8') as f:
                f.write(json.dumps({'ts': time.time(), 'event': 'Stop', 'conversation_id': 'conv-live', 'tool_name': ''}) + '\n')
            ev2 = tail.poll()
            self.assertFalse(any(e['kind'] == 'complete' for e in ev2))
            self.assertIn('conv-live', tail.pending_complete)

            with hooks_file.open('a', encoding='utf-8') as f:
                f.write(json.dumps({'ts': time.time(), 'event': 'PreInvocation', 'conversation_id': 'conv-live', 'tool_name': ''}) + '\n')
            ev3 = tail.poll()
            self.assertNotIn('conv-live', tail.pending_complete)
            self.assertEqual(ev3[-1]['state'], 'thinking')
            self.assertTrue(ev3[-1]['clear_unread'])

            # 3) Subagent transcript completion is completely ignored
            with sub_tf.open('a', encoding='utf-8') as f:
                f.write('\n'.join([
                    json.dumps({'step_index': 1, 'type': 'USER_INPUT', 'status': 'DONE', 'created_at': _iso_now()}),
                    json.dumps({'step_index': 2, 'type': 'PLANNER_RESPONSE', 'status': 'DONE', 'created_at': _iso_now()}),
                ]) + '\n')
            self.assertEqual(tail.poll(), [])

            # 4) Genuine final Stop settles after complete_settle_seconds -> emits complete
            with hooks_file.open('a', encoding='utf-8') as f:
                f.write(json.dumps({'ts': time.time(), 'event': 'Stop', 'conversation_id': 'conv-live', 'tool_name': ''}) + '\n')
            self.assertEqual(tail.poll(), [])
            time.sleep(0.16)
            ev4 = tail.poll()
            self.assertTrue(any(e['kind'] == 'complete' for e in ev4))

            # 5) StatusIndicator + Roster immediately clear unread & show busy when the session resumes working!
            ind = StatusIndicator()
            roster = ConversationRoster()
            comp = next(e for e in ev4 if e['kind'] == 'complete')
            ind.notify_complete(comp)
            roster.observe(comp)
            self.assertEqual(ind.visual(), 'attention')

            with hooks_file.open('a', encoding='utf-8') as f:
                f.write(json.dumps({'ts': time.time(), 'event': 'PreInvocation', 'conversation_id': 'conv-live', 'tool_name': ''}) + '\n')
            ev5 = tail.poll()
            for e in ev5:
                ind.observe(e)
                roster.observe(e)
            self.assertEqual(ind.unread, [])
            self.assertEqual(ind.visual(), 'busy')
            chosen, extra = roster.selection(ind.unread)
            self.assertEqual(chosen[0]['state'], 'thinking')
            self.assertEqual(extra, 0)


class DualProviderUiTests(unittest.TestCase):
    def test_settings_switcher_hot_swaps_between_codex_and_antigravity(self):
        import enhanced
        import desktop
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            cfg = tmp_dir / 'settings.json'
            with patch.object(enhanced, 'STATE_DIR', tmp_dir), \
                 patch.object(enhanced, 'CONFIG', cfg), \
                 patch.object(desktop, 'STATE_DIR', tmp_dir), \
                 patch.object(desktop, 'CONFIG', cfg), \
                 patch('desktop_settings.autostart_enabled', return_value=False), \
                 patch('codex_startup.enabled', return_value=False):
                pet = desktop.DesktopPet(monitor=False)
                try:
                    pet.open_settings()
                    APP.processEvents()
                    s = pet.settings_dialog
                    s.build_page(3)
                    APP.processEvents()

                    self.assertIsNone(s.tabs._header)
                    self.assertEqual(s.tabs.tabText(2), '打字')
                    self.assertEqual(pet.linkage_provider(), 'codex')
                    self.assertEqual(s.tabs.tabText(3), 'Codex')
                    self.assertEqual(pet.bubble.provider, 'codex')
                    btn = pet.bubble._editor_provider_button
                    self.assertIsNotNone(btn)
                    self.assertEqual(btn.objectName(), 'open_codex')
                    self.assertEqual(btn.text(), 'Codex')

                    # Switch to Antigravity via the switcher inside page 3
                    ag_idx = s.provider_switch.findData('antigravity')
                    self.assertGreaterEqual(ag_idx, 0)
                    s.provider_switch.setCurrentIndex(ag_idx, False)
                    APP.processEvents()

                    self.assertEqual(pet.linkage_provider(), 'antigravity')
                    self.assertEqual(pet.bubble.provider, 'antigravity')
                    self.assertEqual(s.tabs.tabText(3), 'Antigravity')
                    self.assertEqual(pet.bubble._editor_provider_button.text(), 'Antigravity')
                    s.tabs.setCurrentIndex(3)
                    APP.processEvents()
                    self.assertTrue(s.codex_section_widget.isHidden())
                    self.assertFalse(s.ag_section_widget.isHidden())

                    # Honest desktop quota state
                    pet.ag_quota_ready([], 'Antigravity 桌面端', 'ag_desktop_only')
                    self.assertIn('Antigravity', pet.bubble.quota_caption)
                    self.assertEqual(pet.connection_health.records['quota']['code'], 'ag_desktop_only')

                    # Switch back to Codex
                    cx_idx = s.provider_switch.findData('codex')
                    s.provider_switch.setCurrentIndex(cx_idx, False)
                    APP.processEvents()
                    self.assertEqual(pet.linkage_provider(), 'codex')
                    self.assertEqual(s.tabs.tabText(3), 'Codex')
                    self.assertEqual(pet.bubble._editor_provider_button.text(), 'Codex')
                    self.assertFalse(s.codex_section_widget.isHidden())
                    self.assertTrue(s.ag_section_widget.isHidden())
                finally:
                    pet.close()
                    APP.processEvents()

    def test_ag_quota_card_click_install_or_login_flow(self):
        import enhanced
        import desktop
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QMessageBox

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            cfg = tmp_dir / 'settings.json'
            with patch.object(enhanced, 'STATE_DIR', tmp_dir), \
                 patch.object(enhanced, 'CONFIG', cfg), \
                 patch.object(desktop, 'STATE_DIR', tmp_dir), \
                 patch.object(desktop, 'CONFIG', cfg), \
                 patch('desktop_settings.autostart_enabled', return_value=False), \
                 patch('codex_startup.enabled', return_value=False):
                pet = desktop.DesktopPet(monitor=False)
                try:
                    pet.open_settings()
                    APP.processEvents()
                    s = pet.settings_dialog
                    s.build_page(3)
                    APP.processEvents()

                    ag_idx = s.provider_switch.findData('antigravity')
                    s.provider_switch.setCurrentIndex(ag_idx, False)
                    APP.processEvents()

                    card = s.ag_health_panel.cards['quota']
                    action_lbl = s.ag_health_panel.action_labels['quota']

                    # 1) CLI missing + degraded quota -> shows one-click install CTA & prompts on click
                    with patch('antigravity_adapter.find_agy_cli', return_value=None):
                        pet.ag_quota_ready([], 'Antigravity 桌面端', 'ag_desktop_only')
                        APP.processEvents()
                        self.assertTrue(card._actionable)
                        self.assertIn('一键安装', action_lbl.text())
                        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No) as qbox:
                            QTest.mouseClick(card, Qt.MouseButton.LeftButton)
                            APP.processEvents()
                            qbox.assert_called_once()

                    # 2) CLI present + ag_cli_login -> shows GUI browser login CTA & opens in-app browser login dialog (no raw cmd/terminal!)
                    fake_cli = tmp_dir / 'agy'
                    fake_cli.write_text('#!/bin/sh\n', encoding='utf-8')
                    fake_cli.chmod(0o755)
                    with patch('antigravity_adapter.find_agy_cli', return_value=fake_cli), \
                         patch.object(s, 'open_ag_browser_login') as browser_login, \
                         patch('antigravity_adapter.launch_agy_login_terminal') as terminal_launcher:
                        pet.ag_quota_ready([], 'Antigravity CLI', 'ag_cli_login')
                        APP.processEvents()
                        self.assertEqual(pet.connection_health.records['quota']['code'], 'ag_cli_login')
                        self.assertTrue(card._actionable)
                        self.assertIn('浏览器', action_lbl.text())
                        QTest.mouseClick(action_lbl, Qt.MouseButton.LeftButton)
                        APP.processEvents()
                        browser_login.assert_called_once_with(fake_cli)
                        terminal_launcher.assert_not_called()

                    # 2b) Network error keeps accurate code & clicking card refreshes instead of forcing login
                    with patch('antigravity_adapter.find_agy_cli', return_value=fake_cli), \
                         patch.object(pet, 'refresh_quota') as refresh_mock:
                        pet.ag_quota_ready([], 'Antigravity CLI', 'network')
                        APP.processEvents()
                        self.assertEqual(pet.connection_health.records['quota']['code'], 'network')
                        self.assertTrue(card._actionable)
                        self.assertIn('刷新', action_lbl.text())
                        QTest.mouseClick(card, Qt.MouseButton.LeftButton)
                        APP.processEvents()
                        refresh_mock.assert_called_once_with(force=True)

                    # 3) Quota available -> card returns to calm non-clickable state
                    pet.ag_quota_ready(
                        [{'name': 'Gemini 3.1 Pro', 'remaining': 88.0, 'resetsAt': time.time() + 3600}],
                        'agy CLI',
                        'ok',
                    )
                    APP.processEvents()
                    self.assertFalse(card._actionable)
                    self.assertTrue(action_lbl.isHidden())

                    # 4) Transient network failure after having valid quota preserves previous windows instead of blanking UI
                    pet.ag_quota_ready([], 'Antigravity CLI', 'network')
                    APP.processEvents()
                    self.assertEqual(len(pet.quota_windows), 1)
                    self.assertEqual(pet.quota_windows[0]['remaining'], 88.0)
                finally:
                    pet.close()
                    APP.processEvents()


class AntigravityQuotaSyncFixTests(unittest.TestCase):
    def test_find_agy_cli_discovers_gemini_bin_and_skips_broken_batch_wrapper(self):
        if sys.platform == 'win32':
            self.skipTest('POSIX exec-format batch wrapper test')
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp)
            broken = fake_home / '.local' / 'bin' / 'agy'
            broken.parent.mkdir(parents=True, exist_ok=True)
            broken.write_bytes(b'@echo off\r\n:: Antigravity Context Meter\r\nsetlocal\r\nnode foo.js %*\r\n')
            broken.chmod(0o755)

            good = fake_home / '.gemini' / 'bin' / 'agy'
            good.parent.mkdir(parents=True, exist_ok=True)
            good.write_text('#!/bin/sh\necho 1.5.22\n', encoding='utf-8')
            good.chmod(0o755)

            with patch.dict(os.environ, {'HOME': str(fake_home), 'BAILONG_AGY': ''}, clear=False), \
                 patch('antigravity_adapter.Path.home', return_value=fake_home), \
                 patch('antigravity_adapter.shutil.which', return_value=str(broken)):
                found = ag.find_agy_cli()
                self.assertEqual(found, good.resolve())
                all_clis = ag.iter_agy_clis()
                self.assertIn(good.resolve(), all_clis)
                self.assertNotIn(broken.resolve(), all_clis)

    def test_parse_agy_usage_json_and_error_classification(self):
        sample_stdout = json.dumps({
            'conversation_id': '',
            'status': 'SUCCESS',
            'command': {
                'name': 'usage',
                'data': {
                    'groups': [
                        {
                            'name': 'Gemini Models',
                            'buckets': [
                                {'id': 'gemini-weekly', 'window': 'weekly', 'remaining_fraction': 0.4845, 'reset_time': '2026-12-10T02:45:59Z'},
                                {'id': 'gemini-5h', 'window': '5h', 'remaining_fraction': 0.3519, 'reset_time': '2026-12-04T11:10:00Z'},
                            ],
                        },
                        {
                            'name': 'Claude and GPT models',
                            'buckets': [
                                {'id': '3p-weekly', 'window': 'weekly', 'remaining_fraction': 1, 'reset_time': '1970-01-01T00:00:00Z'},
                                {'id': '3p-5h', 'window': '5h', 'remaining_fraction': 1, 'reset_time': '1970-01-01T00:00:00Z'},
                            ],
                        },
                    ],
                },
            },
        })
        parsed = ag._parse_agy_usage_json(sample_stdout)
        self.assertIsNotNone(parsed)
        self.assertIn('quota', parsed)
        self.assertAlmostEqual(parsed['quota']['gemini-5h']['remaining_fraction'], 0.3519)
        self.assertAlmostEqual(parsed['quota']['gemini-weekly']['remaining_fraction'], 0.4845)
        self.assertEqual(parsed['quota']['3p-5h']['remaining_fraction'], 1)

        gem = ag._parse_statusline_windows(parsed, bucket='gemini')
        self.assertEqual([w['remaining'] for w in gem], [35.2, 48.4])
        tp = ag._parse_statusline_windows(parsed, bucket='3p')
        self.assertEqual([w['remaining'] for w in tp], [100.0, 100.0])
        self.assertTrue(tp[0].get('full_unused'))

        self.assertEqual(
            ag._classify_agy_usage_error(1, '', 'Error: Please sign in to view account usage. Launch the CLI without arguments to sign in.\n'),
            'ag_cli_login',
        )
        self.assertEqual(ag._classify_agy_usage_error(1, '', 'Error: dial tcp: no such host'), 'network')
        self.assertEqual(ag._classify_agy_usage_error(1, '', 'Error: context deadline exceeded'), 'timeout')
        self.assertEqual(ag._classify_agy_usage_error(2, '', 'Error: unknown command "usage"'), 'unsupported')

    def test_read_antigravity_quota_uses_usage_json_and_handles_auth_error(self):
        if sys.platform == 'win32':
            self.skipTest('POSIX mock shell script test')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'ag'
            (root / 'brain').mkdir(parents=True, exist_ok=True)
            sl = Path(tmp) / 'antigravity-statusline.json'

            ok_cli = Path(tmp) / 'agy-ok'
            ok_cli.write_text(
                '#!/bin/sh\n'
                'if [ "$1" = "usage" ] && [ "$2" = "--json" ]; then\n'
                '  printf \'%s\\n\' \'{"status":"SUCCESS","command":{"name":"usage","data":{"groups":[{"name":"Gemini Models","buckets":[{"id":"gemini-5h","window":"5h","remaining_fraction":0.64,"reset_time":"2026-12-04T11:10:00Z"},{"id":"gemini-weekly","window":"weekly","remaining_fraction":0.82,"reset_time":"2026-12-10T02:45:59Z"}]},{"name":"Claude and GPT models","buckets":[{"id":"3p-5h","window":"5h","remaining_fraction":1,"reset_time":"1970-01-01T00:00:00Z"},{"id":"3p-weekly","window":"weekly","remaining_fraction":0.91,"reset_time":"2026-12-10T02:45:59Z"}]}]}}}\'\n'
                '  exit 0\n'
                'fi\n'
                'exit 2\n',
                encoding='utf-8',
            )
            ok_cli.chmod(0o755)

            broken_cli = Path(tmp) / 'agy-broken'
            broken_cli.write_text('#!/bin/sh\necho "broken wrapper" >&2\nexit 127\n', encoding='utf-8')
            broken_cli.chmod(0o755)

            with patch('antigravity_adapter.statusline_snapshot_path', return_value=sl), \
                 patch('antigravity_adapter.find_agy_cli', return_value=broken_cli), \
                 patch('antigravity_adapter.iter_agy_clis', return_value=[broken_cli, ok_cli]):
                windows, source, code = ag.read_antigravity_quota(root, bucket='gemini', live=True, max_cache_age=0.0)
                self.assertEqual(code, 'ok')
                self.assertEqual([w['remaining'] for w in windows], [64.0, 82.0])
                groups = ag.read_antigravity_all_groups()
                self.assertEqual(set(groups.keys()), {'gemini', '3p'})
                self.assertEqual([w['remaining'] for w in groups['3p']], [100.0, 91.0])

            # Unauthenticated CLI returns ag_cli_login cleanly (never falls back to hanging PTY)
            sl2 = Path(tmp) / 'antigravity-statusline-2.json'
            auth_cli = Path(tmp) / 'agy-unauth'
            auth_cli.write_text(
                '#!/bin/sh\n'
                'echo "Error: Please sign in to view account usage. Launch the CLI without arguments to sign in." >&2\n'
                'exit 1\n',
                encoding='utf-8',
            )
            auth_cli.chmod(0o755)
            with patch.dict(os.environ, {'AG_METER_STATE_DIR': str(Path(tmp) / 'no-cm')}, clear=False), \
                 patch('antigravity_adapter.statusline_snapshot_path', return_value=sl2), \
                 patch('antigravity_adapter.find_agy_cli', return_value=auth_cli), \
                 patch('antigravity_adapter.iter_agy_clis', return_value=[auth_cli]), \
                 patch('antigravity_adapter.fetch_agy_statusline_quota') as pty_fallback:
                windows, _, code = ag.read_antigravity_quota(root, bucket='gemini', live=True, max_cache_age=0.0)
                self.assertEqual(windows, [])
                self.assertEqual(code, 'ag_cli_login')
                pty_fallback.assert_not_called()

    def test_extract_oauth_url_and_headless_login_session(self):
        wrapped = (
            'Your browser should open automatically. If not:\n\n'
            ' https://accounts.google.com/o/oauth2/auth?access_type=offline&client_id=107100\n'
            ' 6060591-test.apps.googleusercontent.com&redirect_uri=https%3A%2F%2Fantigravity\n'
            ' .google%2Foauth-callback&response_type=code&state=abc123XYZ\n\n'
            ' Copy and paste the URL or click on the link below:\n'
        )
        url = ag._extract_oauth_url(wrapped)
        self.assertEqual(
            url,
            'https://accounts.google.com/o/oauth2/auth?access_type=offline&client_id=107100'
            '6060591-test.apps.googleusercontent.com&redirect_uri=https%3A%2F%2Fantigravity'
            '.google%2Foauth-callback&response_type=code&state=abc123XYZ',
        )

        if sys.platform == 'win32':
            return
        with tempfile.TemporaryDirectory() as tmp:
            code_log = Path(tmp) / 'received_code.txt'
            token_file = Path(tmp) / 'antigravity-oauth-token'
            mock_agy = Path(tmp) / 'mock-agy-login'
            mock_agy.write_text(
                f'#!{sys.executable}\n'
                'import sys, time, pathlib\n'
                'if len(sys.argv) >= 3 and sys.argv[1] == "usage" and sys.argv[2] == "--json":\n'
                f'    if pathlib.Path({str(token_file)!r}).is_file():\n'
                '        print(\'{"status":"SUCCESS","command":{"name":"usage","data":{"groups":[{"name":"Gemini Models","buckets":[{"id":"gemini-5h","window":"5h","remaining_fraction":0.95,"reset_time":"2026-12-04T11:10:00Z"}]}]}}}\')\n'
                '        sys.exit(0)\n'
                '    sys.stderr.write("Error: Please sign in to view account usage.\\n")\n'
                '    sys.exit(1)\n'
                'print("Welcome to the Antigravity CLI. You are currently not signed in.", flush=True)\n'
                'print("Select login method:\\n > 1. Google OAuth\\n2. Use a Google Cloud project", flush=True)\n'
                'sel = sys.stdin.readline()\n'
                'print("Your browser should open automatically. If not:\\n\\n https://accounts.google.com/o/oauth2/auth?client_id=test&state=xyz\\n\\nIf you aren\'t automatically redirected, paste the authorization code below:", flush=True)\n'
                'code = sys.stdin.readline().strip()\n'
                f'pathlib.Path({str(code_log)!r}).write_text(code, encoding="utf-8")\n'
                f'pathlib.Path({str(token_file)!r}).write_text("ok", encoding="utf-8")\n'
                'print("Signed in successfully!", flush=True)\n'
                'time.sleep(0.2)\n',
                encoding='utf-8',
            )
            mock_agy.chmod(0o755)

            urls: list[str] = []
            done_events: list[tuple[bool, str, object]] = []
            sl_iso = Path(tmp) / 'isolated-statusline.json'
            with patch('antigravity_adapter.statusline_snapshot_path', return_value=sl_iso):
                session = ag.AgyLoginSession(cli=mock_agy, token_path=token_file)
                session.start(
                    on_url=lambda u: urls.append(u),
                    on_done=lambda ok, msg, snap: done_events.append((ok, msg, snap)),
                )
                try:
                    deadline = time.monotonic() + 5.0
                    while not urls and time.monotonic() < deadline:
                        time.sleep(0.05)
                    self.assertEqual(urls, ['https://accounts.google.com/o/oauth2/auth?client_id=test&state=xyz'])
                    self.assertTrue(session.submit_code('AUTH-CODE-999'))
                    deadline = time.monotonic() + 5.0
                    while not done_events and time.monotonic() < deadline:
                        time.sleep(0.05)
                    self.assertTrue(done_events)
                    ok, _, snap = done_events[0]
                    self.assertTrue(ok)
                    self.assertIsNotNone(snap)
                    self.assertEqual(code_log.read_text(encoding='utf-8'), 'AUTH-CODE-999')
                finally:
                    session.stop()

    def test_agy_browser_login_dialog_ui_without_terminal(self):
        from desktop_settings import AgyBrowserLoginDialog
        with tempfile.TemporaryDirectory() as tmp:
            fake_cli = Path(tmp) / 'agy'
            fake_cli.write_text('#!/bin/sh\n', encoding='utf-8')
            fake_cli.chmod(0o755)
            dlg = AgyBrowserLoginDialog(fake_cli)
            try:
                self.assertFalse(dlg.open_browser_btn.isEnabled())
                self.assertFalse(dlg.copy_url_btn.isEnabled())
                dlg._on_url('https://accounts.google.com/o/oauth2/auth?client_id=demo&state=123')
                APP.processEvents()
                self.assertTrue(dlg.open_browser_btn.isEnabled())
                self.assertTrue(dlg.copy_url_btn.isEnabled())
                completed = []
                dlg.completed.connect(lambda ok, msg, snap: completed.append((ok, msg, snap)))
                dlg._on_done(True, '登录成功', {'quota': {'gemini-5h': {'remaining_fraction': 0.5}}})
                APP.processEvents()
                self.assertEqual(len(completed), 1)
                self.assertTrue(completed[0][0])
            finally:
                dlg.close()
                APP.processEvents()

    def test_context_meter_proxy_modules_json_and_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / 'AntigravityContextMeter'
            state.mkdir(parents=True, exist_ok=True)
            with patch.dict(os.environ, {'AG_METER_STATE_DIR': str(state)}, clear=False):
                # 1) Legacy proxy.json works when modules.json absent
                (state / 'proxy.json').write_text(json.dumps({
                    'enabled': True,
                    'httpProxy': 'http://127.0.0.1:10809',
                    'noProxy': 'localhost,127.0.0.1',
                }), encoding='utf-8')
                px = ag.read_context_meter_proxy()
                self.assertEqual(px.get('HTTP_PROXY'), 'http://127.0.0.1:10809')
                self.assertEqual(px.get('HTTPS_PROXY'), 'http://127.0.0.1:10809')

                # 2) Unified modules.json with enabled=False fails closed (never falls back to legacy proxy.json!)
                (state / 'modules.json').write_text(json.dumps({
                    'modules': {'proxy': {'enabled': False, 'httpProxy': 'http://127.0.0.1:7897'}}
                }), encoding='utf-8')
                self.assertEqual(ag.read_context_meter_proxy(), {})

                # 3) Unified modules.json with enabled=True activates no-TUN proxy
                (state / 'modules.json').write_text(json.dumps({
                    'modules': {'proxy': {'enabled': True, 'httpProxy': '127.0.0.1:7897', 'allProxy': 'socks5://127.0.0.1:7898'}}
                }), encoding='utf-8')
                px2 = ag.read_context_meter_proxy()
                self.assertEqual(px2.get('HTTP_PROXY'), 'http://127.0.0.1:7897')
                self.assertEqual(px2.get('HTTPS_PROXY'), 'http://127.0.0.1:7897')
                self.assertEqual(px2.get('ALL_PROXY'), 'socks5://127.0.0.1:7898')

    def test_context_meter_wrapper_unwrap_extracts_target_and_proxy(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw_bin = Path(tmp) / ('agy.exe' if sys.platform == 'win32' else 'agy-real')
            if sys.platform == 'win32':
                raw_bin.write_bytes(b'MZ' + b'\x00' * 128)
            else:
                raw_bin.write_text('#!/bin/sh\necho 1.5.22\n', encoding='utf-8')
                raw_bin.chmod(0o755)

            wrapper = Path(tmp) / ('agy.cmd' if sys.platform == 'win32' else 'agy')
            wrapper.write_bytes((
                '@echo off\r\n'
                ':: Antigravity Context Meter - Enhanced Proxy Wrapper with Context Companion\r\n'
                'setlocal\r\n'
                'set HTTP_PROXY=http://127.0.0.1:7890\r\n'
                f'node "/opt/antigravity-context-viewer/meter-cli-companion.js" --run "{raw_bin}" %*\r\n'
                'exit /b %errorlevel%\r\n'
            ).encode('utf-8'))
            if sys.platform != 'win32':
                wrapper.chmod(0o755)

            is_wrap, targets, proxy_env = ag._unwrap_context_meter_wrapper(wrapper)
            self.assertTrue(is_wrap)
            self.assertIn(raw_bin.resolve(), [t.resolve() for t in targets])
            self.assertEqual(proxy_env.get('HTTP_PROXY'), 'http://127.0.0.1:7890')

            # iter_agy_clis must resolve to the unwrapped direct binary, never the companion wrapper
            with patch.dict(os.environ, {'BAILONG_AGY': str(wrapper)}, clear=False), \
                 patch('antigravity_adapter.Path.home', return_value=Path(tmp)), \
                 patch('antigravity_adapter.shutil.which', return_value=str(wrapper)):
                clis = ag.iter_agy_clis()
                self.assertIn(raw_bin.resolve(), clis)
                self.assertNotIn(wrapper.resolve(), clis)

    def test_context_meter_quota_zero_login_sync_and_privacy_sanitization(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'ag'
            (root / 'brain').mkdir(parents=True, exist_ok=True)
            sl = Path(tmp) / 'antigravity-statusline.json'
            cm_state = Path(tmp) / 'AntigravityContextMeter'
            cm_state.mkdir(parents=True, exist_ok=True)
            now_ms = int(time.time() * 1000)

            (cm_state / 'accounts_v1.json').write_text(json.dumps({
                'version': 1,
                'activeAccountEmail': 'secret-user@example.com',
                'accounts': {
                    'secret-user@example.com': {
                        'email': 'secret-user@example.com',
                        'tierName': 'Google AI Pro',
                        'credential': {'refreshToken': '1//SUPER-SECRET-REFRESH-TOKEN'},
                        'lastQuotaUpdatedAtMs': now_ms,
                        'quotaSnapshot': {
                            'syncState': 'fresh',
                            'fetchedAtMs': now_ms,
                            'pools': [
                                {
                                    'poolKey': 'shared_gemini_main',
                                    'noPermission': False,
                                    'buckets': [
                                        {'windowKey': '5h', 'remainingFraction': 0.645, 'resetTimeIso': '2026-12-04T11:10:00Z'},
                                        {'windowKey': 'weekly', 'remainingFraction': 0.812, 'resetTimeIso': '2026-12-10T02:45:59Z'},
                                    ],
                                },
                                {
                                    'poolKey': 'shared_3p_pool',
                                    'noPermission': False,
                                    'buckets': [
                                        {'windowKey': '5h', 'remainingFraction': 1, 'resetTimeIso': None},
                                        {'windowKey': 'weekly', 'remainingFraction': 1, 'resetTimeIso': None},
                                    ],
                                },
                            ],
                        },
                    }
                },
            }), encoding='utf-8')

            with patch.dict(os.environ, {'AG_METER_STATE_DIR': str(cm_state)}, clear=False), \
                 patch('antigravity_adapter.statusline_snapshot_path', return_value=sl), \
                 patch('antigravity_adapter.find_agy_cli', return_value=None):
                # Even without agy CLI installed/logged in, Context Meter quota syncs cleanly!
                windows, source, code = ag.read_antigravity_quota(root, bucket='gemini', live=True, max_cache_age=0.0)
                self.assertEqual(code, 'ok')
                self.assertEqual(source, 'Context Meter')
                self.assertEqual([w['remaining'] for w in windows], [64.5, 81.2])

                groups = ag.read_antigravity_all_groups()
                self.assertEqual(set(groups.keys()), {'gemini', '3p'})
                self.assertEqual([w['remaining'] for w in groups['3p']], [100.0, 100.0])
                self.assertTrue(groups['3p'][0].get('full_unused'))

                # Persisted snapshot must NEVER contain email or credential tokens
                raw_saved = sl.read_text(encoding='utf-8')
                self.assertNotIn('secret-user@example.com', raw_saved)
                self.assertNotIn('SUPER-SECRET-REFRESH-TOKEN', raw_saved)

            # Secondary fallback: task_quota_history_v1.json when accounts_v1.json is absent
            (cm_state / 'accounts_v1.json').unlink()
            sl2 = Path(tmp) / 'antigravity-statusline-hist.json'
            (cm_state / 'task_quota_history_v1.json').write_text(json.dumps({
                'schemaVersion': 1,
                'savedAtMs': now_ms,
                'sessions': [{
                    'sessionId': 'sess-1',
                    'recencyMs': now_ms,
                    'entries': [{
                        'poolKey': 'shared_gemini_main',
                        'windows': {
                            '5h': {'afterFraction': 0.72, 'afterResetTimeIso': '2026-12-04T11:10:00Z', 'settledAtMs': now_ms},
                            'weekly': {'afterFraction': 0.55, 'afterResetTimeIso': '2026-12-10T02:45:59Z', 'settledAtMs': now_ms},
                        },
                    }],
                }],
            }), encoding='utf-8')
            with patch.dict(os.environ, {'AG_METER_STATE_DIR': str(cm_state)}, clear=False), \
                 patch('antigravity_adapter.statusline_snapshot_path', return_value=sl2), \
                 patch('antigravity_adapter.find_agy_cli', return_value=None):
                windows_h, source_h, code_h = ag.read_antigravity_quota(root, bucket='gemini', live=True, max_cache_age=0.0)
                self.assertEqual(code_h, 'ok')
                self.assertEqual(source_h, 'Context Meter')
                self.assertEqual([w['remaining'] for w in windows_h], [72.0, 55.0])

            # Coexistence check: configure_hooks preserves antigravity-context-viewer autoguard hook
            hooks_cfg = Path(tmp) / 'hooks.json'
            cm_hook = {'type': 'command', 'command': 'node "/opt/antigravity-context-viewer/autoguard/auto_guard_hook.js"'}
            hooks_cfg.write_text(json.dumps({'hooks': {'PreToolUse': [{'matcher': '.*', 'hooks': [cm_hook]}]}}), encoding='utf-8')
            with patch.dict(os.environ, {'BAILONG_ANTIGRAVITY_HOOKS_CONFIG': str(hooks_cfg), 'LOCALAPPDATA': tmp}), \
                 patch('antigravity_adapter.data_dir', return_value=Path(tmp)):
                ag.configure_hooks(True, hooks_cfg)
                saved_on = json.loads(hooks_cfg.read_text(encoding='utf-8'))
                self.assertTrue(any('auto_guard_hook.js' in json.dumps(e) for e in saved_on['hooks']['PreToolUse']))
                ag.configure_hooks(False, hooks_cfg)
                saved_off = json.loads(hooks_cfg.read_text(encoding='utf-8'))
                self.assertEqual(saved_off['hooks']['PreToolUse'], [{'matcher': '.*', 'hooks': [cm_hook]}])


if __name__ == '__main__':
    unittest.main()
