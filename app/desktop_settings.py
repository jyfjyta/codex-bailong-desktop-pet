"""Non-modal settings, live controls and character diagnostics."""
import copy
import threading
from PySide6.QtCore import Qt,QThread,Signal,QUrl
from PySide6.QtGui import QShortcut,QKeySequence,QDesktopServices
from PySide6.QtWidgets import (QApplication,QDialog,QVBoxLayout,QHBoxLayout,QGridLayout,QFormLayout,QTabWidget,QTabBar,QStackedWidget,QWidget,
    QCheckBox,QDoubleSpinBox,QPlainTextEdit,QPushButton,QComboBox,QLabel,QFileDialog,QMessageBox,QScrollArea,QLineEdit)
from desktop_core import DEFAULTS,VERSION
from desktop_services import autostart_enabled,set_autostart,import_character,validate_character,all_items
from pathlib import Path
from platform_paths import MACOS
SYSTEM='macOS' if MACOS else 'Windows'
from settings_draft import SettingsDraft
from connection_widgets import CapabilityPanel
from ui_theme import MUTED,PRIMARY,BORDER,PANEL,SURFACE,SELECTED,INK,ACCENT,editor_stylesheet
from typography import FONT_CSS
from settings_controls import SwitchRow,SlidingSegments
from choice_controls import ChoiceCombo as QComboBox
from number_controls import DecimalField as QDoubleSpinBox
from card_motion import AnimatedDisclosure

class SettingsTabs(QWidget):
    """QTabWidget-compatible tab container with a persistent bar directly beneath the tab strip."""
    currentChanged=Signal(int)
    def __init__(self,parent=None):
        super().__init__(parent)
        self._bar=QTabBar(self);self._bar.setExpanding(True);self._bar.setDrawBase(False)
        self._stack=QStackedWidget(self)
        self._header=None
        self._layout=QVBoxLayout(self);self._layout.setContentsMargins(0,0,0,0);self._layout.setSpacing(5)
        self._layout.addWidget(self._bar)
        self._layout.addWidget(self._stack,1)
        self._bar.currentChanged.connect(self._on_changed)
    def _on_changed(self,index):
        if 0<=index<self._stack.count():self._stack.setCurrentIndex(index)
        self.currentChanged.emit(index)
    def set_header_widget(self,widget):
        if self._header is not None:self._layout.removeWidget(self._header)
        self._header=widget
        if widget is not None:self._layout.insertWidget(1,widget)
    def setDocumentMode(self,enabled):self._bar.setDocumentMode(enabled)
    def tabBar(self):return self._bar
    def addTab(self,widget,label):
        self._stack.addWidget(widget);return self._bar.addTab(label)
    def count(self):return self._bar.count()
    def currentIndex(self):return self._bar.currentIndex()
    def setCurrentIndex(self,index):self._bar.setCurrentIndex(index)
    def tabText(self,index):return self._bar.tabText(index)
    def setTabText(self,index,text):self._bar.setTabText(index,text)
    def setTabToolTip(self,index,tip):self._bar.setTabToolTip(index,tip)
    def widget(self,index):return self._stack.widget(index)
    def currentWidget(self):return self._stack.currentWidget()

class ConnectionJob(QThread):
    report=Signal(object)
    def __init__(self,parent=None,provider='codex',bucket='gemini'):
        super().__init__(parent);self.cancel=threading.Event();self.provider=provider;self.bucket=bucket
    def run(self):
        try:
            if self.provider=='antigravity':
                from antigravity_adapter import check_antigravity_connection
                self.report.emit(check_antigravity_connection(bucket=self.bucket,cancel=self.cancel))
            else:
                from codex_connection import check_connection
                self.report.emit(check_connection(cancel=self.cancel))
        except Exception:self.report.emit(dict(summary='连接检查暂不可用，请稍后重试。'))

class AgyInstallJob(QThread):
    done=Signal(bool,object,str,object)
    def __init__(self,bucket='gemini',parent=None):
        super().__init__(parent);self.bucket=bucket
    def run(self):
        try:
            from antigravity_adapter import install_agy_cli,read_antigravity_quota
            ok,cli,msg=install_agy_cli()
            quota=None
            if ok and cli is not None:
                quota=read_antigravity_quota(bucket=self.bucket,live=True,max_cache_age=0.0)
            self.done.emit(ok,cli,msg,quota)
        except Exception as error:
            self.done.emit(False,None,f'安装过程发生异常：{error}',None)


class AgyBrowserLoginDialog(QDialog):
    """Friendly GUI dialog for Google OAuth login via background `agy` (no raw cmd/Terminal window)."""
    _sig_url=Signal(str)
    _sig_status=Signal(str)
    _sig_done=Signal(bool,str,object)
    completed=Signal(bool,str,object)

    def __init__(self,cli,parent=None):
        super().__init__(parent)
        self.cli=cli
        self._url=''
        self._finished=False
        self._session=None
        self.setWindowTitle('Antigravity 浏览器登录')
        self.setModal(False)
        self.resize(470,310)
        self.setStyleSheet(editor_stylesheet(FONT_CSS)+f'QPushButton{{border:0;border-radius:7px;padding:6px 12px;}}')
        root=QVBoxLayout(self);root.setContentsMargins(16,14,16,14);root.setSpacing(10)

        title=QLabel('使用浏览器一键登录 Google 账号')
        title.setStyleSheet(f'font-size:15px;font-weight:600;color:{INK};')
        root.addWidget(title)

        intro=QLabel('无需操作命令行窗口：点击后会自动在浏览器打开 Google 官方授权页面，完成登录即可自动同步剩余额度。')
        intro.setWordWrap(True);intro.setStyleSheet(f'font-size:12px;color:{MUTED};')
        root.addWidget(intro)

        self.status_label=QLabel('正在启动后台授权引导，请稍候…')
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet(f'background:{SURFACE};border:1px solid {BORDER};border-radius:8px;padding:8px 10px;font-size:12px;color:{INK};')
        root.addWidget(self.status_label)

        step1_row=QHBoxLayout();step1_row.setSpacing(8)
        self.open_browser_btn=QPushButton('在浏览器打开登录页')
        self.open_browser_btn.setProperty('role','primary')
        self.open_browser_btn.setEnabled(False)
        self.open_browser_btn.clicked.connect(self._open_url)
        step1_row.addWidget(self.open_browser_btn,1)
        self.copy_url_btn=QPushButton('复制登录链接')
        self.copy_url_btn.setEnabled(False)
        self.copy_url_btn.clicked.connect(self._copy_url)
        step1_row.addWidget(self.copy_url_btn)
        root.addLayout(step1_row)

        step2_hint=QLabel('如果浏览器授权后页面显示了一串授权码（未自动跳回），请粘贴到下方提交；若已自动完成登录，本窗口会自动关闭：')
        step2_hint.setWordWrap(True);step2_hint.setStyleSheet(f'font-size:11px;color:{MUTED};')
        root.addWidget(step2_hint)

        code_row=QHBoxLayout();code_row.setSpacing(8)
        self.code_input=QLineEdit()
        self.code_input.setPlaceholderText('可选：粘贴浏览器页面显示的授权码…')
        self.code_input.returnPressed.connect(self._submit_code)
        code_row.addWidget(self.code_input,1)
        self.submit_code_btn=QPushButton('提交授权码')
        self.submit_code_btn.clicked.connect(self._submit_code)
        code_row.addWidget(self.submit_code_btn)
        root.addLayout(code_row)

        footer=QHBoxLayout();footer.setSpacing(8)
        self.terminal_fallback_btn=QPushButton('高级：打开终端手动登录')
        self.terminal_fallback_btn.clicked.connect(self._open_terminal_fallback)
        footer.addWidget(self.terminal_fallback_btn)
        footer.addStretch(1)
        self.cancel_btn=QPushButton('取消')
        self.cancel_btn.clicked.connect(self.reject)
        footer.addWidget(self.cancel_btn)
        root.addLayout(footer)

        self._sig_url.connect(self._on_url)
        self._sig_status.connect(self._on_status)
        self._sig_done.connect(self._on_done)

    def start_login(self):
        from antigravity_adapter import AgyLoginSession
        self._session=AgyLoginSession(cli=self.cli)
        self._session.start(
            on_url=lambda u:self._sig_url.emit(str(u)),
            on_status=lambda m:self._sig_status.emit(str(m)),
            on_done=lambda ok,msg,snap:self._sig_done.emit(bool(ok),str(msg),snap),
        )

    def _on_url(self,url):
        self._url=url
        self.open_browser_btn.setEnabled(bool(url))
        self.copy_url_btn.setEnabled(bool(url))

    def _on_status(self,msg):
        if not self._finished:
            self.status_label.setText(msg)

    def _open_url(self):
        if self._url:
            QDesktopServices.openUrl(QUrl(self._url))
            self.status_label.setText('已再次在浏览器打开 Google 授权页，请完成登录授权…')

    def _copy_url(self):
        if self._url:
            QApplication.clipboard().setText(self._url)
            self.status_label.setText('已复制登录链接，可粘贴到任意浏览器中打开完成登录。')

    def _submit_code(self):
        code=self.code_input.text().strip()
        if not code:
            self.status_label.setText('请先粘贴浏览器页面显示的授权码。')
            return
        if self._session is not None and self._session.submit_code(code):
            self.submit_code_btn.setEnabled(False)
            self.status_label.setText('已提交授权码，正在验证登录并同步账户剩余额度…')
        else:
            self.status_label.setText('授权引导尚未就绪，请稍候再试或点击上方“在浏览器打开登录页”。')

    def _open_terminal_fallback(self):
        from antigravity_adapter import launch_agy_login_terminal
        self._stop_session()
        launched=launch_agy_login_terminal(self.cli)
        self.status_label.setText('已打开系统终端运行 agy，请在终端完成登录后点击“刷新剩余额度”。' if launched else '未能打开系统终端，请手动在终端运行 agy 完成登录。')

    def _on_done(self,ok,msg,snap):
        if self._finished:return
        self._finished=True
        self.status_label.setText(msg)
        self.completed.emit(ok,msg,snap)
        if ok:
            self.accept()
        else:
            self.submit_code_btn.setEnabled(True)

    def _stop_session(self):
        sess=self._session
        self._session=None
        if sess is not None:
            sess.stop()

    def reject(self):
        self._stop_session()
        super().reject()

    def closeEvent(self,event):
        self._stop_session()
        super().closeEvent(event)

class LibraryJob(QThread):
    result=Signal(object);failed=Signal(str)
    def __init__(self,source,destination=None,parent=None):super().__init__(parent);self.source=source;self.destination=destination
    def run(self):
        try:
            if self.destination:self.result.emit(import_character(self.source,self.destination))
            else:self.result.emit(validate_character(self.source))
        except Exception as error:self.failed.emit(str(error)[:250])

class ConverterJob(LibraryJob):
    def run(self):
        from optional_tools import save_ffmpeg
        try:save_ffmpeg(self.source);self.result.emit(str(self.source))
        except (OSError,ValueError) as error:self.failed.emit(str(error))

class PathsJob(QThread):
    result=Signal(object);failed=Signal(str)
    def __init__(self,values,parent=None):super().__init__(parent);self.values=values
    def run(self):
        from codex_connection import validate_paths
        try:
            if self.values.get('operation')=='list_wsl':
                from wsl_codex import distributions
                self.result.emit(distributions())
            else:self.result.emit(validate_paths(self.values))
        except (OSError,ValueError,RuntimeError) as error:self.failed.emit(str(error))

class SettingsDialog(QDialog):
    def __init__(self,pet,embedded=False,lazy=False):
        super().__init__(pet,Qt.WindowType.Widget if embedded else Qt.WindowType.Dialog);self.pet=pet;self.embedded=embedded;self.fields={};self.job=None;self.connection_job=None;self.ag_install_job=None;self._ag_installing=False;self._ag_login_dialog=None
        self.field_tabs={};self.field_titles={};self.factors={};self._writing_widgets=True;self.draft=None;self.path_job=None
        if embedded:self.setWindowFlags(Qt.WindowType.Widget)
        self.setWindowTitle('白龙桌宠设置');self.resize(590,680)
        self.setStyleSheet(editor_stylesheet(FONT_CSS)+
            f'QPushButton{{border:0;border-radius:7px;padding:6px 10px;}}'
            f'QTabWidget::pane{{border:0;background:{PANEL};}}QTabBar::tab{{background:{SELECTED};color:{MUTED};border:0;border-radius:6px;padding:7px 10px;margin:2px;}}'
            f'QTabBar::tab:selected{{background:{SURFACE};color:{INK};}}'
            f'QScrollBar:vertical{{background:{SELECTED};width:12px;margin:0;border:0;border-radius:6px;}}'
            f'QScrollBar::handle:vertical{{background:{ACCENT};border:2px solid {SELECTED};border-radius:6px;min-height:42px;}}'
            f'QScrollBar::handle:vertical:hover{{background:{PRIMARY};}}QScrollBar::handle:vertical:pressed{{background:{INK};}}'
            'QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;width:0;border:0;background:transparent;}'
            'QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:transparent;}'
            'QScrollBar:vertical:disabled,QScrollBar::handle:vertical:disabled{background:transparent;border-color:transparent;}')
        outer=QVBoxLayout(self);self.tabs=SettingsTabs(self);outer.addWidget(self.tabs,1)
        outer.setContentsMargins(10,8,10,8);outer.setSpacing(6);self.tabs.setDocumentMode(True);self.tabs.tabBar().setExpanding(True)
        self._page_forms={};self._built_pages=set();self._building_index=0;self.refresh_buttons={};self.ag_refresh_buttons={}
        for title in ['面板与显示', '人物与动作', '打字伴侣', 'AI 联动', '角色与素材', '闲聊与台词', '更新与维护']:self.tab(title)
        self.build_page(0)
        if not lazy:
            for index in range(1,7):self.build_page(index)
        self.draft_status=QLabel();self.draft_status.setWordWrap(True);outer.addWidget(self.draft_status)
        self.status=QLabel();self.status.setWordWrap(True);outer.addWidget(self.status)
        row=QHBoxLayout()
        self.defaults_button=QPushButton('本页恢复默认');self.defaults_button.clicked.connect(self.defaults);row.addWidget(self.defaults_button)
        self.discard_button=QPushButton('放弃修改');self.discard_button.clicked.connect(self.reload);row.addWidget(self.discard_button)
        self.apply_button=QPushButton('应用');self.apply_button.clicked.connect(self.apply);row.addWidget(self.apply_button)
        button=QPushButton('返回' if embedded else '关闭');button.clicked.connect(self.dismiss);row.addWidget(button)
        for control in self.findChildren(QPushButton):control.setAutoDefault(False)
        self.apply_button.setProperty('role','primary');self.apply_button.setAutoDefault(True);self.apply_button.setDefault(True)
        self.save_shortcut=QShortcut(QKeySequence('Ctrl+S'),self);self.save_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut);self.save_shortcut.activated.connect(self.apply)
        self.tabs.tabBar().setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        outer.addLayout(row);self.tabs.currentChanged.connect(self.activate_page);self.reload()
        if hasattr(pet,'settingsChanged'):pet.settingsChanged.connect(self.sync_from_pet)
        pet.bubble.dataBusyChanged.connect(self.update_refresh_state)
        for key in self.refresh_buttons:self.update_refresh_state(key,getattr(pet.bubble,key+'_busy'))
    def build_page(self,index):
        if index in self._built_pages:return
        self._built_pages.add(index);self._building_index=index;self._writing_widgets=True
        getattr(self,'build_page_'+str(index))()
        if self.draft:self.fill(self.draft.values);self.refresh_library();self.update_draft_state()
        for button in self.findChildren(QPushButton):button.setAutoDefault(False)
        self._writing_widgets=False
    def activate_page(self,index):
        self.build_page(index);self.update_draft_state()
    def build_page_0(self):
        pet=self.pet
        appearance=self.tab('面板与显示')
        self.section(appearance,'显示内容',None)
        self.check(appearance,'panel_detached','面板与人物分别移动')
        for key,title in [('character_visible','显示人物'),('on_top','始终置顶'),('video_fullscreen_yield','全屏应用时让位' if MACOS else '全屏视频时让位'),('mouse_through','鼠标穿透（可从托盘恢复）'),('bubble','显示面板'),('quota_visible','显示额度和重置时间')]:
            self.check(appearance,key,title)
            if key=='video_fullscreen_yield':
                note=QLabel('完成提醒确认后，视频仍全屏则继续让位；退出全屏恢复当前置顶设置。')
                note.setWordWrap(True);note.setStyleSheet(f'font-size:11px;color:{MUTED};');appearance.addRow(note)
        self.section(appearance,'卡片与快捷入口','自动模式闲置后收为胶囊；手动选择胶囊或极简后不会因新状态自动展开。')
        self.mode=SlidingSegments([('自动','auto'),('胶囊','mini'),('极简','minimal')])
        appearance.addRow('卡片显示模式',self.mode);self.fields['bubble_mode']=self.mode;self.field_tabs['bubble_mode']=0;self.field_titles['bubble_mode']='卡片显示模式'
        self.mode.currentIndexChanged.connect(lambda:self.edited('bubble_mode'))
        from quick_actions import ACTIONS
        self.shortcut=QComboBox()
        for key,title,icon in ACTIONS:self.shortcut.addItem(title,key)
        appearance.addRow('胶囊左侧快捷功能',self.shortcut);self.fields['capsule_action']=self.shortcut;self.field_tabs['capsule_action']=0;self.field_titles['capsule_action']='胶囊快捷功能'
        self.shortcut.currentIndexChanged.connect(lambda:self.edited('capsule_action'))
        self.website=QLineEdit();self.website.setPlaceholderText('https://…');self.website.setAccessibleName('自定义网页地址');self.website.setMaxLength(2048)
        appearance.addRow('自定义网页地址',self.website);self.fields['capsule_website']=self.website;self.field_tabs['capsule_website']=0;self.field_titles['capsule_website']='自定义网页地址'
        self.website.textChanged.connect(lambda:self.edited('capsule_website'))
        note=QLabel('仅卡片时可拖动空白处或极简圆；点击极简圆回到正常卡片，右键可切换显示模式。人物隐藏后暂停动画，Codex 联动继续。');note.setWordWrap(True);appearance.addRow(note)

    def build_page_1(self):
        pet=self.pet
        behavior=self.tab('人物与动作')
        self.section(behavior,'位置与移动',None)
        self.number(behavior,'scale','角色大小（倍）',.4,2.5,.1)
        self.check(behavior,'no_move','锁定人物位置（禁止拖动和自主走动）')
        self.check(behavior,'wandering','允许自主走动（不影响手动拖动）')
        self.check(behavior,'wander_horizontal_only','自主走动仅水平')
        self.number(behavior,'move_range','自主走动范围',.1,1,.1,factor=100,suffix='%')
        self.check(behavior,'drag_physics','松手后惯性滑行与反弹')
        self.section(behavior,'动作与声音','自动动作静音；只在你主动点击或手动播放时使用音效。')
        self.check(behavior,'random_actions','自动随机动作')
        self.check(behavior,'sound','主动点击人物或手动动作时播放音效')
        self.advanced_button=QPushButton('展开高级动作参数');self.advanced_button.setCheckable(True);behavior.addRow(self.advanced_button)
        advanced=QWidget();advanced_form=QFormLayout(advanced);advanced_form.setContentsMargins(0,0,0,0)
        for key,title,lo,hi,step in [('playback_speed','播放速度（倍）',.25,3,.25),('action_gap','动作结束后等待（秒）',0,60,1),('random_interval','自主动作间隔（秒）',3,600,1),('move_speed','自主走动基础速度（像素/秒）',10,300,5)]:self.number(advanced_form,key,title,lo,hi,step)
        self.advanced_card=AnimatedDisclosure(advanced);behavior.addRow(self.advanced_card)
        self.advanced_button.toggled.connect(self.advanced_card.set_expanded)
        self.advanced_button.toggled.connect(lambda checked:self.advanced_button.setText('收起高级动作参数' if checked else '展开高级动作参数'))

    def build_page_2(self):
        pet=self.pet
        typing=self.tab('打字伴侣')
        self.section(typing,'打字伴侣开关','勾选启用 Q 版敲键盘形态及按键气泡、隐私防窥、自动代打等交互。')
        self.check(typing,'typing_companion','启用打字伴侣（Q 版敲键盘形态）')
        self.check(typing,'tc_key_bubbles','敲击键盘弹出按键气泡')
        self.check(typing,'tc_privacy_guard','输入密码时自动捂眼防窥')
        self.check(typing,'tc_codex_autotype','AI 工作中自动代打键盘')
        self.check(typing,'tc_mouse_mirror','鼠标移动镜像（面向自己反向跟随）')
        self.check(typing,'tc_edge_snap_lr','边缘吸附：左右屏幕边缘磁吸偷看')
        self.check(typing,'tc_edge_snap_tb','边缘吸附：上下屏幕边缘磁吸偷看')
        perm_btn=QPushButton('修复/重连键盘输入监控权限…')
        perm_btn.clicked.connect(lambda:pet.ensure_typing_companion().reconnect_permissions())
        typing.addRow(perm_btn)

        self.section(typing,'打字形象（内置双角色 · 支持自制导入）','切换内置「白龙娘 / 星空猫娘」，或直接导入单张立绘图（自动抠图对齐）/ 多表情形象文件夹；支持复制 V6 风格 AI 提示词。')
        self.tc_skin_combo=QComboBox();self.tc_skin_combo.setObjectName('tc_skin_combo');self.tc_skin_combo.setAccessibleName('打字形象')
        typing.addRow('当前打字形象',self.tc_skin_combo)
        self.fields['tc_skin']=self.tc_skin_combo;self.field_tabs['tc_skin']=2;self.field_titles['tc_skin']='打字形象'
        self.tc_skin_combo.currentIndexChanged.connect(lambda:self._on_tc_skin_changed())

        skin_btn_box=QWidget();skin_btn_col=QVBoxLayout(skin_btn_box);skin_btn_col.setContentsMargins(0,0,0,0);skin_btn_col.setSpacing(6)
        row1=QWidget();hb1=QHBoxLayout(row1);hb1.setContentsMargins(0,0,0,0);hb1.setSpacing(6)
        for btn_name,title,slot in [('import_tc_skin_image','导入单图角色…',self.import_typing_skin_image),('import_tc_skin','导入形象文件夹…',self.import_typing_skin)]:
            btn=QPushButton(title);btn.setObjectName(btn_name);btn.clicked.connect(slot);hb1.addWidget(btn)
        row2=QWidget();hb2=QHBoxLayout(row2);hb2.setContentsMargins(0,0,0,0);hb2.setSpacing(6)
        for btn_name,title,slot in [('copy_tc_prompt','复制 AI 生图提示词',self.copy_typing_prompt),('open_tc_skins_dir','打开形象目录',self.open_typing_skins_folder),('remove_tc_skin','删除所选形象',self.remove_typing_skin)]:
            btn=QPushButton(title);btn.setObjectName(btn_name);btn.clicked.connect(slot);hb2.addWidget(btn)
            if btn_name=='remove_tc_skin':self.remove_tc_skin_btn=btn
        skin_btn_col.addWidget(row1);skin_btn_col.addWidget(row2)
        typing.addRow(skin_btn_box)
        skin_note=QLabel('提示：导入单张白底/透明底胸像（PNG/JPG/WebP）会自动抠图并对齐键盘；多表情目录支持 idle/happy/wink/angry 等短文件名、bongo_body_*.png 或 Antigravity-Star-Suite。')
        skin_note.setWordWrap(True);skin_note.setStyleSheet(f'font-size:11px;color:{MUTED};');typing.addRow(skin_note)

        self.section(typing,'触发条件与表情自定义','为点击、摸头、连打停顿、拖拽晃动或 AI 任务事件指定触发的表情；修改后点击“应用”生效。')
        from typing_companion.skins import TRIGGER_SPECS,CLICK_EXPRESSION_CHOICES,EXPRESSION_CHOICES
        self.tc_trigger_combos={}
        for key,title,_,allow_random in TRIGGER_SPECS:
            combo=QComboBox();combo.setObjectName('tc_trigger_'+key);combo.setAccessibleName(title)
            for code,label in (CLICK_EXPRESSION_CHOICES if allow_random else EXPRESSION_CHOICES):
                combo.addItem(label,code)
            combo.currentIndexChanged.connect(lambda *args,trig_key=key:self._on_tc_trigger_edited(trig_key))
            self.tc_trigger_combos[key]=combo;typing.addRow(title,combo)
        self.field_tabs['tc_trigger_expressions']=2;self.field_titles['tc_trigger_expressions']='触发条件表情'
        self.field_tabs['tc_trigger_overrides']=2;self.field_titles['tc_trigger_overrides']='自定义触发覆盖'
        preview_row=QWidget();preview_grid=QGridLayout(preview_row);preview_grid.setContentsMargins(0,0,0,0);preview_grid.setSpacing(4)
        for idx,(label,code) in enumerate([('开心','happy'),('眨眼','wink'),('生气','angry'),('委屈','flustered'),('偷笑','smug'),('星星眼','starry'),('打盹','sleepy'),('恢复自动','auto')]):
            btn=QPushButton(label);btn.setObjectName('tc_preview_'+code);btn.clicked.connect(lambda checked=False,c=code:self.preview_typing_expression(c));preview_grid.addWidget(btn,idx//4,idx%4)
        typing.addRow('即时预览表情',preview_row)
        self.refresh_typing_skins()

    def build_page_3(self):
        pet=self.pet
        connection=self.tab('AI 联动')

        provider_card=QWidget();provider_card.setObjectName('linkage_provider_bar')
        provider_card.setStyleSheet(f'QWidget#linkage_provider_bar{{background:{SURFACE};border:1px solid {BORDER};border-radius:8px;}}')
        pb_row=QHBoxLayout(provider_card);pb_row.setContentsMargins(10,6,8,6);pb_row.setSpacing(8)
        pb_title=QLabel('联动平台');pb_title.setStyleSheet(f'font-size:12px;font-weight:500;color:{PRIMARY};background:transparent;')
        pb_row.addWidget(pb_title)
        self.provider_switch=SlidingSegments([('Codex','codex'),('Antigravity','antigravity')],compact=True)
        self.provider_switch.setObjectName('linkage_provider_switch')
        self.provider_switch.setAccessibleName('切换联动平台：Codex 或 Antigravity')
        self.provider_switch.currentIndexChanged.connect(self._on_provider_switched)
        pb_row.addWidget(self.provider_switch,1)
        self.provider_hint=QLabel();self.provider_hint.setStyleSheet(f'font-size:11px;color:{MUTED};background:transparent;')
        pb_row.addWidget(self.provider_hint)
        connection.addRow(provider_card)

        self.ag_section_widget=QWidget();ag_form=QFormLayout(self.ag_section_widget)
        ag_form.setContentsMargins(0,0,0,0);ag_form.setVerticalSpacing(5);ag_form.setHorizontalSpacing(12)
        self.section(ag_form,'Antigravity 桌面端联动','通过官方本机日志、Hooks 与官方 agy CLI 只读联动：状态、Token 与账户剩余% 均与桌面端同步，不发对话不扣额度。')
        self.ag_bucket_switch=SlidingSegments([('Gemini 模型','gemini'),('Claude 与 GPT','3p')],compact=True)
        self.ag_bucket_switch.setObjectName('ag_quota_bucket_switch')
        self.ag_bucket_switch.setAccessibleName('选择卡片优先显示的 Antigravity 额度模型组')
        self.ag_bucket_switch.currentIndexChanged.connect(self._on_ag_bucket_switched)
        ag_form.addRow('卡片显示模型组',self.ag_bucket_switch)
        ag_quota_note=QLabel('提示：桌面端与官方 agy CLI 共用同一账号配额；展开详情可同时查看 Gemini 与 Claude/GPT 全部 4 项限额及重置倒计时。')
        ag_quota_note.setWordWrap(True);ag_quota_note.setStyleSheet(f'font-size:11px;color:{MUTED};');ag_form.addRow(ag_quota_note)
        ag_btn_row=QWidget();ag_btns=QHBoxLayout(ag_btn_row);ag_btns.setContentsMargins(0,0,0,0)
        self.ag_connection_button=QPushButton('检测 Antigravity 连接与额度');self.ag_connection_button.setProperty('role','primary');self.ag_connection_button.clicked.connect(self.check_ag_connection);ag_btns.addWidget(self.ag_connection_button,1)
        self.ag_open_button=QPushButton('打开 Antigravity');self.ag_open_button.clicked.connect(pet.open_assistant);ag_btns.addWidget(self.ag_open_button)
        ag_form.addRow(ag_btn_row)
        self.ag_health_panel=CapabilityPanel();ag_form.addRow(self.ag_health_panel)
        self.ag_health_panel.cardClicked.connect(self._on_ag_health_card_clicked)
        self._sync_ag_health_panel(pet.connection_health.snapshot())
        pet.connectionHealthChanged.connect(self._sync_ag_health_panel)
        ag_ref_row=QWidget();ag_refs=QHBoxLayout(ag_ref_row);ag_refs.setContentsMargins(0,0,0,0);self.ag_refresh_buttons={}
        for key,title,slot in [('quota','刷新剩余额度',lambda:pet.refresh_quota(force=True)),('token','刷新本机 Token',pet.refresh_tokens)]:
            button=QPushButton(title);button.clicked.connect(slot);ag_refs.addWidget(button);self.ag_refresh_buttons[key]=(button,title)
        ag_form.addRow(ag_ref_row)
        self.section(ag_form,'官方 Hooks 实时推送（可选）','在 ~/.gemini/config/hooks.json 中安全合并白龙只读通知脚本，不会改动你的其他 Hooks；不启用也可自动轮询本机对话日志。')
        self.ag_hooks_status=QLabel();self.ag_hooks_status.setWordWrap(True);self.ag_hooks_status.setStyleSheet(f'font-size:11px;color:{MUTED};');ag_form.addRow(self.ag_hooks_status)
        self.ag_hooks_button=QPushButton();self.ag_hooks_button.clicked.connect(self.toggle_ag_hooks);ag_form.addRow(self.ag_hooks_button)
        self.ag_connection_text=QPlainTextEdit();self.ag_connection_text.setReadOnly(True);self.ag_connection_text.setMaximumHeight(120);self.ag_connection_text.setAccessibleName('Antigravity 连接检测报告')
        self.ag_connection_text.setPlainText('点击“检测 Antigravity 连接”查看桌面端、本地日志、Hooks 与 Token 统计状态；全程只读不消耗额度。');ag_form.addRow(self.ag_connection_text)
        connection.addRow(self.ag_section_widget)

        self.section(connection,'启动与退出',SYSTEM+' 登录启动与应用联动相互独立；按需开启。'+('首次开启时 macOS 会提示新增后台项目，可在“登录项与扩展”中管理。' if MACOS else ''))
        self.startup=SwitchRow('登录 '+SYSTEM+' 时启动');connection.addRow(self.startup)
        self.field_tabs['startup']=self._building_index;self.field_titles['startup']='开机启动'
        self.startup.toggled.connect(lambda:self.edited('startup'))
        self.codex_lifecycle_widget=QWidget();lifecycle_form=QFormLayout(self.codex_lifecycle_widget)
        lifecycle_form.setContentsMargins(0,0,0,0);lifecycle_form.setVerticalSpacing(5);lifecycle_form.setHorizontalSpacing(12)
        self.codex_startup=SwitchRow('随 Codex 桌面端启动' if MACOS else '随 Windows Codex 桌面端启动');lifecycle_form.addRow(self.codex_startup)
        self.field_tabs['codex_startup']=self._building_index;self.field_titles['codex_startup']='随 Codex 启动'
        self.codex_startup.toggled.connect(lambda:self.edited('codex_startup'))
        note=QLabel(('登录时运行轻量监听；识别 Codex 桌面端。' if MACOS else '登录时运行轻量监听；识别 Codex 桌面端，不依赖 Codex++。')+'手动退出桌宠后，本次 Codex 使用期间不再拉起。可另行开启关闭联动。');note.setWordWrap(True);note.setStyleSheet(f'font-size:11px;color:{MUTED};');lifecycle_form.addRow(note)
        self.check(lifecycle_form,'codex_exit','Codex 桌面端关闭后退出桌宠（确认退出后约6秒）')
        connection.addRow(self.codex_lifecycle_widget)
        self.section(connection,'状态与人物响应','面板持续更新，人物在安全边界切换；不会逐条打断动作。')
        self.check(connection,'commentary','显示 Codex 工作过程与回复摘要')
        self.check(connection,'status_actions','人物响应 Codex 状态')
        self.number(connection,'status_action_interval','单次状态动作最小间隔（秒）',8,120,1)
        note=QLabel('思考/阅读和处理任务在状态稳定1.5秒后进入，保持中段循环，状态改变后自然收尾。其他动作完整播放并按间隔检查。完成消息立即提醒，庆祝等待安全边界。');note.setWordWrap(True);note.setStyleSheet('font-size:11px;color:#706879;');connection.addRow(note)

        self.codex_section_widget=QWidget();codex_form=QFormLayout(self.codex_section_widget)
        codex_form.setContentsMargins(0,0,0,0);codex_form.setVerticalSpacing(5);codex_form.setHorizontalSpacing(12)
        self.section(codex_form,'Codex 连接健康','各项独立检测；失败不会当作已读、零额度或零用量。')
        self.connection_button=QPushButton('检测连接与额度');self.connection_button.setProperty('role','primary');self.connection_button.clicked.connect(self.check_connection);codex_form.addRow(self.connection_button)
        self.health_panel=CapabilityPanel();self.health_panel.set_snapshot(pet.connection_health.snapshot());codex_form.addRow(self.health_panel)
        pet.connectionHealthChanged.connect(self.health_panel.set_snapshot)
        row=QWidget();buttons=QHBoxLayout(row);buttons.setContentsMargins(0,0,0,0);self.refresh_buttons={}
        for key,title,slot in [('quota','刷新额度',pet.refresh_quota),('reset','刷新重置消息',pet.refresh_reset_feed),('token','刷新 Token',pet.refresh_tokens)]:
            button=QPushButton(title);button.clicked.connect(slot);buttons.addWidget(button);self.refresh_buttons[key]=(button,title)
        codex_form.addRow(row)
        self.path_toggle=QPushButton('连接路径与检测报告');self.path_toggle.setCheckable(True);codex_form.addRow(self.path_toggle)
        path_body=QWidget();paths=QFormLayout(path_body);paths.setContentsMargins(0,4,0,4)
        from codex_connection import saved_paths,data_home
        saved=saved_paths();self.path_fields={};self.native_path_rows=[];self.path_form=paths
        self.path_source=SlidingSegments([('Windows','windows'),('WSL','wsl')]);self.path_source.setCurrentIndex(self.path_source.findData(saved.get('source') or 'windows'),False);paths.addRow('连接来源',self.path_source)
        if MACOS:paths.setRowVisible(self.path_source,False) # WSL is a Windows source
        for key,title in [('home','Codex 数据目录'),('cli','Codex CLI 程序')]:
            row=QWidget();layout=QHBoxLayout(row);layout.setContentsMargins(0,0,0,0)
            field=QLineEdit(saved.get(key,''));field.setPlaceholderText('留空自动识别');field.setAccessibleName(title);self.path_fields[key]=field;layout.addWidget(field,1)
            browse=QPushButton('选择…');browse.clicked.connect(lambda checked=False,k=key:self.choose_path(k));layout.addWidget(browse);paths.addRow(title,row)
            self.native_path_rows.append(row)
        self.wsl_body=QWidget();wsl_form=QFormLayout(self.wsl_body);wsl_form.setContentsMargins(0,0,0,0)
        distro_row=QWidget();distro_layout=QHBoxLayout(distro_row);distro_layout.setContentsMargins(0,0,0,0)
        self.wsl_distro=QComboBox();self.wsl_distro.setAccessibleName('WSL 发行版')
        self.wsl_distro.addItem(saved.get('wsl_distro') or '请刷新发行版',saved.get('wsl_distro',''));distro_layout.addWidget(self.wsl_distro,1)
        self.wsl_refresh=QPushButton('刷新发行版');self.wsl_refresh.clicked.connect(self.refresh_wsl_sources);distro_layout.addWidget(self.wsl_refresh);wsl_form.addRow('发行版',distro_row)
        self.wsl_fields={};self._wsl_path=saved.get('wsl_path','')
        for key,title,hint in [('wsl_user','Linux 用户','留空使用默认用户'),('wsl_home','Linux 数据目录','留空识别 CODEX_HOME'),('wsl_cli','Linux CLI 路径','留空自动识别 codex')]:
            field=QLineEdit(saved.get(key,''));field.setPlaceholderText(hint);field.setAccessibleName(title);self.wsl_fields[key]=field;wsl_form.addRow(title,field)
        paths.addRow(self.wsl_body)
        self.active_path=QLabel('当前生效目录：'+str(data_home()));self.active_path.setWordWrap(True);self.active_path.setStyleSheet(f'font-size:11px;color:{MUTED};');paths.addRow(self.active_path)
        note=QLabel('保存后重启桌宠生效；环境变量优先。只修改本桌宠的路径，不更改 Codex 或登录凭据。' if MACOS else '保存后重启桌宠生效。WSL 验证会启动所选发行版；使用 Linux 登录，Windows 数据独立保留。');note.setWordWrap(True);note.setStyleSheet(f'font-size:11px;color:{MUTED};');paths.addRow(note)
        row=QWidget();layout=QHBoxLayout(row);layout.setContentsMargins(0,0,0,0)
        self.save_paths_button=QPushButton('验证并保存路径');self.save_paths_button.clicked.connect(self.validate_paths);layout.addWidget(self.save_paths_button)
        reset=QPushButton('改为自动识别');reset.clicked.connect(self.clear_paths);layout.addWidget(reset);paths.addRow(row)
        self.path_status=QLabel();self.path_status.setWordWrap(True);paths.addRow(self.path_status)
        self.connection_text=QPlainTextEdit();self.connection_text.setReadOnly(True);self.connection_text.setMaximumHeight(140);self.connection_text.setAccessibleName('最近一次连接检测报告')
        self.connection_text.setPlainText('点击“检测连接与额度”生成只读报告；不会发送对话或消耗 Token。');paths.addRow(self.connection_text)
        self.paths_card=AnimatedDisclosure(path_body);codex_form.addRow(self.paths_card);self.path_toggle.toggled.connect(self.paths_card.set_expanded)
        self.path_source.currentIndexChanged.connect(self.path_source_changed);self.path_source_changed()
        connection.addRow(self.codex_section_widget)
        self._refresh_ag_hooks_ui()
        self._update_provider_ui(self.pet.settings.get('linkage_provider','codex'))

    def build_page_4(self):
        pet=self.pet
        library=self.tab('角色与素材')
        self.section(library,'在线角色商店','按需下载经典白龙动画包或扩展模型娘动作包；下载与切换立即生效，不属于设置草稿。')
        from pet_store_ui import PetStorePanel
        self.pet_store_panel=PetStorePanel(pet,on_installed=self._on_store_installed,on_switch=self._switch_character_key,on_removed=self._on_store_removed,parent=self)
        library.addRow(self.pet_store_panel)
        if self.pet_store_panel.material_panel is not None:
            self.material_panel=self.pet_store_panel.material_panel
        self.section(library,'角色资源','切换、导入和预览立即执行；预览始终静音。')
        self.characters=QComboBox();library.addRow('当前角色',self.characters)
        button=QPushButton('切换到所选角色');button.clicked.connect(self.switch_character);library.addRow(button)
        button=QPushButton('导入角色文件夹（WebP / GIF / WebM）');button.clicked.connect(self.import_pack);library.addRow(button)
        tool=QPushButton('WebM 转换工具…');tool.clicked.connect(self.select_converter);library.addRow(tool)
        self.actions=QComboBox();library.addRow('动作分类与预览',self.actions)
        button=QPushButton('静音预览所选动作');button.clicked.connect(self.preview);library.addRow(button)
        button=QPushButton('检查所有素材');button.clicked.connect(self.validate);library.addRow(button)
        self.library_status=QLabel();self.library_status.setWordWrap(True);library.addRow(self.library_status)

    def build_page_5(self):
        pet=self.pet
        chat=self.tab('闲聊与台词')
        self.section(chat,'白龙聊天服务','与 Codex 的只读联动独立；仅主动发送时调用。')
        button=QPushButton('配置白龙聊天服务…');button.clicked.connect(pet.open_chat_service);chat.addRow(button)
        self.section(chat,'自动台词','自动台词与主动闲聊相互独立；台词始终无声。')
        self.check(chat,'self_talk','启用自动台词')
        self.check(chat,'talk_quiet','Codex 工作时不自言自语')
        self.number(chat,'talk_min','台词最短间隔（秒）',5,3600,5);self.number(chat,'talk_max','台词最长间隔（秒）',5,7200,5)
        self.lines=QPlainTextEdit();self.lines.setMaximumHeight(100);self.lines.setPlaceholderText('每行一句，自动台词不会播放声音');chat.addRow('自定义台词',self.lines)
        self.field_tabs['talk_lines']=self._building_index;self.field_titles['talk_lines']='自定义台词';self.lines.textChanged.connect(lambda:self.edited('talk_lines'))

    def build_page_6(self):
        pet=self.pet
        maintenance=self.tab('更新与维护')
        self.section(maintenance,'软件更新','检查 GitHub 公开稳定版；'+('下载后打开 DMG 安装镜像由你拖入“应用程序”覆盖（保留设置与数据）。' if MACOS else '下载和安装由你主动发起。'))
        self.check(maintenance,'update_checks','自动检查更新（不自动下载）')
        if hasattr(pet,'updates'):
            from update_widgets import UpdatePanel
            self.update_panel=UpdatePanel(pet.updates);maintenance.addRow(self.update_panel)
        self.section(maintenance,'诊断与数据','维护操作立即执行；不属于设置草稿。')
        for title,slot in [('打开配置与聊天记录目录',pet.open_data),('导出诊断报告（不含对话和密钥）',pet.export_diagnostics),('备份设置（不含密钥与对话）',pet.backup_settings),('恢复设置备份',pet.restore_settings)]+([] if MACOS else [('清理历史版本与备份（先预览）',pet.cleanup_installations)]):
            button=QPushButton(title);button.clicked.connect(slot);maintenance.addRow(button)
        maintenance.addRow(QLabel('程序版本 '+VERSION))

    def section(self,form,title,note):
        name=QLabel(title);name.setStyleSheet(f'font-size:13px;font-weight:500;color:{PRIMARY};background:transparent;padding:2px;margin-top:10px;');form.addRow(name)
        if note:
            label=QLabel(note);label.setWordWrap(True);label.setStyleSheet(f'font-size:11px;color:{MUTED};margin-bottom:3px;');form.addRow(label)
    def choose_path(self,key):
        if key=='home':value=QFileDialog.getExistingDirectory(self,'选择 Codex 数据目录',self.path_fields[key].text())
        elif MACOS:
            # The CLI ships inside ChatGPT.app; open there so the bundle need not be browsed into.
            start=self.path_fields[key].text() or next((p for p in ('/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin',) if Path(p).is_dir()),'')
            value,_=QFileDialog.getOpenFileName(self,'选择 Codex CLI（不是桌面主程序）',start,'所有文件 (*)')
        else:value,_=QFileDialog.getOpenFileName(self,'选择 Codex CLI（不是桌面主程序）',self.path_fields[key].text(),'程序 (*.exe);;所有文件 (*)')
        if value:self.path_fields[key].setText(value)
    def path_source_changed(self,*args):
        wsl=self.path_source.currentData()=='wsl'
        if 'codex_exit' in self.fields:self.fields['codex_exit'].setEnabled(not wsl)
        for row in self.native_path_rows:self.path_form.setRowVisible(row,not wsl)
        self.wsl_body.setVisible(wsl)
        if self.paths_card.expanded:self.paths_card.refresh_content()
    def path_values(self):
        values={key:field.text().strip().strip('"') for key,field in {**self.path_fields,**self.wsl_fields}.items()}
        return dict(values,source=self.path_source.currentData(),wsl_distro=self.wsl_distro.currentData() or '',wsl_path=self._wsl_path)
    def clear_paths(self):
        fields=self.wsl_fields if self.path_source.currentData()=='wsl' else self.path_fields
        for field in fields.values():field.clear()
    def refresh_wsl_sources(self):
        if self.path_job and self.path_job.isRunning():return
        self.wsl_refresh.setEnabled(False);self.save_paths_button.setEnabled(False);self.path_status.setText('正在查找已安装的 WSL 发行版…')
        self.path_job=PathsJob(dict(operation='list_wsl'),self);self.path_job.result.connect(self.wsl_sources_done);self.path_job.failed.connect(self.path_status.setText)
        self.path_job.finished.connect(lambda:[self.wsl_refresh.setEnabled(True),self.save_paths_button.setEnabled(True)]);self.path_job.start()
    def wsl_sources_done(self,names):
        selected=self.wsl_distro.currentData();self.wsl_distro.clear()
        for name in names:self.wsl_distro.addItem(name,name)
        if selected in names:self.wsl_distro.setCurrentIndex(self.wsl_distro.findData(selected))
        if not names:self.wsl_distro.addItem('未找到发行版','')
        self.path_status.setText('请选择发行版，再验证并保存。' if names else '尚未安装 WSL 发行版。')
    def validate_paths(self):
        if self.path_job and self.path_job.isRunning():return
        values=self.path_values()
        self.save_paths_button.setEnabled(False);self.path_status.setText('正在验证路径与 CLI 版本…')
        self.path_job=PathsJob(values,self);self.path_job.result.connect(self.paths_done);self.path_job.failed.connect(self.path_status.setText)
        self.path_job.finished.connect(lambda:self.save_paths_button.setEnabled(True));self.path_job.start()
    def paths_done(self,values):
        if self.path_values()!=self.path_job.values:
            self.path_status.setText('验证期间输入已改变，请重新验证；未保存。');return
        from desktop import STATE_DIR
        from codex_connection import save_paths
        try:save_paths(values,STATE_DIR/'connection-paths.json')
        except OSError:self.path_status.setText('路径保存失败，输入仍保留。');return
        for key,field in {**self.path_fields,**self.wsl_fields}.items():field.setText(values.get(key,''))
        self._wsl_path=values.get('wsl_path','')
        self.path_status.setText('已验证并保存，重启桌宠后生效；当前监测继续使用原路径。')
    def update_refresh_state(self,key,busy):
        for mapping in (self.refresh_buttons,getattr(self,'ag_refresh_buttons',{})):
            if key in mapping:
                button,title=mapping[key];button.setEnabled(not busy);button.setText('查询中…' if busy else title)
    def tab(self,title):
        if title in self._page_forms:return self._page_forms[title]
        widget=QWidget();form=QFormLayout(widget);form.setVerticalSpacing(5);form.setHorizontalSpacing(12);form.setContentsMargins(9,3,9,10)
        if self.embedded:
            widget.setObjectName('settings_category');widget.setStyleSheet('QWidget#settings_category{background:#f5f2f7;}')
            form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
            area=QScrollArea();area.setWidgetResizable(True)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            # Reserve the gutter so opening a disclosure cannot rewrap its body.
            area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn);area.setWidget(widget)
            bar=area.verticalScrollBar();bar.setSingleStep(32)
            bar.rangeChanged.connect(lambda low,high,b=bar:b.setEnabled(high>low))
            index=self.tabs.addTab(area,{'面板与显示':'面板','人物与动作':'人物','打字伴侣':'打字','AI 联动':'Codex','角色与素材':'素材','闲聊与台词':'闲聊','更新与维护':'维护'}.get(title,title))
            self.tabs.setTabToolTip(index,title)
        else:self.tabs.addTab(widget,title)
        self._page_forms[title]=form
        return form
    def dismiss(self):
        if self.embedded:self.pet.bubble.return_to_status()
        else:self.hide()
    def keyPressEvent(self,event):
        if self.embedded and event.key()==Qt.Key.Key_Escape:self.dismiss();event.accept();return
        super().keyPressEvent(event)
    def check(self,form,key,title):
        widget=SwitchRow(title);self.fields[key]=widget;form.addRow(widget);self.field_tabs[key]=self._building_index;self.field_titles[key]=title
        widget.toggled.connect(lambda:self.edited(key))
    def number(self,form,key,title,lo,hi,step,factor=1,suffix=''):
        widget=QDoubleSpinBox();widget.setRange(lo*factor,hi*factor);widget.setSingleStep(step*factor);widget.setDecimals(0 if step*factor>=1 else 2);widget.setSuffix(suffix)
        self.fields[key]=widget;self.factors[key]=factor;self.field_tabs[key]=self._building_index;self.field_titles[key]=title;form.addRow(title,widget)
        widget.valueChanged.connect(lambda:self.edited(key))
    def fill(self,settings):
        self._writing_widgets=True
        if hasattr(self,'tc_skin_combo'):
            self.refresh_typing_skins(settings.get('tc_skin',DEFAULTS['tc_skin']))
        for key,widget in self.fields.items():
            if isinstance(widget,QCheckBox):widget.setChecked(settings.get(key,DEFAULTS[key]))
            elif isinstance(widget,(QComboBox,SlidingSegments)):
                idx=widget.findData(settings.get(key,DEFAULTS[key]))
                widget.setCurrentIndex(idx if idx>=0 else 0)
            elif isinstance(widget,QLineEdit):widget.setText(settings.get(key,DEFAULTS[key]))
            else:widget.setValue(settings.get(key,DEFAULTS[key])*self.factors.get(key,1))
        if hasattr(self,'tc_trigger_combos'):
            self._sync_tc_trigger_combos(settings.get('tc_skin',DEFAULTS['tc_skin']),settings.get('tc_trigger_overrides'))
        if hasattr(self,'lines'):
            lines='\n'.join(settings.get('talk_lines',DEFAULTS['talk_lines']))
            current=[line.strip() for line in self.lines.toPlainText().splitlines() if line.strip()]
            if current!=settings.get('talk_lines',DEFAULTS['talk_lines']):self.lines.setPlainText(lines)
        if hasattr(self,'startup'):self.startup.setChecked(bool(settings.get('startup',False)))
        if hasattr(self,'codex_startup'):self.codex_startup.setChecked(bool(settings.get('codex_startup',False)))
        self._update_provider_ui(settings.get('linkage_provider','codex'))
        self._writing_widgets=False
    def _on_provider_switched(self,*args):
        if self._writing_widgets:return
        value=self.provider_switch.currentData() or 'codex'
        if value==self.pet.settings.get('linkage_provider','codex'):
            self._update_provider_ui(value);return
        try:
            self.pet.apply_settings({'linkage_provider':value})
            label='Antigravity 桌面端' if value=='antigravity' else 'Codex'
            self.status.setText(f'已切换联动平台为 {label}（已立即生效并保存）。')
        except (OSError,ValueError) as error:
            self.status.setText('切换联动平台失败：'+str(error))
        self._update_provider_ui(self.pet.settings.get('linkage_provider','codex'))
    def _on_ag_bucket_switched(self,*args):
        if self._writing_widgets:return
        value=self.ag_bucket_switch.currentData() or 'gemini'
        if value==self.pet.settings.get('antigravity_quota_bucket','gemini'):return
        try:
            self.pet.apply_settings({'antigravity_quota_bucket':value})
            label='Claude 与 GPT 模型' if value=='3p' else 'Gemini 模型'
            self.status.setText(f'已切换卡片优先显示 {label} 额度（已立即生效并保存）。')
        except (OSError,ValueError) as error:
            self.status.setText('切换额度模型组失败：'+str(error))
    def _update_provider_ui(self,provider):
        ag=provider=='antigravity'
        if hasattr(self,'provider_switch'):
            idx=self.provider_switch.findData('antigravity' if ag else 'codex')
            if idx>=0 and self.provider_switch.currentIndex()!=idx:
                blocked=self.provider_switch.blockSignals(True)
                self.provider_switch.setCurrentIndex(idx,False)
                self.provider_switch.blockSignals(blocked)
        if hasattr(self,'provider_hint'):
            self.provider_hint.setText('桌面端 + agy 额度' if ag else 'CLI + 本机日志')
        if self.tabs.count()>3:
            self.tabs.setTabText(3,('Antigravity' if self.embedded else 'Antigravity 联动') if ag else ('Codex' if self.embedded else 'Codex 联动'))
            self.tabs.setTabToolTip(3,'Antigravity 联动' if ag else 'Codex 联动')
        label='Antigravity' if ag else 'Codex'
        if 'tc_codex_autotype' in self.fields:
            self.fields['tc_codex_autotype'].setText(f'{label} 工作中自动代打键盘')
        if hasattr(self,'codex_section_widget'):
            self.codex_lifecycle_widget.setVisible(not ag)
            self.codex_section_widget.setVisible(not ag)
            self.ag_section_widget.setVisible(ag)
            if hasattr(self,'ag_bucket_switch'):
                bval=self.pet.settings.get('antigravity_quota_bucket','gemini')
                bidx=self.ag_bucket_switch.findData(bval)
                if bidx>=0 and self.ag_bucket_switch.currentIndex()!=bidx:
                    blocked=self.ag_bucket_switch.blockSignals(True)
                    self.ag_bucket_switch.setCurrentIndex(bidx,False)
                    self.ag_bucket_switch.blockSignals(blocked)
            if 'commentary' in self.fields:self.fields['commentary'].setText(f'显示 {label} 工作过程与回复摘要')
            if 'status_actions' in self.fields:self.fields['status_actions'].setText(f'人物响应 {label} 状态')
            if ag:
                self._refresh_ag_hooks_ui()
                if hasattr(self,'ag_health_panel'):self._sync_ag_health_panel(self.pet.connection_health.snapshot())
    def _tc_skin_builtin_map(self):
        return dict(getattr(self,'_tc_skin_is_builtin',{}))
    def _sync_remove_tc_skin_btn(self):
        btn=getattr(self,'remove_tc_skin_btn',None)
        if btn is None or not hasattr(self,'tc_skin_combo'):return
        sid=self.tc_skin_combo.currentData()
        btn.setEnabled(bool(sid) and not self._tc_skin_builtin_map().get(sid,True))
    def _sync_tc_trigger_combos(self,skin_id=None,overrides=None):
        if not hasattr(self,'tc_trigger_combos'):return
        from typing_companion.skins import effective_trigger_expressions,resolve_skin
        sid=skin_id or (self.tc_skin_combo.currentData() if hasattr(self,'tc_skin_combo') else DEFAULTS['tc_skin'])
        skin=resolve_skin(sid)
        persona=skin.get('meta',{}).get('persona')
        if overrides is None:
            overrides=self.draft.values.get('tc_trigger_overrides',{}) if self.draft is not None else self.pet.settings.get('tc_trigger_overrides',{})
        eff=effective_trigger_expressions(persona,overrides)
        prev_writing=self._writing_widgets
        self._writing_widgets=True
        try:
            for k,combo in self.tc_trigger_combos.items():
                val=eff.get(k,DEFAULTS['tc_trigger_expressions'].get(k,'none'))
                idx=combo.findData(val)
                combo.setCurrentIndex(idx if idx>=0 else 0)
        finally:
            self._writing_widgets=prev_writing
    def _on_tc_trigger_edited(self,trig_key):
        if self._writing_widgets or self.draft is None:return
        combo=self.tc_trigger_combos.get(trig_key)
        if combo is None:return
        val=combo.currentData() or DEFAULTS['tc_trigger_expressions'][trig_key]
        overrides=dict(self.draft.values.get('tc_trigger_overrides') or {})
        overrides[trig_key]=val
        self.draft.set('tc_trigger_overrides',overrides)
        self.edited('tc_trigger_expressions')
    def _on_tc_skin_changed(self):
        self._sync_remove_tc_skin_btn()
        if not self._writing_widgets:
            self._sync_tc_trigger_combos()
        self.edited('tc_skin')
    def refresh_typing_skins(self,target_skin=None):
        if not hasattr(self,'tc_skin_combo'):return
        from typing_companion.skins import list_skins
        prev_writing=self._writing_widgets
        self._writing_widgets=True
        try:
            selected=target_skin
            if selected is None:
                if self.draft is not None:selected=self.draft.values.get('tc_skin',self.pet.settings.get('tc_skin',DEFAULTS['tc_skin']))
                else:selected=self.tc_skin_combo.currentData() or self.pet.settings.get('tc_skin',DEFAULTS['tc_skin'])
            self.tc_skin_combo.clear()
            builtin_map={}
            for item in list_skins():
                label=item['name'] if item['builtin'] else f"{item['name']}（{item['id']}）"
                self.tc_skin_combo.addItem(label,item['id'])
                builtin_map[item['id']]=bool(item.get('builtin'))
            self._tc_skin_is_builtin=builtin_map
            idx=self.tc_skin_combo.findData(selected)
            self.tc_skin_combo.setCurrentIndex(idx if idx>=0 else 0)
            self._sync_remove_tc_skin_btn()
        finally:
            self._writing_widgets=prev_writing
    def import_typing_skin_image(self):
        source,_=QFileDialog.getOpenFileName(self,'选择自制打字伴侣单图（支持白底自动抠图对齐）','','图片文件 (*.png *.jpg *.jpeg *.webp)')
        if not source:return
        try:
            from typing_companion.skins import import_skin_image
            skin=import_skin_image(source)
            self.refresh_typing_skins(skin['id'])
            if self.draft is not None:
                self.draft.set('tc_skin',skin['id'])
                self.update_draft_state()
            self.status.setText(f"已从单图导入打字形象「{skin['name']}」，点击“应用”即可切换使用。")
        except (OSError,ValueError) as error:
            self.status.setText('单图导入失败：'+str(error))
    def import_typing_skin(self):
        source=QFileDialog.getExistingDirectory(self,'选择包含 idle / bongo_body_idle.png / Antigravity-Star-Suite 的形象文件夹')
        if not source:return
        try:
            from typing_companion.skins import import_skin
            skin=import_skin(source)
            self.refresh_typing_skins(skin['id'])
            if self.draft is not None:
                self.draft.set('tc_skin',skin['id'])
                self.update_draft_state()
            self.status.setText(f"已导入打字形象「{skin['name']}」，点击“应用”即可切换使用。")
        except (OSError,ValueError) as error:
            self.status.setText('导入打字形象失败：'+str(error))
    def copy_typing_prompt(self):
        from typing_companion.skins import STYLE_PROMPT_TEMPLATE
        cb=QApplication.clipboard()
        if cb is not None:cb.setText(STYLE_PROMPT_TEMPLATE)
        self.status.setText('已复制白龙 V6 同款糯米团子风 AI 生图提示词（中英双语），可直接粘贴到生图工具。')
    def remove_typing_skin(self):
        if not hasattr(self,'tc_skin_combo'):return
        sid=self.tc_skin_combo.currentData()
        if not sid:return
        try:
            from typing_companion.skins import BUILTIN_SKIN_ID,remove_skin
            remove_skin(sid)
            if self.pet.settings.get('tc_skin')==sid:
                self.pet.apply_settings({'tc_skin':BUILTIN_SKIN_ID})
            if self.draft is not None and self.draft.values.get('tc_skin')==sid:
                self.draft.set('tc_skin',BUILTIN_SKIN_ID)
                self.update_draft_state()
            self.refresh_typing_skins(BUILTIN_SKIN_ID)
            self.status.setText('已删除自定义打字形象。')
        except (OSError,ValueError) as error:
            self.status.setText('删除失败：'+str(error))
    def open_typing_skins_folder(self):
        from typing_companion.skins import ensure_skins_guide
        folder=ensure_skins_guide()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
    def preview_typing_expression(self,expr):
        if not self.pet.is_typing_companion():
            self.status.setText('请先启用打字伴侣后预览表情。');return
        self.pet.ensure_typing_companion().trigger_expression(None if expr=='auto' else expr)
    def _refresh_ag_hooks_ui(self):
        if not hasattr(self,'ag_hooks_button'):return
        try:
            from antigravity_adapter import hooks_installed,hooks_config_path
            installed=hooks_installed();cfg=hooks_config_path()
        except Exception:installed=False;cfg='~/.gemini/config/hooks.json'
        self.ag_hooks_status.setText(
            f'当前状态：已启用官方 Hooks（配置文件：{cfg}）' if installed
            else f'当前状态：未启用（将自动轮询 ~/.gemini/antigravity 本地对话日志）')
        self.ag_hooks_button.setText('停用 Antigravity 官方 Hooks' if installed else '一键启用 Antigravity 官方 Hooks（推荐）')
    def toggle_ag_hooks(self):
        try:
            from antigravity_adapter import hooks_installed,configure_hooks
            target=not hooks_installed()
            configure_hooks(target)
            self._refresh_ag_hooks_ui()
            msg='已启用 Antigravity 官方 Hooks，后续对话将毫秒级实时同步状态。' if target else '已停用 Antigravity 官方 Hooks，白龙将继续通过本地会话日志轮询状态。'
            self.status.setText(msg)
            self.ag_connection_text.setPlainText(msg)
            self.pet.refresh_quota()
        except OSError as error:
            self.status.setText('Hooks 配置写入失败：'+str(error))
    def values_from_pet(self,read_startup=False):
        values={key:copy.deepcopy(self.pet.settings.get(key,DEFAULTS[key])) for key in DEFAULTS}
        values['talk_lines']=copy.deepcopy(self.pet.settings.get('talk_lines',DEFAULTS['talk_lines']))
        if read_startup:
            from codex_startup import enabled
            try:values['startup']=autostart_enabled();values['codex_startup']=enabled()
            except OSError:self.status.setText('开机启动状态读取失败；其他设置仍可修改。')
        return values
    def reload(self):
        self.status.clear();values=self.values_from_pet(read_startup=True);values.setdefault('startup',False)
        self.draft=SettingsDraft(values);self.fill(self.draft.values);self.refresh_library();self.update_draft_state()
    def sync_from_pet(self,changes=None,read_startup=False):
        if self.draft is None:return
        self.draft.rebase(self.values_from_pet(read_startup));self.fill(self.draft.values);self.update_draft_state()
    def edited(self,key):
        if self._writing_widgets or self.draft is None:return
        if key=='startup':value=self.startup.isChecked()
        elif key=='codex_startup':value=self.codex_startup.isChecked()
        elif key=='talk_lines':value=[line.strip() for line in self.lines.toPlainText().splitlines() if line.strip()]
        elif key=='tc_trigger_expressions':
            value={k:(w.currentData() or DEFAULTS['tc_trigger_expressions'][k]) for k,w in getattr(self,'tc_trigger_combos',{}).items()}
        else:
            widget=self.fields[key];value=widget.isChecked() if isinstance(widget,QCheckBox) else widget.currentData() if isinstance(widget,(QComboBox,SlidingSegments)) else widget.text() if isinstance(widget,QLineEdit) else widget.value()/self.factors.get(key,1)
        self.draft.set(key,value);self.status.clear();self.update_draft_state()
    def update_draft_state(self,*args):
        if self.draft is None:return
        self.website.setEnabled(self.shortcut.currentData()=='website')
        count=len(self.draft.dirty);self.apply_button.setEnabled(bool(count));self.discard_button.setEnabled(bool(count))
        text=f'{count} 项未保存，Ctrl+S 应用' if count else '设置已保存'
        if self.draft.conflicts:
            names='、'.join(self.field_titles[k] for k in sorted(self.draft.conflicts))
            text+='\n外部也修改了：'+names+'。应用将采用此处草稿；放弃修改将采用当前值。'
        self.draft_status.setText(text)
        self.defaults_button.setEnabled(any(tab==self.tabs.currentIndex() and key in DEFAULTS for key,tab in self.field_tabs.items()))
        if 'no_move' in self.fields:
            locked=self.fields['no_move'].isChecked()
            walking=self.fields['wandering'].isChecked() and not locked
            for key in ('wandering','drag_physics'):self.fields[key].setEnabled(not locked)
            for key in ('wander_horizontal_only','move_speed','move_range'):self.fields[key].setEnabled(walking)
        if 'status_actions' in self.fields:self.fields['status_action_interval'].setEnabled(self.fields['status_actions'].isChecked())
        if 'self_talk' in self.fields:
            talking=self.fields['self_talk'].isChecked()
            for key in ('talk_quiet','talk_min','talk_max'):self.fields[key].setEnabled(talking)
            self.lines.setEnabled(talking)
    def defaults(self):
        for key,tab in self.field_tabs.items():
            if tab==self.tabs.currentIndex() and key in DEFAULTS:self.draft.set(key,copy.deepcopy(DEFAULTS[key]))
        self.fill(self.draft.values);self.update_draft_state();self.status.setText('已载入本页默认值，应用后生效；不影响启动登记、角色资源及聊天服务。')
    def apply(self):
        values=self.draft.changes();startup=values.pop('startup',None);codex_startup=values.pop('codex_startup',None);messages=[]
        if values:
            try:
                self.pet.apply_settings(values)
                for key in values:
                    self.draft.values[key]=copy.deepcopy(self.pet.settings[key]);self.draft.baseline[key]=copy.deepcopy(self.pet.settings[key]);self.draft.conflicts.discard(key)
                messages.append('桌宠设置已保存。')
            except (OSError,ValueError) as error:messages.append('桌宠设置保存失败：'+str(error))
        if startup is not None:
            try:set_autostart(startup);self.draft.rebase({'startup':startup});messages.append('开机启动已保存。')
            except OSError as error:messages.append('开机启动保存失败：'+str(error)+'；可单独重试。')
        if codex_startup is not None:
            from codex_startup import configure
            try:configure(codex_startup);self.draft.rebase({'codex_startup':codex_startup});messages.append('Codex 启动联动已保存。')
            except OSError as error:messages.append('Codex 启动联动保存失败：'+str(error)+'；可单独重试。')
        self.fill(self.draft.values);self.update_draft_state();self.status.setText('\n'.join(messages))
    def refresh_library(self):
        if not hasattr(self,'characters'):return
        self.characters.clear()
        for key,name in self.pet.character_choices():self.characters.addItem(name,key)
        self.characters.setCurrentIndex(self.characters.findData(self.pet.settings.get('character','builtin')))
        self.actions.clear()
        for group,items in self.pet.action_groups().items():
            for item in items:self.actions.addItem(group+' / '+item.get('name',item['id']),item)
        self.library_status.setText(f'当前 {len(all_items(self.pet.manifest))} 段素材；缺省类别使用待机或现有动作回退。')
    def _switch_character_key(self,key):
        if not key:return
        try:
            self.pet.switch_character(key)
            self.refresh_library()
            if self.draft is not None:self.sync_from_pet()
        except (OSError,ValueError,KeyError) as error:
            self.library_status.setText('切换失败：'+str(error))
    def _on_store_installed(self,key):
        self.refresh_library()
        idx=self.characters.findData(key)
        if idx>=0:self.characters.setCurrentIndex(idx)
    def _on_store_removed(self,key):
        self.refresh_library()
        if self.draft is not None:self.sync_from_pet()
    def switch_character(self):
        self._switch_character_key(self.characters.currentData())
    def preview(self):
        item=self.actions.currentData()
        if item:self.pet.choose(item,interactive=False,manual=True)
    def select_converter(self):
        if self.job and self.job.isRunning():self.library_status.setText('正在检查或导入，请稍等…');return
        path,_=QFileDialog.getOpenFileName(self,'选择 FFmpeg 转换工具（仅导入 WebM 时使用）',next((p for p in ('/opt/homebrew/bin','/usr/local/bin') if Path(p).is_dir()),'') if MACOS else '','FFmpeg (ffmpeg);;所有文件 (*)' if MACOS else 'FFmpeg (ffmpeg*.exe);;所有文件 (*)')
        if not path:return
        self.library_status.setText('正在后台验证转换工具…')
        self.job=ConverterJob(path,None,self)
        self.job.result.connect(lambda _:self.library_status.setText('转换工具已验证，导入 WebM 时使用；日常动画播放不依赖它。'))
        self.job.failed.connect(self.library_status.setText);self.job.start()
    def import_pack(self):
        source=QFileDialog.getExistingDirectory(self,'选择包含素材清单或分类素材文件夹的角色包')
        if source:self.start_job(source,self.pet.character_dir)
    def validate(self):self.start_job(self.pet.asset_root)
    def start_job(self,source,destination=None):
        if self.job and self.job.isRunning():self.library_status.setText('正在检查或导入，请稍等…');return
        self.library_status.setText('后台检查 / 转换中，桌宠仍可操作…')
        self.job=LibraryJob(source,destination,self)
        self.job.result.connect(lambda value:self.job_done(value,destination));self.job.failed.connect(lambda error:self.library_status.setText('素材检查失败：'+error));self.job.start()
    def job_done(self,value,destination):
        self.refresh_library();self.library_status.setText('角色已导入，可在上方切换。' if destination else '所有素材已逐帧检查，可正常读取。')
    def check_connection(self):
        if self.connection_job and self.connection_job.isRunning():return
        self.connection_button.setEnabled(False);self.connection_text.setPlainText('正在检查本机 Codex 和账户额度…')
        self.connection_job=ConnectionJob(self,provider='codex');self.connection_job.report.connect(self.connection_done)
        self.connection_job.finished.connect(lambda:self.connection_button.setEnabled(True));self.connection_job.start()
    def connection_done(self,report):
        from desktop import STATE_DIR
        from desktop_core import atomic_json
        self.pet.update_connection_health(report.get('capabilities',{}))
        path=STATE_DIR/'codex-connection-check.json'
        try:atomic_json(path,report);note='\n\n报告已保存：'+str(path)
        except OSError:note='\n\n报告文件保存失败；检测结果仍可查看。'
        self.connection_text.setPlainText(report.get('summary','检查完成')+note)
    def _sync_ag_health_panel(self,snapshot):
        if not hasattr(self,'ag_health_panel'):return
        self.ag_health_panel.set_snapshot(snapshot)
        q_info=(snapshot or {}).get('capabilities',{}).get('quota',{})
        q_state=q_info.get('state','unknown')
        q_code=q_info.get('code','')
        if self._ag_installing:
            self.ag_health_panel.set_card_action('quota','正在安装官方 agy CLI，请稍等…')
        elif q_state!='available':
            try:
                from antigravity_adapter import find_agy_cli
                cli=find_agy_cli()
            except Exception:cli=None
            if cli is None:
                cta='点击一键安装官方 agy CLI ↗'
            elif q_code in ('network','timeout'):
                cta='网络或代理暂不可达 · 点击重新刷新额度 ↻'
            elif q_code=='ag_cli_error':
                cta='点击重新刷新额度（或浏览器重新登录） ↻'
            else:
                cta='点击打开浏览器一键登录 Google 账号 ↗'
            self.ag_health_panel.set_card_action('quota',cta)
        else:
            self.ag_health_panel.set_card_action('quota',None)
    def _on_ag_health_card_clicked(self,key):
        if key=='quota':self.install_or_login_agy_cli()
    def open_ag_browser_login(self,cli=None):
        from antigravity_adapter import find_agy_cli
        target=cli or find_agy_cli()
        if target is None:
            self.status.setText('未检测到官方 agy CLI，请先安装。')
            return
        if self._ag_login_dialog is not None:
            try:
                if self._ag_login_dialog.isVisible():
                    self._ag_login_dialog.raise_()
                    self._ag_login_dialog.activateWindow()
                    return
            except RuntimeError:
                self._ag_login_dialog=None
        dlg=AgyBrowserLoginDialog(target,parent=self)
        dlg.completed.connect(self._on_ag_browser_login_done)
        dlg.finished.connect(lambda *_:setattr(self,'_ag_login_dialog',None))
        self._ag_login_dialog=dlg
        dlg.show()
        dlg.start_login()
        msg='已开启浏览器一键登录引导，请在浏览器中完成 Google 账号授权（无需操作命令行）。'
        self.status.setText(msg)
        if hasattr(self,'ag_connection_text'):self.ag_connection_text.setPlainText(msg)
    def _on_ag_browser_login_done(self,ok,message,snapshot):
        self.status.setText(message)
        if hasattr(self,'ag_connection_text'):
            self.ag_connection_text.setPlainText(message)
        if ok:
            from antigravity_adapter import _parse_statusline_windows
            bucket=self.pet.settings.get('antigravity_quota_bucket','gemini')
            windows=_parse_statusline_windows(snapshot,bucket=bucket) if isinstance(snapshot,dict) else []
            if windows and self.pet.linkage_provider()=='antigravity':
                self.pet.ag_quota_ready(windows,'agy CLI','ok')
            else:
                self.pet.refresh_quota(force=True)
            self.check_ag_connection()
    def install_or_login_agy_cli(self):
        if self._ag_installing or (self.ag_install_job and self.ag_install_job.isRunning()):
            self.status.setText('正在后台安装官方 agy CLI，请稍等…');return
        from antigravity_adapter import find_agy_cli,install_agy_cli_display
        cli=find_agy_cli()
        q_code=self.pet.connection_health.records.get('quota',{}).get('code','') if hasattr(self.pet,'connection_health') else ''
        if cli is not None:
            if q_code in ('network','timeout'):
                self.pet.refresh_quota(force=True)
                msg='正在重新刷新 Antigravity 剩余额度，请确认网络或系统代理连接正常…'
                self.status.setText(msg)
                if hasattr(self,'ag_connection_text'):self.ag_connection_text.setPlainText(msg)
                return
            self.open_ag_browser_login(cli)
            return
        cmd_text=install_agy_cli_display()
        reply=QMessageBox.question(
            self,'一键安装官方 agy CLI',
            f'检测到本机尚未安装官方 Antigravity CLI（agy），安装后即可实时同步账户剩余额度百分比。\n\n将执行官方安装命令：\n{cmd_text}\n\n是否立即开始后台安装？',
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.Yes,
        )
        if reply!=QMessageBox.StandardButton.Yes:return
        self._ag_installing=True
        self.status.setText('正在后台安装官方 agy CLI（可能需要 10~60 秒）…')
        if hasattr(self,'ag_connection_text'):
            self.ag_connection_text.setPlainText(f'正在后台运行官方安装命令：\n{cmd_text}\n\n安装完成后会自动尝试读取剩余额度，无需关闭此窗口…')
        if hasattr(self,'ag_health_panel'):
            self.ag_health_panel.set_card_action('quota','正在安装官方 agy CLI，请稍等…')
        bucket=self.pet.settings.get('antigravity_quota_bucket','gemini')
        self.ag_install_job=AgyInstallJob(bucket=bucket,parent=self)
        self.ag_install_job.done.connect(self._on_ag_install_done)
        self.ag_install_job.start()
    def _on_ag_install_done(self,ok,cli_path,message,quota_result):
        self._ag_installing=False
        if ok:
            windows,source,code=quota_result if isinstance(quota_result,tuple) and len(quota_result)==3 else ([],None,None)
            known=any(isinstance(w.get('remaining'),(int,float)) for w in (windows or []))
            if known:
                if self.pet.linkage_provider()=='antigravity':
                    self.pet.ag_quota_ready(windows,source or 'agy CLI',code or 'ok')
                self.status.setText('官方 agy CLI 安装成功，已实时同步账户剩余额度！')
                if hasattr(self,'ag_connection_text'):
                    self.ag_connection_text.setPlainText(message+'\n已成功读取实时账户剩余额度，状态已恢复正常！')
                self.check_ag_connection()
                return
            self.status.setText('官方 agy CLI 安装成功！已开启浏览器一键登录引导。')
            if hasattr(self,'ag_connection_text'):
                self.ag_connection_text.setPlainText(message+'\n请在弹出的浏览器页面完成 Google 账号登录（无需操作命令行），完成后自动同步剩余额度。')
            self.open_ag_browser_login(cli_path)
        else:
            self.status.setText('官方 agy CLI 安装未完成，请查看下方详情。')
            if hasattr(self,'ag_connection_text'):
                self.ag_connection_text.setPlainText(message)
        self._sync_ag_health_panel(self.pet.connection_health.snapshot())
    def check_ag_connection(self):
        if self.connection_job and self.connection_job.isRunning():return
        self.ag_connection_button.setEnabled(False);self.ag_connection_text.setPlainText('正在通过官方 agy CLI 与本地日志检查 Antigravity 连接及剩余额度…')
        bucket=self.pet.settings.get('antigravity_quota_bucket','gemini')
        self.connection_job=ConnectionJob(self,provider='antigravity',bucket=bucket);self.connection_job.report.connect(self.ag_connection_done)
        self.connection_job.finished.connect(lambda:self.ag_connection_button.setEnabled(True));self.connection_job.start()
    def ag_connection_done(self,report):
        from desktop import STATE_DIR
        from desktop_core import atomic_json
        self.pet.update_connection_health(report.get('capabilities',{}))
        if report.get('quota_read') and report.get('quota_windows') and self.pet.linkage_provider()=='antigravity':
            self.pet.ag_quota_ready(report['quota_windows'],report.get('quota_source') or 'agy CLI','ok')
        path=STATE_DIR/'antigravity-connection-check.json'
        try:atomic_json(path,report);note='\n\n报告已保存：'+str(path)
        except OSError:note='\n\n报告文件保存失败；检测结果仍可查看。'
        self.ag_connection_text.setPlainText(report.get('summary','检查完成')+note)
        self._refresh_ag_hooks_ui()
    def closeEvent(self,event):self.hide();event.ignore()
