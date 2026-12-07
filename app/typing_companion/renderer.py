"""v8 Compact Steam-BongoCat Bailong Renderer: 100% original-art shoulder-pivoted cuffed paws with live swing, mouse-glide & lift-slap."""
from __future__ import annotations

import copy
import json
import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)

from .layout import COMPANION_H, COMPANION_W, DESK_TILT_DEG, LINEART_HEX, TAIL_KEY_IDS, UI_FONT_FAMILY, PerspectiveDeck
from .skins import (
    DEFAULT_TRIGGER_EXPRESSIONS,
    builtin_assets_dir,
    normalize_skin_persona,
    normalize_trigger_expressions,
)


class Spring:
    """240Hz sub-stepped second-order damped harmonic oscillator."""

    def __init__(self, initial: float = 0.0, hz: float = 3.0, damping: float = 0.85) -> None:
        self.x = initial
        self.v = 0.0
        self.hz = hz
        self.damping = damping

    def step(self, target: float, dt: float) -> float:
        if dt <= 0.0:
            return self.x
        dt = min(0.05, dt)
        w = 2.0 * math.pi * self.hz
        n = max(1, math.ceil(dt * 240.0))
        h = dt / n
        for _ in range(n):
            self.v += (w * w * (target - self.x) - 2.0 * self.damping * w * self.v) * h
            self.x += self.v * h
        return self.x

    def kick(self, dv: float) -> None:
        self.v += dv


@dataclass
class PawState:
    """Live KuroCat 4-state paw kinematics driving original-art shoulder-pivoted cuffed paws."""

    side: str  # 'left' (mouse + left keyboard zone) | 'right' (right keyboard zone)
    x: float
    y: float
    tx: float
    ty: float
    mode: str = 'idle'  # 'mouse' | 'poke' | 'curled' | 'idle'
    poke_time: float = 0.0
    last_active_at: float = -100.0
    squash: float = 0.0
    lift: float = 0.0   # 0 = resting/pressing on desk; 1 = lifted up mid-swing / curled hover
    held_vks: list[int] = field(default_factory=list)


@dataclass
class KeyBubble:
    label: str
    is_space: bool
    accent_color: str | None
    x: float
    y: float
    vx: float
    vy: float
    rot: float
    born: float
    ttl: float = 0.86


@dataclass
class FxParticle:
    kind: str  # 'spark' | 'heart' | 'zzz'
    x: float
    y: float
    vx: float
    vy: float
    life: float = 1.0


@dataclass
class KeyRipple:
    x: float
    y: float
    r: float = 3.5
    life: float = 1.0


class TypingCompanionRenderer:
    """Renders compact BongoCat-tilted Bailong with 100% original-art shoulder-pivoted cuffed paws & global mouse eye tracking."""

    CHAR_DRAW_W = 228.0
    CHAR_DRAW_H = 228.0
    CHAR_ORIGIN_X = 26.0
    CHAR_ORIGIN_Y = -6.0
    LIFT_DRAW_W = 220.0
    LIFT_DRAW_H = 220.0
    LIFT_ORIGIN_X = (COMPANION_W - LIFT_DRAW_W) * 0.5
    LIFT_ORIGIN_Y = 12.0

    SPRITE_NAMES: tuple[str, ...] = (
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

    EXPRESSION_NAMES: tuple[str, ...] = (
        'happy',
        'wink',
        'angry',
        'sleepy',
        'starry',
        'smug',
        'flustered',
        'shy',
    )

    def __init__(self, asset_dir: Path | None = None) -> None:
        if asset_dir is None:
            asset_dir = builtin_assets_dir()
        self.default_asset_dir = Path(asset_dir)
        self.asset_dir = self.default_asset_dir
        self.skin_id = 'bailong'
        self.skin_dir: Path | None = None
        self._skin_meta: dict | None = None
        self.persona: dict = normalize_skin_persona(None, skin_id='bailong')
        self.trigger_expressions: dict[str, str] = dict(DEFAULT_TRIGGER_EXPRESSIONS)
        self.deck = PerspectiveDeck()
        self._raw_images: dict[str, QImage] | None = None
        self._pixmaps: dict[str, QPixmap] | None = None
        self._scaled_key: tuple[int, int] | None = None
        self._scaled_cache: dict[str, QPixmap] = {}

        self._load_geometry_meta(self.default_asset_dir)

        self.shift_spring = Spring(0.0, hz=5.2, damping=0.88)
        self.bob_spring = Spring(0.0, hz=4.6, damping=0.84)
        self.pet_lean_spring = Spring(0.0, hz=4.8, damping=0.88)

        # KuroCat-inspired drag lift, smooth underdamped pendulum & landing squash springs
        self.drag_spring = Spring(0.0, hz=7.2, damping=0.86)
        self.drag_swing_spring = Spring(0.0, hz=2.35, damping=0.40)
        self.squash_spring = Spring(0.0, hz=7.5, damping=0.62)
        self.is_dragging = False
        self.drag_amount = 0.0
        self.drag_swing = 0.0
        self.drag_vel_x = 0.0
        self._drag_raw_vx = 0.0
        self._drag_sample_at = -100.0
        # KuroCat-inspired screen-edge magnetic wall-peek (left / right outer screen borders)
        self.peek_spring = Spring(0.0, hz=6.2, damping=0.80)
        self.peek_hover_spring = Spring(0.0, hz=5.8, damping=0.76)
        self.peek_edge = 'none'
        self.peek_preview_edge = 'none'
        self.peek_visual_edge = 'left'
        self.peek_amount = 0.0
        self.peek_hover = 0.0
        self._peek_hovered = False
        self._shake_x_dir = 0
        self._shake_x_opp = 0.0
        self._shake_x_times: list[float] = []
        self._shake_y_dir = 0
        self._shake_y_opp = 0.0
        self._shake_y_times: list[float] = []
        self._shake_last_at = -100.0

        # Dizzy & curious continuous channels + expression cross-fade state
        self.dizzy_until = 0.0
        self.dizzy_amount = 0.0
        self.dizzy_phase = 0.0
        self.curious_until = 0.0
        self.curious_amount = 0.0
        self._pointer_samples: list[tuple[float, float]] = []
        self._last_ptr_norm: tuple[float, float] | None = None
        self.blush_amount = 0.0
        self.cheek_energy = 0.0
        self.ear_energy = 0.0
        self._ear_stroke_started_at = -100.0
        self._ear_last_stroke_at = -100.0
        self._ear_event_emitted = False
        self._head_stage = 0
        self._cheek_event_emitted = False
        self._persona_events: list[str] = []
        self._curr_expr = 'idle'
        self._prev_expr = 'idle'
        self._expr_blend = 1.0
        self._expr_changed_at = 0.0
        self._double_blink_at = 0.0

        # Phase-integrated breathing & idle vignette director
        self.elapsed = 0.0
        self.breath_phase = 0.0
        self.sleep_amount = 0.0
        self._idle_act: dict | None = None
        self._next_idle_act_at = 11.0
        self._doze_done_this_idle = False
        self._doze_jolt_fired = False
        self._last_step_now = 0.0

        # KuroCat-style fast liquid Live2D eye gaze tracking REAL global desktop mouse cursor!
        self.eye_x_spring = Spring(0.0, hz=8.8, damping=0.94)
        self.eye_y_spring = Spring(0.0, hz=8.8, damping=0.94)
        self.cursor_dx = 0.0
        self.cursor_dy = 0.0
        self.has_cursor_vec = False

        self.mouse_nx = 0.5
        self.mouse_ny = 0.5
        self.mouse_mirror = True
        self.mouse_left = False
        self.mouse_right = False
        self.mouse_middle = False
        self.mouse_left_press = 0.0
        self.mouse_right_press = 0.0
        self.mouse_middle_press = 0.0
        self.mouse_active_at = 0.0
        self.wheel_pulse = 0.0

        mx, my = self._mouse_grip_world()
        rx, ry = self._right_rest_world()
        self.left_paw = PawState('left', mx, my, mx, my, mode='mouse')
        self.right_paw = PawState('right', rx, ry, rx, ry, mode='idle')

        self.pressed_keys: dict[str, float] = {}
        self.vk_owner: dict[int, str] = {}
        self.vk_to_key_id: dict[int, str] = {}
        self._last_tap_side = 'right'

        self.privacy_mode = False
        self.privacy_pulse_at = -100.0
        self.show_key_bubbles = True

        self.last_input_at = 0.0
        self.last_key_at = -100.0
        self.last_key_x = self.deck.KB_CX
        self.key_timestamps: list[float] = []
        self.typing_heat = 0.0
        self.mood_tier = 0
        self.mood_changed_at = 0.0

        self.next_blink_at = 4.2
        self.blink_until = 0.0
        self.celebrate_until = 0.0
        self.happy_until = 0.0
        self.wink_until = 0.0
        self.angry_until = 0.0
        self.starry_until = 0.0
        self.smug_until = 0.0
        self.flustered_until = 0.0
        self._custom_expr: str | None = None
        self._custom_expr_until = 0.0
        self.manual_expr: str | None = None
        self.manual_expr_until = 0.0
        self.click_timestamps: list[float] = []
        self.backspace_timestamps: list[float] = []
        self._burst_key_count = 0
        self.pet_energy = 0.0
        self.pet_dir_x = 0.0
        self.drowsy = False
        self.sleeping = False
        self._next_zzz_at = 0.0

        self.bubbles: list[KeyBubble] = []
        self.particles: list[FxParticle] = []
        self.ripples: list[KeyRipple] = []

        self._font_bubble = QFont(UI_FONT_FAMILY)
        self._font_bubble.setPixelSize(10)
        self._font_bubble.setWeight(QFont.Weight.Bold)

        self._font_badge = QFont(UI_FONT_FAMILY)
        self._font_badge.setPixelSize(8)
        self._font_badge.setWeight(QFont.Weight.Bold)

        self._font_key_alpha = QFont(UI_FONT_FAMILY)
        self._font_key_alpha.setPixelSize(6)
        self._font_key_alpha.setWeight(QFont.Weight.Bold)

        self._font_key_mod = QFont(UI_FONT_FAMILY)
        self._font_key_mod.setPixelSize(5)
        self._font_key_mod.setWeight(QFont.Weight.DemiBold)

    def _peek_geometry(self) -> tuple[str, float, float, float]:
        """Single source of truth for screen-edge peek placement: (edge, face_cx, face_cy, rot_deg)."""
        edge = self.peek_visual_edge if self.peek_visual_edge in ('left', 'right', 'top', 'bottom') else 'left'
        peek_p = max(0.0, min(1.0, self.peek_amount))
        extra_pop = max(0.0, min(1.0, self.peek_hover)) * 13.0
        slide_out = (1.0 - peek_p) * 36.0
        if edge == 'top':
            mid_x = COMPANION_W * 0.50 + math.sin(self.breath_phase) * 0.85
            return 'top', mid_x, 16.0 + extra_pop - slide_out, 180.0
        if edge == 'bottom':
            mid_x = COMPANION_W * 0.50 + math.sin(self.breath_phase) * 0.85
            return 'bottom', mid_x, COMPANION_H - (18.0 + extra_pop) + slide_out, 0.0
        mid_y = COMPANION_H * 0.50 + 2.0 + math.sin(self.breath_phase) * 0.85
        if edge == 'left':
            return 'left', 18.0 + extra_pop - slide_out, mid_y, 78.0
        return 'right', COMPANION_W - (19.0 + extra_pop) + slide_out, mid_y, -76.0

    def is_peeking(self) -> bool:
        return self.peek_edge != 'none' or self.peek_amount > 0.35

    def eye_logical_pos(self) -> QPointF:
        if self.peek_amount > 0.35:
            _, cx, cy, _ = self._peek_geometry()
            return QPointF(cx, cy)
        return QPointF(
            self.CHAR_ORIGIN_X + self.shift_spring.x + self._eye_center_norm[0] * self.CHAR_DRAW_W,
            self.CHAR_ORIGIN_Y + self._clamped_bob() + self._eye_center_norm[1] * self.CHAR_DRAW_H,
        )

    def _shoulder_world(self, side: str) -> QPointF:
        nx, ny = self._shoulder_l_norm if side == 'left' else self._shoulder_r_norm
        sx = self.CHAR_ORIGIN_X + self.shift_spring.x + nx * self.CHAR_DRAW_W
        sy = self.CHAR_ORIGIN_Y + self._clamped_bob() + ny * self.CHAR_DRAW_H
        ang = self.pet_lean_spring.x
        if abs(ang) < 0.002:
            return QPointF(sx, sy)
        px, py = self.deck.DESK_PIVOT_X, self.deck.DESK_PIVOT_Y
        dx, dy = sx - px, sy - py
        c, s = math.cos(ang), math.sin(ang)
        return QPointF(px + dx * c - dy * s, py + dx * s + dy * c)

    def _right_rest_world(self) -> tuple[float, float]:
        # Natural resting tip of her original-art right cuffed paw right on the upper keyboard edge
        return self.deck.local_to_world_xy(42.0, 12.0)

    def _map_key_to_natural_paw_target(self, pk, side: str) -> tuple[float, float]:
        """Map every key directly onto its REAL keyboard region so her paws genuinely hit each key zone!"""
        if pk.spec.id == 'space':
            lx = 4.0 if side == 'left' else 44.0
            ly = 13.5
            return self.deck.local_to_world_xy(lx, ly)
        lx = max(-38.0, min(90.0, pk.local_center.x()))
        ly = max(12.0, min(40.0, pk.local_center.y() - 1.5))
        return self.deck.local_to_world_xy(lx, ly)

    def _is_tsundere_cat(self) -> bool:
        return self.persona.get('style') == 'tsundere_cat'

    def _emit_persona_event(self, event_key: str) -> None:
        if not event_key:
            return
        if len(self._persona_events) >= 16:
            self._persona_events.pop(0)
        self._persona_events.append(event_key)

    def drain_persona_events(self) -> list[str]:
        if not self._persona_events:
            return []
        out = list(self._persona_events)
        self._persona_events.clear()
        return out

    def _load_geometry_meta(self, folder: Path, extra_meta: dict | None = None) -> None:
        self._body_size = 512.0
        self._eye_center_norm = (0.5078, 0.5020)
        self._shoulder_l_norm = (0.4141, 0.6367)
        self._shoulder_r_norm = (0.5977, 0.6562)
        self._paw_meta = {
            'left': {'w': 98, 'h': 76, 'pivot': [78.0, 14.0], 'tip': [34.0, 54.0]},
            'right': {'w': 78, 'h': 78, 'pivot': [38.0, 10.0], 'tip': [34.0, 54.0]},
        }
        sources: list[dict] = []
        for candidate in (self.default_asset_dir / 'meta.json', folder / 'meta.json', folder / 'skin.json'):
            if candidate.is_file():
                try:
                    data = json.loads(candidate.read_text(encoding='utf-8'))
                    if isinstance(data, dict):
                        sources.append(data)
                except (OSError, ValueError):
                    pass
        if isinstance(extra_meta, dict):
            sources.append(extra_meta)
        raw_persona: object = None
        for meta in sources:
            if 'version' in meta and meta.get('version', 0) < 8 and 'skin.json' not in str(meta):
                pass
            try:
                if 'body_size' in meta:
                    self._body_size = float(meta['body_size'])
                if isinstance(meta.get('eye_center_norm'), (list, tuple)) and len(meta['eye_center_norm']) == 2:
                    self._eye_center_norm = (float(meta['eye_center_norm'][0]), float(meta['eye_center_norm'][1]))
                if isinstance(meta.get('shoulder_l_norm'), (list, tuple)) and len(meta['shoulder_l_norm']) == 2:
                    self._shoulder_l_norm = (float(meta['shoulder_l_norm'][0]), float(meta['shoulder_l_norm'][1]))
                if isinstance(meta.get('shoulder_r_norm'), (list, tuple)) and len(meta['shoulder_r_norm']) == 2:
                    self._shoulder_r_norm = (float(meta['shoulder_r_norm'][0]), float(meta['shoulder_r_norm'][1]))
                if isinstance(meta.get('paw_l'), dict):
                    self._paw_meta['left'] = dict(meta['paw_l'])
                if isinstance(meta.get('paw_r'), dict):
                    self._paw_meta['right'] = dict(meta['paw_r'])
                if 'persona' in meta and isinstance(meta.get('persona'), dict):
                    raw_persona = meta.get('persona')
            except (TypeError, ValueError, KeyError):
                pass
        self.persona = normalize_skin_persona(raw_persona, skin_id=self.skin_id)

    def set_skin(self, skin_id: str, skin_dir: Path | None, meta: dict | None = None) -> bool:
        """Switch active typing companion skin folder and flush cached sprites cleanly."""
        target_id = str(skin_id or 'bailong').strip() or 'bailong'
        target_dir = None if (target_id == 'bailong' or skin_dir is None) else Path(skin_dir)
        same_target = target_id == self.skin_id and target_dir == self.skin_dir
        if same_target and (meta is None or meta == self._skin_meta):
            return False
        self.skin_id = target_id
        self.skin_dir = target_dir
        self._skin_meta = copy.deepcopy(meta) if isinstance(meta, dict) else None
        self.asset_dir = target_dir if target_dir is not None else self.default_asset_dir
        self._load_geometry_meta(self.asset_dir, extra_meta=meta)
        self.ear_energy = 0.0
        self._ear_stroke_started_at = -100.0
        self._ear_last_stroke_at = -100.0
        self._ear_event_emitted = False
        self._head_stage = 0
        self._cheek_event_emitted = False
        self.click_timestamps.clear()
        self._persona_events.clear()
        self._raw_images = None
        self._pixmaps = None
        self._scaled_key = None
        self._scaled_cache.clear()
        return True

    def set_trigger_expressions(self, mapping: dict | None) -> None:
        self.trigger_expressions = normalize_trigger_expressions(mapping)

    def _ensure_raw_images(self) -> dict[str, QImage]:
        if self._raw_images is None:
            imgs: dict[str, QImage] = {}
            custom_dir = self.skin_dir if (self.skin_dir is not None and self.skin_dir.is_dir()) else None
            custom_idle = (custom_dir / 'bongo_body_idle.png') if custom_dir is not None else None
            custom_has_idle = bool(custom_idle is not None and custom_idle.is_file())
            eye_layers = {'bongo_sclera', 'bongo_irises', 'bongo_eye_frame', 'bongo_collar_front'}
            paw_layers = {'bongo_paw_l', 'bongo_paw_r'}
            for name in self.SPRITE_NAMES:
                if custom_dir is not None:
                    override = custom_dir / f'{name}.png'
                    if override.is_file():
                        imgs[name] = QImage(str(override))
                    elif custom_has_idle and name in eye_layers:
                        imgs[name] = QImage()
                    elif custom_has_idle and name not in paw_layers:
                        imgs[name] = QImage(str(custom_idle))
                    else:
                        fallback = self.default_asset_dir / f'{name}.png'
                        imgs[name] = QImage(str(fallback)) if fallback.is_file() else QImage()
                else:
                    p = self.default_asset_dir / f'{name}.png'
                    imgs[name] = QImage(str(p)) if p.is_file() else QImage()
            self._raw_images = imgs
        return self._raw_images

    def ensure_sprites(self) -> dict[str, QPixmap]:
        if self._pixmaps is None:
            raw = self._ensure_raw_images()
            self._pixmaps = {
                name: (QPixmap.fromImage(im) if not im.isNull() else QPixmap())
                for name, im in raw.items()
            }
        return self._pixmaps

    def _scaled_sprites(self, pixel_w: int, pixel_h: int) -> dict[str, QPixmap]:
        key = (max(1, pixel_w), max(1, pixel_h))
        if self._scaled_key == key and self._scaled_cache:
            return self._scaled_cache
        raw = self._ensure_raw_images()
        scaled: dict[str, QPixmap] = {}
        for name in (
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
        ):
            im = raw.get(name)
            if im is not None and not im.isNull():
                sim = im.scaled(
                    key[0], key[1],
                    Qt.AspectRatioMode.IgnoreAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                scaled[name] = QPixmap.fromImage(sim)
            else:
                scaled[name] = QPixmap()
        self._scaled_key = key
        self._scaled_cache = scaled
        return scaled

    def choose_expression(self, now: float) -> str:
        """Rich KuroCat interactive expression state machine: normal typing/clicking keeps calm idle + cursor gaze!"""
        if self.privacy_mode:
            return 'shy'
        if self.manual_expr and now < self.manual_expr_until:
            return self.manual_expr
        if now < self.dizzy_until or self.dizzy_amount > 0.25:
            return 'angry'
        if self._custom_expr and now < self._custom_expr_until:
            return self._custom_expr
        if now < self.angry_until:
            return 'angry'
        if now < self.flustered_until:
            return 'flustered'
        peeking_now = self.peek_edge != 'none' or self.peek_preview_edge != 'none' or self.peek_amount > 0.45
        if (self.is_dragging or self.drag_amount > 0.35) and not peeking_now:
            return 'angry'
        if now < self.starry_until or now < self.celebrate_until:
            return 'starry'
        if self.pet_energy > 0.22:
            expr = self.trigger_expressions.get('head_stroke', 'happy')
            if expr != 'none':
                if self._is_tsundere_cat() and self.pet_energy < 0.62:
                    return 'smug'
                return expr
        if self.ear_energy > 0.18 and self._is_tsundere_cat():
            return 'smug'
        if now < self.happy_until:
            return 'happy'
        if self.cheek_energy > 0.22:
            expr = self.trigger_expressions.get('cheek_stroke', 'wink')
            if expr != 'none':
                return expr
        if now < self.wink_until:
            return 'wink'
        if now < self.smug_until:
            return 'smug'
        if self.sleeping or now < self.blink_until:
            return 'blink'
        if self._idle_act is not None and self._idle_act.get('kind') == 'slow_blink':
            t0 = self._idle_act['t0']
            dur = self._idle_act['dur']
            if 0.12 <= (now - t0) / max(0.01, dur) <= 0.88:
                return 'blink'
        if self._idle_act is not None and self._idle_act.get('kind') == 'derp_stare':
            return 'sleepy'
        if self._idle_act is not None and self._idle_act.get('kind') == 'doze_nod' and not self._doze_jolt_fired:
            return 'sleepy'
        if self.drowsy:
            return 'sleepy'
        return 'idle'

    def reset_transient(self, now: float) -> None:
        self.pressed_keys.clear()
        self.vk_owner.clear()
        self.vk_to_key_id.clear()
        self.left_paw.held_vks.clear()
        self.right_paw.held_vks.clear()
        self.mouse_left = self.mouse_right = self.mouse_middle = False
        self.mouse_left_press = self.mouse_right_press = self.mouse_middle_press = 0.0
        mx, my = self._mouse_grip_world()
        rx, ry = self._right_rest_world()
        self.left_paw.x = self.left_paw.tx = mx
        self.left_paw.y = self.left_paw.ty = my
        self.left_paw.mode = 'mouse'
        self.left_paw.lift = 0.0
        self.left_paw.squash = 0.0
        self.right_paw.x = self.right_paw.tx = rx
        self.right_paw.y = self.right_paw.ty = ry
        self.right_paw.mode = 'idle'
        self.right_paw.lift = 0.0
        self.right_paw.squash = 0.0
        self.bubbles.clear()
        self.ripples.clear()
        self.last_input_at = now
        self.mouse_active_at = now
        self.drowsy = False
        self.sleeping = False
        self.pet_energy = 0.0
        self.celebrate_until = 0.0
        self.happy_until = 0.0
        self.wink_until = 0.0
        self.angry_until = 0.0
        self.starry_until = 0.0
        self.smug_until = 0.0
        self.flustered_until = 0.0
        self._custom_expr = None
        self._custom_expr_until = 0.0
        self.manual_expr = None
        self.manual_expr_until = 0.0
        self.click_timestamps.clear()
        self.backspace_timestamps.clear()
        self._burst_key_count = 0
        self.pet_dir_x = 0.0
        self.mood_tier = 0
        self.mood_changed_at = now
        self.next_blink_at = now + random.uniform(4.2, 6.8)
        self._double_blink_at = 0.0
        self.is_dragging = False
        self.drag_amount = 0.0
        self.drag_swing = 0.0
        self.drag_vel_x = 0.0
        self._drag_raw_vx = 0.0
        self._drag_sample_at = -100.0
        self.drag_spring = Spring(0.0, hz=7.2, damping=0.86)
        self.drag_swing_spring = Spring(0.0, hz=2.35, damping=0.40)
        self.squash_spring = Spring(0.0, hz=7.5, damping=0.62)
        self.peek_spring = Spring(0.0, hz=6.2, damping=0.80)
        self.peek_hover_spring = Spring(0.0, hz=5.8, damping=0.76)
        self.peek_edge = 'none'
        self.peek_preview_edge = 'none'
        self.peek_visual_edge = 'left'
        self.peek_amount = 0.0
        self.peek_hover = 0.0
        self._peek_hovered = False
        self._reset_shake_detector()
        self.dizzy_until = 0.0
        self.dizzy_amount = 0.0
        self.curious_until = 0.0
        self.curious_amount = 0.0
        self._pointer_samples.clear()
        self._last_ptr_norm = None
        self.blush_amount = 0.0
        self.cheek_energy = 0.0
        self.ear_energy = 0.0
        self._ear_stroke_started_at = -100.0
        self._ear_last_stroke_at = -100.0
        self._ear_event_emitted = False
        self._head_stage = 0
        self._cheek_event_emitted = False
        self._persona_events.clear()
        self.particles.clear()
        self._curr_expr = 'idle'
        self._prev_expr = 'idle'
        self._expr_blend = 1.0
        self._expr_changed_at = now
        self.sleep_amount = 0.0
        self._idle_act = None
        self._next_idle_act_at = now + random.uniform(8.5, 13.5)
        self._doze_done_this_idle = False
        self._doze_jolt_fired = False
        self._last_step_now = now

    def _reset_shake_detector(self) -> None:
        self._shake_x_dir = 0
        self._shake_x_opp = 0.0
        self._shake_x_times.clear()
        self._shake_y_dir = 0
        self._shake_y_opp = 0.0
        self._shake_y_times.clear()
        self._shake_last_at = -100.0

    def _cancel_idle_vignette(self, now: float) -> None:
        self._idle_act = None
        self._doze_done_this_idle = False
        self._doze_jolt_fired = False
        self._next_idle_act_at = now + random.uniform(8.5, 14.5)

    def set_peek_edge(self, edge: str, now: float) -> None:
        """Lock or release KuroCat-style screen-edge magnetic wall-peek ('left' | 'right' | 'top' | 'bottom' | 'none')."""
        nxt = edge if edge in ('left', 'right', 'top', 'bottom') else 'none'
        self.peek_preview_edge = 'none'
        if nxt != self.peek_edge:
            self.peek_edge = nxt
            if nxt != 'none':
                self.peek_visual_edge = nxt
                self.angry_until = 0.0
                self.dizzy_until = 0.0
                self.flustered_until = 0.0
                self.bubbles.clear()
                self._wake_up(now)
                self._cancel_idle_vignette(now)
                self.peek_spring.kick(1.4)
            else:
                self._peek_hovered = False
                self.squash_spring.kick(2.2)

    def set_peek_preview(self, edge: str, now: float) -> None:
        """Live drag preview: preemptively tuck desk and peek sideways while dragged near an outer screen border."""
        nxt = edge if edge in ('left', 'right', 'top', 'bottom') else 'none'
        if nxt != self.peek_preview_edge:
            self.peek_preview_edge = nxt
            if nxt != 'none':
                self.peek_visual_edge = nxt
                self._wake_up(now)
                self.peek_spring.kick(0.9)

    def set_peek_hovered(self, hovered: bool) -> None:
        self._peek_hovered = bool(hovered)

    def set_dragging(self, dragging: bool, now: float, land_fx: bool = True) -> None:
        """Enter or exit live lifted-drag state with smooth pendulum inertia and landing squash."""
        was_active = self.is_dragging
        self.is_dragging = bool(dragging)
        if self.is_dragging:
            self._wake_up(now)
            self._cancel_idle_vignette(now)
            self.drag_vel_x = 0.0
            self._drag_raw_vx = 0.0
            self._drag_sample_at = now
            if not was_active:
                self._reset_shake_detector()
                self.drag_spring.kick(1.8)
                self.drag_swing_spring.kick(random.choice((-0.75, 0.75)))
                self.squash_spring.kick(-1.4)
                if self._is_tsundere_cat() and not self.privacy_mode and self.peek_edge == 'none':
                    self._emit_persona_event('drag_lifted')
        else:
            self.drag_vel_x = 0.0
            self._drag_raw_vx = 0.0
            self.peek_preview_edge = 'none'
            self._reset_shake_detector()
            if was_active and land_fx and self.peek_edge == 'none' and self.drag_amount > 0.20:
                self._on_drag_land(now)

    def update_drag_velocity(self, vx: float, vy: float, now: float) -> None:
        if not self.is_dragging:
            return
        cx = max(-2.6, min(2.6, float(vx)))
        cy = max(-2.6, min(2.6, float(vy)))
        self._drag_raw_vx = cx
        self._drag_sample_at = now
        if not self.privacy_mode:
            self._record_drag_shake(cx, cy, now)

    def _record_drag_shake(self, vx: float, vy: float, now: float) -> None:
        """Dual-axis reversal detector (modeled on KuroCat recordScruffShake): 3 rapid reversals -> dizzy!"""
        if now - self._shake_last_at > 0.70:
            self._shake_x_dir = 0
            self._shake_x_opp = 0.0
            self._shake_y_dir = 0
            self._shake_y_opp = 0.0
        self._shake_last_at = now

        def _check_axis(vel: float, cur_dir: int, opp: float, times: list[float]) -> tuple[int, float, list[float], bool]:
            mag = abs(vel)
            if mag < 0.08:
                return cur_dir, opp, times, False
            sign = 1 if vel > 0 else -1
            if cur_dir == 0:
                nxt = opp + mag
                if nxt >= 0.75:
                    return sign, 0.0, times, False
                return 0, nxt, times, False
            if sign == cur_dir:
                return cur_dir, max(0.0, opp - mag * 0.5), times, False
            nxt = opp + mag
            if nxt >= 1.10:
                last_ts = times[-1] if times else -100.0
                recent = [t for t in times if now - t <= 2.3]
                if now - last_ts >= 0.09:
                    recent.append(now)
                triggered = len(recent) >= 3
                return sign, 0.0, (recent[-2:] if triggered else recent), triggered
            return cur_dir, nxt, times, False

        self._shake_x_dir, self._shake_x_opp, self._shake_x_times, trig_x = _check_axis(
            vx, self._shake_x_dir, self._shake_x_opp, self._shake_x_times
        )
        self._shake_y_dir, self._shake_y_opp, self._shake_y_times, trig_y = _check_axis(
            vy, self._shake_y_dir, self._shake_y_opp, self._shake_y_times
        )
        if trig_x or trig_y:
            self.trigger_dizzy(now, 3.4)

    def _on_drag_land(self, now: float) -> None:
        if now < self.dizzy_until:
            self.dizzy_until = max(self.dizzy_until, now + 2.4)
        self.squash_spring.kick(4.4)
        self.bob_spring.kick(9.0)
        for side, px_x, px_y in ((-1.0, 34.0, 178.0), (1.0, 244.0, 200.0)):
            if len(self.particles) < 12:
                self.particles.append(
                    FxParticle(
                        kind='dust',
                        x=px_x,
                        y=px_y,
                        vx=side * 24.0,
                        vy=-12.0 - random.uniform(0.0, 5.0),
                        life=1.0,
                    )
                )

    def trigger_dizzy(self, now: float, duration: float = 3.4) -> None:
        """Spinning golden stars + drunken wobble after rapid back-and-forth shaking."""
        self.dizzy_until = max(self.dizzy_until, now + duration)
        self.angry_until = 0.0
        self._wake_up(now)
        self._cancel_idle_vignette(now)
        self.squash_spring.kick(2.6)

    def is_dizzy(self, now: float) -> bool:
        return now < self.dizzy_until or self.dizzy_amount > 0.25

    def on_cheek_stroke(self, dx: float, dy: float, now: float) -> bool:
        """Gentle cheek/chin rub -> sweet wink + progressive pink blush + warm hearts."""
        dist = math.hypot(dx, dy)
        if dist < 1.5:
            return False
        self._wake_up(now)
        self._cancel_idle_vignette(now)
        prev = self.cheek_energy
        self.cheek_energy = min(1.0, self.cheek_energy + dist * 0.012)
        if self.cheek_energy > 0.30:
            self.angry_until = 0.0
            self.flustered_until = 0.0
        self.pet_dir_x = max(-1.0, min(1.0, self.pet_dir_x * 0.84 + (dx / max(4.0, dist)) * 0.30))
        if self.cheek_energy > 0.22 and not self._cheek_event_emitted:
            self._cheek_event_emitted = True
            if self._is_tsundere_cat():
                self._emit_persona_event('chin_scratch')
                self._spawn_particle('note', *self._fx_anchor())
        if self.cheek_energy > 0.26 and random.random() < 0.15:
            hx = random.uniform(44.0, 56.0) if random.random() < 0.5 else random.uniform(222.0, 236.0)
            p_kind = 'note' if (self._is_tsundere_cat() and random.random() < 0.45) else 'heart'
            self._spawn_particle(p_kind, hx, random.uniform(66.0, 82.0))
        return self.cheek_energy > 0.22 or prev <= 0.22

    def on_ear_stroke(self, dx: float, dy: float, now: float) -> bool:
        """Cat-ear hover/touch: sensitive twitch + tsundere blush; sustained >1.2s provokes airplane-ear hiss!"""
        dist = math.hypot(dx, dy)
        if dist < 1.0 or not self._is_tsundere_cat() or self.privacy_mode:
            return False
        self._wake_up(now)
        self._cancel_idle_vignette(now)
        if now - self._ear_last_stroke_at > 0.45:
            self._ear_stroke_started_at = now
            self._ear_event_emitted = False
        self._ear_last_stroke_at = now
        prev = self.ear_energy
        self.ear_energy = min(1.0, self.ear_energy + dist * 0.018)
        self.pet_lean_spring.kick((-1.0 if dx >= 0 else 1.0) * 0.28)
        self.bob_spring.kick(-4.0)
        if not self._ear_event_emitted:
            self._ear_event_emitted = True
            self.smug_until = max(self.smug_until, now + 1.4)
            self._emit_persona_event('ear_touch')
        if (now - self._ear_stroke_started_at) >= 1.2:
            self.ear_energy = 0.0
            self._ear_stroke_started_at = now + 2.0
            self._ear_event_emitted = False
            self._trigger_cat_hiss(now, duration=2.6)
            return True
        return self.ear_energy > 0.18 or prev <= 0.18

    def _trigger_cat_hiss(self, now: float, duration: float = 2.8) -> None:
        """Feisty airplane-ear catgirl angry meow with comic '喵~' particle and anger shiver."""
        self._clear_transient_expressions()
        self.pet_energy = 0.0
        self._head_stage = 0
        self.trigger_angry(now, duration)
        self._expr_changed_at = now
        self.squash_spring.kick(2.4)
        self._emit_persona_event('poke_hiss')

    def set_privacy_mode(self, active: bool, now: float) -> None:
        if self.privacy_mode == active:
            return
        self.privacy_mode = active
        if active:
            self.pressed_keys.clear()
            self.vk_owner.clear()
            self.vk_to_key_id.clear()
            self.left_paw.held_vks.clear()
            self.right_paw.held_vks.clear()
            self.bubbles.clear()
            self.ripples.clear()
            self.drowsy = False
            self.sleeping = False
        self.last_input_at = now

    def on_privacy_pulse(self, now: float) -> None:
        self.privacy_pulse_at = now
        self.last_input_at = now
        self.bob_spring.kick(7.0)

    def _wake_up(self, now: float) -> None:
        self.drowsy = False
        self.sleeping = False
        self.last_input_at = now

    def _fx_anchor(self, side: str = 'either') -> tuple[float, float]:
        if self.peek_amount > 0.35:
            edge, cx, cy, _ = self._peek_geometry()
            if edge == 'top':
                return cx + random.uniform(-34.0, 34.0), random.uniform(96.0, 118.0)
            if edge == 'bottom':
                return cx + random.uniform(-34.0, 34.0), COMPANION_H - random.uniform(96.0, 118.0)
            fx = random.uniform(108.0, 126.0) if edge == 'left' else random.uniform(154.0, 172.0)
            return fx, cy + random.uniform(-34.0, 26.0)
        if side == 'left' or (side == 'either' and random.random() < 0.5):
            return random.uniform(44.0, 56.0), random.uniform(62.0, 78.0)
        return random.uniform(222.0, 236.0), random.uniform(62.0, 78.0)

    def trigger_celebrate(self, now: float, duration: float = 2.6) -> None:
        """Codex completion / milestone -> sparkling starry-eyed excitement!"""
        self.celebrate_until = max(self.celebrate_until, now + duration)
        self.starry_until = max(self.starry_until, now + duration)
        self._wake_up(now)
        self.bob_spring.kick(-15.0)
        self._spawn_particle('spark', *self._fx_anchor('left'))
        self._spawn_particle('spark', *self._fx_anchor('right'))

    def trigger_happy(self, now: float, duration: float = 2.4) -> None:
        """Big bright laughing smile (Option B)."""
        self.happy_until = max(self.happy_until, now + duration)
        self._wake_up(now)
        self.bob_spring.kick(-12.0)
        self._spawn_particle('spark', *self._fx_anchor('left'))
        self._spawn_particle('heart', *self._fx_anchor('right'))

    def trigger_wink(self, now: float, duration: float = 1.9) -> None:
        """Playful sweet wink greeting (Option D)."""
        self.wink_until = max(self.wink_until, now + duration)
        self.pet_energy = 0.0
        self.happy_until = 0.0
        self._wake_up(now)
        self.bob_spring.kick(-10.0)
        self._spawn_particle('heart', *self._fx_anchor('right'))

    def trigger_angry(self, now: float, duration: float = 2.8) -> None:
        """Cute pouty angry Bailong (💢) — tsundere_cat also emits a crisp comic '喵~'."""
        self.angry_until = max(self.angry_until, now + duration)
        self.happy_until = 0.0
        self.wink_until = 0.0
        self.pet_energy = 0.0
        self._wake_up(now)
        self.bob_spring.kick(14.0)
        self.pet_lean_spring.kick(random.choice((-0.45, 0.45)))
        if self._is_tsundere_cat() and not self.privacy_mode:
            mx, my = self._fx_anchor('right')
            self._spawn_particle('meow', min(COMPANION_W - 36.0, mx + 6.0), max(46.0, my - 10.0))

    def trigger_smug(self, now: float, duration: float = 2.2) -> None:
        """Proud '哼哼' smug smile after finishing a typing burst."""
        self.smug_until = max(self.smug_until, now + duration)
        self._wake_up(now)
        self.bob_spring.kick(-8.0)

    def trigger_flustered(self, now: float, duration: float = 2.4) -> None:
        """Teary flustered expression (💧) when shaken or spamming Backspace."""
        self.flustered_until = max(self.flustered_until, now + duration)
        self._wake_up(now)
        self.bob_spring.kick(12.0)
        self.pet_lean_spring.kick(random.choice((-0.55, 0.55)))
        if self._is_tsundere_cat():
            self._spawn_particle('tear', *self._fx_anchor('left'))
            self._spawn_particle('tear', *self._fx_anchor('right'))

    def _clear_transient_expressions(self) -> None:
        self.angry_until = self.flustered_until = self.starry_until = self.celebrate_until = 0.0
        self.happy_until = self.wink_until = self.smug_until = 0.0
        self._custom_expr = None
        self._custom_expr_until = 0.0

    def trigger_by_name(self, expr: str | None, now: float, duration: float = 2.4) -> str | None:
        """Fire a named expression preset (including 'random' or 'none' no-op)."""
        if not expr or expr == 'none':
            return None
        chosen = expr
        if chosen == 'random':
            pool = ('flustered', 'wink', 'smug', 'happy', 'starry')
            last = getattr(self, '_last_click_expr', None)
            choices = [e for e in pool if e != last] or list(pool)
            chosen = random.choice(choices)
            self._last_click_expr = chosen
        if chosen == 'flustered':
            self.trigger_flustered(now, duration)
        elif chosen == 'wink':
            self.trigger_wink(now, duration)
        elif chosen == 'smug':
            self.trigger_smug(now, duration)
        elif chosen == 'happy':
            self.trigger_happy(now, duration)
        elif chosen == 'angry':
            self.trigger_angry(now, duration)
        elif chosen == 'starry':
            self.trigger_celebrate(now, duration)
        elif chosen in ('sleepy', 'shy'):
            self._custom_expr = chosen
            self._custom_expr_until = max(self._custom_expr_until, now + duration)
            self._wake_up(now)
            if chosen == 'sleepy':
                self._spawn_particle('zzz', 214.0, 58.0)
        return chosen

    def trigger_manual_expression(self, expr: str | None, now: float, duration: float = 6.0) -> None:
        """Let the user preview/hold any interactive expression from the right-click menu or settings."""
        if not expr or expr == 'auto':
            self.manual_expr = None
            self.manual_expr_until = 0.0
            self._clear_transient_expressions()
            self._wake_up(now)
            return
        if expr in self.EXPRESSION_NAMES:
            self.manual_expr = expr
            self.manual_expr_until = now + duration
            self._wake_up(now)
            if expr in ('happy', 'starry'):
                self._spawn_particle('spark', 50.0, 68.0)
                self._spawn_particle('spark', 228.0, 68.0)
            elif expr == 'wink':
                self._spawn_particle('heart', 226.0, 68.0)
            elif expr == 'sleepy':
                self._spawn_particle('zzz', 214.0, 58.0)
            elif expr == 'angry' and self._is_tsundere_cat():
                self._spawn_particle('meow', 236.0, 56.0)
            self.bob_spring.kick(-10.0)

    def on_pet_click(self, now: float) -> str:
        """Single click pokes companion -> configured expression (for tsundere_cat default: angry + '喵~')."""
        preset = self.trigger_expressions.get('click', 'random')
        if not preset or preset == 'none':
            return 'none'
        self._clear_transient_expressions()
        self.pet_energy = 0.0
        self._head_stage = 0
        if self._is_tsundere_cat() and not self.privacy_mode:
            self.click_timestamps = [t for t in self.click_timestamps if (now - t) <= 6.0]
            self.click_timestamps.append(now)
            if preset != 'angry' and len(self.click_timestamps) >= 3:
                self.click_timestamps.clear()
                self._trigger_cat_hiss(now, duration=2.8)
                return 'angry'
            chosen = self.trigger_by_name(preset, now, 2.2)
            self.bob_spring.kick(-11.0)
            self.squash_spring.kick(-2.2)
            self._emit_persona_event('click')
            return chosen or 'none'
        chosen = self.trigger_by_name(preset, now, 2.2)
        return chosen or 'none'

    def on_head_stroke(self, dx: float, dy: float, now: float) -> bool:
        dist = math.hypot(dx, dy)
        if dist < 1.5:
            return False
        self._wake_up(now)
        prev = self.pet_energy
        self.pet_energy = min(1.0, self.pet_energy + dist * 0.010)
        # Sustained gentle head-petting soothes her back to happy without 2px post-click jitter cancelling reactions
        if self.pet_energy > 0.35:
            self.angry_until = 0.0
            self.flustered_until = 0.0
        self.pet_dir_x = max(-1.0, min(1.0, self.pet_dir_x * 0.82 + (dx / max(4.0, dist)) * 0.35))
        if self._is_tsundere_cat() and self.trigger_expressions.get('head_stroke', 'happy') != 'none':
            if self.pet_energy >= 0.62:
                if self._head_stage < 2:
                    self._head_stage = 2
                    self._emit_persona_event('head_purr')
                    self._spawn_particle('note', *self._fx_anchor('left'))
                    self._spawn_particle('heart', *self._fx_anchor('right'))
                elif random.random() < 0.16:
                    self._spawn_particle('note' if random.random() < 0.65 else 'heart', *self._fx_anchor())
            elif self.pet_energy > 0.22 and self._head_stage < 1:
                self._head_stage = 1
                self._emit_persona_event('head_tsundere')
            return self.pet_energy > 0.22 or prev <= 0.22
        if self.pet_energy > 0.28 and random.random() < 0.12:
            self._spawn_particle('spark' if random.random() < 0.5 else 'heart', *self._fx_anchor())
        return self.pet_energy > 0.22 or prev <= 0.22

    def on_cursor_vector(self, dx_px: float, dy_px: float, now: float) -> None:
        self.cursor_dx = dx_px
        self.cursor_dy = dy_px
        self.has_cursor_vec = True
        if not self.sleeping and not self.drowsy:
            self.last_input_at = max(self.last_input_at, now)

    def on_key_down(self, vk: int, now: float, repeat: bool = False, synthetic: bool = False) -> None:
        if self.privacy_mode:
            if not repeat:
                self.on_privacy_pulse(now)
            return

        if not synthetic:
            self.drowsy = False
            self.sleeping = False
            self.last_input_at = now
            self._cancel_idle_vignette(now)
            if not repeat:
                self._burst_key_count += 1
            if vk in (0x08, 0x2E):  # Backspace / Delete spam -> configured reaction (default cute pouty angry)!
                self.backspace_timestamps = [t for t in self.backspace_timestamps if now - t < 2.2]
                self.backspace_timestamps.append(now)
                if len(self.backspace_timestamps) >= 7:
                    self.backspace_timestamps.clear()
                    self._burst_key_count = 0
                    self.trigger_by_name(self.trigger_expressions.get('backspace_spam', 'angry'), now, 2.6)
                    if self._is_tsundere_cat():
                        self._emit_persona_event('backspace_spam')

        pk = self.deck.resolve_vk(vk)
        if pk is None:
            return

        self.pressed_keys[pk.spec.id] = 1.0
        if repeat:
            return

        self.last_key_at = now
        self.key_timestamps.append(now)
        if len(self.key_timestamps) > 48:
            del self.key_timestamps[:-48]

        cx, cy = pk.center.x(), pk.center.y()
        self.last_key_x = cx
        self.bob_spring.kick(9.0)

        mouse_btn_held = self.mouse_left or self.mouse_right
        if mouse_btn_held:
            side = 'right'
        elif pk.spec.id == 'space':
            side = 'left' if self._last_tap_side == 'right' else 'right'
        elif pk.local_center.x() < self.deck.KB_LOCAL_CX - 2.0:
            side = 'left'
        else:
            side = 'right'

        paw = self.left_paw if side == 'left' else self.right_paw
        self.vk_owner[vk] = side
        self.vk_to_key_id[vk] = pk.spec.id
        self._last_tap_side = side
        if vk in paw.held_vks:
            paw.held_vks.remove(vk)
        paw.held_vks.append(vk)

        tx, ty = self._map_key_to_natural_paw_target(pk, side)
        paw.mode = 'poke'
        paw.tx = tx
        paw.ty = ty
        paw.poke_time = 0.0
        paw.last_active_at = now
        paw.squash = 1.0
        paw.lift = 0.85  # crisp initial lift-then-slap arc!

        if pk.spec.id in TAIL_KEY_IDS:
            self.ripples.append(KeyRipple(cx, cy, r=3.5, life=1.0))

        if self.show_key_bubbles and not synthetic and self.peek_amount < 0.35 and pk.spec.bubble:
            if len(self.bubbles) >= 9:
                self.bubbles.pop(0)
            self.bubbles.append(
                KeyBubble(
                    label=pk.spec.bubble,
                    is_space=(pk.spec.id == 'space'),
                    accent_color=None,
                    x=cx + random.uniform(-3.0, 3.0),
                    y=cy - 19.0,
                    vx=random.uniform(-7.0, 7.0),
                    vy=-48.0 - random.uniform(0.0, 12.0),
                    rot=random.uniform(-5.0, 5.0),
                    born=now,
                )
            )

    def on_key_up(self, vk: int, now: float) -> None:
        pk = self.deck.resolve_vk(vk)
        if pk is not None:
            self.pressed_keys.pop(pk.spec.id, None)
        self.vk_to_key_id.pop(vk, None)
        owner = self.vk_owner.pop(vk, None)
        for paw in (self.left_paw, self.right_paw):
            if vk in paw.held_vks:
                paw.held_vks.remove(vk)
        if owner == 'left' and self.left_paw.held_vks:
            self._retarget_to_latest_held(self.left_paw)
        elif owner == 'right' and self.right_paw.held_vks:
            self._retarget_to_latest_held(self.right_paw)

    def _retarget_to_latest_held(self, paw: PawState) -> None:
        while paw.held_vks:
            vk = paw.held_vks[-1]
            kid = self.vk_to_key_id.get(vk)
            pk = self.deck.keys.get(kid) if kid else None
            if pk is not None:
                paw.tx, paw.ty = self._map_key_to_natural_paw_target(pk, paw.side)
                return
            paw.held_vks.pop()

    def on_mouse_move(self, nx: float, ny: float, now: float) -> None:
        nx_c = max(0.0, min(1.0, nx))
        ny_c = max(0.0, min(1.0, ny))
        if self._last_ptr_norm is not None:
            dist = math.hypot(nx_c - self._last_ptr_norm[0], ny_c - self._last_ptr_norm[1])
            if dist > 0.002:
                self._pointer_samples.append((now, dist))
                if dist > 0.015:
                    self._cancel_idle_vignette(now)
        self._last_ptr_norm = (nx_c, ny_c)
        self.mouse_nx = nx_c
        self.mouse_ny = ny_c
        self.mouse_active_at = now
        if not self.left_paw.held_vks:
            self.left_paw.mode = 'mouse'
        if not self.sleeping:
            self.last_input_at = now

    def on_mouse_button(self, button: str, down: bool, now: float) -> None:
        if down:
            self.sleeping = False
        self.last_input_at = now
        self.mouse_active_at = now
        if button == 'left':
            self.mouse_left = down
            if down:
                self.mouse_left_press = 1.0
        elif button == 'right':
            self.mouse_right = down
            if down:
                self.mouse_right_press = 1.0
        else:
            self.mouse_middle = down
            if down:
                self.mouse_middle_press = 1.0

        if down:
            self.left_paw.mode = 'mouse'
            self.left_paw.squash = 1.0
            self.left_paw.lift = 0.65
            self.left_paw.last_active_at = now
            self.bob_spring.kick(7.5)
            if self.show_key_bubbles and not self.privacy_mode and self.peek_amount < 0.35:
                mx, my = self._mouse_world_pos()
                lbl = 'LMB' if button == 'left' else ('RMB' if button == 'right' else 'MMB')
                col = '#c6b4fa' if button == 'left' else ('#f4a6c2' if button == 'right' else '#dfd7f2')
                if len(self.bubbles) >= 9:
                    self.bubbles.pop(0)
                self.bubbles.append(
                    KeyBubble(
                        label=lbl,
                        is_space=False,
                        accent_color=col,
                        x=mx + (4.0 if button == 'left' else -4.0),
                        y=my - 18.0,
                        vx=random.uniform(-3.0, 3.0),
                        vy=-38.0,
                        rot=0.0,
                        born=now,
                        ttl=0.70,
                    )
                )

    def on_mouse_wheel(self, delta: int, now: float) -> None:
        self.last_input_at = now
        self.mouse_active_at = now
        self.wheel_pulse = 1.0 if delta > 0 else -1.0

    def render_pacing_tier(self, now: float) -> str:
        """4-tier smart frame pacing modeled on KuroCat: action(60fps) -> ambient(24fps) -> idle(15fps) -> sleep(10fps)."""
        if self.is_animating_fast(now):
            return 'action'
        if self.sleep_amount > 0.92 and not self.particles:
            return 'sleep'
        if self._idle_act is not None or (now - self.mouse_active_at < 1.2) or self.curious_amount > 0.03:
            return 'ambient'
        return 'idle'

    def is_animating_fast(self, now: float) -> bool:
        if self.is_dragging or self.drag_amount > 0.02 or abs(self.drag_swing) > 0.04 or abs(self.squash_spring.x) > 0.03:
            return True
        peek_goal = 1.0 if self.peek_edge != 'none' else (0.90 if self.peek_preview_edge != 'none' else 0.0)
        if abs(self.peek_amount - peek_goal) > 0.015 or abs(self.peek_spring.v) > 0.02:
            return True
        if (0.01 < self.peek_hover < 0.99) or abs(self.peek_hover_spring.v) > 0.02:
            return True
        if self._expr_blend < 0.99 or self.dizzy_amount > 0.02 or self.cheek_energy > 0.05 or self.ear_energy > 0.05:
            return True
        if self.pressed_keys or self.mouse_left or self.mouse_right or self.mouse_middle:
            return True
        if self.left_paw.mode in ('poke', 'curled', 'dangle') or self.right_paw.mode in ('poke', 'curled', 'dangle'):
            return True
        if self.left_paw.lift > 0.03 or self.right_paw.lift > 0.03:
            return True
        if self.bubbles or self.ripples or self.particles:
            return True
        if (
            now < self.celebrate_until
            or now < self.happy_until
            or now < self.wink_until
            or now < self.angry_until
            or now < self.starry_until
            or now < self.smug_until
            or now < self.flustered_until
            or now < self.dizzy_until
            or now < self.manual_expr_until
            or self.pet_energy > 0.05
        ):
            return True
        if now - self.last_input_at < 2.2:
            return True
        if abs(self.shift_spring.v) > 0.25 or abs(self.bob_spring.v) > 0.25 or abs(self.eye_x_spring.v) > 0.2:
            return True
        return False

    def _update_paw(self, paw: PawState, dt: float, now: float) -> None:
        if self.drag_amount > 0.15:
            paw.mode = 'dangle'
            sh = self._shoulder_world(paw.side)
            sway_x = self.drag_swing * 15.0 + math.sin(self.elapsed * 5.2 + (0.0 if paw.side == 'left' else 1.4)) * 3.0 * self.drag_amount
            tx = sh.x() + (-10.0 if paw.side == 'left' else 10.0) + sway_x
            ty = sh.y() + 26.0 + self.drag_amount * 7.0
            want_lift = 0.25
            follow = 1.0 - math.exp(-24.0 * dt)
            paw.x += (tx - paw.x) * follow
            paw.y += (ty - paw.y) * follow
            paw.lift += (want_lift - paw.lift) * (1.0 - math.exp(-18.0 * dt))
            paw.squash = max(0.0, paw.squash * math.exp(-12.0 * dt))
            return

        if paw.mode == 'dangle':
            paw.mode = 'mouse' if paw.side == 'left' else 'idle'

        has_held = bool(paw.held_vks)
        if has_held:
            self._retarget_to_latest_held(paw)
            paw.mode = 'poke'
            paw.poke_time = min(paw.poke_time + dt, 0.10)
            paw.last_active_at = now
        elif paw.mode == 'poke':
            paw.poke_time += dt
            if paw.poke_time > 0.14:
                if paw.side == 'left' and (
                    self.mouse_left or self.mouse_right or (now - self.mouse_active_at < 0.85 and len(self.key_timestamps) < 3)
                ):
                    paw.mode = 'mouse'
                elif now - self.last_key_at < 0.65 or self.pressed_keys:
                    paw.mode = 'curled'
                else:
                    paw.mode = 'mouse' if paw.side == 'left' else 'idle'
        elif paw.mode == 'curled':
            if now - self.last_key_at > 0.68 and not self.pressed_keys:
                paw.mode = 'mouse' if paw.side == 'left' else 'idle'
        elif paw.side == 'left' and (self.mouse_left or self.mouse_right or now - self.mouse_active_at < 2.4):
            paw.mode = 'mouse'

        if paw.mode == 'mouse' and paw.side == 'left':
            tx, ty = self._mouse_grip_world()
            want_lift = 0.0
        elif paw.mode == 'poke':
            tx, ty = paw.tx, paw.ty
            want_lift = 0.0
        elif paw.mode == 'curled':
            if paw.side == 'left':
                tx, ty = self.deck.local_to_world_xy(-14.0, 9.0)
            else:
                tx, ty = self._right_rest_world()
            want_lift = 0.72
        else:
            if paw.side == 'left':
                tx, ty = self._mouse_grip_world()
                want_lift = 0.0
            else:
                tx, ty = self._right_rest_world()
                want_lift = 0.0
                if self._idle_act is not None and self._idle_act.get('kind') == 'paw_fidget':
                    u = max(0.0, min(1.0, (now - self._idle_act['t0']) / max(0.01, self._idle_act['dur'])))
                    want_lift = 0.55 * abs(math.sin(u * math.pi * 2.0))

        follow_rate = 38.0 if paw.mode == 'poke' else (30.0 if paw.mode == 'mouse' else 20.0)
        follow = 1.0 - math.exp(-follow_rate * dt)
        paw.x += (tx - paw.x) * follow
        paw.y += (ty - paw.y) * follow
        paw.lift += (want_lift - paw.lift) * (1.0 - math.exp(-24.0 * dt))
        paw.squash = max(0.0, paw.squash * math.exp(-12.0 * dt))

    def _step_idle_vignettes(self, now: float, idle_for: float) -> tuple[float, float, float, float]:
        """Idle life director (modeled on KuroCat): head_tilt, ambient_look, slow_blink, paw_fidget, doze_nod."""
        extra_lean = 0.0
        extra_bob = 0.0
        look_gx = 0.0
        look_gy = 0.0
        blocked = (
            self.privacy_mode
            or self.is_dragging
            or self.peek_edge != 'none'
            or self.peek_amount > 0.25
            or self.sleeping
            or now < self.angry_until
            or now < self.flustered_until
            or now < self.dizzy_until
            or now < self.celebrate_until
            or now < self.starry_until
            or self.pet_energy > 0.15
            or self.cheek_energy > 0.15
            or bool(self.pressed_keys)
        )
        if blocked:
            self._idle_act = None
            return extra_lean, extra_bob, look_gx, look_gy

        if self._idle_act is not None:
            elapsed_act = now - self._idle_act['t0']
            dur = max(0.01, self._idle_act['dur'])
            if elapsed_act >= dur:
                self._idle_act = None
                self._doze_jolt_fired = False
                self._next_idle_act_at = now + random.uniform(7.5, 13.5)
            else:
                u = elapsed_act / dur
                kind = self._idle_act['kind']
                if kind == 'head_tilt':
                    env = math.sin(u * math.pi)
                    extra_lean = self._idle_act['dir'] * 0.095 * env
                elif kind == 'ambient_look':
                    env = math.sin(u * math.pi)
                    look_gx = self._idle_act['gx'] * env
                    look_gy = self._idle_act['gy'] * env
                    extra_lean = (self._idle_act['gx'] / 6.0) * 0.032 * env
                elif kind == 'ear_flick':
                    extra_lean = math.sin(u * math.pi * 4.0) * 0.042 * (1.0 - u)
                elif kind == 'derp_stare':
                    extra_bob = 0.6 * math.sin(u * math.pi)
                elif kind == 'doze_nod':
                    if u < 0.72:
                        p = u / 0.72
                        extra_bob = 3.2 * (p * p)
                        extra_lean = 0.055 * p
                    else:
                        if not self._doze_jolt_fired:
                            self._doze_jolt_fired = True
                            self.bob_spring.kick(-11.0)
                            self.squash_spring.kick(-2.4)
                        extra_bob = -0.6 * (1.0 - (u - 0.72) / 0.28)
                return extra_lean, extra_bob, look_gx, look_gy

        # Start a new vignette when quietly idle
        if idle_for >= 26.0 and idle_for < 38.0 and not self._doze_done_this_idle:
            self._doze_done_this_idle = True
            self._doze_jolt_fired = False
            self._idle_act = {'kind': 'doze_nod', 't0': now, 'dur': 2.8}
        elif idle_for >= 7.5 and not self.drowsy and now >= self._next_idle_act_at:
            choices_v = ('head_tilt', 'ambient_look', 'slow_blink', 'paw_fidget')
            if self._is_tsundere_cat():
                choices_v = choices_v + ('ear_flick', 'derp_stare')
            kind = random.choice(choices_v)
            if kind == 'head_tilt':
                self._idle_act = {'kind': kind, 't0': now, 'dur': 2.2, 'dir': random.choice((-1.0, 1.0))}
            elif kind == 'ambient_look':
                self._idle_act = {
                    'kind': kind,
                    't0': now,
                    'dur': 2.5,
                    'gx': random.choice((-4.8, 4.8)),
                    'gy': random.uniform(-2.6, -0.8),
                }
            elif kind == 'slow_blink':
                self._idle_act = {'kind': kind, 't0': now, 'dur': 0.44}
            elif kind == 'ear_flick':
                self._idle_act = {'kind': kind, 't0': now, 'dur': 0.55}
            elif kind == 'derp_stare':
                self._idle_act = {'kind': kind, 't0': now, 'dur': 1.80}
            else:
                self._idle_act = {'kind': kind, 't0': now, 'dur': 1.25}
        return extra_lean, extra_bob, look_gx, look_gy

    def step(self, now: float, dt: float) -> None:
        if dt <= 1e-5:
            return
        dt = min(0.05, dt)
        self.elapsed += dt
        self._last_step_now = now

        # Drag lift, smooth underdamped pendulum (velocity + acceleration inertia) & landing squash springs
        self.drag_amount = max(0.0, min(1.08, self.drag_spring.step(1.0 if self.is_dragging else 0.0, dt)))
        if self.is_dragging:
            raw_vx = self._drag_raw_vx if (now - self._drag_sample_at) <= 0.055 else 0.0
            prev_vx = self.drag_vel_x
            smooth_alpha = 1.0 - math.exp(-dt / 0.050)
            self.drag_vel_x += (raw_vx - self.drag_vel_x) * smooth_alpha
            accel_x = max(-16.0, min(16.0, (self.drag_vel_x - prev_vx) / max(0.004, dt)))
            drag_swing_target = -(self.drag_vel_x * 1.10 + accel_x * 0.055)
        else:
            self.drag_vel_x *= math.exp(-12.0 * dt)
            drag_swing_target = 0.0
        self.drag_swing = self.drag_swing_spring.step(drag_swing_target, dt)
        self.squash_spring.step(0.0, dt)

        # Screen-edge magnetic wall-peek & hover pop-out springs
        peek_goal = 1.0 if self.peek_edge != 'none' else (0.90 if self.peek_preview_edge != 'none' else 0.0)
        self.peek_amount = max(0.0, min(1.06, self.peek_spring.step(peek_goal, dt)))
        hover_goal = 1.0 if ((self._peek_hovered and self.peek_edge != 'none') or self.peek_preview_edge != 'none') else 0.0
        self.peek_hover = max(0.0, min(1.0, self.peek_hover_spring.step(hover_goal, dt)))

        # Dizzy continuous channel (orbiting golden stars + subtle drunken wobble)
        dizzy_active = not self.privacy_mode and now < self.dizzy_until
        self.dizzy_amount += ((1.0 if dizzy_active else 0.0) - self.dizzy_amount) * (1.0 - math.exp(-(14.0 if dizzy_active else 5.5) * dt))
        if self.dizzy_amount < 0.004 and not dizzy_active:
            self.dizzy_amount = 0.0
        if self.dizzy_amount > 0.004:
            self.dizzy_phase = (self.dizzy_phase + dt * (5.2 + self.dizzy_amount * 2.4)) % (math.pi * 2.0)

        # Fast pointer movement triggers Curious dilated eyes (when awake & not typing)
        self._pointer_samples = [(t, d) for t, d in self._pointer_samples if now - t <= 0.22]
        ptr_speed = sum(d for _, d in self._pointer_samples) / 0.22
        can_curious = (
            not self.sleeping
            and not self.privacy_mode
            and not self.is_dragging
            and now >= self.angry_until
            and now >= self.dizzy_until
            and (now - self.last_key_at) > 0.90
        )
        if can_curious and len(self._pointer_samples) >= 3 and ptr_speed > 0.85:
            self.curious_until = max(self.curious_until, now + 2.0)
        curious_on = can_curious and now < self.curious_until
        self.curious_amount += ((1.0 if curious_on else 0.0) - self.curious_amount) * (1.0 - math.exp(-(12.0 if curious_on else 4.5) * dt))
        if self.curious_amount < 0.004 and not curious_on:
            self.curious_amount = 0.0

        idle_for = max(0.0, now - self.last_input_at)
        if not self.privacy_mode and (
            self.is_dragging
            or self.peek_edge != 'none'
            or self.peek_amount > 0.25
            or now < self.celebrate_until
            or now < self.starry_until
            or now < self.angry_until
            or now < self.flustered_until
            or now < self.dizzy_until
        ):
            self.drowsy = False
            self.sleeping = False
        elif not self.privacy_mode and not self.pressed_keys:
            if idle_for > 95.0:
                if not self.sleeping:
                    self.sleeping = True
                    self.drowsy = False
                    self._idle_act = None
                    self._next_zzz_at = now + 0.4
            elif idle_for > 38.0:
                if not self.drowsy and not self.sleeping:
                    self.drowsy = True
                    self._next_zzz_at = now + 0.5
            else:
                self.drowsy = False
                self.sleeping = False

        want_sleep = 1.0 if (self.sleeping and not self.privacy_mode and not self.is_dragging) else 0.0
        self.sleep_amount += (want_sleep - self.sleep_amount) * (1.0 - math.exp(-(1.6 if want_sleep else 6.5) * dt))
        if self.sleep_amount < 0.002 and not want_sleep:
            self.sleep_amount = 0.0

        # Phase-integrated breathing: smoothly slows down & deepens during sleep with zero phase jump
        breath_freq = 2.1 - self.sleep_amount * 0.95
        self.breath_phase = (self.breath_phase + dt * breath_freq) % (math.pi * 2.0)

        if (self.sleeping or self.drowsy) and now >= self._next_zzz_at:
            self._next_zzz_at = now + (2.1 if self.sleeping else 2.6)
            self._spawn_particle('zzz', 210.0, 56.0)

        if self._burst_key_count > 0 and (now - self.last_key_at) >= 0.9:
            count = self._burst_key_count
            self._burst_key_count = 0
            if count >= 18 and not self.privacy_mode and random.random() < 0.50:
                self.trigger_by_name(self.trigger_expressions.get('burst_pause', 'angry'), now, 2.4)

        cutoff = now - 2.5
        while self.key_timestamps and self.key_timestamps[0] < cutoff:
            self.key_timestamps.pop(0)
        kps = len(self.key_timestamps) / 2.5
        instant_heat = min(1.0, kps / 7.5)
        rate = 4.0 if instant_heat > self.typing_heat else 1.4
        self.typing_heat += (instant_heat - self.typing_heat) * (1.0 - math.exp(-rate * dt))

        dwell = now - self.mood_changed_at
        if self.mood_tier == 0 and self.typing_heat > 0.45 and dwell > 0.8:
            self.mood_tier = 1
            self.mood_changed_at = now
        elif self.mood_tier == 1:
            if self.typing_heat > 0.80 and dwell > 1.5:
                self.mood_tier = 2
                self.mood_changed_at = now
            elif self.typing_heat < 0.20 and dwell > 1.8:
                self.mood_tier = 0
                self.mood_changed_at = now
        elif self.mood_tier == 2 and self.typing_heat < 0.50 and dwell > 2.2:
            self.mood_tier = 1
            self.mood_changed_at = now

        self.pet_energy *= math.exp(-1.35 * dt)
        self.cheek_energy *= math.exp(-1.20 * dt)
        self.ear_energy *= math.exp(-1.80 * dt)
        if self.pet_energy <= 0.12:
            self._head_stage = 0
        if self.cheek_energy <= 0.10:
            self._cheek_event_emitted = False
        if self.ear_energy <= 0.08:
            self._ear_event_emitted = False
        if self.pet_energy < 0.05 and self.cheek_energy < 0.05:
            self.pet_dir_x *= math.exp(-4.0 * dt)
        blush_target = max(self.pet_energy, self.cheek_energy, self.ear_energy * 0.85, 0.72 if now < self.happy_until else 0.0)
        self.blush_amount += (blush_target - self.blush_amount) * (1.0 - math.exp(-7.0 * dt))
        if self.blush_amount < 0.01 and blush_target <= 0.01:
            self.blush_amount = 0.0

        self.wheel_pulse *= math.exp(-9.0 * dt)
        if not self.mouse_left:
            self.mouse_left_press *= math.exp(-14.0 * dt)
        if not self.mouse_right:
            self.mouse_right_press *= math.exp(-14.0 * dt)
        if not self.mouse_middle:
            self.mouse_middle_press *= math.exp(-14.0 * dt)

        # Natural blink with 20% cute double-blink cadence
        if self._double_blink_at > 0.0 and now >= self._double_blink_at:
            self._double_blink_at = 0.0
            self.blink_until = now + 0.12
        elif now >= self.next_blink_at:
            self.blink_until = now + 0.13
            if random.random() < 0.20:
                self._double_blink_at = now + 0.22
            self.next_blink_at = now + random.uniform(4.2, 7.0)

        # Idle vignette choreography
        v_lean, v_bob, v_gx, v_gy = self._step_idle_vignettes(now, idle_for)

        # Expression transition cross-fade (100ms smooth blend + micro squash pop on emotion change)
        target_expr = self.choose_expression(now)
        if target_expr != self._curr_expr:
            self._prev_expr = self._curr_expr
            self._curr_expr = target_expr
            self._expr_blend = 0.0
            self._expr_changed_at = now
            if target_expr in ('angry', 'flustered'):
                self.squash_spring.kick(1.8)
            elif target_expr in ('happy', 'starry', 'wink', 'smug'):
                self.squash_spring.kick(-1.5)
        if self._expr_blend < 1.0:
            self._expr_blend = min(1.0, self._expr_blend + dt / 0.10)

        if self.privacy_mode:
            shift_target = 0.0
            bob_target = 0.5 if (now - self.privacy_pulse_at < 0.16) else 0.0
            lean_target = 0.0
        elif self.is_dragging:
            shift_target = 0.0
            bob_target = 0.0
            lean_target = 0.0
        elif self.sleeping:
            shift_target = 0.0
            bob_target = 1.2 + math.sin(self.breath_phase) * 1.15
            lean_target = 0.0
        else:
            if now - self.last_key_at < 0.75:
                norm_k = max(-1.0, min(1.0, (self.last_key_x - self.deck.KB_CX) / 62.0))
                shift_target = norm_k * 11.5
                reach_lean = norm_k * 0.064
            else:
                shift_target = (0.5 - self.mouse_nx) * 5.0
                reach_lean = (0.5 - self.mouse_nx) * 0.022
            breath_amp = 0.85 + self.sleep_amount * 0.65
            bob_target = math.sin(self.breath_phase) * breath_amp + v_bob
            lean_target = (self.pet_dir_x * 0.028 if max(self.pet_energy, self.cheek_energy) > 0.22 else reach_lean) + v_lean

        self.shift_spring.step(shift_target, dt)
        self.bob_spring.step(bob_target, dt)
        self.pet_lean_spring.step(lean_target, dt)

        self._update_paw(self.left_paw, dt, now)
        self._update_paw(self.right_paw, dt, now)

        # Real Global Desktop Mouse Cursor Eye Tracking (+ ambient_look vignette)
        gaze_tx, gaze_ty = 0.0, 0.0
        if target_expr == 'idle':
            if abs(v_gx) > 0.05 or abs(v_gy) > 0.05:
                gaze_tx, gaze_ty = v_gx, v_gy
            elif self.has_cursor_vec:
                dist = math.hypot(self.cursor_dx, self.cursor_dy)
                if dist > 4.0:
                    ux, uy = self.cursor_dx / dist, self.cursor_dy / dist
                    strength = min(1.0, dist / 280.0)
                    gaze_tx = ux * strength * 5.8
                    gaze_ty = uy * strength * 3.8
            else:
                gaze_tx = (self.mouse_nx - 0.5) * 2.0 * 5.5
                gaze_ty = (self.mouse_ny - 0.5) * 2.0 * 3.6

        self.eye_x_spring.step(gaze_tx, dt)
        self.eye_y_spring.step(gaze_ty, dt)

        self.bubbles = [b for b in self.bubbles if (now - b.born) < b.ttl]
        for b in self.bubbles:
            b.x += b.vx * dt
            b.y += b.vy * dt
            b.vy *= math.exp(-3.2 * dt)

        for rp in self.ripples:
            rp.r += 38.0 * dt
            rp.life -= 2.5 * dt
        self.ripples = [rp for rp in self.ripples if rp.life > 0.0]

        for pt in self.particles:
            pt.x += pt.vx * dt
            pt.y += pt.vy * dt
            if pt.kind == 'dust':
                pt.vx *= math.exp(-5.0 * dt)
                pt.life -= 2.2 * dt
            else:
                pt.life -= 1.05 * dt
        self.particles = [pt for pt in self.particles if pt.life > 0.0]

    def _mouse_local_pos(self) -> tuple[float, float]:
        # Bailong sits facing the user (180° rotated desk); mirrored mode moves opposite user cursor,
        # while direct mode follows the same horizontal/vertical screen direction.
        dx = (0.5 - self.mouse_nx) if self.mouse_mirror else (self.mouse_nx - 0.5)
        dy = (0.5 - self.mouse_ny) if self.mouse_mirror else (self.mouse_ny - 0.5)
        mx = self.deck.MOUSE_LOCAL_X + dx * 18.0
        my = self.deck.MOUSE_LOCAL_Y + dy * 12.0
        return mx, my

    def _mouse_world_pos(self) -> tuple[float, float]:
        lx, ly = self._mouse_local_pos()
        return self.deck.local_to_world_xy(lx, ly)

    def _mouse_grip_world(self) -> tuple[float, float]:
        lx, ly = self._mouse_local_pos()
        lr_bias = self.mouse_left_press - self.mouse_right_press
        any_click = max(self.mouse_left_press, self.mouse_right_press, self.mouse_middle_press)
        gx = lx + 2.5 + lr_bias * 4.8
        gy = ly - 5.0 + any_click * 4.6
        return self.deck.local_to_world_xy(gx, gy)

    def _clamped_bob(self) -> float:
        return max(-3.2, min(4.2, self.bob_spring.x))

    def _spawn_particle(self, kind: str, x: float, y: float) -> None:
        if len(self.particles) >= 12:
            return
        vx = random.uniform(-6.0, 6.0)
        vy = -20.0 - random.uniform(0.0, 9.0)
        if kind == 'zzz':
            vx = 6.0
        elif kind in ('hiss', 'meow'):
            vx = random.uniform(-4.0, 4.0)
            vy = -16.0
        elif kind == 'note':
            vx = random.uniform(-8.0, 8.0)
            vy = -22.0
        elif kind == 'tear':
            vx = random.uniform(-10.0, 10.0)
            vy = -8.0
        self.particles.append(
            FxParticle(
                kind=kind,
                x=x,
                y=y,
                vx=vx,
                vy=vy,
                life=1.0,
            )
        )

    def _ear_zone_centers_logical(self) -> list[tuple[float, float, float]]:
        zones = self.persona.get('ear_zones') if isinstance(self.persona, dict) else None
        if not zones:
            return []
        ox = self.CHAR_ORIGIN_X + self.shift_spring.x
        oy = self.CHAR_ORIGIN_Y + self._clamped_bob()
        out: list[tuple[float, float, float]] = []
        for item in zones:
            out.append((
                ox + float(item['cx']) * self.CHAR_DRAW_W,
                oy + float(item['cy']) * self.CHAR_DRAW_H,
                float(item['r']) * self.CHAR_DRAW_W,
            ))
        return out

    def hit_test(self, x: float, y: float, widget_w: float, widget_h: float) -> bool:
        if widget_w <= 0 or widget_h <= 0:
            return False
        lx = x * (COMPANION_W / widget_w)
        ly = y * (COMPANION_H / widget_h)
        if self.peek_amount > 0.35:
            edge, cx, cy, _ = self._peek_geometry()
            max_reach = 112.0 + self.peek_hover * 14.0
            if edge == 'left':
                return lx <= max_reach and abs(ly - cy) <= 92.0
            if edge == 'right':
                return lx >= (COMPANION_W - max_reach) and abs(ly - cy) <= 92.0
            if edge == 'top':
                return ly <= max_reach and abs(lx - cx) <= 96.0
            return ly >= (COMPANION_H - max_reach) and abs(lx - cx) <= 96.0
        for ex, ey, er in self._ear_zone_centers_logical():
            if math.hypot(lx - ex, ly - ey) <= er:
                return True
        dl = self.deck.world_to_local(QPointF(lx, ly))
        if QRectF(-100.0, -3.0, 220.0, 66.0).contains(dl):
            return True
        dx = (lx - 140.0) / 100.0
        dy = (ly - 96.0) / 86.0
        return (dx * dx + dy * dy) <= 1.0

    def is_head_point(self, x: float, y: float, widget_w: float, widget_h: float) -> bool:
        return self.hover_zone(x, y, widget_w, widget_h) in ('head', 'ear')

    def hover_zone(self, x: float, y: float, widget_w: float, widget_h: float) -> str:
        """Distinguish cat-ear zone, headpat zone, cheek/chin rub zone, and body zone."""
        if widget_w <= 0 or widget_h <= 0:
            return 'none'
        lx = x * (COMPANION_W / widget_w)
        ly = y * (COMPANION_H / widget_h)
        if self.peek_amount > 0.35:
            if not self.hit_test(x, y, widget_w, widget_h):
                return 'none'
            edge, cx, cy, _ = self._peek_geometry()
            if edge in ('top', 'bottom'):
                return 'head' if abs(lx - cx) <= 60.0 else 'body'
            return 'head' if abs(ly - cy) <= 58.0 else 'body'
        if not self.privacy_mode:
            for ex, ey, er in self._ear_zone_centers_logical():
                if math.hypot(lx - ex, ly - ey) <= er:
                    return 'ear'
        eye = self.eye_logical_pos()
        if math.hypot(lx - eye.x(), ly - (eye.y() - 16.0)) <= 48.0:
            return 'head'
        if math.hypot(lx - eye.x(), ly - (eye.y() + 18.0)) <= 36.0:
            return 'cheek'
        if self.hit_test(x, y, widget_w, widget_h):
            return 'body'
        return 'none'

    def _body_transform_params(self, now: float) -> tuple[float, float, float, float, float]:
        """Compute sitting-body (lift_y, rot_deg, scale_x, scale_y, pivot_y) strictly anchored to desk edge."""
        d = min(1.0, max(0.0, self.drag_amount))
        sq = max(-0.10, min(0.10, self.squash_spring.x * 0.014))
        breath_sy = 0.007 * math.sin(self.breath_phase) * (1.0 - d)
        dizzy_wobble = math.sin(self.dizzy_phase * 0.8) * 2.4 * self.dizzy_amount
        angry_shiver = 0.0
        if now < self.angry_until and (now - self._expr_changed_at) < 0.35:
            angry_shiver = math.sin(now * 58.0) * 1.1
        raw_rot = math.degrees(self.pet_lean_spring.x) + dizzy_wobble + angry_shiver
        rot_deg = max(-3.0, min(3.0, raw_rot))
        scale_x = 1.0 + sq
        scale_y = 1.0 - sq + breath_sy
        return 0.0, rot_deg, scale_x, scale_y, self.deck.DESK_PIVOT_Y

    def _draw_lifted_body(self, painter: QPainter, scaled: dict[str, QPixmap], now: float, lift_alpha: float) -> None:
        """Render full-body Q-version Bailong clutching her mini-keyboard with silky scruff-pivoted pendulum swing."""
        pm = scaled.get('bongo_drag_lifted')
        if pm is None or pm.isNull():
            pm = self.ensure_sprites().get('bongo_drag_lifted')
        if pm is None or pm.isNull():
            return
        d = min(1.0, max(0.0, self.drag_amount))
        sq = max(-0.07, min(0.07, self.squash_spring.x * 0.012))
        hover_breath = math.sin(self.elapsed * 3.6) * 0.009 * d
        dizzy_wobble = math.sin(self.dizzy_phase * 0.8) * 3.6 * self.dizzy_amount
        # Single gentle low-frequency hover sway when held still, attenuated while swinging fast
        still_weight = max(0.0, 1.0 - abs(self.drag_swing) * 0.65)
        hover_sway = math.sin(self.elapsed * 2.8) * 1.5 * d * still_weight
        # Smooth tanh soft-saturation prevents any harsh wall-snap at extreme fling speeds.
        # Qt rotate(+deg) is clockwise (bottom swings left); drag_swing > 0 when dragging left,
        # so negate drag_swing to let the hanging body lag behind the drag direction naturally.
        raw_deg = -self.drag_swing * 12.0 + hover_sway + dizzy_wobble
        rot_deg = 16.5 * math.tanh(raw_deg / 16.5)
        scale_x = 1.0 - 0.022 * d + sq + hover_breath
        scale_y = 1.0 + 0.026 * d - sq - hover_breath
        lift_y = -2.2 * d + (1.0 - lift_alpha) * 5.0

        pivot_x = COMPANION_W * 0.5
        pivot_y = 26.0
        dest = QRectF(
            self.LIFT_ORIGIN_X,
            self.LIFT_ORIGIN_Y + lift_y,
            self.LIFT_DRAW_W,
            self.LIFT_DRAW_H,
        )
        painter.save()
        painter.setOpacity(max(0.0, min(1.0, lift_alpha)))
        painter.translate(pivot_x, pivot_y)
        if abs(rot_deg) >= 0.05:
            painter.rotate(rot_deg)
        if abs(scale_x - 1.0) >= 0.002 or abs(scale_y - 1.0) >= 0.002:
            painter.scale(scale_x, scale_y)
        painter.translate(-pivot_x, -pivot_y)
        painter.drawPixmap(dest, pm, QRectF(pm.rect()))
        painter.restore()

    def _draw_edge_peek(
        self,
        painter: QPainter,
        scaled: dict[str, QPixmap],
        expr: str,
        now: float,
        peek_p: float,
    ) -> None:
        """Render KuroCat-style screen-edge wall-peek: peeking head + live gaze + cuffed paws gripping border."""
        edge, target_x, target_y, rot_deg = self._peek_geometry()
        draw_w = 220.0
        draw_h = 220.0
        piv_lx = self._eye_center_norm[0] * draw_w
        piv_ly = self._eye_center_norm[1] * draw_h

        painter.save()
        painter.setClipRect(QRectF(0.0, 0.0, COMPANION_W, COMPANION_H))
        painter.setOpacity(max(0.0, min(1.0, peek_p * 1.45)))

        # Layer A: Peeking Q-version Bailong head & live eye-tracking rotated out from screen edge
        painter.save()
        painter.translate(target_x, target_y)
        painter.rotate(rot_deg)
        dest = QRectF(-piv_lx, -piv_ly, draw_w, draw_h)
        has_live_layers = (
            not scaled.get('bongo_sclera', QPixmap()).isNull()
            and not scaled.get('bongo_irises', QPixmap()).isNull()
            and not scaled.get('bongo_eye_frame', QPixmap()).isNull()
        )
        if expr == 'idle' and has_live_layers:
            pm_sclera = scaled['bongo_sclera']
            pm_iris = scaled['bongo_irises']
            pm_frame = scaled['bongo_eye_frame']
            painter.drawPixmap(dest, pm_sclera, QRectF(pm_sclera.rect()))
            shift_scale = draw_w / self._body_size
            # Transform screen-space eye gaze into the rotated head's local coordinate frame
            rad = math.radians(-rot_deg)
            gx, gy = self.eye_x_spring.x, self.eye_y_spring.x
            lgx = gx * math.cos(rad) - gy * math.sin(rad)
            lgy = gx * math.sin(rad) + gy * math.cos(rad)
            iris_dest = dest.translated(lgx * shift_scale, lgy * shift_scale)
            painter.drawPixmap(iris_dest, pm_iris, QRectF(pm_iris.rect()))
            painter.drawPixmap(dest, pm_frame, QRectF(pm_frame.rect()))
        else:
            pm = scaled.get(f'bongo_body_{expr}') or scaled.get('bongo_body_idle')
            if pm is not None and not pm.isNull():
                painter.drawPixmap(dest, pm, QRectF(pm.rect()))
        painter.restore()

        # Layer B: Two original-art cuffed chibi paws gripping flush around the active screen border
        if peek_p > 0.20:
            sprites = self.ensure_sprites()
            paw_alpha = max(0.0, min(1.0, (peek_p - 0.20) / 0.35))
            paw_slide = (1.0 - min(1.0, peek_p)) * 22.0
            paw_scale = 0.45
            painter.save()
            painter.setOpacity(paw_alpha)
            if edge in ('top', 'bottom'):
                is_top = edge == 'top'
                edge_y = 0.0 if is_top else COMPANION_H
                dir_sign = 1.0 if is_top else -1.0
                for idx, (paw_key, x_off, rot_local, mirror_x) in enumerate((
                    ('bongo_paw_l', -62.0, -8.0, False),
                    ('bongo_paw_r', 62.0, -8.0, True),
                )):
                    paw_pm = sprites.get(paw_key)
                    if paw_pm is None or paw_pm.isNull():
                        continue
                    pw_w = paw_pm.width() * paw_scale
                    pw_h = paw_pm.height() * paw_scale
                    bob = math.sin(self.elapsed * 2.4 + (0.0 if idx == 0 else math.pi)) * 1.0
                    px = target_x + x_off + bob
                    py = edge_y + dir_sign * (13.0 + self.peek_hover * 3.0 - paw_slide)
                    painter.save()
                    painter.translate(px, py)
                    painter.scale(-1.0 if mirror_x else 1.0, -1.0 if is_top else 1.0)
                    painter.rotate(rot_local)
                    painter.drawPixmap(QRectF(-pw_w * 0.5, -pw_h * 0.46, pw_w, pw_h), paw_pm, QRectF(paw_pm.rect()))
                    painter.restore()
            else:
                is_left = edge == 'left'
                edge_x = 0.0 if is_left else COMPANION_W
                dir_sign = 1.0 if is_left else -1.0
                for idx, (paw_key, y_off, rot_local, mirror_y) in enumerate((
                    ('bongo_paw_l', -64.0, 94.0, False),
                    ('bongo_paw_r', 66.0, 94.0, True),
                )):
                    paw_pm = sprites.get(paw_key)
                    if paw_pm is None or paw_pm.isNull():
                        continue
                    pw_w = paw_pm.width() * paw_scale
                    pw_h = paw_pm.height() * paw_scale
                    bob = math.sin(self.elapsed * 2.4 + (0.0 if idx == 0 else math.pi)) * 1.0
                    px = edge_x + dir_sign * (13.0 + self.peek_hover * 3.0 - paw_slide)
                    py = target_y + y_off + bob
                    painter.save()
                    painter.translate(px, py)
                    painter.scale(1.0 if is_left else -1.0, -1.0 if mirror_y else 1.0)
                    painter.rotate(rot_local)
                    painter.drawPixmap(QRectF(-pw_w * 0.5, -pw_h * 0.46, pw_w, pw_h), paw_pm, QRectF(paw_pm.rect()))
                    painter.restore()
            painter.restore()

        painter.restore()

    def paint(self, painter: QPainter, target_rect: QRectF, dpr: float, now: float) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        sx = target_rect.width() / COMPANION_W
        sy = target_rect.height() / COMPANION_H
        painter.translate(target_rect.left(), target_rect.top())
        painter.scale(sx, sy)

        body_pw = max(1, round(self.CHAR_DRAW_W * sx * dpr))
        body_ph = max(1, round(self.CHAR_DRAW_H * sy * dpr))
        scaled = self._scaled_sprites(body_pw, body_ph)
        expr = self.choose_expression(now)

        d_clamped = min(1.0, max(0.0, self.drag_amount))
        peek_p = max(0.0, min(1.0, self.peek_amount))
        has_lifted_art = not scaled.get('bongo_drag_lifted', QPixmap()).isNull()
        if has_lifted_art and d_clamped > 0.01:
            sit_alpha = max(0.0, min(1.0, 1.0 - d_clamped * 1.45))
            lift_alpha = max(0.0, min(1.0, d_clamped * 1.55))
        else:
            sit_alpha = 1.0
            lift_alpha = 0.0
        if peek_p > 0.01:
            sit_alpha *= max(0.0, min(1.0, 1.0 - peek_p * 1.65))
            lift_alpha *= max(0.0, min(1.0, 1.0 - peek_p * 1.85))

        if sit_alpha > 0.01:
            painter.save()
            if sit_alpha < 0.999:
                painter.setOpacity(sit_alpha)
                painter.translate(0.0, 4.0 * d_clamped)

            # Layer 1: Slim compact Q-version Bailong upper body behind the +9.65° BongoCat desk
            self._draw_bongo_body(painter, scaled, expr, now)

            # Layer 2: +9.65° BongoCat-tilted desk mat + live 180° 3D mechanical keyboard + live 3D downward mouse
            pw = max(1, round(target_rect.width() * dpr))
            ph = max(1, round(target_rect.height() * dpr))
            deck_pm = self.deck.static_deck_pixmap(pw, ph)
            painter.drawPixmap(QRectF(0.0, 0.0, COMPANION_W, COMPANION_H), deck_pm, QRectF(deck_pm.rect()))

            painter.save()
            painter.translate(self.deck.DESK_PIVOT_X, self.deck.DESK_PIVOT_Y)
            painter.rotate(self.deck.TILT_DEG)
            if not self.privacy_mode:
                for key_id, amount in self.pressed_keys.items():
                    pk = self.deck.keys.get(key_id)
                    if pk is not None:
                        self.deck._paint_keycap(
                            painter,
                            pk,
                            pressed=amount,
                            font_alpha=self._font_key_alpha,
                            font_mod=self._font_key_mod,
                        )
            else:
                self._draw_privacy_shield_local(painter)

            self._draw_3d_downward_mouse_local(painter)
            painter.restore()

            for rp in self.ripples:
                painter.save()
                painter.setPen(QPen(QColor(156, 128, 224, int(205 * max(0.0, rp.life))), 1.7))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(QPointF(rp.x, rp.y), rp.r, rp.r * 0.56)
                painter.restore()

            # Layer 3: ONE single unbroken Live2D arm per side from real shoulder socket -> over desk -> into buttoned cuff!
            if expr != 'shy':
                self._draw_original_paw(painter, self._shoulder_world('left'), self.left_paw)
                self._draw_original_paw(painter, self._shoulder_world('right'), self.right_paw)
                # Layer 4: Live2D front overlay (lower chin, side-hair & center white halter bodice) covering shoulder sockets!
                self._draw_collar_front_overlay(painter, scaled, now)
            painter.restore()

        if lift_alpha > 0.01:
            self._draw_lifted_body(painter, scaled, now, lift_alpha)

        if peek_p > 0.01:
            self._draw_edge_peek(painter, scaled, expr, now, peek_p)

        # Layer 4.5: Micro-expression overlays (progressive cheek blush + crown-height 3D orbiting dizzy stars)
        self._draw_expression_overlays(painter, expr, now, sit_alpha=sit_alpha)

        # Layer 5: Crisp 3D floating keycap / LMB / RMB bubbles + cel-shaded hearts / Zzz / landing dust
        self._draw_key_bubbles(painter, now)
        self._draw_particles(painter)

        painter.restore()

    def _draw_single_body_expr(self, painter: QPainter, scaled: dict[str, QPixmap], dest: QRectF, expr: str) -> None:
        gx = self.eye_x_spring.x
        gy = self.eye_y_spring.x
        gaze_mag = math.hypot(gx, gy)
        has_live_layers = (
            not scaled.get('bongo_sclera', QPixmap()).isNull()
            and not scaled.get('bongo_irises', QPixmap()).isNull()
            and not scaled.get('bongo_eye_frame', QPixmap()).isNull()
        )
        if expr == 'idle' and has_live_layers and (gaze_mag >= 0.18 or self.curious_amount > 0.04):
            pm_sclera = scaled['bongo_sclera']
            pm_iris = scaled['bongo_irises']
            pm_frame = scaled['bongo_eye_frame']
            painter.drawPixmap(dest, pm_sclera, QRectF(pm_sclera.rect()))
            shift_scale = self.CHAR_DRAW_W / self._body_size
            iris_dest = dest.translated(gx * shift_scale, gy * shift_scale)
            if self.curious_amount > 0.04:
                # Subtle curious pupil dilation (up to +5.5%) when tracking fast pointer movement
                dilate = 1.0 + 0.055 * min(1.0, self.curious_amount)
                cx = dest.left() + self._eye_center_norm[0] * dest.width()
                cy = dest.top() + self._eye_center_norm[1] * dest.height()
                painter.save()
                painter.translate(cx, cy)
                painter.scale(dilate, dilate)
                painter.translate(-cx, -cy)
                painter.drawPixmap(iris_dest, pm_iris, QRectF(pm_iris.rect()))
                painter.restore()
            else:
                painter.drawPixmap(iris_dest, pm_iris, QRectF(pm_iris.rect()))
            painter.drawPixmap(dest, pm_frame, QRectF(pm_frame.rect()))
        else:
            pm = scaled.get(f'bongo_body_{expr}') or scaled.get('bongo_body_idle')
            if pm is not None and not pm.isNull():
                painter.drawPixmap(dest, pm, QRectF(pm.rect()))

    def _draw_bongo_body(self, painter: QPainter, scaled: dict[str, QPixmap], expr: str, now: float) -> None:
        bob = self._clamped_bob()
        lift_y, rot_deg, scale_x, scale_y, pivot_y = self._body_transform_params(now)

        painter.save()
        pivot_x = self.deck.DESK_PIVOT_X
        if abs(rot_deg) >= 0.08 or abs(scale_x - 1.0) >= 0.002 or abs(scale_y - 1.0) >= 0.002:
            painter.translate(pivot_x, pivot_y)
            if abs(rot_deg) >= 0.08:
                painter.rotate(rot_deg)
            if abs(scale_x - 1.0) >= 0.002 or abs(scale_y - 1.0) >= 0.002:
                painter.scale(scale_x, scale_y)
            painter.translate(-pivot_x, -pivot_y)

        dest = QRectF(
            self.CHAR_ORIGIN_X + self.shift_spring.x,
            self.CHAR_ORIGIN_Y + bob + lift_y,
            self.CHAR_DRAW_W,
            self.CHAR_DRAW_H,
        )

        # Smooth 100ms cross-fade when switching between two expressions (zero harsh PPT snap!)
        if self._expr_blend < 0.99 and self._prev_expr != expr and expr == self._curr_expr:
            self._draw_single_body_expr(painter, scaled, dest, self._prev_expr)
            painter.save()
            painter.setOpacity(max(0.0, min(1.0, self._expr_blend)))
            self._draw_single_body_expr(painter, scaled, dest, expr)
            painter.restore()
        else:
            self._draw_single_body_expr(painter, scaled, dest, expr)
        painter.restore()

    def _draw_collar_front_overlay(self, painter: QPainter, scaled: dict[str, QPixmap], now: float) -> None:
        """Draw lower chin, front side-hair locks & center white halter bodice ON TOP of shoulder sockets (Live2D Layer 4)."""
        pm = scaled.get('bongo_collar_front')
        if pm is None or pm.isNull():
            return
        bob = self._clamped_bob()
        lift_y, rot_deg, scale_x, scale_y, pivot_y = self._body_transform_params(now)
        painter.save()
        pivot_x = self.deck.DESK_PIVOT_X
        if abs(rot_deg) >= 0.08 or abs(scale_x - 1.0) >= 0.002 or abs(scale_y - 1.0) >= 0.002:
            painter.translate(pivot_x, pivot_y)
            if abs(rot_deg) >= 0.08:
                painter.rotate(rot_deg)
            if abs(scale_x - 1.0) >= 0.002 or abs(scale_y - 1.0) >= 0.002:
                painter.scale(scale_x, scale_y)
            painter.translate(-pivot_x, -pivot_y)
        dest = QRectF(
            self.CHAR_ORIGIN_X + self.shift_spring.x,
            self.CHAR_ORIGIN_Y + bob + lift_y,
            self.CHAR_DRAW_W,
            self.CHAR_DRAW_H,
        )
        painter.drawPixmap(dest, pm, QRectF(pm.rect()))
        painter.restore()

    def _draw_expression_overlays(self, painter: QPainter, expr: str, now: float, sit_alpha: float = 1.0) -> None:
        """Micro-expression polish: progressive cheek blush (sitting) and crown-height 3D orbiting dizzy stars."""
        eye = self.eye_logical_pos()
        ex, ey = eye.x(), eye.y()
        d = min(1.0, max(0.0, self.drag_amount))

        # 1) Progressive soft pink cheek blush while being petted or cheek-rubbed (sitting only)
        if self.blush_amount > 0.06 and sit_alpha > 0.15 and expr in ('happy', 'wink', 'idle', 'starry'):
            alpha = int(105 * min(1.0, self.blush_amount) * sit_alpha)
            for side in (-1.0, 1.0):
                cx = ex + side * 24.0
                cy = ey + 11.5
                grad = QRadialGradient(QPointF(cx, cy), 11.5)
                grad.setColorAt(0.0, QColor(255, 134, 174, alpha))
                grad.setColorAt(1.0, QColor(255, 134, 174, 0))
                painter.save()
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(grad)
                painter.drawEllipse(QPointF(cx, cy), 11.5, 6.2)
                painter.restore()

        # 2) 3D orbiting golden stars cleanly above her horns/crown when shaken dizzy (never overlapping eyes)
        if self.dizzy_amount > 0.08:
            orbit_cx = ex * (1.0 - d) + (COMPANION_W * 0.5 - self.drag_swing * 2.5) * d
            orbit_cy = 15.0
            rx = 44.0 + 2.0 * d
            ry = 5.8
            stars = []
            for idx in range(3):
                ang = self.dizzy_phase + idx * (math.pi * 2.0 / 3.0)
                depth = math.sin(ang)  # -1 back, +1 front
                sx = orbit_cx + math.cos(ang) * rx
                sy = orbit_cy + depth * ry
                stars.append((depth, sx, sy, 4.4 + 1.5 * (depth + 1.0) * 0.5))
            stars.sort(key=lambda item: item[0])
            for depth, sx, sy, sz in stars:
                painter.save()
                painter.setOpacity(min(1.0, self.dizzy_amount) * (0.55 + 0.45 * (depth + 1.0) * 0.5))
                painter.translate(sx, sy)
                painter.rotate(math.degrees(self.dizzy_phase * 1.3))
                star_path = QPainterPath()
                for k in range(10):
                    r = sz if k % 2 == 0 else sz * 0.44
                    a = -math.pi * 0.5 + k * math.pi / 5.0
                    pt = QPointF(math.cos(a) * r, math.sin(a) * r)
                    if k == 0:
                        star_path.moveTo(pt)
                    else:
                        star_path.lineTo(pt)
                star_path.closeSubpath()
                painter.setBrush(QColor('#ffd86b'))
                painter.setPen(QPen(QColor(LINEART_HEX), 1.2))
                painter.drawPath(star_path)
                painter.restore()

    def _draw_chibi_arm(
        self,
        painter: QPainter,
        sh: QPointF,
        ctrl: QPointF,
        cuff_join: QPointF,
        lift_px: float,
    ) -> None:
        """Draw ONE unbroken canon warm-cream chibi arm from shoulder socket (behind chin/hair) -> IN FRONT OF desk -> cuff."""
        dx = cuff_join.x() - sh.x()
        dy = cuff_join.y() - sh.y()
        dist = math.hypot(dx, dy)
        if dist <= 3.0:
            return

        def _norm(ax: float, ay: float) -> tuple[float, float]:
            l = max(1e-4, math.hypot(ax, ay))
            return -ay / l, ax / l

        nmx, nmy = _norm(dx, dy)
        n0x, n0y = _norm(ctrl.x() - sh.x(), ctrl.y() - sh.y())
        n2x, n2y = _norm(cuff_join.x() - ctrl.x(), cuff_join.y() - ctrl.y())
        # Prevent normal flip / bowtie pinch on short arms
        if n0x * nmx + n0y * nmy < 0.0:
            n0x, n0y = -n0x, -n0y
        if n2x * nmx + n2y * nmy < 0.0:
            n2x, n2y = -n2x, -n2y

        # Tuck start 5px inside shoulder socket (covered seamlessly by Layer 4 chin/hair/bodice overlay!)
        u0x, u0y = dx / dist, dy / dist
        sh_in = QPointF(sh.x() - u0x * 5.0, sh.y() - u0y * 5.0)

        # Plump canon warm-cream chibi arm proportions (6.8px shoulder -> 6.2px elbow -> 5.3px wrist inside 17px buttoned cuff)
        w0, wm, w2 = 6.8, 6.2, 5.3
        s_a = QPointF(sh_in.x() + n0x * w0, sh_in.y() + n0y * w0)
        m_a = QPointF(ctrl.x() + nmx * wm, ctrl.y() + nmy * wm)
        e_a = QPointF(cuff_join.x() + n2x * w2, cuff_join.y() + n2y * w2)

        s_b = QPointF(sh_in.x() - n0x * w0, sh_in.y() - n0y * w0)
        m_b = QPointF(ctrl.x() - nmx * wm, ctrl.y() - nmy * wm)
        e_b = QPointF(cuff_join.x() - n2x * w2, cuff_join.y() - n2y * w2)

        fill_path = QPainterPath()
        fill_path.moveTo(s_a)
        fill_path.quadTo(m_a, e_a)
        fill_path.lineTo(e_b)
        fill_path.quadTo(m_b, s_b)
        fill_path.closeSubpath()

        edge_a = QPainterPath()
        edge_a.moveTo(s_a)
        edge_a.quadTo(m_a, e_a)
        edge_b = QPainterPath()
        edge_b.moveTo(s_b)
        edge_b.quadTo(m_b, e_b)

        # Cast soft shadow ONLY on the desk surface (never on her dress!)
        desk_clip = QPainterPath()
        desk_clip.moveTo(self.deck.local_to_world(QPointF(-130.0, -0.5)))
        desk_clip.lineTo(self.deck.local_to_world(QPointF(145.0, -0.5)))
        desk_clip.lineTo(self.deck.local_to_world(QPointF(145.0, 95.0)))
        desk_clip.lineTo(self.deck.local_to_world(QPointF(-130.0, 95.0)))
        desk_clip.closeSubpath()
        painter.save()
        painter.setClipPath(desk_clip)
        shadow_path = fill_path.translated(0.0, 2.6 + lift_px * 0.36)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(46, 34, 78, int(34 * (1.0 - min(0.5, lift_px / 18.0)))))
        painter.drawPath(shadow_path)
        painter.restore()

        # Paint the unbroken arm completely UNCLIPPED IN FRONT OF the tilted desk border!
        painter.save()
        grad = QLinearGradient(m_a, m_b)
        grad.setColorAt(0.0, QColor('#fff6ee'))
        grad.setColorAt(0.58, QColor('#fcece2'))
        grad.setColorAt(1.0, QColor('#eed6d4'))
        painter.setBrush(grad)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPath(fill_path)

        # Soft cuff rim shadow where her white buttoned cuff wraps around the wrist
        cuff_shadow = QRadialGradient(cuff_join, 7.2)
        cuff_shadow.setColorAt(0.0, QColor(214, 178, 186, 125))
        cuff_shadow.setColorAt(1.0, QColor(214, 178, 186, 0))
        painter.setBrush(cuff_shadow)
        painter.drawPath(fill_path)

        pen = QPen(QColor(LINEART_HEX), 1.85, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(edge_a)
        painter.drawPath(edge_b)
        painter.restore()

    def _draw_original_paw(self, painter: QPainter, sh: QPointF, paw: PawState) -> None:
        """Draw ONE unbroken Live2D arm from her real shoulder socket -> over desk edge -> unstretched original-art buttoned cuff & paw."""
        sprites = self.ensure_sprites()
        pm = sprites.get('bongo_paw_l' if paw.side == 'left' else 'bongo_paw_r')
        if pm is None or pm.isNull():
            return
        meta = self._paw_meta[paw.side]
        piv = meta['pivot']
        tip = meta['tip']
        draw_scale = self.CHAR_DRAW_W / self._body_size

        rest_dx = (tip[0] - piv[0]) * draw_scale
        rest_dy = (tip[1] - piv[1]) * draw_scale
        rest_len = max(1.0, math.hypot(rest_dx, rest_dy))
        rest_ang = math.atan2(rest_dy, rest_dx)

        # Lift-and-slap perpendicular offset off the tilted desk
        rad = math.radians(DESK_TILT_DEG)
        up_nx, up_ny = math.sin(rad), -math.cos(rad)
        lift_px = paw.lift * 9.5
        tx = paw.x + up_nx * lift_px
        ty = paw.y + up_ny * lift_px

        # True shoulder socket tucked behind her cheek & white halter dress (covered by Layer 4 overlay!)
        sh_loc = self.deck.world_to_local(sh)
        t_loc = self.deck.world_to_local(QPointF(tx, ty))
        reach_dist = math.hypot(tx - sh.x(), ty - sh.y())

        # Organic outward chibi elbow curve flowing cleanly over the tilted desk edge
        out_dir = -1.0 if paw.side == 'left' else 1.0
        elbow_lx = sh_loc.x() * 0.45 + t_loc.x() * 0.55 + out_dir * min(9.5, reach_dist * 0.16)
        elbow_ly = sh_loc.y() * 0.35 + t_loc.y() * 0.65 - 1.0 - lift_px * 0.22
        ctrl = self.deck.local_to_world(QPointF(elbow_lx, elbow_ly))

        # Align buttoned cuff & paw seamlessly to forearm end-tangent (zero wrist kink!)
        tan_dx = tx - ctrl.x()
        tan_dy = ty - ctrl.y()
        if math.hypot(tan_dx, tan_dy) < 4.0:
            tan_dx, tan_dy = tx - sh.x(), ty - sh.y()
        want_ang = math.atan2(tan_dy, tan_dx)

        delta_deg = math.degrees(want_ang - rest_ang)
        while delta_deg > 180.0:
            delta_deg -= 360.0
        while delta_deg < -180.0:
            delta_deg += 360.0
        rot_deg = max(-68.0, min(68.0, delta_deg))

        final_ang = rest_ang + math.radians(rot_deg)
        cuff_x = tx - math.cos(final_ang) * rest_len
        cuff_y = ty - math.sin(final_ang) * rest_len

        hx = cuff_x + math.cos(final_ang) * rest_len
        hy = cuff_y + math.sin(final_ang) * rest_len

        # Layer 3a: Unbroken plump canon warm-cream chibi arm from shoulder socket into buttoned cuff
        cuff_join = QPointF(cuff_x + math.cos(final_ang) * 3.0, cuff_y + math.sin(final_ang) * 3.0)
        self._draw_chibi_arm(painter, sh, ctrl, cuff_join, lift_px)

        # Layer 3b: Soft contact shadow directly below paw tip on keycap/mouse
        painter.save()
        shadow_alpha = int(44 * (1.0 - paw.lift * 0.55))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(42, 30, 68, shadow_alpha))
        painter.drawEllipse(QPointF(hx - up_nx * lift_px * 0.85, hy - up_ny * lift_px * 0.85 + 2.4), 8.2 * (1.0 - paw.lift * 0.16), 3.6)

        # Layer 3c: 100% original-art unstretched buttoned cuff + 3-fingered paw ON TOP!
        painter.translate(cuff_x, cuff_y)
        painter.rotate(rot_deg)
        sx_scale = draw_scale * (1.0 + paw.squash * 0.06)
        sy_scale = draw_scale * (1.0 - paw.squash * 0.04)
        painter.scale(sx_scale, sy_scale)
        painter.drawPixmap(QPointF(-piv[0], -piv[1]), pm)
        painter.restore()

    def _draw_3d_downward_mouse_local(self, painter: QPainter) -> None:
        mx, my = self._mouse_local_pos()
        rx, ry = 13.5, 16.8
        l_press = self.mouse_left_press
        r_press = self.mouse_right_press
        m_press = max(self.mouse_middle_press, abs(self.wheel_pulse))
        line_col = QColor(LINEART_HEX)

        painter.save()
        painter.translate(mx, my)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(34, 24, 58, 52))
        painter.drawEllipse(QPointF(0.6, 3.6), rx + 0.3, ry)

        rim_grad = QLinearGradient(-rx, -ry * 0.5, rx, ry * 0.5)
        rim_grad.setColorAt(0.0, QColor('#b7aad4'))
        rim_grad.setColorAt(0.55, QColor('#a495c7'))
        rim_grad.setColorAt(1.0, QColor('#8c7cb4'))
        painter.setBrush(rim_grad)
        painter.setPen(QPen(line_col, 1.8))
        painter.drawEllipse(QPointF(0.0, 2.3), rx, ry)

        shell_path = QPainterPath()
        shell_path.addEllipse(QPointF(0.0, 0.0), rx, ry)

        dome_grad = QRadialGradient(QPointF(-3.5, -7.0), ry * 1.3)
        dome_grad.setColorAt(0.0, QColor('#ffffff'))
        dome_grad.setColorAt(0.58, QColor('#f6f2fc'))
        dome_grad.setColorAt(1.0, QColor('#e1d7f3'))
        painter.fillPath(shell_path, dome_grad)

        painter.save()
        painter.setClipPath(shell_path)

        if not self.privacy_mode and l_press > 0.06:
            l_plate = QPainterPath()
            l_plate.moveTo(0.0, 1.0)
            l_plate.quadTo(rx * 0.52, 0.8, rx + 2.0, -0.3)
            l_plate.lineTo(rx + 2.0, ry + 2.0)
            l_plate.lineTo(0.0, ry + 2.0)
            l_plate.closeSubpath()
            painter.fillPath(l_plate, QColor(174, 148, 238, int(230 * min(1.0, l_press + 0.25))))

        if not self.privacy_mode and r_press > 0.06:
            r_plate = QPainterPath()
            r_plate.moveTo(-rx - 2.0, -0.3)
            r_plate.quadTo(-rx * 0.52, 0.8, 0.0, 1.0)
            r_plate.lineTo(0.0, ry + 2.0)
            r_plate.lineTo(-rx - 2.0, ry + 2.0)
            r_plate.closeSubpath()
            painter.fillPath(r_plate, QColor(238, 146, 180, int(230 * min(1.0, r_press + 0.25))))

        seam = QPainterPath()
        seam.moveTo(-rx - 1.0, -0.3)
        seam.quadTo(0.0, 1.7, rx + 1.0, -0.3)
        painter.setPen(QPen(QColor('#65558a'), 1.2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(seam)

        painter.setPen(QPen(QColor('#56467a'), 1.25))
        painter.drawLine(QPointF(0.0, 1.1), QPointF(0.0, ry + 1.0))

        housing = QRectF(-2.1, 3.3, 4.2, 7.4)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(line_col)
        painter.drawRoundedRect(housing, 2.1, 2.1)

        wheel_shift = self.wheel_pulse * 1.2
        wheel = QRectF(-1.3, 4.1 + wheel_shift, 2.6, 5.6)
        painter.setBrush(QColor('#c2aefa' if m_press > 0.15 else '#a496c7'))
        painter.drawRoundedRect(wheel, 1.3, 1.3)

        f_lr = QFont('PingFang SC')
        f_lr.setPixelSize(6)
        f_lr.setWeight(QFont.Weight.Bold)
        painter.setFont(f_lr)
        painter.setPen(QColor('#3a2f52' if l_press > 0.1 else '#8a7ca8'))
        painter.drawText(QRectF(2.3, 8.0, 8.0, 6.5), Qt.AlignmentFlag.AlignCenter, 'L')
        painter.setPen(QColor('#ffffff' if r_press > 0.1 else '#8a7ca8'))
        painter.drawText(QRectF(-10.3, 8.0, 8.0, 6.5), Qt.AlignmentFlag.AlignCenter, 'R')

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 175))
        painter.drawEllipse(QPointF(-4.2, -8.0), 3.8, 2.2)

        painter.restore()

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(line_col, 1.8))
        painter.drawPath(shell_path)
        painter.restore()

    def _draw_privacy_shield_local(self, painter: QPainter) -> None:
        painter.save()
        poly = self.deck.bezel_polygon_local(expand_x=1.5, expand_top=1.5, expand_bot=1.8)
        painter.setBrush(QColor(238, 232, 250, 224))
        painter.setPen(QPen(QColor('#7d6aa8'), 1.3))
        painter.drawPolygon(poly)

        label = str(self.persona.get('privacy_text') or '隐私保护 · 白龙已闭眼')
        f = QFont('PingFang SC')
        f.setPixelSize(9)
        f.setWeight(QFont.Weight.DemiBold)
        painter.setFont(f)
        tw = QFontMetricsF(f).horizontalAdvance(label)
        badge_w = max(108.0, min(146.0, tw + 18.0))
        badge = QRectF(
            self.deck.KB_LOCAL_CX - badge_w * 0.5,
            (self.deck.KB_TOP_Y + self.deck.KB_BOT_Y) * 0.5 - 9.5,
            badge_w,
            19.0,
        )
        painter.setBrush(QColor('#fcfbfe'))
        painter.setPen(QPen(QColor(LINEART_HEX), 1.4))
        painter.drawRoundedRect(badge, 9.5, 9.5)

        painter.setPen(QColor(LINEART_HEX))
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, label)
        painter.restore()

    def _draw_key_bubbles(self, painter: QPainter, now: float) -> None:
        if not self.bubbles:
            return
        fm = QFontMetricsF(self._font_bubble)
        line_col = QColor(LINEART_HEX)
        for b in self.bubbles:
            age = max(0.0, now - b.born)
            t = min(1.0, age / b.ttl)
            if t < 0.12:
                scale = 0.65 + math.sin((t / 0.12) * math.pi * 0.65) * 0.40
            elif t > 0.75:
                scale = 1.0 - ((t - 0.75) / 0.25) * 0.12
            else:
                scale = 1.0
            alpha = 1.0 if t < 0.70 else max(0.0, 1.0 - (t - 0.70) / 0.30)

            is_badge = b.accent_color is not None
            tw = 30.0 if is_badge else (34.0 if b.is_space else max(21.0, fm.horizontalAdvance(b.label) + 11.0))
            th = 17.0 if is_badge else 20.0

            painter.save()
            painter.setOpacity(alpha)
            painter.translate(b.x, b.y)
            painter.rotate(b.rot)
            painter.scale(scale, scale)

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(34, 24, 58, 48))
            painter.drawRoundedRect(QRectF(-tw * 0.5, -th * 0.5 + 2.8, tw, th), 5.0, 5.0)

            skirt = QRectF(-tw * 0.5, -th * 0.5 + 1.8, tw, th)
            painter.setBrush(QColor('#6c5c91' if is_badge else '#c7bcdf'))
            painter.setPen(QPen(line_col, 1.35))
            painter.drawRoundedRect(skirt, 4.8, 4.8)

            face = QRectF(-tw * 0.5, -th * 0.5, tw, th - 0.8)
            painter.setBrush(QColor(b.accent_color) if is_badge else QColor('#fcfbfe'))
            painter.setPen(QPen(line_col, 1.35))
            painter.drawRoundedRect(face, 4.8, 4.8)

            if b.is_space:
                painter.setPen(QPen(line_col, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                painter.drawLine(QPointF(-7.5, -0.8), QPointF(-7.5, 1.8))
                painter.drawLine(QPointF(-7.5, 1.8), QPointF(7.5, 1.8))
                painter.drawLine(QPointF(7.5, 1.8), QPointF(7.5, -0.8))
            else:
                painter.setFont(self._font_badge if is_badge else self._font_bubble)
                painter.setPen(line_col)
                painter.drawText(face, Qt.AlignmentFlag.AlignCenter, b.label)
            painter.restore()

    def _draw_anime_heart(self, painter: QPainter, x: float, y: float, size: float = 5.6) -> None:
        path = QPainterPath()
        s = size
        path.moveTo(0.0, s * 0.58)
        path.cubicTo(-s * 1.15, -s * 0.12, -s * 0.92, -s * 0.98, 0.0, -s * 0.36)
        path.cubicTo(s * 0.92, -s * 0.98, s * 1.15, -s * 0.12, 0.0, s * 0.58)
        path.closeSubpath()

        painter.save()
        painter.translate(x, y)
        painter.setBrush(QColor('#f798bc'))
        painter.setPen(QPen(QColor(LINEART_HEX), 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPath(path)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 210))
        painter.drawEllipse(QPointF(-s * 0.34, -s * 0.34), s * 0.18, s * 0.13)
        painter.restore()

    def _draw_comic_word_particle(self, painter: QPainter, x: float, y: float, text: str, fill_hex: str, life: float, rot: float) -> None:
        scale = 0.90 + (1.0 - max(0.0, min(1.0, life))) * 0.22
        f = QFont(UI_FONT_FAMILY)
        f.setPixelSize(14)
        f.setWeight(QFont.Weight.Black)
        painter.save()
        painter.translate(x, y)
        painter.rotate(rot)
        painter.scale(scale, scale)
        painter.setFont(f)
        # Clean bright white outer halo so '喵~' pops crisply over both light and dark wallpapers
        for ox, oy in ((-2.0, 0.0), (2.0, 0.0), (0.0, -2.0), (0.0, 2.0), (-1.4, -1.4), (1.4, -1.4), (-1.4, 1.4), (1.4, 1.4)):
            painter.setPen(QColor(255, 255, 255, 235))
            painter.drawText(QPointF(ox, oy), text)
        for ox, oy in ((-1.0, 0.0), (1.0, 0.0), (0.0, -1.0), (0.0, 1.0)):
            painter.setPen(QColor(LINEART_HEX))
            painter.drawText(QPointF(ox, oy), text)
        painter.setPen(QColor(fill_hex))
        painter.drawText(QPointF(0.0, 0.0), text)
        painter.restore()

    def _draw_tear_drop(self, painter: QPainter, x: float, y: float) -> None:
        path = QPainterPath()
        path.moveTo(0.0, -4.5)
        path.cubicTo(3.2, -0.5, 3.6, 3.8, 0.0, 4.4)
        path.cubicTo(-3.6, 3.8, -3.2, -0.5, 0.0, -4.5)
        path.closeSubpath()
        painter.save()
        painter.translate(x, y)
        painter.setBrush(QColor('#8ce0ff'))
        painter.setPen(QPen(QColor(LINEART_HEX), 1.15))
        painter.drawPath(path)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 220))
        painter.drawEllipse(QPointF(-1.0, 0.6), 0.9, 1.4)
        painter.restore()

    def _draw_particles(self, painter: QPainter) -> None:
        if not self.particles:
            return
        p_cfg = self.persona.get('particles') if isinstance(self.persona, dict) else {}
        f = QFont(UI_FONT_FAMILY)
        f.setPixelSize(10)
        f.setWeight(QFont.Weight.Bold)
        painter.setFont(f)
        for pt in self.particles:
            painter.save()
            painter.setOpacity(max(0.0, min(1.0, pt.life)))
            if pt.kind == 'zzz':
                painter.setPen(QColor('#6c589c'))
                painter.drawText(QPointF(pt.x, pt.y), 'Zzz')
            elif pt.kind == 'heart':
                self._draw_anime_heart(painter, pt.x, pt.y, size=5.6)
            elif pt.kind == 'hiss':
                self._draw_comic_word_particle(painter, pt.x, pt.y, str(p_cfg.get('hiss_text') or '喵~'), '#ff6fae', pt.life, -8.0)
            elif pt.kind == 'meow':
                self._draw_comic_word_particle(painter, pt.x, pt.y, str(p_cfg.get('meow_text') or '喵~'), '#ff6fae', pt.life, 8.0)
            elif pt.kind == 'note':
                painter.setPen(QColor('#8d6fe8'))
                painter.drawText(QPointF(pt.x, pt.y), str(p_cfg.get('purr_symbol') or '♪'))
            elif pt.kind == 'tear':
                self._draw_tear_drop(painter, pt.x, pt.y)
            elif pt.kind == 'dust':
                r_dust = 5.4 + (1.0 - pt.life) * 4.6
                painter.setPen(QPen(QColor(134, 120, 166, int(130 * max(0.0, pt.life))), 1.0))
                painter.setBrush(QColor(216, 206, 236, int(210 * max(0.0, pt.life))))
                painter.drawEllipse(QPointF(pt.x, pt.y), r_dust, r_dust * 0.68)
            else:
                painter.setPen(QColor('#9c7fe6'))
                painter.drawText(QPointF(pt.x, pt.y), str(p_cfg.get('spark_symbol') or '✦'))
            painter.restore()
