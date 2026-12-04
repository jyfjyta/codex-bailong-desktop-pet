"""Qt settings panel unifying built-in Bailong animation packs and aboutme-pets store packs."""
from __future__ import annotations

import threading

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from choice_controls import ChoiceCombo
from pet_store import (
    STORE_REPO,
    character_key_for_pet,
    download_pet_pack,
    fetch_catalog,
    installed_store_status,
    load_cached_catalog,
    remove_pet_pack,
)
from ui_theme import BORDER, INK, MUTED, PRIMARY, SURFACE

BUILTIN_BAILONG_ID = '__builtin_bailong__'


class _CatalogJob(QThread):
    loaded = Signal(list)
    failed = Signal(str)

    def __init__(self, state_dir=None, parent=None):
        super().__init__(parent)
        self.state_dir = state_dir

    def run(self):
        try:
            pets = fetch_catalog(state_dir=self.state_dir)
            self.loaded.emit(pets)
        except Exception as error:
            self.failed.emit(str(error) or '获取角色商店目录失败')


class _PetDownloadJob(QThread):
    progress = Signal(int, int, str)
    succeeded = Signal(dict)
    failed = Signal(str)

    def __init__(self, pet_entry: dict, tier: str, state_dir=None, parent=None):
        super().__init__(parent)
        self.pet_entry = dict(pet_entry)
        self.tier = tier
        self.state_dir = state_dir
        self.cancel = threading.Event()

    def run(self):
        try:
            result = download_pet_pack(
                self.pet_entry,
                tier=self.tier,
                state_dir=self.state_dir,
                cancel=self.cancel,
                progress=lambda cur, total, label: self.progress.emit(cur, total, label),
            )
            self.succeeded.emit(result)
        except InterruptedError:
            self.failed.emit('已取消下载')
        except Exception as error:
            self.failed.emit(str(error) or '下载角色包失败')


class PetStorePanel(QWidget):
    """Unified inline settings panel for built-in Bailong packs and store pets."""

    idle = Signal()

    def __init__(self, pet, on_installed=None, on_switch=None, on_removed=None, state_dir=None, parent=None):
        super().__init__(parent)
        self.pet = pet
        self.on_installed = on_installed
        self.on_switch = on_switch
        self.on_removed = on_removed
        if state_dir is None and hasattr(pet, 'character_dir'):
            from pathlib import Path
            state_dir = Path(pet.character_dir).parent
        self.state_dir = state_dir
        self._catalog: list[dict] = load_cached_catalog(state_dir, fallback_default=True)
        self._catalog_job: _CatalogJob | None = None
        self._download_job: _PetDownloadJob | None = None
        self._has_materials = hasattr(pet, 'materials')
        self.material_panel = None
        self.builtin_container: QWidget | None = None

        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 2, 0, 2)
        root.setSpacing(6)

        row1 = QHBoxLayout()
        row1.setSpacing(6)
        self.pet_combo = ChoiceCombo()
        self.pet_combo.currentIndexChanged.connect(self._update_selected_info)
        row1.addWidget(self.pet_combo, 1)
        self.refresh_btn = QPushButton('刷新目录')
        self.refresh_btn.clicked.connect(self.refresh_catalog)
        row1.addWidget(self.refresh_btn)
        root.addLayout(row1)

        if self._has_materials:
            from material_controller import MaterialPanel

            self.builtin_container = QWidget()
            self.builtin_container.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            b_layout = QVBoxLayout(self.builtin_container)
            b_layout.setContentsMargins(0, 2, 0, 0)
            b_layout.setSpacing(6)

            self.material_panel = MaterialPanel(pet.materials, parent=self.builtin_container)
            b_layout.addWidget(self.material_panel)

            b_row = QHBoxLayout()
            b_row.setSpacing(6)
            self.builtin_use_btn = QPushButton('切换为经典白龙')
            self.builtin_use_btn.clicked.connect(self._switch_to_classic_bailong)
            b_row.addWidget(self.builtin_use_btn)

            self.builtin_typing_btn = QPushButton('切回打字伴侣')
            self.builtin_typing_btn.clicked.connect(self._switch_to_typing_companion)
            b_row.addWidget(self.builtin_typing_btn)
            b_layout.addLayout(b_row)

            pet.materials.changed.connect(self._on_builtin_materials_changed)
            root.addWidget(self.builtin_container)

        self.store_container = QWidget()
        self.store_container.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        s_layout = QVBoxLayout(self.store_container)
        s_layout.setContentsMargins(0, 0, 0, 0)
        s_layout.setSpacing(6)

        self.info_card = QFrame()
        self.info_card.setObjectName('pet_store_info_card')
        self.info_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.info_card.setStyleSheet(
            f'QFrame#pet_store_info_card{{background:{SURFACE};border:1px solid {BORDER};border-radius:8px;}}'
        )
        info_layout = QVBoxLayout(self.info_card)
        info_layout.setContentsMargins(10, 8, 10, 8)
        info_layout.setSpacing(4)

        label_qss = f'QLabel{{color:{MUTED};font-size:11px;background:transparent;border:0;padding:0;}}'
        self.pet_info = QLabel('正在加载在线角色商店目录…')
        self.pet_info.setWordWrap(True)
        self.pet_info.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.pet_info.setStyleSheet(label_qss)
        info_layout.addWidget(self.pet_info)

        self.pet_state = QLabel('')
        self.pet_state.setWordWrap(True)
        self.pet_state.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.pet_state.setStyleSheet(f'QLabel{{color:{INK};font-size:11px;background:transparent;border:0;padding:0;}}')
        info_layout.addWidget(self.pet_state)
        s_layout.addWidget(self.info_card)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self.core_btn = QPushButton('下载轻量核心包')
        self.core_btn.clicked.connect(lambda: self.start_download('core'))
        row2.addWidget(self.core_btn)

        self.full_btn = QPushButton('下载完整动作包')
        self.full_btn.clicked.connect(lambda: self.start_download('full'))
        row2.addWidget(self.full_btn)

        self.cancel_btn = QPushButton('取消下载')
        self.cancel_btn.clicked.connect(self.cancel_download)
        self.cancel_btn.setVisible(False)
        row2.addWidget(self.cancel_btn)
        s_layout.addLayout(row2)

        row3 = QHBoxLayout()
        row3.setSpacing(6)
        self.switch_btn = QPushButton('切换为此角色')
        self.switch_btn.clicked.connect(self._switch_selected)
        row3.addWidget(self.switch_btn)

        self.back_typing_btn = QPushButton('切回打字伴侣')
        self.back_typing_btn.clicked.connect(self._switch_to_typing_companion)
        row3.addWidget(self.back_typing_btn)

        self.remove_btn = QPushButton('删除素材')
        self.remove_btn.clicked.connect(self._remove_selected)
        row3.addWidget(self.remove_btn)
        s_layout.addLayout(row3)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(True)
        self.progress.setVisible(False)
        s_layout.addWidget(self.progress)

        self.status_label = QLabel(f'来源：{STORE_REPO}（透明 WebP 精灵表，按需下载，仅限非商业学习交流与署名使用）')
        self.status_label.setWordWrap(True)
        self.status_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.status_label.setStyleSheet(f'QLabel{{color:{MUTED};font-size:11px;background:transparent;border:0;}}')
        s_layout.addWidget(self.status_label)

        root.addWidget(self.store_container)

        self._populate_catalog(self._catalog, initial=True)

    def _busy(self) -> bool:
        return bool(self._download_job and self._download_job.isRunning())

    def _builtin_label(self) -> str:
        installed = self._has_materials and getattr(self.pet.materials.store, 'current', None) is not None
        prefix = '✓ ' if installed else ''
        return f'{prefix}白龙娘 · 经典动画 (512px / 720px)'

    def _selected_entry(self) -> dict | None:
        pet_id = self.pet_combo.currentData()
        if not pet_id or pet_id == BUILTIN_BAILONG_ID:
            return None
        for entry in self._catalog:
            if entry.get('id') == pet_id:
                return entry
        return None

    def _populate_catalog(self, pets: list[dict], *, initial: bool = False):
        current_id = self.pet_combo.currentData()
        if initial and not current_id:
            active_char = str(getattr(self.pet, 'settings', {}).get('character') or 'builtin')
            if active_char.startswith('aboutme-'):
                current_id = active_char[len('aboutme-'):]
            elif self._has_materials:
                current_id = BUILTIN_BAILONG_ID

        installed = installed_store_status(self.state_dir)
        self._catalog = list(pets)
        self.pet_combo.blockSignals(True)
        self.pet_combo.clear()
        if self._has_materials:
            self.pet_combo.addItem(self._builtin_label(), BUILTIN_BAILONG_ID)
        for entry in self._catalog:
            pid = entry.get('id')
            prefix = '✓ ' if str(pid or '') in installed else ''
            label = f"{prefix}{entry.get('name') or pid} ({pid})"
            self.pet_combo.addItem(label, pid)
        if current_id:
            idx = self.pet_combo.findData(current_id)
            if idx >= 0:
                self.pet_combo.setCurrentIndex(idx)
        self.pet_combo.blockSignals(False)
        self._update_selected_info()

    def _on_builtin_materials_changed(self, snapshot=None):
        if self._has_materials:
            idx = self.pet_combo.findData(BUILTIN_BAILONG_ID)
            if idx >= 0:
                desired = self._builtin_label()
                if self.pet_combo.itemText(idx) != desired:
                    self.pet_combo.setItemText(idx, desired)
        self._update_selected_info()

    def _set_primary_role(self, btn: QPushButton, active: bool):
        val = 'primary' if active else ''
        if btn.property('role') != val:
            btn.setProperty('role', val)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _update_selected_info(self):
        selected_id = self.pet_combo.currentData()
        busy = self._busy()
        self.pet_combo.setEnabled(True)
        self.refresh_btn.setEnabled(not busy and not bool(self._catalog_job and self._catalog_job.isRunning()))

        if selected_id == BUILTIN_BAILONG_ID and self.builtin_container is not None:
            self.builtin_container.setVisible(True)
            self.store_container.setVisible(False)
            has_classic = getattr(self.pet.materials.store, 'current', None) is not None
            self.builtin_use_btn.setEnabled(not busy and has_classic)
            self.builtin_typing_btn.setEnabled(not busy)
            self._set_primary_role(self.builtin_use_btn, has_classic)
            self.builtin_container.updateGeometry()
            self.updateGeometry()
            return

        if self.builtin_container is not None:
            self.builtin_container.setVisible(False)
        self.store_container.setVisible(True)

        entry = self._selected_entry()
        if entry is None:
            self.pet_info.setText('暂无目录缓存，请点击“刷新目录”加载 9 套角色包。')
            self.pet_state.setVisible(False)
            self.core_btn.setEnabled(False)
            self.full_btn.setEnabled(False)
            self.switch_btn.setEnabled(False)
            self.remove_btn.setEnabled(False)
            self.back_typing_btn.setEnabled(not busy)
            self.info_card.updateGeometry()
            self.store_container.updateGeometry()
            self.updateGeometry()
            return

        installed = installed_store_status(self.state_dir)
        pid = str(entry.get('id') or '')
        meta = installed.get(pid)
        idx = self.pet_combo.currentIndex()
        if idx >= 0:
            prefix = '✓ ' if meta is not None else ''
            desired_text = f"{prefix}{entry.get('name') or pid} ({pid})"
            if self.pet_combo.itemText(idx) != desired_text:
                self.pet_combo.setItemText(idx, desired_text)

        if meta:
            tier_text = '完整包' if meta.get('tier') == 'full' else '核心包'
            avail = meta.get('totalAvailable') or '?'
            state_line = f"状态：已下载 {tier_text}（{meta.get('installedCount', '?')} / {avail} 个动作）"
        else:
            state_line = '状态：未下载（支持先下核心包体验，后续无损增量补全为完整包）'

        desc = str(entry.get('description') or '').strip()
        self.pet_info.setText(desc or str(entry.get('name') or pid))
        self.pet_state.setText(state_line)
        self.pet_state.setVisible(True)
        self.pet_info.updateGeometry()
        self.pet_state.updateGeometry()
        self.info_card.updateGeometry()

        self.core_btn.setEnabled(not busy)
        self.full_btn.setEnabled(not busy)
        self.switch_btn.setEnabled(not busy and meta is not None)
        self.remove_btn.setEnabled(not busy and meta is not None)
        self.back_typing_btn.setEnabled(not busy)
        self._set_primary_role(self.switch_btn, meta is not None)
        self.cancel_btn.setVisible(busy)
        self.progress.setVisible(busy)
        self.store_container.updateGeometry()
        self.updateGeometry()

    def refresh_catalog(self):
        if (self._catalog_job and self._catalog_job.isRunning()) or self._busy():
            return
        self.refresh_btn.setEnabled(False)
        self.status_label.setStyleSheet(f'QLabel{{color:{PRIMARY};font-size:11px;background:transparent;border:0;}}')
        self.status_label.setText(f'正在从 {STORE_REPO} 拉取最新角色目录…')
        job = _CatalogJob(state_dir=self.state_dir, parent=self)
        self._catalog_job = job
        job.loaded.connect(self._on_catalog_loaded)
        job.failed.connect(self._on_catalog_failed)
        job.finished.connect(self._on_job_finished)
        job.start()

    def _on_catalog_loaded(self, pets: list):
        self._populate_catalog(pets)
        self.status_label.setStyleSheet(f'QLabel{{color:{MUTED};font-size:11px;background:transparent;border:0;}}')
        self.status_label.setText(f'目录已更新，共 {len(pets)} 套透明 WebP 精灵表角色包。')

    def _on_catalog_failed(self, msg: str):
        self.status_label.setStyleSheet(f'QLabel{{color:{INK};font-size:11px;background:transparent;border:0;}}')
        self.status_label.setText(f'拉取目录失败：{msg}')
        self._update_selected_info()

    def start_download(self, tier: str):
        entry = self._selected_entry()
        if entry is None or self._busy():
            return
        label = '完整动作包' if tier == 'full' else '核心包'
        self.progress.setRange(0, 0)
        self.status_label.setStyleSheet(f'QLabel{{color:{PRIMARY};font-size:11px;background:transparent;border:0;}}')
        self.status_label.setText(f"正在准备下载「{entry.get('name') or entry.get('id')}」{label}…")
        job = _PetDownloadJob(entry, tier=tier, state_dir=self.state_dir, parent=self)
        self._download_job = job
        job.progress.connect(self._on_download_progress)
        job.succeeded.connect(self._on_download_done)
        job.failed.connect(self._on_download_failed)
        job.finished.connect(self._on_job_finished)
        self._update_selected_info()
        job.start()

    def _on_download_progress(self, cur: int, total: int, label: str):
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(min(cur, total))
        self.status_label.setText(f'正在下载（{cur}/{total}）：{label}')

    def _on_download_done(self, result: dict):
        self.status_label.setStyleSheet(f'QLabel{{color:{PRIMARY};font-size:11px;background:transparent;border:0;}}')
        self.status_label.setText(f"已下载「{result['name']}」（共 {result['count']} 个动作），可点击“切换为此角色”。")
        self._update_selected_info()
        if callable(self.on_installed):
            self.on_installed(result['key'])

    def _on_download_failed(self, msg: str):
        self.status_label.setStyleSheet(f'QLabel{{color:{INK};font-size:11px;background:transparent;border:0;}}')
        self.status_label.setText(f'下载未完成：{msg}')
        self._update_selected_info()

    def _switch_selected(self):
        entry = self._selected_entry()
        if entry is None:
            return
        key = character_key_for_pet(str(entry.get('id') or ''))
        if callable(self.on_switch):
            self.on_switch(key)
        elif hasattr(self.pet, 'switch_character'):
            self.pet.switch_character(key)
        self.status_label.setStyleSheet(f'QLabel{{color:{PRIMARY};font-size:11px;background:transparent;border:0;}}')
        self.status_label.setText(f"已切换为「{entry.get('name') or key}」。")

    def _switch_to_classic_bailong(self):
        if self._busy():
            return
        try:
            if hasattr(self.pet, 'switch_character'):
                self.pet.switch_character('builtin')
            if hasattr(self.pet, 'apply_settings'):
                self.pet.apply_settings({'typing_companion': False, 'character_visible': True})
            if callable(self.on_removed):
                self.on_removed('builtin')
        except (OSError, ValueError, KeyError):
            pass

    def _switch_to_typing_companion(self):
        if self._busy():
            return
        try:
            if hasattr(self.pet, 'switch_character') and self.pet.settings.get('character', 'builtin') != 'builtin':
                self.pet.switch_character('builtin')
            if hasattr(self.pet, 'apply_settings'):
                self.pet.apply_settings({'typing_companion': True, 'character_visible': True})
            if callable(self.on_removed):
                self.on_removed('builtin')
            self.status_label.setStyleSheet(f'QLabel{{color:{PRIMARY};font-size:11px;background:transparent;border:0;}}')
            self.status_label.setText('已恢复内置敲键盘白龙打字伴侣。')
        except (OSError, ValueError, KeyError) as error:
            self.status_label.setStyleSheet(f'QLabel{{color:{INK};font-size:11px;background:transparent;border:0;}}')
            self.status_label.setText(f'切换打字伴侣失败：{error}')

    def _remove_selected(self):
        entry = self._selected_entry()
        if entry is None or self._busy():
            return
        pet_id = str(entry.get('id') or '')
        name = str(entry.get('name') or pet_id)
        reply = QMessageBox.question(
            self,
            '删除角色素材',
            f'确定删除本地已下载的「{name}」动作包吗？\n删除后可随时在商店重新下载。',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        key = character_key_for_pet(pet_id)
        try:
            if getattr(self.pet, 'settings', {}).get('character') == key and hasattr(self.pet, 'switch_character'):
                self.pet.switch_character('builtin')
                if hasattr(self.pet, 'apply_settings'):
                    self.pet.apply_settings({'typing_companion': True, 'character_visible': True})
            removed = remove_pet_pack(pet_id, state_dir=self.state_dir)
            self._populate_catalog(self._catalog)
            if callable(self.on_removed):
                self.on_removed(key)
            self.status_label.setStyleSheet(f'QLabel{{color:{MUTED};font-size:11px;background:transparent;border:0;}}')
            self.status_label.setText(f'已删除「{name}」本地素材。' if removed else f'未找到「{name}」本地素材。')
        except (OSError, ValueError, KeyError) as error:
            self.status_label.setStyleSheet(f'QLabel{{color:{INK};font-size:11px;background:transparent;border:0;}}')
            self.status_label.setText(f'删除素材失败：{error}')

    def cancel_download(self):
        if self._download_job and self._download_job.isRunning():
            self._download_job.cancel.set()
            self.status_label.setText('正在取消下载，请稍候…')

    def _on_job_finished(self):
        self._update_selected_info()
        cat_running = bool(self._catalog_job and self._catalog_job.isRunning())
        dl_running = bool(self._download_job and self._download_job.isRunning())
        if not cat_running and not dl_running:
            self.idle.emit()

    def shutdown(self) -> bool:
        busy = False
        if self._download_job and self._download_job.isRunning():
            self._download_job.cancel.set()
            if not self._download_job.wait(200):
                busy = True
        if self._catalog_job and self._catalog_job.isRunning():
            if not self._catalog_job.wait(200):
                busy = True
        return not busy
