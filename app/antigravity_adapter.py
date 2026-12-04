"""Read-only Antigravity Desktop adapter: official Hooks, local brain transcripts, token stats & statusLine quota."""
from __future__ import annotations

import calendar
import hashlib
import json
import math
import os
import re
import select
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

from connection_health import sample
from enhanced_core import Session, clean_text, operation_kinds, operation_label, safe_time
from platform_paths import data_dir
from token_analytics import UNKNOWN, migrate as migrate_analytics, model_name, report_snapshot
from token_calendar import counter, month_bounds

HOOK_MARKER = 'bailong-antigravity-hook'
HOOK_EVENTS = ('SessionStart', 'PreInvocation', 'PostInvocation', 'PreToolUse', 'PostToolUse', 'Stop')
_AGY_FETCH_LOCK = threading.Lock()

_USER_REQ_RE = re.compile(r'<USER_REQUEST>\s*([\s\S]*?)\s*</USER_REQUEST>', re.I)
_TASK_ID_RE = re.compile(r'task-(\d+)', re.I)
_RESET_AFTER_RE = re.compile(
    r'quota\s+will\s+reset\s+after\s+(?:(\d+)\s*d)?\s*(?:(\d+)\s*h)?\s*(?:(\d+)\s*m)?\s*(?:(\d+)\s*s)?',
    re.I,
)
_ANSI_RE = re.compile(r'\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*(?:\x07|\x1b\\)')
_POSIX_BIN_MAGICS = (
    b'\x7fELF',
    b'\xcf\xfa\xed\xfe',
    b'\xfe\xed\xfa\xcf',
    b'\xce\xfa\xed\xfe',
    b'\xfe\xed\xfa\xce',
    b'\xca\xfe\xba\xbe',
    b'\xbe\xba\xfe\xca',
    b'\xca\xfe\xba\xbf',
    b'\xbf\xba\xfe\xca',
)


def antigravity_home(home: str | Path | None = None) -> Path:
    value = home or os.environ.get('BAILONG_ANTIGRAVITY_HOME') or (Path.home() / '.gemini' / 'antigravity')
    return Path(os.path.expandvars(str(value))).expanduser().resolve()


def hooks_config_path() -> Path:
    custom = os.environ.get('BAILONG_ANTIGRAVITY_HOOKS_CONFIG')
    if custom:
        return Path(custom).expanduser().resolve()
    return (Path.home() / '.gemini' / 'config' / 'hooks.json').resolve()


def hook_bridge_script_path() -> Path:
    name = 'antigravity-hook-bridge.ps1' if sys.platform == 'win32' else 'antigravity-hook-bridge.py'
    return data_dir() / name


def hook_events_path() -> Path:
    return data_dir() / 'antigravity-events.jsonl'


def statusline_snapshot_path() -> Path:
    return data_dir() / 'antigravity-statusline.json'


def agy_oauth_token_path() -> Path:
    return (Path.home() / '.gemini' / 'antigravity-cli' / 'antigravity-oauth-token').resolve()


def _is_runnable_cli_file(path: Path) -> bool:
    """Fast structural check so broken wrappers (e.g. Windows .bat copied into macOS ~/.local/bin) are skipped."""
    try:
        if not path.is_file():
            return False
        if sys.platform != 'win32' and not os.access(path, os.X_OK):
            return False
        st = path.stat()
        if st.st_size <= 0:
            return False
        with path.open('rb') as f:
            head = f.read(16)
    except OSError:
        return False
    if not head:
        return False
    if sys.platform == 'win32':
        ext = path.suffix.lower()
        if ext == '.exe':
            return head.startswith(b'MZ')
        if ext in ('.cmd', '.bat', '.ps1'):
            return True
        return head.startswith(b'MZ') or head.startswith(b'#!')
    if head.startswith(b'#!'):
        return True
    return any(head.startswith(magic) for magic in _POSIX_BIN_MAGICS)


def context_meter_state_dir() -> Path:
    """Locate AntigravityContextMeter (`antigravity-context-viewer`) state directory across macOS/Windows/Linux."""
    explicit = os.environ.get('AG_METER_STATE_DIR')
    if explicit:
        return Path(os.path.expandvars(explicit)).expanduser().resolve()
    home = Path.home()
    if sys.platform == 'win32':
        base = Path(os.environ.get('LOCALAPPDATA', str(home / 'AppData' / 'Local')))
    elif sys.platform == 'darwin':
        base = home / 'Library' / 'Application Support'
    else:
        base = Path(os.environ.get('XDG_STATE_HOME', str(home / '.local' / 'state')))
    return (base / 'AntigravityContextMeter').resolve()


def _normalize_proxy_url(raw: object) -> str:
    text = str(raw or '').strip()
    if not text:
        return ''
    if '://' not in text:
        text = 'http://' + text
    return text


def read_context_meter_proxy() -> dict[str, str]:
    """Read AntigravityContextMeter no-TUN proxy config (fail-closed when modules.json disables proxy)."""
    state_dir = context_meter_state_dir()
    candidates = [
        state_dir / 'modules.json',
        state_dir / 'proxy.json',
        state_dir.parent / 'AntigravityProxyNoTun' / 'config.json',
    ]
    for cfg_path in candidates:
        if not cfg_path.is_file():
            continue
        is_unified = cfg_path.name == 'modules.json'
        try:
            raw = cfg_path.read_text(encoding='utf-8').strip()
            if not raw:
                if is_unified:
                    return {}
                continue
            cfg = json.loads(raw)
        except (OSError, ValueError):
            if is_unified:
                return {}
            continue
        if not isinstance(cfg, dict):
            if is_unified:
                return {}
            continue
        if is_unified:
            mods = cfg.get('modules')
            proxy_node = mods.get('proxy') if isinstance(mods, dict) else None
            if not isinstance(proxy_node, dict) or proxy_node.get('enabled') is not True:
                return {}
        else:
            proxy_node = cfg
            if proxy_node.get('enabled') is False:
                return {}
        http_proxy = _normalize_proxy_url(proxy_node.get('httpProxy') or proxy_node.get('proxyUrl'))
        if not http_proxy:
            if is_unified:
                return {}
            continue
        all_proxy = _normalize_proxy_url(proxy_node.get('allProxy') or http_proxy) or http_proxy
        raw_no = proxy_node.get('noProxy')
        if raw_no is None:
            raw_no = proxy_node.get('bypassList')
        out = {
            'HTTP_PROXY': http_proxy,
            'http_proxy': http_proxy,
            'HTTPS_PROXY': http_proxy,
            'https_proxy': http_proxy,
            'ALL_PROXY': all_proxy,
            'all_proxy': all_proxy,
        }
        if raw_no is not None and str(raw_no).strip():
            no_str = str(raw_no).strip()
            out['NO_PROXY'] = no_str
            out['no_proxy'] = no_str
        return out
    return {}


_CM_SET_PROXY_RE = re.compile(
    r'^\s*set\s+["\']?(HTTP_PROXY|HTTPS_PROXY|ALL_PROXY|NO_PROXY)=([^"\r\n]+)["\']?\s*$',
    re.I,
)
_CM_RUN_TARGET_RE = re.compile(r'--run\s+(?:"([^"]+)"|(\S+))', re.I)


def _unwrap_context_meter_wrapper(path: Path) -> tuple[bool, list[Path], dict[str, str]]:
    """Detect an AntigravityContextMeter CLI wrapper (`meter-cli-companion.js`) and extract its real binary & proxy."""
    try:
        if not path.is_file() or path.stat().st_size > 65536:
            return False, [], {}
        raw = path.read_bytes()[:8192]
    except OSError:
        return False, [], {}
    if b'\x00' in raw:
        return False, [], {}
    text = raw.decode('utf-8', 'ignore')
    if 'meter-cli-companion.js' not in text and 'AntigravityContextMeter' not in text:
        return False, [], {}

    targets: list[Path] = []
    proxy_env: dict[str, str] = {}
    self_resolved = str(path.resolve()).lower() if sys.platform == 'win32' else str(path.resolve())
    for line in text.splitlines():
        pm = _CM_SET_PROXY_RE.match(line)
        if pm:
            k = pm.group(1).upper()
            v = pm.group(2).strip().strip('"').strip("'")
            if v:
                proxy_env[k] = v
                proxy_env[k.lower()] = v
        rm = _CM_RUN_TARGET_RE.search(line)
        if rm:
            raw_target = (rm.group(1) or rm.group(2) or '').strip().strip('"')
            if raw_target:
                tp = Path(os.path.expandvars(raw_target)).expanduser()
                try:
                    tkey = str(tp.resolve()).lower() if sys.platform == 'win32' else str(tp.resolve())
                except OSError:
                    tkey = ''
                if tkey and tkey != self_resolved:
                    targets.append(tp)
    bak = Path(str(path) + '.bak')
    if bak.is_file():
        targets.append(bak)
    return True, targets, proxy_env


def _wrapper_proxy_env() -> dict[str, str]:
    """Read any proxy variables embedded in an AntigravityContextMeter CLI wrapper script."""
    home = Path.home()
    probes: list[Path] = []
    explicit = os.environ.get('BAILONG_AGY')
    if explicit:
        probes.append(Path(os.path.expandvars(explicit)).expanduser())
    if sys.platform == 'win32':
        local = Path(os.environ.get('LOCALAPPDATA', str(home / 'AppData' / 'Local')))
        probes.extend([
            local / 'agy' / 'bin' / 'agy.cmd',
            home / '.gemini' / 'bin' / 'agy.cmd',
            home / '.gemini' / 'antigravity-cli' / 'bin' / 'agy.cmd',
        ])
    else:
        probes.extend([
            home / '.local' / 'bin' / 'agy',
            home / '.gemini' / 'bin' / 'agy',
        ])
    for p in probes:
        is_wrap, _, penv = _unwrap_context_meter_wrapper(p)
        if is_wrap and penv:
            return penv
    return {}


def iter_agy_clis() -> list[Path]:
    """Return all deduplicated, structurally runnable official Antigravity CLI (`agy`) binaries in priority order.

    Unwraps AntigravityContextMeter (`meter-cli-companion.js`) proxy wrappers so silent background quota queries
    invoke the underlying `agy` binary directly without triggering companion title/session hooks.
    """
    raw_candidates: list[Path] = []
    explicit = os.environ.get('BAILONG_AGY')
    if explicit:
        raw_candidates.append(Path(os.path.expandvars(explicit)).expanduser())
    home = Path.home()
    if sys.platform == 'win32':
        local = Path(os.environ.get('LOCALAPPDATA', str(home / 'AppData' / 'Local')))
        pf = Path(os.environ.get('ProgramFiles', r'C:\Program Files'))
        raw_candidates.append(home / '.gemini' / 'bin' / 'agy.exe')
        raw_candidates.append(home / '.gemini' / 'antigravity-cli' / 'bin' / 'agy.exe')
        which = shutil.which('agy.exe') or shutil.which('agy.cmd') or shutil.which('agy')
        if which:
            raw_candidates.append(Path(which))
        raw_candidates.extend([
            local / 'agy' / 'bin' / 'agy.exe',
            local / 'agy' / 'bin' / 'agy.cmd',
            home / '.local' / 'bin' / 'agy.exe',
            local / 'Programs' / 'Antigravity' / 'bin' / 'agy.exe',
            pf / 'Antigravity' / 'agy.exe',
        ])
    else:
        raw_candidates.append(home / '.gemini' / 'bin' / 'agy')
        raw_candidates.append(home / '.gemini' / 'antigravity-cli' / 'bin' / 'agy')
        which = shutil.which('agy')
        if which:
            raw_candidates.append(Path(which))
        raw_candidates.extend([
            home / '.local' / 'bin' / 'agy',
            Path('/opt/homebrew/bin/agy'),
            Path('/usr/local/bin/agy'),
        ])

    direct: list[Path] = []
    deferred_wrappers: list[Path] = []
    seen: set[str] = set()

    def _add(target: Path, bucket: list[Path]) -> None:
        try:
            if not _is_runnable_cli_file(target):
                return
            resolved = target.resolve()
            key = str(resolved).lower() if sys.platform == 'win32' else str(resolved)
            if key in seen:
                return
            seen.add(key)
            bucket.append(resolved)
        except OSError:
            return

    for path in raw_candidates:
        is_wrap, unwrapped, _ = _unwrap_context_meter_wrapper(path)
        if is_wrap:
            for u in unwrapped:
                _add(u, direct)
            if sys.platform == 'win32':
                _add(path, deferred_wrappers)
        else:
            _add(path, direct)

    return direct if direct else deferred_wrappers


def find_agy_cli() -> Path | None:
    """Locate official Antigravity CLI (`agy`) even from GUI app bundles without shell PATH."""
    clis = iter_agy_clis()
    return clis[0] if clis else None


def _candidate_agy_clis() -> list[Path]:
    """Return primary CLI from find_agy_cli() (preserving test mocks) followed by any other runnable candidates."""
    primary = find_agy_cli()
    if primary is None:
        return []
    out = [primary]
    seen = {str(primary).lower() if sys.platform == 'win32' else str(primary)}
    for extra in iter_agy_clis():
        key = str(extra).lower() if sys.platform == 'win32' else str(extra)
        if key not in seen:
            seen.add(key)
            out.append(extra)
    return out


def _system_proxy_env() -> dict[str, str]:
    """Build subprocess env inheriting OS system proxies & AntigravityContextMeter no-TUN proxy config."""
    env = dict(os.environ)
    if sys.platform == 'win32':
        local = os.environ.get('LOCALAPPDATA', str(Path.home() / 'AppData' / 'Local'))
        extra_bins = [
            str(Path.home() / '.gemini' / 'bin'),
            str(Path(local) / 'agy' / 'bin'),
            str(Path.home() / '.local' / 'bin'),
        ]
    else:
        extra_bins = [
            str(Path.home() / '.gemini' / 'bin'),
            str(Path.home() / '.local' / 'bin'),
            '/opt/homebrew/bin',
            '/usr/local/bin',
        ]
    cur_path = env.get('PATH', '' if sys.platform == 'win32' else '/usr/bin:/bin')
    parts = [p for p in cur_path.split(os.pathsep) if p]
    for b in extra_bins:
        if b not in parts:
            parts.insert(0, b)
    env['PATH'] = os.pathsep.join(parts)

    # 1. AntigravityContextMeter explicit no-TUN proxy takes priority when enabled
    cm_proxy = read_context_meter_proxy()
    if cm_proxy:
        for k, v in cm_proxy.items():
            env[k] = v
    else:
        for k, v in _wrapper_proxy_env().items():
            env.setdefault(k, v)

    # 2. Fall back to OS system proxies
    try:
        proxies = urllib.request.getproxies()
    except Exception:
        proxies = {}
    for key, env_names in (
        ('https', ('HTTPS_PROXY', 'https_proxy')),
        ('http', ('HTTP_PROXY', 'http_proxy')),
        ('all', ('ALL_PROXY', 'all_proxy')),
    ):
        val = proxies.get(key)
        if val:
            for name in env_names:
                env.setdefault(name, val)
    env.setdefault('NO_PROXY', 'localhost,127.0.0.1,::1')
    env.setdefault('no_proxy', 'localhost,127.0.0.1,::1')
    return env


AGY_INSTALL_URL_WIN = 'https://antigravity.google/cli/install.ps1'
AGY_INSTALL_URL_UNIX = 'https://antigravity.google/cli/install.sh'


def install_agy_cli_display(platform_name: str | None = None) -> str:
    """Human-readable official Google Antigravity CLI install command."""
    plat = platform_name or sys.platform
    if plat == 'win32':
        return f'irm {AGY_INSTALL_URL_WIN} | iex'
    return f'curl -fsSL {AGY_INSTALL_URL_UNIX} | bash'


def install_agy_cli_command(platform_name: str | None = None) -> list[str]:
    """Subprocess argv to run the official Google Antigravity CLI installer."""
    plat = platform_name or sys.platform
    if plat == 'win32':
        ps_cmd = (
            "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; "
            f"irm '{AGY_INSTALL_URL_WIN}' | iex"
        )
        return ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', ps_cmd]
    return ['/bin/bash', '-lc', f'curl -fsSL {AGY_INSTALL_URL_UNIX} | bash']


def install_agy_cli(timeout: float = 180.0) -> tuple[bool, Path | None, str]:
    """Download and install the official Google Antigravity CLI (`agy`) via Google's official installer."""
    existing = find_agy_cli()
    if existing is not None:
        return True, existing, f'已检测到官方 agy CLI：{existing}'

    cmd = install_agy_cli_command()
    kwargs: dict = {
        'env': _system_proxy_env(),
        'stdout': subprocess.PIPE,
        'stderr': subprocess.PIPE,
        'text': True,
        'encoding': 'utf-8',
        'errors': 'replace',
        'timeout': max(30.0, float(timeout)),
    }
    if sys.platform == 'win32':
        kwargs['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)

    try:
        proc = subprocess.run(cmd, **kwargs)
    except subprocess.TimeoutExpired:
        return False, None, f'安装超时，请检查网络或代理后在终端手动运行：{install_agy_cli_display()}'
    except OSError as exc:
        return False, None, f'无法启动安装程序（{exc}），请在终端手动运行：{install_agy_cli_display()}'

    cli = find_agy_cli()
    if cli is not None:
        return True, cli, f'官方 agy CLI 安装成功：{cli}'

    err_tail = ((proc.stderr or '') + '\n' + (proc.stdout or '')).strip()
    lines = [ln.strip() for ln in err_tail.splitlines() if ln.strip()]
    detail = lines[-1][:180] if lines else f'退出码 {proc.returncode}'
    return (
        False,
        None,
        f'官方 agy CLI 安装未完成（{detail}）。请检查网络/代理后在终端手动运行：{install_agy_cli_display()}',
    )


def launch_agy_login_terminal(cli: Path | None = None) -> bool:
    """Open a visible OS terminal running `agy` so the user can complete first-time Google OAuth login."""
    target = cli or find_agy_cli()
    if target is None:
        return False
    try:
        if sys.platform == 'win32':
            escaped = str(target).replace("'", "''")
            ps_script = (
                f"Write-Host '请在下方完成 Antigravity (agy) 首次登录，完成后关闭此窗口并回到白龙点击“刷新剩余额度”。' -ForegroundColor Cyan; "
                f"& '{escaped}'"
            )
            subprocess.Popen(
                ['powershell.exe', '-NoExit', '-NoProfile', '-Command', ps_script],
                env=_system_proxy_env(),
                creationflags=getattr(subprocess, 'CREATE_NEW_CONSOLE', 0x00000010),
            )
            return True
        if sys.platform == 'darwin':
            escaped = str(target).replace('\\', '\\\\').replace('"', '\\"')
            apple = (
                'tell application "Terminal"\n'
                '  activate\n'
                f'  do script "\\"{escaped}\\""\n'
                'end tell'
            )
            subprocess.Popen(['/usr/bin/osascript', '-e', apple], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        return False
    except OSError:
        return False


def _win_statusline_capture_ps1(out_file: Path) -> str:
    escaped = str(out_file).replace("'", "''")
    return (
        "$ErrorActionPreference = 'SilentlyContinue'\n"
        "$raw = [Console]::In.ReadToEnd()\n"
        f"$dst = '{escaped}'\n"
        "$tmp = $dst + '.tmp'\n"
        "[IO.File]::WriteAllText($tmp, $raw, [Text.UTF8Encoding]::new($false))\n"
        "Move-Item -Force -Path $tmp -Destination $dst\n"
        "Write-Output 'ok'\n"
    )


def _run_agy_windows_conpty(
    cli: Path,
    settings_file: Path,
    cwd: str,
    out_file: Path,
    env: dict[str, str],
    timeout: float,
    cancel: threading.Event | None,
) -> dict | None:
    """Run official `agy --settings <file>` invisibly inside a Windows 10/11 ConPTY (zero window flash)."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    if not hasattr(kernel32, 'CreatePseudoConsole'):
        return None

    PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE = 0x00020016
    EXTENDED_STARTUPINFO_PRESENT = 0x00080000
    CREATE_NO_WINDOW = 0x08000000
    CREATE_UNICODE_ENVIRONMENT = 0x00000400

    class _COORD(ctypes.Structure):
        _fields_ = [('X', ctypes.c_short), ('Y', ctypes.c_short)]

    class _STARTUPINFOW(ctypes.Structure):
        _fields_ = [
            ('cb', wintypes.DWORD), ('lpReserved', wintypes.LPWSTR),
            ('lpDesktop', wintypes.LPWSTR), ('lpTitle', wintypes.LPWSTR),
            ('dwX', wintypes.DWORD), ('dwY', wintypes.DWORD),
            ('dwXSize', wintypes.DWORD), ('dwYSize', wintypes.DWORD),
            ('dwXCountChars', wintypes.DWORD), ('dwYCountChars', wintypes.DWORD),
            ('dwFillAttribute', wintypes.DWORD), ('dwFlags', wintypes.DWORD),
            ('wShowWindow', wintypes.WORD), ('cbReserved2', wintypes.WORD),
            ('lpReserved2', ctypes.c_void_p), ('hStdInput', wintypes.HANDLE),
            ('hStdOutput', wintypes.HANDLE), ('hStdError', wintypes.HANDLE),
        ]

    class _STARTUPINFOEXW(ctypes.Structure):
        _fields_ = [('StartupInfo', _STARTUPINFOW), ('lpAttributeList', ctypes.c_void_p)]

    class _PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [
            ('hProcess', wintypes.HANDLE), ('hThread', wintypes.HANDLE),
            ('dwProcessId', wintypes.DWORD), ('dwThreadId', wintypes.DWORD),
        ]

    kernel32.CreatePipe.argtypes = [ctypes.POINTER(wintypes.HANDLE), ctypes.POINTER(wintypes.HANDLE), ctypes.c_void_p, wintypes.DWORD]
    kernel32.CreatePipe.restype = wintypes.BOOL
    kernel32.CreatePseudoConsole.argtypes = [_COORD, wintypes.HANDLE, wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    kernel32.CreatePseudoConsole.restype = ctypes.c_long
    kernel32.ClosePseudoConsole.argtypes = [ctypes.c_void_p]
    kernel32.ClosePseudoConsole.restype = None
    kernel32.InitializeProcThreadAttributeList.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_size_t)]
    kernel32.InitializeProcThreadAttributeList.restype = wintypes.BOOL
    kernel32.UpdateProcThreadAttribute.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p]
    kernel32.UpdateProcThreadAttribute.restype = wintypes.BOOL
    kernel32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
    kernel32.DeleteProcThreadAttributeList.restype = None
    kernel32.CreateProcessW.argtypes = [
        wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
        wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
        ctypes.POINTER(_STARTUPINFOEXW), ctypes.POINTER(_PROCESS_INFORMATION),
    ]
    kernel32.CreateProcessW.restype = wintypes.BOOL
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.TerminateProcess.restype = wintypes.BOOL
    kernel32.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    kernel32.ReadFile.restype = wintypes.BOOL
    kernel32.WriteFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    kernel32.WriteFile.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    in_r, in_w = wintypes.HANDLE(), wintypes.HANDLE()
    out_r, out_w = wintypes.HANDLE(), wintypes.HANDLE()
    if not kernel32.CreatePipe(ctypes.byref(in_r), ctypes.byref(in_w), None, 0):
        return None
    if not kernel32.CreatePipe(ctypes.byref(out_r), ctypes.byref(out_w), None, 0):
        kernel32.CloseHandle(in_r); kernel32.CloseHandle(in_w)
        return None

    hpc = ctypes.c_void_p()
    attr_buf = None
    pi = _PROCESS_INFORMATION()
    got: dict | None = None
    try:
        hr = kernel32.CreatePseudoConsole(_COORD(100, 30), in_r, out_w, 0, ctypes.byref(hpc))
        if hr != 0 or not hpc.value:
            return None
        # Child side ends are duplicated by ConPTY; close our copies.
        kernel32.CloseHandle(in_r); in_r = wintypes.HANDLE()
        kernel32.CloseHandle(out_w); out_w = wintypes.HANDLE()

        size = ctypes.c_size_t(0)
        kernel32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
        attr_buf = ctypes.create_string_buffer(size.value)
        if not kernel32.InitializeProcThreadAttributeList(attr_buf, 1, 0, ctypes.byref(size)):
            return None
        if not kernel32.UpdateProcThreadAttribute(
            attr_buf, 0, PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE, hpc, ctypes.sizeof(ctypes.c_void_p), None, None
        ):
            return None

        si = _STARTUPINFOEXW()
        si.StartupInfo.cb = ctypes.sizeof(_STARTUPINFOEXW)
        si.lpAttributeList = ctypes.cast(attr_buf, ctypes.c_void_p)

        cmdline = ctypes.create_unicode_buffer(subprocess.list2cmdline([str(cli), '--settings', str(settings_file)]))
        env_block = '\0'.join(f'{k}={v}' for k, v in env.items()) + '\0\0'
        env_buf = ctypes.create_unicode_buffer(env_block)

        ok = kernel32.CreateProcessW(
            None, cmdline, None, None, False,
            EXTENDED_STARTUPINFO_PRESENT | CREATE_NO_WINDOW | CREATE_UNICODE_ENVIRONMENT,
            ctypes.cast(env_buf, ctypes.c_void_p), cwd, ctypes.byref(si), ctypes.byref(pi),
        )
        if not ok:
            return None

        stop_drain = threading.Event()
        def _drain():
            buf = ctypes.create_string_buffer(4096)
            read_n = wintypes.DWORD(0)
            while not stop_drain.is_set():
                if not kernel32.ReadFile(out_r, buf, 4096, ctypes.byref(read_n), None) or read_n.value == 0:
                    break

        drainer = threading.Thread(target=_drain, name='BailongAgyConPtyDrain', daemon=True)
        drainer.start()

        deadline = time.monotonic() + max(4.0, float(timeout))
        while time.monotonic() < deadline:
            if cancel is not None and cancel.is_set():
                break
            if out_file.is_file():
                try:
                    parsed = json.loads(out_file.read_text(encoding='utf-8-sig'))
                    if isinstance(parsed, dict) and isinstance(parsed.get('quota'), dict) and parsed['quota']:
                        got = parsed
                        break
                except (OSError, ValueError):
                    pass
            if kernel32.WaitForSingleObject(pi.hProcess, 150) == 0:
                break
        stop_drain.set()
        if pi.hProcess and kernel32.WaitForSingleObject(pi.hProcess, 0) != 0:
            written = wintypes.DWORD(0)
            kernel32.WriteFile(in_w, b'\x04\x04', 2, ctypes.byref(written), None)
            if kernel32.WaitForSingleObject(pi.hProcess, 1500) != 0:
                kernel32.TerminateProcess(pi.hProcess, 0)
                kernel32.WaitForSingleObject(pi.hProcess, 1500)
        return got
    except Exception:
        return None
    finally:
        if attr_buf is not None:
            try:
                kernel32.DeleteProcThreadAttributeList(attr_buf)
            except Exception:
                pass
        if hpc.value:
            try:
                kernel32.ClosePseudoConsole(hpc)
            except Exception:
                pass
        for h in (pi.hThread, pi.hProcess, in_r, in_w, out_r, out_w):
            if h and getattr(h, 'value', h):
                try:
                    kernel32.CloseHandle(h)
                except Exception:
                    pass


def _parse_agy_usage_json(raw: str) -> dict | None:
    """Parse official `agy usage --json` stdout into the privacy-safe statusLine quota snapshot schema."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    cleaned = _ANSI_RE.sub('', raw).strip()
    start = cleaned.find('{')
    end = cleaned.rfind('}')
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(cleaned[start:end + 1])
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    cmd = data.get('command') if isinstance(data.get('command'), dict) else {}
    cmd_data = cmd.get('data') if isinstance(cmd.get('data'), dict) else {}
    groups = cmd_data.get('groups') if isinstance(cmd_data.get('groups'), list) else data.get('groups')
    if not isinstance(groups, list):
        return None

    quota: dict[str, dict] = {}
    for group in groups:
        if not isinstance(group, dict):
            continue
        gname = str(group.get('name') or '').lower()
        default_prefix = '3p' if any(tok in gname for tok in ('claude', 'gpt', '3p', 'third')) else 'gemini'
        buckets = group.get('buckets')
        if not isinstance(buckets, list):
            continue
        for bucket in buckets:
            if not isinstance(bucket, dict):
                continue
            bid = str(bucket.get('id') or '').strip().lower()
            if not bid:
                win = str(bucket.get('window') or '').strip().lower()
                if win in ('5h', 'weekly'):
                    bid = f'{default_prefix}-{win}'
            if not bid:
                continue
            frac = bucket.get('remaining_fraction')
            if not isinstance(frac, (int, float)) or isinstance(frac, bool) or not math.isfinite(frac):
                continue
            entry: dict = {'remaining_fraction': frac}
            if bucket.get('reset_time') is not None:
                entry['reset_time'] = bucket.get('reset_time')
            if bucket.get('reset_in_seconds') is not None:
                entry['reset_in_seconds'] = bucket.get('reset_in_seconds')
            quota[bid] = entry
    if not quota:
        return None
    return {
        'fetched_at': time.time(),
        'plan_tier': data.get('plan_tier') or cmd_data.get('plan_tier'),
        'version': data.get('version'),
        'quota': quota,
    }


def _classify_agy_usage_error(returncode: int, stdout_text: str, stderr_text: str) -> str:
    """Classify non-success `agy usage --json` exit into honest connection health codes."""
    combined = _ANSI_RE.sub('', f'{stderr_text or ""}\n{stdout_text or ""}').lower()
    if any(tok in combined for tok in (
        'please sign in',
        'not signed in',
        'unauthenticated',
        'sign in',
        'login required',
        'unauthorized',
        'token expired',
        'invalid_grant',
    )):
        return 'ag_cli_login'
    if any(tok in combined for tok in (
        'unknown command',
        'unknown flag',
        'flags provided but not defined',
        'usage of agy',
    )):
        return 'unsupported'
    if any(tok in combined for tok in ('timeout', 'timed out', 'deadline exceeded')):
        return 'timeout'
    if any(tok in combined for tok in (
        'dial tcp',
        'no such host',
        'connection refused',
        'connection reset',
        'network',
        'proxy',
        'tls',
        'certificate',
        'unreachable',
        '502',
        '503',
        '504',
        'eof',
    )):
        return 'network'
    return 'ag_cli_error'


def fetch_agy_usage_quota(
    cli: Path | None = None,
    timeout: float = 25.0,
    cancel: threading.Event | None = None,
) -> tuple[dict | None, str]:
    """Silently query live quota via official headless `agy usage --json` (zero PTY, zero prompts, zero tokens)."""
    target = cli or find_agy_cli()
    if target is None:
        return None, 'ag_desktop_only'
    from desktop_core import atomic_json

    with _AGY_FETCH_LOCK:
        if cancel is not None and cancel.is_set():
            return None, 'cancelled'
        kwargs: dict = {
            'env': _system_proxy_env(),
            'stdin': subprocess.DEVNULL,
            'stdout': subprocess.PIPE,
            'stderr': subprocess.PIPE,
        }
        if sys.platform == 'win32':
            kwargs['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)
        try:
            proc = subprocess.Popen([str(target), 'usage', '--json'], **kwargs)
        except OSError:
            return None, 'ag_cli_error'

        out_chunks: list[bytes] = []
        err_chunks: list[bytes] = []

        def _reader(stream, bucket):
            try:
                while True:
                    chunk = stream.read(4096)
                    if not chunk:
                        break
                    bucket.append(chunk)
            except OSError:
                pass

        t_out = threading.Thread(target=_reader, args=(proc.stdout, out_chunks), name='BailongAgyUsageOut', daemon=True)
        t_err = threading.Thread(target=_reader, args=(proc.stderr, err_chunks), name='BailongAgyUsageErr', daemon=True)
        t_out.start()
        t_err.start()

        deadline = time.monotonic() + max(5.0, float(timeout))
        cancelled = False
        timed_out = False
        while proc.poll() is None:
            if cancel is not None and cancel.is_set():
                cancelled = True
                break
            if time.monotonic() >= deadline:
                timed_out = True
                break
            time.sleep(0.1)

        if cancelled or timed_out:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=1.0)
                except Exception:
                    pass
        t_out.join(timeout=1.0)
        t_err.join(timeout=1.0)
        for stream in (proc.stdout, proc.stderr):
            try:
                if stream is not None:
                    stream.close()
            except OSError:
                pass

        if cancelled:
            return None, 'cancelled'
        if timed_out:
            return None, 'timeout'

        stdout_text = b''.join(out_chunks).decode('utf-8', 'replace')
        stderr_text = b''.join(err_chunks).decode('utf-8', 'replace')
        if proc.returncode == 0:
            sanitized = _parse_agy_usage_json(stdout_text)
            if sanitized:
                try:
                    atomic_json(statusline_snapshot_path(), sanitized)
                except OSError:
                    pass
                return sanitized, 'ok'
        return None, _classify_agy_usage_error(proc.returncode or 1, stdout_text, stderr_text)


def _extract_oauth_url(text: str) -> str | None:
    """Reconstruct the Google OAuth URL from line-wrapped `agy` TUI output."""
    clean = _ANSI_RE.sub('', text or '').replace('\r\n', '\n').replace('\r', '\n')
    lines = clean.split('\n')
    start_idx = -1
    prefix = ''
    for idx, line in enumerate(lines):
        pos = line.find('https://accounts.google.com/')
        if pos < 0:
            pos = line.find('https://antigravity.google/oauth')
        if pos >= 0:
            start_idx = idx
            prefix = line[pos:].strip()
            break
    if start_idx < 0:
        return None
    parts = [prefix]
    for line in lines[start_idx + 1:]:
        stripped = line.strip()
        if not stripped:
            break
        if any(ch.isspace() for ch in stripped):
            break
        if stripped.startswith(('─', '━', '→', '(')):
            break
        if not re.match(r"^[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+$", stripped):
            break
        parts.append(stripped)
    url = ''.join(parts).rstrip('.,;)')
    if url.startswith('https://') and ('oauth' in url.lower() or 'client_id=' in url.lower()):
        return url
    return None


class AgyLoginSession:
    """Headless background controller for `agy` Google OAuth login (zero visible cmd/Terminal window)."""

    def __init__(
        self,
        cli: Path | None = None,
        token_path: Path | None = None,
        timeout: float = 300.0,
    ) -> None:
        self.cli = cli or find_agy_cli()
        self.token_path = token_path or agy_oauth_token_path()
        self.timeout = max(30.0, float(timeout))
        self._stop = threading.Event()
        self._io_lock = threading.Lock()
        self._write_fn = None
        self._thread: threading.Thread | None = None
        self.oauth_url: str | None = None

    def start(self, on_url=None, on_status=None, on_done=None) -> bool:
        if self.cli is None or not _is_runnable_cli_file(self.cli):
            if on_done:
                on_done(False, '未检测到可用的官方 agy CLI，请先安装。', None)
            return False
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run,
            args=(on_url, on_status, on_done),
            name='BailongAgyBrowserLogin',
            daemon=True,
        )
        self._thread.start()
        return True

    def submit_code(self, code: str) -> bool:
        text = (code or '').strip()
        if not text:
            return False
        with self._io_lock:
            fn = self._write_fn
            if fn is None:
                return False
            try:
                fn((text + '\r').encode('utf-8'))
                return True
            except OSError:
                return False

    def stop(self) -> None:
        self._stop.set()
        with self._io_lock:
            fn = self._write_fn
            if fn is not None:
                try:
                    fn(b'\x03\x04')
                except OSError:
                    pass
        if self._thread is not None and self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=3.0)

    def _token_mtime(self) -> float | None:
        try:
            if self.token_path.is_file():
                return self.token_path.stat().st_mtime
        except OSError:
            pass
        return None

    def _run(self, on_url, on_status, on_done) -> None:
        baseline_mtime = self._token_mtime()
        if on_status:
            on_status('正在启动 Google 浏览器登录引导…')
        if sys.platform == 'win32':
            auth_ok, err_msg = self._run_win_conpty(baseline_mtime, on_url, on_status)
        else:
            auth_ok, err_msg = self._run_posix_pty(baseline_mtime, on_url, on_status)

        if self._stop.is_set() and not auth_ok:
            if on_done:
                on_done(False, '已取消登录。', None)
            return
        if not auth_ok:
            if on_done:
                on_done(False, err_msg or '登录未完成，请重试。', None)
            return
        if on_status:
            on_status('授权已完成，正在同步账户剩余额度…')
        snap, code = fetch_agy_usage_quota(cli=self.cli, timeout=20.0, cancel=self._stop)
        if snap:
            if on_done:
                on_done(True, 'Google 账号登录成功，已同步最新剩余额度！', snap)
        elif code == 'ag_cli_login':
            if on_done:
                on_done(False, '授权似乎尚未生效，请重新点击浏览器登录完成授权。', None)
        else:
            if on_done:
                on_done(True, 'Google 账号登录成功！请稍候点击“刷新剩余额度”查看最新百分比。', None)

    def _check_chunk(self, raw_chunk: bytes, state: dict, write_fn, baseline_mtime, on_url, on_status) -> bool:
        text = raw_chunk.decode('utf-8', 'replace')
        clean_part = _ANSI_RE.sub('', text)
        state['buf'] = (state['buf'] + clean_part)[-32768:]
        low = state['buf'].lower()

        if not state['sent_enter'] and ('google oauth' in low or 'select login method' in low):
            state['saw_login'] = True
            state['sent_enter'] = True
            time.sleep(0.2)
            try:
                write_fn(b'\r')
                if on_status:
                    on_status('已选择 Google 账号授权，正在打开浏览器…')
            except OSError:
                pass

        if not state['url_sent']:
            url = _extract_oauth_url(state['buf'])
            if url:
                state['saw_login'] = True
                state['url_sent'] = True
                self.oauth_url = url
                if on_url:
                    on_url(url)
                if on_status:
                    on_status('已在浏览器打开 Google 登录页；请在浏览器点击同意授权。若网页显示授权码，可粘贴到下方提交。')

        cur_mtime = self._token_mtime()
        if cur_mtime is not None and (baseline_mtime is None or cur_mtime > baseline_mtime + 1e-6):
            return True
        if any(tok in low for tok in ('signed in successfully', 'successfully signed in', 'authentication successful')):
            return True
        return False

    def _run_posix_pty(self, baseline_mtime, on_url, on_status) -> tuple[bool, str]:
        import fcntl
        import pty
        import struct
        import termios

        master, slave = pty.openpty()
        proc = None
        state = {'buf': '', 'sent_enter': False, 'url_sent': False, 'saw_login': False}
        auth_ok = False
        err_msg = ''
        try:
            try:
                fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 50, 160, 0, 0))
            except OSError:
                pass
            env = _system_proxy_env()
            env.setdefault('TERM', 'xterm-256color')
            with tempfile.TemporaryDirectory(prefix='bailong-agy-login-') as tmp:
                proc = subprocess.Popen(
                    [str(self.cli)],
                    cwd=tmp,
                    env=env,
                    stdin=slave,
                    stdout=slave,
                    stderr=slave,
                    close_fds=True,
                )
                os.close(slave)
                slave = -1

                def _write(data: bytes) -> None:
                    os.write(master, data)

                with self._io_lock:
                    self._write_fn = _write

                started = time.monotonic()
                deadline = started + self.timeout
                while time.monotonic() < deadline and not self._stop.is_set():
                    rlist, _, _ = select.select([master], [], [], 0.25)
                    if rlist:
                        try:
                            chunk = os.read(master, 4096)
                            if not chunk:
                                break
                            if self._check_chunk(chunk, state, _write, baseline_mtime, on_url, on_status):
                                auth_ok = True
                                break
                        except OSError:
                            break
                    cur_mtime = self._token_mtime()
                    if cur_mtime is not None and (baseline_mtime is None or cur_mtime > baseline_mtime + 1e-6):
                        auth_ok = True
                        break
                    if not state['saw_login'] and time.monotonic() - started > 4.0 and baseline_mtime is not None:
                        auth_ok = True
                        break
                    if proc.poll() is not None:
                        cur_mtime = self._token_mtime()
                        if cur_mtime is not None and (baseline_mtime is None or cur_mtime > baseline_mtime + 1e-6):
                            auth_ok = True
                        elif proc.returncode == 0 and state['saw_login']:
                            auth_ok = True
                        else:
                            err_msg = '官方 agy 登录进程已提前退出，请重试。'
                        break
                if not auth_ok and not err_msg and not self._stop.is_set():
                    err_msg = '等待浏览器登录超时，请重新点击登录。'
        except OSError as exc:
            err_msg = f'无法启动 agy 登录引导：{exc}'
        finally:
            with self._io_lock:
                self._write_fn = None
            if slave >= 0:
                try:
                    os.close(slave)
                except OSError:
                    pass
            if proc is not None and proc.poll() is None:
                try:
                    os.write(master, b'\x03\x04')
                    proc.wait(timeout=1.5)
                except Exception:
                    try:
                        proc.terminate()
                        proc.wait(timeout=1.5)
                    except Exception:
                        try:
                            proc.kill()
                        except OSError:
                            pass
            try:
                os.close(master)
            except OSError:
                pass
        return auth_ok, err_msg

    def _run_win_conpty(self, baseline_mtime, on_url, on_status) -> tuple[bool, str]:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        if not hasattr(kernel32, 'CreatePseudoConsole'):
            return False, '当前 Windows 版本不支持无窗口 ConPTY，请点击下方“打开终端手动登录”。'

        PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE = 0x00020016
        EXTENDED_STARTUPINFO_PRESENT = 0x00080000
        CREATE_NO_WINDOW = 0x08000000
        CREATE_UNICODE_ENVIRONMENT = 0x00000400

        class _COORD(ctypes.Structure):
            _fields_ = [('X', ctypes.c_short), ('Y', ctypes.c_short)]

        class _STARTUPINFOW(ctypes.Structure):
            _fields_ = [
                ('cb', wintypes.DWORD), ('lpReserved', wintypes.LPWSTR),
                ('lpDesktop', wintypes.LPWSTR), ('lpTitle', wintypes.LPWSTR),
                ('dwX', wintypes.DWORD), ('dwY', wintypes.DWORD),
                ('dwXSize', wintypes.DWORD), ('dwYSize', wintypes.DWORD),
                ('dwXCountChars', wintypes.DWORD), ('dwYCountChars', wintypes.DWORD),
                ('dwFillAttribute', wintypes.DWORD), ('dwFlags', wintypes.DWORD),
                ('wShowWindow', wintypes.WORD), ('cbReserved2', wintypes.WORD),
                ('lpReserved2', ctypes.c_void_p), ('hStdInput', wintypes.HANDLE),
                ('hStdOutput', wintypes.HANDLE), ('hStdError', wintypes.HANDLE),
            ]

        class _STARTUPINFOEXW(ctypes.Structure):
            _fields_ = [('StartupInfo', _STARTUPINFOW), ('lpAttributeList', ctypes.c_void_p)]

        class _PROCESS_INFORMATION(ctypes.Structure):
            _fields_ = [
                ('hProcess', wintypes.HANDLE), ('hThread', wintypes.HANDLE),
                ('dwProcessId', wintypes.DWORD), ('dwThreadId', wintypes.DWORD),
            ]

        kernel32.CreatePipe.argtypes = [ctypes.POINTER(wintypes.HANDLE), ctypes.POINTER(wintypes.HANDLE), ctypes.c_void_p, wintypes.DWORD]
        kernel32.CreatePipe.restype = wintypes.BOOL
        kernel32.CreatePseudoConsole.argtypes = [_COORD, wintypes.HANDLE, wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
        kernel32.CreatePseudoConsole.restype = ctypes.c_long
        kernel32.ClosePseudoConsole.argtypes = [ctypes.c_void_p]
        kernel32.ClosePseudoConsole.restype = None
        kernel32.InitializeProcThreadAttributeList.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_size_t)]
        kernel32.InitializeProcThreadAttributeList.restype = wintypes.BOOL
        kernel32.UpdateProcThreadAttribute.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p]
        kernel32.UpdateProcThreadAttribute.restype = wintypes.BOOL
        kernel32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
        kernel32.DeleteProcThreadAttributeList.restype = None
        kernel32.CreateProcessW.argtypes = [
            wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
            wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
            ctypes.POINTER(_STARTUPINFOEXW), ctypes.POINTER(_PROCESS_INFORMATION),
        ]
        kernel32.CreateProcessW.restype = wintypes.BOOL
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel32.TerminateProcess.restype = wintypes.BOOL
        kernel32.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        kernel32.ReadFile.restype = wintypes.BOOL
        kernel32.WriteFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        kernel32.WriteFile.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        in_r, in_w = wintypes.HANDLE(), wintypes.HANDLE()
        out_r, out_w = wintypes.HANDLE(), wintypes.HANDLE()
        if not kernel32.CreatePipe(ctypes.byref(in_r), ctypes.byref(in_w), None, 0):
            return False, '无法创建后台登录管道。'
        if not kernel32.CreatePipe(ctypes.byref(out_r), ctypes.byref(out_w), None, 0):
            kernel32.CloseHandle(in_r)
            kernel32.CloseHandle(in_w)
            return False, '无法创建后台登录输出管道。'

        hpc = ctypes.c_void_p()
        attr_buf = None
        pi = _PROCESS_INFORMATION()
        state = {'buf': '', 'sent_enter': False, 'url_sent': False, 'saw_login': False}
        auth_ok_evt = threading.Event()
        err_msg = ''
        try:
            hr = kernel32.CreatePseudoConsole(_COORD(160, 50), in_r, out_w, 0, ctypes.byref(hpc))
            if hr != 0 or not hpc.value:
                return False, '无法初始化 Windows ConPTY 后台登录。'
            kernel32.CloseHandle(in_r)
            in_r = wintypes.HANDLE()
            kernel32.CloseHandle(out_w)
            out_w = wintypes.HANDLE()

            size = ctypes.c_size_t(0)
            kernel32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
            attr_buf = ctypes.create_string_buffer(size.value)
            if not kernel32.InitializeProcThreadAttributeList(attr_buf, 1, 0, ctypes.byref(size)):
                return False, '无法初始化进程属性。'
            if not kernel32.UpdateProcThreadAttribute(
                attr_buf, 0, PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE, hpc, ctypes.sizeof(ctypes.c_void_p), None, None
            ):
                return False, '无法绑定后台终端属性。'

            si = _STARTUPINFOEXW()
            si.StartupInfo.cb = ctypes.sizeof(_STARTUPINFOEXW)
            si.lpAttributeList = ctypes.cast(attr_buf, ctypes.c_void_p)
            env = _system_proxy_env()
            env_block = '\0'.join(f'{k}={v}' for k, v in env.items()) + '\0\0'
            env_buf = ctypes.create_unicode_buffer(env_block)
            cmdline = ctypes.create_unicode_buffer(subprocess.list2cmdline([str(self.cli)]))

            with tempfile.TemporaryDirectory(prefix='bailong-agy-login-') as tmp:
                ok = kernel32.CreateProcessW(
                    None, cmdline, None, None, False,
                    EXTENDED_STARTUPINFO_PRESENT | CREATE_NO_WINDOW | CREATE_UNICODE_ENVIRONMENT,
                    ctypes.cast(env_buf, ctypes.c_void_p), tmp, ctypes.byref(si), ctypes.byref(pi),
                )
                if not ok:
                    return False, '无法后台启动 agy 登录进程。'

                def _write(data: bytes) -> None:
                    written = wintypes.DWORD(0)
                    kernel32.WriteFile(in_w, data, len(data), ctypes.byref(written), None)

                with self._io_lock:
                    self._write_fn = _write

                stop_drain = threading.Event()

                def _drain() -> None:
                    buf = ctypes.create_string_buffer(4096)
                    read_n = wintypes.DWORD(0)
                    while not stop_drain.is_set():
                        if not kernel32.ReadFile(out_r, buf, 4096, ctypes.byref(read_n), None) or read_n.value == 0:
                            break
                        if self._check_chunk(buf.raw[:read_n.value], state, _write, baseline_mtime, on_url, on_status):
                            auth_ok_evt.set()
                            break

                drainer = threading.Thread(target=_drain, name='BailongAgyLoginWinDrain', daemon=True)
                drainer.start()

                started = time.monotonic()
                deadline = started + self.timeout
                while time.monotonic() < deadline and not self._stop.is_set() and not auth_ok_evt.is_set():
                    cur_mtime = self._token_mtime()
                    if cur_mtime is not None and (baseline_mtime is None or cur_mtime > baseline_mtime + 1e-6):
                        auth_ok_evt.set()
                        break
                    if not state['saw_login'] and time.monotonic() - started > 4.0 and baseline_mtime is not None:
                        auth_ok_evt.set()
                        break
                    if kernel32.WaitForSingleObject(pi.hProcess, 200) == 0:
                        cur_mtime = self._token_mtime()
                        if cur_mtime is not None and (baseline_mtime is None or cur_mtime > baseline_mtime + 1e-6):
                            auth_ok_evt.set()
                        else:
                            err_msg = '官方 agy 登录进程已提前退出，请重试。'
                        break

                stop_drain.set()
                if pi.hProcess and kernel32.WaitForSingleObject(pi.hProcess, 0) != 0:
                    _write(b'\x03\x04')
                    if kernel32.WaitForSingleObject(pi.hProcess, 1500) != 0:
                        kernel32.TerminateProcess(pi.hProcess, 0)
                        kernel32.WaitForSingleObject(pi.hProcess, 1500)
                if not auth_ok_evt.is_set() and not err_msg and not self._stop.is_set():
                    err_msg = '等待浏览器登录超时，请重新点击登录。'
                return auth_ok_evt.is_set(), err_msg
        except Exception as exc:
            return False, f'后台登录引导异常：{exc}'
        finally:
            with self._io_lock:
                self._write_fn = None
            if attr_buf is not None:
                try:
                    kernel32.DeleteProcThreadAttributeList(attr_buf)
                except Exception:
                    pass
            if hpc.value:
                try:
                    kernel32.ClosePseudoConsole(hpc)
                except Exception:
                    pass
            for h in (pi.hThread, pi.hProcess, in_r, in_w, out_r, out_w):
                if h and getattr(h, 'value', h):
                    try:
                        kernel32.CloseHandle(h)
                    except Exception:
                        pass


def fetch_agy_statusline_quota(
    timeout: float = 18.0,
    cancel: threading.Event | None = None,
    cli: Path | None = None,
) -> dict | None:
    """Fallback: silently query live quota via official `agy --settings` ephemeral statusLine (zero prompts, zero tokens)."""
    cli = cli or find_agy_cli()
    if cli is None:
        return None
    from desktop_core import atomic_json

    with _AGY_FETCH_LOCK:
        if cancel is not None and cancel.is_set():
            return None
        with tempfile.TemporaryDirectory(prefix='bailong-agy-') as tmp:
            out_file = Path(tmp) / 'statusline.json'
            if sys.platform == 'win32':
                cap_script = Path(tmp) / 'capture.ps1'
                cap_script.write_text(_win_statusline_capture_ps1(out_file), encoding='utf-8')
                status_cmd = f'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "{cap_script}"'
            else:
                py = '/usr/bin/python3' if Path('/usr/bin/python3').is_file() else sys.executable
                cap_script = Path(tmp) / 'capture.py'
                cap_script.write_text(
                    'import os, pathlib, sys\n'
                    'data = sys.stdin.read()\n'
                    f'dst = pathlib.Path({str(out_file)!r})\n'
                    'tmp = dst.with_suffix(".tmp")\n'
                    'tmp.write_text(data, encoding="utf-8")\n'
                    'os.replace(tmp, dst)\n'
                    'print("ok")\n',
                    encoding='utf-8',
                )
                status_cmd = f'"{py}" "{cap_script}"'

            settings_file = Path(tmp) / 'settings.json'
            settings_file.write_text(json.dumps({
                'statusLine': {
                    'type': 'command',
                    'command': status_cmd,
                    'enabled': True,
                },
                'altScreenMode': 'never',
                'trustedWorkspaces': [tmp],
            }), encoding='utf-8')

            if sys.platform == 'win32':
                got = _run_agy_windows_conpty(cli, settings_file, tmp, out_file, _system_proxy_env(), timeout, cancel)
            else:
                import pty
                master, slave = pty.openpty()
                proc = None
                got = None
                try:
                    proc = subprocess.Popen(
                        [str(cli), '--settings', str(settings_file)],
                        cwd=tmp,
                        env=_system_proxy_env(),
                        stdin=slave,
                        stdout=slave,
                        stderr=slave,
                        close_fds=True,
                    )
                    os.close(slave)
                    slave = -1
                    deadline = time.monotonic() + max(4.0, float(timeout))
                    while time.monotonic() < deadline:
                        if cancel is not None and cancel.is_set():
                            break
                        rlist, _, _ = select.select([master], [], [], 0.2)
                        if rlist:
                            try:
                                chunk = os.read(master, 4096)
                                if not chunk and proc.poll() is not None:
                                    break
                            except OSError:
                                break
                        if out_file.is_file():
                            try:
                                parsed = json.loads(out_file.read_text(encoding='utf-8'))
                                if isinstance(parsed, dict) and isinstance(parsed.get('quota'), dict) and parsed['quota']:
                                    got = parsed
                                    break
                            except (OSError, ValueError):
                                pass
                        if proc.poll() is not None:
                            break
                except OSError:
                    got = None
                finally:
                    if slave >= 0:
                        try:
                            os.close(slave)
                        except OSError:
                            pass
                    if proc is not None and proc.poll() is None:
                        try:
                            os.write(master, b'\x04\x04')
                            proc.wait(timeout=2.0)
                        except Exception:
                            try:
                                proc.terminate()
                                proc.wait(timeout=2.0)
                            except Exception:
                                try:
                                    proc.kill()
                                except OSError:
                                    pass
                    try:
                        os.close(master)
                    except OSError:
                        pass

        if not got:
            return None
        # Persist only privacy-safe quota fields (no email/cwd/transcript path).
        sanitized = {
            'fetched_at': time.time(),
            'plan_tier': got.get('plan_tier'),
            'version': got.get('version'),
            'quota': got.get('quota'),
        }
        try:
            atomic_json(statusline_snapshot_path(), sanitized)
        except OSError:
            pass
        return sanitized


def antigravity_app_paths() -> list[Path]:
    if sys.platform == 'darwin':
        candidates = [
            Path('/Applications/Antigravity.app'),
            Path.home() / 'Applications' / 'Antigravity.app',
            Path('/Applications/Antigravity IDE.app'),
            Path.home() / 'Applications' / 'Antigravity IDE.app',
        ]
        return [p for p in candidates if p.is_dir()]
    if sys.platform == 'win32':
        local = Path(os.environ.get('LOCALAPPDATA', str(Path.home() / 'AppData' / 'Local')))
        pf = Path(os.environ.get('ProgramFiles', r'C:\Program Files'))
        candidates = [
            local / 'Programs' / 'Antigravity' / 'Antigravity.exe',
            local / 'Antigravity' / 'Antigravity.exe',
            pf / 'Antigravity' / 'Antigravity.exe',
            local / 'Programs' / 'Antigravity IDE' / 'Antigravity IDE.exe',
        ]
        return [p for p in candidates if p.is_file()]
    return []


def antigravity_desktop_open() -> bool | None:
    if sys.platform not in ('darwin', 'win32'):
        return None
    try:
        import psutil
        for proc in psutil.process_iter(['name', 'exe']):
            try:
                name = (proc.info.get('name') or '').lower()
                exe = (proc.info.get('exe') or '').lower().replace('\\', '/')
                if sys.platform == 'win32':
                    if name in ('antigravity.exe', 'antigravity ide.exe') or '/antigravity/antigravity.exe' in exe:
                        return True
                else:
                    if 'antigravity' in name or '/antigravity.app/' in exe or '/antigravity ide.app/' in exe:
                        return True
            except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
                continue
        return False
    except Exception:
        if sys.platform == 'darwin':
            try:
                done = subprocess.run(['pgrep', '-fi', 'Antigravity.app'], capture_output=True, timeout=2)
                return done.returncode == 0
            except OSError:
                return None
        return None


def open_antigravity() -> bool:
    if sys.platform == 'darwin':
        for app in antigravity_app_paths():
            try:
                done = subprocess.run(['open', '-a', str(app)], capture_output=True, timeout=5)
                if done.returncode == 0:
                    return True
            except (OSError, subprocess.TimeoutExpired):
                continue
        try:
            done = subprocess.run(['open', '-a', 'Antigravity'], capture_output=True, timeout=5)
            return done.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False
    if sys.platform == 'win32':
        for app in antigravity_app_paths():
            try:
                subprocess.Popen([str(app)], creationflags=0x08000000)
                return True
            except OSError:
                continue
        try:
            os.startfile('Antigravity')  # type: ignore[attr-defined]
            return True
        except OSError:
            return False
    return False


def _win_hook_bridge_ps1() -> str:
    return (
        "param([string]$Event = 'unknown', [string]$OutPath = '', [string]$Marker = '')\n"
        "$ErrorActionPreference = 'SilentlyContinue'\n"
        "if (-not $OutPath) { $OutPath = Join-Path $env:LOCALAPPDATA 'BailongEnhanced\\antigravity-events.jsonl' }\n"
        "$raw = ''\n"
        "try { if ([Console]::IsInputRedirected) { $raw = [Console]::In.ReadToEnd() } } catch {}\n"
        "$payload = @{}\n"
        "try { if ($raw.Trim()) { $parsed = $raw | ConvertFrom-Json; if ($parsed) { $payload = $parsed } } } catch {}\n"
        "$cid = ''\n"
        "if ($payload.conversation_id) { $cid = [string]$payload.conversation_id }\n"
        "elseif ($env:ANTIGRAVITY_CONVERSATION_ID) { $cid = [string]$env:ANTIGRAVITY_CONVERSATION_ID }\n"
        "$tool = ''\n"
        "if ($payload.tool_name) { $tool = [string]$payload.tool_name }\n"
        "elseif ($payload.name) { $tool = [string]$payload.name }\n"
        "$st = ''\n"
        "if ($payload.status) { $st = [string]$payload.status }\n"
        "$ts = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000.0\n"
        "$rec = @{ ts = $ts; event = $Event; conversation_id = $cid.Substring(0, [Math]::Min(96, $cid.Length)); tool_name = $tool.Substring(0, [Math]::Min(64, $tool.Length)); status = $st.Substring(0, [Math]::Min(32, $st.Length)) }\n"
        "$json = $rec | ConvertTo-Json -Compress\n"
        "$dir = Split-Path -Parent $OutPath\n"
        "if ($dir -and -not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }\n"
        "$lines = @()\n"
        "if (Test-Path $OutPath) { $lines = @(Get-Content -Path $OutPath -Encoding UTF8 | Select-Object -Last 199) }\n"
        "$lines += $json\n"
        "$tmp = $OutPath + '.tmp'\n"
        "[IO.File]::WriteAllText($tmp, (($lines -join \"`n\") + \"`n\"), [Text.UTF8Encoding]::new($false))\n"
        "Move-Item -Force -Path $tmp -Destination $OutPath\n"
    )


def _hook_bridge_source() -> str:
    return (
        '#!/usr/bin/env python3\n'
        '"""Lightweight read-only Antigravity hook notifier for Bailong pet."""\n'
        'import json, os, sys, time\n'
        'from pathlib import Path\n'
        'event = sys.argv[1] if len(sys.argv) > 1 else "unknown"\n'
        'out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path.home() / "Library/Application Support/BailongEnhanced/antigravity-events.jsonl"\n'
        'raw = ""\n'
        'try:\n'
        '    if not sys.stdin.isatty():\n'
        '        raw = sys.stdin.read(65536)\n'
        'except Exception:\n'
        '    raw = ""\n'
        'payload = {}\n'
        'try:\n'
        '    parsed = json.loads(raw) if raw.strip() else {}\n'
        '    if isinstance(parsed, dict):\n'
        '        payload = parsed\n'
        'except Exception:\n'
        '    payload = {}\n'
        'record = {\n'
        '    "ts": time.time(),\n'
        '    "event": event,\n'
        '    "conversation_id": str(payload.get("conversation_id") or os.environ.get("ANTIGRAVITY_CONVERSATION_ID") or "")[:96],\n'
        '    "tool_name": str(payload.get("tool_name") or payload.get("name") or "")[:64],\n'
        '    "status": str(payload.get("status") or "")[:32],\n'
        '}\n'
        'try:\n'
        '    out.parent.mkdir(parents=True, exist_ok=True)\n'
        '    lines = out.read_text(encoding="utf-8").splitlines()[-199:] if out.exists() else []\n'
        '    lines.append(json.dumps(record, ensure_ascii=False))\n'
        '    tmp = out.with_suffix(".tmp")\n'
        '    tmp.write_text("\\n".join(lines) + "\\n", encoding="utf-8")\n'
        '    os.replace(tmp, out)\n'
        'except Exception:\n'
        '    pass\n'
    )


def _is_our_hook(entry: object) -> bool:
    if not isinstance(entry, dict):
        return False
    cmd = str(entry.get('command') or '')
    if HOOK_MARKER in cmd or 'antigravity-hook-bridge.py' in cmd or 'antigravity-hook-bridge.ps1' in cmd:
        return True
    nested = entry.get('hooks')
    if isinstance(nested, list):
        return any(_is_our_hook(item) for item in nested)
    return False


def hooks_installed(config_path: Path | None = None) -> bool:
    path = config_path or hooks_config_path()
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return False
    hooks = data.get('hooks') if isinstance(data, dict) else None
    if not isinstance(hooks, dict):
        return False
    return any(isinstance(entries, list) and any(_is_our_hook(e) for e in entries) for entries in hooks.values())


def configure_hooks(enable: bool, config_path: Path | None = None) -> bool:
    """Safely merge or remove Bailong lifecycle hooks inside ~/.gemini/config/hooks.json without touching other hooks."""
    from desktop_core import atomic_json

    path = config_path or hooks_config_path()
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}

    hooks = data.get('hooks')
    if not isinstance(hooks, dict):
        hooks = {}

    for ev in list(hooks.keys()):
        entries = hooks.get(ev)
        if isinstance(entries, list):
            cleaned = [e for e in entries if not _is_our_hook(e)]
            if cleaned:
                hooks[ev] = cleaned
            else:
                hooks.pop(ev, None)

    if enable:
        script = hook_bridge_script_path()
        script.parent.mkdir(parents=True, exist_ok=True)
        events_file = hook_events_path()
        if sys.platform == 'win32':
            script.write_text(_win_hook_bridge_ps1(), encoding='utf-8')
            for ev in HOOK_EVENTS:
                cmd = f'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "{script}" -Event {ev} -OutPath "{events_file}" -Marker {HOOK_MARKER}'
                entry: dict
                if ev in ('PreToolUse', 'PostToolUse'):
                    entry = {'matcher': '.*', 'hooks': [{'type': 'command', 'command': cmd}]}
                else:
                    entry = {'type': 'command', 'command': cmd}
                existing = hooks.get(ev)
                if not isinstance(existing, list):
                    existing = []
                existing.append(entry)
                hooks[ev] = existing
        else:
            script.write_text(_hook_bridge_source(), encoding='utf-8')
            try:
                script.chmod(0o755)
            except OSError:
                pass
            py = '/usr/bin/python3' if Path('/usr/bin/python3').is_file() else 'python3'
            for ev in HOOK_EVENTS:
                cmd = f'{py} "{script}" {ev} "{events_file}" # {HOOK_MARKER}'
                entry = (
                    {'matcher': '.*', 'hooks': [{'type': 'command', 'command': cmd}]}
                    if ev in ('PreToolUse', 'PostToolUse')
                    else {'type': 'command', 'command': cmd}
                )
                existing = hooks.get(ev)
                if not isinstance(existing, list):
                    existing = []
                existing.append(entry)
                hooks[ev] = existing

    data['hooks'] = hooks
    atomic_json(path, data)
    return enable


def _parse_reset_after(text: str, stamp: float) -> float | None:
    if not isinstance(text, str) or 'reset after' not in text.lower():
        return None
    m = _RESET_AFTER_RE.search(text)
    if not m:
        return None
    days = int(m.group(1) or 0)
    hours = int(m.group(2) or 0)
    mins = int(m.group(3) or 0)
    secs = int(m.group(4) or 0)
    delta = days * 86400 + hours * 3600 + mins * 60 + secs
    if delta <= 0:
        return None
    return stamp + delta


def _extract_user_title(content: str) -> str:
    if not isinstance(content, str):
        return ''
    m = _USER_REQ_RE.search(content)
    raw = m.group(1) if m else content
    return clean_text(raw, 42)


def _discover_transcripts(home: Path, limit: int | None = None) -> list[Path]:
    roots = [home / 'brain']
    # Unify Desktop & official CLI transcripts when using the default ~/.gemini/antigravity home.
    default_home = (Path.home() / '.gemini' / 'antigravity').resolve()
    if home == default_home:
        cli_brain = (Path.home() / '.gemini' / 'antigravity-cli' / 'brain').resolve()
        if cli_brain.is_dir() and cli_brain not in roots:
            roots.append(cli_brain)
    found: list[tuple[float, Path]] = []
    seen: set[str] = set()
    for brain in roots:
        if not brain.is_dir():
            continue
        try:
            for entry in brain.iterdir():
                if not entry.is_dir():
                    continue
                tf = entry / '.system_generated' / 'logs' / 'transcript.jsonl'
                try:
                    if tf.is_file():
                        resolved = str(tf.resolve())
                        if resolved in seen:
                            continue
                        seen.add(resolved)
                        found.append((tf.stat().st_mtime, tf))
                except OSError:
                    continue
        except OSError:
            continue
    found.sort(key=lambda item: item[0], reverse=True)
    files = [p for _, p in found]
    return files[:limit] if limit is not None else files


def _parse_statusline_windows(payload: dict, bucket: str = 'gemini', fetched_at: float | None = None) -> list[dict]:
    quota = payload.get('quota') if isinstance(payload, dict) else None
    if not isinstance(quota, dict):
        return []
    prefix = '3p' if bucket == '3p' else 'gemini'
    base_ts = float(fetched_at or payload.get('fetched_at') or time.time())
    plan = payload.get('plan_tier')
    windows: list[dict] = []
    for key, label in ((f'{prefix}-5h', '5小时'), (f'{prefix}-weekly', '一周')):
        item = quota.get(key)
        if not isinstance(item, dict):
            continue
        frac = item.get('remaining_fraction')
        if isinstance(frac, (int, float)) and not isinstance(frac, bool) and math.isfinite(frac):
            rem = round(max(0.0, min(100.0, float(frac) * 100.0)), 1)
        else:
            rem = None
        reset_raw = item.get('reset_time')
        resets_at = safe_time(reset_raw) if reset_raw else None
        if resets_at is not None and resets_at <= 86400:
            resets_at = None
        if resets_at is None:
            in_sec = item.get('reset_in_seconds')
            if isinstance(in_sec, (int, float)) and not isinstance(in_sec, bool) and in_sec > 0:
                resets_at = base_ts + float(in_sec)
        w_dict: dict = {'name': label, 'remaining': rem, 'resetsAt': resets_at, 'bucket': prefix}
        if resets_at is None and rem is not None and rem >= 99.9:
            w_dict['full_unused'] = True
        if plan:
            w_dict['plan'] = str(plan)[:40].lower()
        windows.append(w_dict)
    return windows


def _read_cached_statusline(max_age: float = 6 * 3600) -> tuple[dict | None, float]:
    sl_path = statusline_snapshot_path()
    if not sl_path.is_file():
        return None, 0.0
    try:
        st = sl_path.stat()
        age = max(0.0, time.time() - st.st_mtime)
        if age > max_age:
            return None, age
        payload = json.loads(sl_path.read_text(encoding='utf-8'))
        if isinstance(payload, dict) and isinstance(payload.get('quota'), dict) and payload['quota']:
            return payload, age
    except (OSError, ValueError, TypeError):
        pass
    return None, 0.0


def _cm_pool_prefix(pool_key: object) -> str | None:
    low = str(pool_key or '').strip().lower()
    if not low:
        return None
    if any(tok in low for tok in ('3p', 'claude', 'gpt', 'sonnet', 'opus')):
        return '3p'
    if 'gemini' in low or 'orchestrator' in low:
        return 'gemini'
    return None


def _cm_window_key(raw: object) -> str | None:
    low = str(raw or '').strip().lower()
    if low == '5h' or '5h' in low or 'five' in low:
        return '5h'
    if low in ('weekly', '7d') or 'week' in low or '7d' in low:
        return 'weekly'
    return None


def read_context_meter_quota(max_age: float = 12 * 3600) -> tuple[dict | None, float]:
    """Read privacy-safe quota-only projection from AntigravityContextMeter (`accounts_v1.json` / `task_quota_history_v1.json`).

    Strictly discards all emails, tokens, and credentials — extracts only remaining fractions, reset timestamps, and tier label.
    """
    state_dir = context_meter_state_dir()
    now = time.time()

    # 1. Primary: active account quotaSnapshot in accounts_v1.json (quota-only fields)
    acc_file = state_dir / 'accounts_v1.json'
    if acc_file.is_file():
        try:
            raw = json.loads(acc_file.read_text(encoding='utf-8'))
            if isinstance(raw, dict):
                active_key = str(raw.get('activeAccountEmail') or '').strip().lower()
                accs = raw.get('accounts')
                rec = None
                if isinstance(accs, dict):
                    if active_key:
                        for k, v in accs.items():
                            if isinstance(v, dict) and (str(k).strip().lower() == active_key or str(v.get('email') or '').strip().lower() == active_key):
                                rec = v
                                break
                    if rec is None:
                        candidates = [v for v in accs.values() if isinstance(v, dict) and isinstance(v.get('quotaSnapshot'), dict)]
                        candidates.sort(key=lambda item: float(item.get('lastQuotaUpdatedAtMs') or (item.get('quotaSnapshot') or {}).get('fetchedAtMs') or 0), reverse=True)
                        rec = candidates[0] if candidates else None
                elif isinstance(accs, list):
                    for item in accs:
                        if isinstance(item, dict) and (item.get('isActive') or (active_key and str(item.get('email') or '').strip().lower() == active_key)):
                            rec = item
                            break
                    if rec is None:
                        candidates = [item for item in accs if isinstance(item, dict) and isinstance(item.get('quotaSnapshot'), dict)]
                        candidates.sort(key=lambda item: float(item.get('lastQuotaUpdatedAtMs') or (item.get('quotaSnapshot') or {}).get('fetchedAtMs') or 0), reverse=True)
                        rec = candidates[0] if candidates else None

                snap = rec.get('quotaSnapshot') if isinstance(rec, dict) else None
                if isinstance(snap, dict) and not snap.get('staleDiscarded') and not snap.get('accountIdentityMismatch') and snap.get('dataFreshness') != 'error_fallback':
                    fetched_ms = snap.get('fetchedAtMs') or (rec.get('lastQuotaUpdatedAtMs') if isinstance(rec, dict) else None)
                    fetched_at = (float(fetched_ms) / 1000.0) if isinstance(fetched_ms, (int, float)) and fetched_ms > 1e11 else acc_file.stat().st_mtime
                    age = max(0.0, now - fetched_at)
                    if age <= max_age:
                        quota: dict[str, dict] = {}
                        for pool in (snap.get('pools') or []):
                            if not isinstance(pool, dict) or pool.get('noPermission'):
                                continue
                            prefix = _cm_pool_prefix(pool.get('poolKey') or pool.get('title'))
                            if not prefix:
                                continue
                            for b in (pool.get('buckets') or []):
                                if not isinstance(b, dict):
                                    continue
                                wk = _cm_window_key(b.get('windowKey') or b.get('window') or b.get('bucketId'))
                                if not wk:
                                    continue
                                frac = b.get('remainingFraction')
                                if not isinstance(frac, (int, float)) or isinstance(frac, bool) or not math.isfinite(frac):
                                    continue
                                entry: dict = {'remaining_fraction': max(0.0, min(1.0, float(frac)))}
                                reset_iso = b.get('resetTimeIso') or b.get('resetTime')
                                if isinstance(reset_iso, str) and reset_iso.strip():
                                    entry['reset_time'] = reset_iso.strip()
                                quota[f'{prefix}-{wk}'] = entry
                        if quota:
                            plan = rec.get('tierName') or (snap.get('planStatus') or {}).get('tierName') if isinstance(rec, dict) else None
                            payload = {
                                'fetched_at': fetched_at,
                                'plan_tier': str(plan)[:40] if plan else None,
                                'version': 'context-meter',
                                'quota': quota,
                            }
                            return payload, age
        except (OSError, ValueError, TypeError):
            pass

    # 2. Secondary: credential-free task_quota_history_v1.json
    hist_file = state_dir / 'task_quota_history_v1.json'
    if hist_file.is_file():
        try:
            raw = json.loads(hist_file.read_text(encoding='utf-8'))
            if isinstance(raw, dict):
                best_per_key: dict[str, tuple[float, dict]] = {}
                for sess in (raw.get('sessions') or []):
                    if not isinstance(sess, dict):
                        continue
                    s_recency = float(sess.get('recencyMs') or 0) / 1000.0
                    for entry in (sess.get('entries') or []):
                        if not isinstance(entry, dict):
                            continue
                        prefix = _cm_pool_prefix(entry.get('poolKey'))
                        if not prefix:
                            continue
                        wins = entry.get('windows')
                        if not isinstance(wins, dict):
                            continue
                        for wk_raw, w_obj in wins.items():
                            if not isinstance(w_obj, dict):
                                continue
                            wk = _cm_window_key(wk_raw or w_obj.get('windowKey'))
                            if not wk:
                                continue
                            frac = w_obj.get('afterFraction')
                            if frac is None and isinstance(w_obj.get('afterPct'), (int, float)):
                                frac = float(w_obj['afterPct']) / 100.0
                            if not isinstance(frac, (int, float)) or isinstance(frac, bool) or not math.isfinite(frac):
                                continue
                            ts_ms = w_obj.get('settledAtMs') or w_obj.get('afterAtMs') or raw.get('savedAtMs') or 0
                            ts = (float(ts_ms) / 1000.0) if isinstance(ts_ms, (int, float)) and ts_ms > 1e11 else (s_recency or hist_file.stat().st_mtime)
                            key = f'{prefix}-{wk}'
                            prev = best_per_key.get(key)
                            if prev is None or ts >= prev[0]:
                                rec_q: dict = {'remaining_fraction': max(0.0, min(1.0, float(frac)))}
                                reset_iso = w_obj.get('afterResetTimeIso') or w_obj.get('resetTimeIso')
                                if isinstance(reset_iso, str) and reset_iso.strip():
                                    rec_q['reset_time'] = reset_iso.strip()
                                best_per_key[key] = (ts, rec_q)
                if best_per_key:
                    freshest_ts = max(ts for ts, _ in best_per_key.values())
                    age = max(0.0, now - freshest_ts)
                    if age <= max_age:
                        return {
                            'fetched_at': freshest_ts,
                            'plan_tier': None,
                            'version': 'context-meter-history',
                            'quota': {k: v for k, (_, v) in best_per_key.items()},
                        }, age
        except (OSError, ValueError, TypeError):
            pass

    return None, 0.0


def read_antigravity_all_groups() -> dict[str, list[dict]]:
    """Return both Gemini and Claude/GPT quota groups from the freshest local statusLine or Context Meter snapshot."""
    payload, age = _read_cached_statusline(max_age=24 * 3600)
    cm_payload, cm_age = read_context_meter_quota(max_age=24 * 3600)
    if cm_payload and (not payload or cm_age < age):
        payload = cm_payload
    if not payload:
        return {}
    fetched_at = float(payload.get('fetched_at') or time.time())
    groups: dict[str, list[dict]] = {}
    for bucket in ('gemini', '3p'):
        wins = _parse_statusline_windows(payload, bucket=bucket, fetched_at=fetched_at)
        if wins:
            groups[bucket] = wins
    return groups


def read_antigravity_quota(
    home: str | Path | None = None,
    bucket: str = 'gemini',
    live: bool = True,
    max_cache_age: float = 60.0,
    cancel: threading.Event | None = None,
) -> tuple[list[dict], str, str]:
    """Read documented Antigravity quota via official agy CLI, AntigravityContextMeter snapshot, or 429 cooldown.

    Returns (windows, source_label, status_code):
      - status_code == 'ok' when real percentage windows are read from agy CLI or Context Meter.
      - status_code == 'ag_rate_limited' when an active 429 cooldown timestamp is observed in recent transcripts.
      - status_code == 'ag_desktop_only' when agy CLI is not installed and no quota snapshot exists.
    """
    from desktop_core import atomic_json

    now = time.time()
    cached, age = _read_cached_statusline(max_age=6 * 3600)
    cm_snap, cm_age = read_context_meter_quota(max_age=12 * 3600)

    # Fast path: use fresh local cache or fresh AntigravityContextMeter snapshot without spawning subprocess
    if cm_snap and (not live or cm_age <= max_cache_age) and (not cached or cm_age < age):
        windows = _parse_statusline_windows(cm_snap, bucket=bucket)
        if windows:
            return windows, 'Context Meter', 'ok'
    if cached and (not live or age <= max_cache_age):
        windows = _parse_statusline_windows(cached, bucket=bucket)
        if windows:
            return windows, 'agy CLI', 'ok'

    # Live path: prefer official headless `agy usage --json`, falling back to statusLine only for older CLI builds
    clis = _candidate_agy_clis()
    last_err = ''
    if live and clis:
        for cli in clis:
            if cancel is not None and cancel.is_set():
                break
            fresh, err = fetch_agy_usage_quota(cli=cli, cancel=cancel)
            if fresh:
                windows = _parse_statusline_windows(fresh, bucket=bucket)
                if windows:
                    return windows, 'agy CLI', 'ok'
            if err == 'cancelled':
                break
            if err == 'unsupported':
                fresh_sl = fetch_agy_statusline_quota(cancel=cancel, cli=cli)
                if fresh_sl:
                    windows = _parse_statusline_windows(fresh_sl, bucket=bucket)
                    if windows:
                        return windows, 'agy CLI', 'ok'
                last_err = 'ag_cli_login'
                continue
            if err in ('network', 'timeout'):
                last_err = err
                break
            last_err = err or 'ag_cli_error'
            if err == 'ag_cli_login':
                continue
        if cm_snap:
            windows = _parse_statusline_windows(cm_snap, bucket=bucket)
            if windows:
                try:
                    atomic_json(statusline_snapshot_path(), cm_snap)
                except OSError:
                    pass
                return windows, 'Context Meter', 'ok'
        if cached and last_err != 'ag_cli_login':
            windows = _parse_statusline_windows(cached, bucket=bucket)
            if windows:
                return windows, 'agy CLI 缓存', 'ok'
    else:
        if cm_snap:
            windows = _parse_statusline_windows(cm_snap, bucket=bucket)
            if windows:
                try:
                    atomic_json(statusline_snapshot_path(), cm_snap)
                except OSError:
                    pass
                return windows, 'Context Meter', 'ok'
        if cached:
            windows = _parse_statusline_windows(cached, bucket=bucket)
            if windows:
                return windows, 'statusLine', 'ok'

    # Fallback: check recent Antigravity Desktop transcripts for an active HTTP 429 reset notice
    root = antigravity_home(home)
    latest_reset: float | None = None
    for tf in _discover_transcripts(root, limit=6):
        try:
            size = tf.stat().st_size
            with tf.open('rb') as f:
                if size > 65536:
                    f.seek(size - 65536)
                    f.readline()
                for line in f:
                    if b'reset after' not in line.lower():
                        continue
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    stamp = safe_time(obj.get('created_at'))
                    reset_ts = _parse_reset_after(str(obj.get('content') or ''), stamp)
                    if reset_ts and reset_ts > now and (latest_reset is None or reset_ts > latest_reset):
                        latest_reset = reset_ts
        except OSError:
            continue

    if latest_reset is not None:
        return [{'name': '配额冷却', 'remaining': 0.0, 'resetsAt': latest_reset}], 'Antigravity', 'ag_rate_limited'

    if clis:
        if last_err in ('network', 'timeout', 'ag_cli_login', 'ag_cli_error'):
            return [], 'Antigravity CLI', last_err
        return [], 'Antigravity CLI', 'ag_cli_login'
    return [], 'Antigravity 桌面端', 'ag_desktop_only'


class AntigravityTail:
    """Read-only tailer combining ~/.gemini/antigravity/brain/*/transcript.jsonl & official Hooks events."""

    def __init__(
        self,
        home: str | Path | None = None,
        hooks_file: Path | None = None,
        complete_settle_seconds: float = 2.5,
    ) -> None:
        self.home = antigravity_home(home)
        self.hooks_file = hooks_file or hook_events_path()
        self.complete_settle_seconds = max(0.0, float(complete_settle_seconds))
        self.offsets: dict[str, int] = {}
        self.hook_offset = 0
        self.sessions: dict[str, Session] = {}
        self.running_steps: dict[str, set[str]] = {}
        self.pending_complete: dict[str, tuple[float, str, str, str]] = {}
        self.subagent_ids: set[str] = set()
        self._subagent_scan_at = 0.0
        self.last_active_wall = 0.0
        self.seeded = False
        self.files: list[Path] = []
        self.health = sample('unknown', 'starting')

    def _refresh_subagents(self, now_m: float) -> set[str]:
        if now_m - self._subagent_scan_at < 15.0 and self._subagent_scan_at > 0:
            return self.subagent_ids
        self._subagent_scan_at = now_m
        found: set[str] = set()
        roots = [self.home / 'brain']
        default_home = (Path.home() / '.gemini' / 'antigravity').resolve()
        if self.home == default_home:
            cli_brain = (Path.home() / '.gemini' / 'antigravity-cli' / 'brain').resolve()
            if cli_brain.is_dir() and cli_brain not in roots:
                roots.append(cli_brain)
        for brain in roots:
            if not brain.is_dir():
                continue
            try:
                for p in brain.glob('*/.system_generated/subagents/*.json'):
                    found.add(p.stem)
            except OSError:
                continue
        self.subagent_ids = found
        return found

    def _status_event(
        self,
        sid: str,
        s: Session,
        activity: str = 'commentary',
        turn_started: bool = False,
        clear_unread: bool = False,
    ) -> dict:
        return dict(
            kind='status',
            session=sid,
            state=s.state,
            text=s.message,
            title=s.title,
            turn=s.turn,
            activity=activity,
            display=s.display or s.message,
            compacting=False,
            waiting_reason='',
            waiting=0,
            user_message=turn_started,
            turn_started=turn_started,
            clear_unread=clear_unread or turn_started or s.state in ('thinking', 'working', 'responding'),
            active=sum(not x.done for x in self.sessions.values()),
        )

    def _schedule_complete(self, sid: str, s: Session, turn_key: str, message: str, now_m: float) -> list[dict]:
        """Debounce completion so intermediate yields / background-wait pauses never flash false '已完成'."""
        if self.running_steps.get(sid):
            s.done = False
            s.state = 'working'
            s.message = '后台任务执行中…'
            s.display = '后台任务执行中'
            return [self._status_event(sid, s, activity='tool', clear_unread=True)]
        if self.complete_settle_seconds <= 0.0:
            return self._commit_complete(sid, s, turn_key, message)
        self.pending_complete[sid] = (now_m, turn_key, s.title, message)
        return []

    def _commit_complete(self, sid: str, s: Session, turn_key: str, message: str) -> list[dict]:
        was_active = not s.done
        s.done = True
        s.state = 'complete'
        s.message = message
        s.display = '任务已完成'
        if not was_active:
            return []
        return [
            dict(kind='complete', session=sid, turn=turn_key, title=s.title, text=s.message),
            self._status_event(sid, s, activity='commentary'),
        ]

    def _apply_transcript_line(self, sid: str, obj: dict, historical: bool) -> list[dict]:
        if sid in self.subagent_ids:
            return []
        s = self.sessions.setdefault(sid, Session(title='Antigravity 对话', message='等待 Antigravity 新消息'))
        now_m = time.monotonic()
        s.updated = now_m
        typ = str(obj.get('type') or '')
        status = str(obj.get('status') or '')
        step_key = str(obj.get('step_index', ''))
        stamp = safe_time(obj.get('created_at'))
        events: list[dict] = []

        if typ == 'USER_INPUT':
            self.pending_complete.pop(sid, None)
            self.running_steps.pop(sid, None)
            title = _extract_user_title(str(obj.get('content') or ''))
            if title:
                s.title = title
            s.turn = str(obj.get('step_index', stamp))
            s.done = False
            s.state = 'thinking'
            s.message = ('正在处理：' + s.title) if title else '收到任务，正在思考…'
            s.display = '正在思考'
            if not historical:
                self.last_active_wall = max(self.last_active_wall, time.time())
                events.append(self._status_event(sid, s, activity='thinking', turn_started=True, clear_unread=True))
            return events

        if typ == 'GENERIC':
            if step_key:
                steps = self.running_steps.setdefault(sid, set())
                if status == 'RUNNING':
                    steps.add(step_key)
                    self.pending_complete.pop(sid, None)
                    s.done = False
                    s.state = 'working'
                    s.message = '后台任务执行中…'
                    s.display = '后台任务执行中'
                    if not historical:
                        self.last_active_wall = max(self.last_active_wall, time.time())
                        events.append(self._status_event(sid, s, activity='tool', clear_unread=True))
                elif status in ('DONE', 'ERROR', 'FAILED', 'CANCELLED'):
                    steps.discard(step_key)
            return events

        if typ == 'SYSTEM_MESSAGE':
            content_str = str(obj.get('content') or '')
            steps = self.running_steps.get(sid)
            if steps:
                matched_ids = _TASK_ID_RE.findall(content_str)
                if matched_ids:
                    for tid in matched_ids:
                        steps.discard(tid)
                elif 'finished' in content_str.lower() or 'completed' in content_str.lower():
                    steps.clear()
                if not steps:
                    self.running_steps.pop(sid, None)
            # System wakeup (e.g. background task finished) means the agent is about to resume reasoning.
            if not historical and (sid in self.pending_complete or not s.done or self.running_steps.get(sid) or 'finished' in content_str.lower()):
                self.pending_complete.pop(sid, None)
                s.done = False
                s.state = 'thinking'
                s.message = '收到系统事件，正在继续处理…'
                s.display = '正在继续处理'
                self.last_active_wall = max(self.last_active_wall, time.time())
                events.append(self._status_event(sid, s, activity='thinking', clear_unread=True))
            return events

        if typ == 'PLANNER_RESPONSE':
            tool_calls = obj.get('tool_calls') or []
            if isinstance(tool_calls, list) and tool_calls:
                self.pending_complete.pop(sid, None)
                kinds: list[str] = []
                for tc in tool_calls:
                    if isinstance(tc, dict):
                        for k in operation_kinds({'name': tc.get('name', '')}):
                            if k not in kinds:
                                kinds.append(k)
                label = operation_label(kinds or ['tool'], finished=False)
                s.done = False
                s.state = 'working'
                s.message = label
                s.display = label
                if not historical:
                    self.last_active_wall = max(self.last_active_wall, time.time())
                    events.append(self._status_event(sid, s, activity=(kinds[0] if kinds else 'tool'), clear_unread=True))
                return events

            if status == 'DONE':
                if historical:
                    s.done = True
                    s.state = 'complete'
                    s.message = '任务已完成，可以查看 Antigravity 回复啦。'
                    s.display = '任务已完成'
                    return events
                turn_key = s.turn or step_key or str(stamp)
                return self._schedule_complete(sid, s, turn_key, '任务已完成，可以查看 Antigravity 回复啦。', now_m)

            if status in ('ERROR', 'FAILED', 'CANCELLED'):
                self.pending_complete.pop(sid, None)
                self.running_steps.pop(sid, None)
                s.done = True
                s.state = 'interrupted'
                s.message = 'Antigravity 任务中断或出错'
                s.display = s.message
                if not historical:
                    events.append(dict(kind='error', session=sid, title=s.title, text=s.message))
                    events.append(self._status_event(sid, s))
                return events

        # Detect HTTP 429 quota cooldown announcements inside system messages
        reset_ts = _parse_reset_after(str(obj.get('content') or ''), stamp)
        if reset_ts and reset_ts > time.time() and not historical:
            events.append(dict(
                kind='quota',
                windows=[{'name': '配额冷却', 'remaining': 0.0, 'resetsAt': reset_ts}],
                observed=stamp,
                source='session',
            ))
        return events

    def _poll_hooks(self) -> list[dict]:
        if not self.hooks_file.is_file():
            return []
        try:
            size = self.hooks_file.stat().st_size
        except OSError:
            return []
        if not self.seeded:
            self.hook_offset = size
            return []
        if size < self.hook_offset:
            self.hook_offset = 0
        if size == self.hook_offset:
            return []

        events: list[dict] = []
        now_m = time.monotonic()
        try:
            with self.hooks_file.open('rb') as f:
                f.seek(self.hook_offset)
                for raw in f:
                    if not raw.endswith(b'\n'):
                        break
                    self.hook_offset = f.tell()
                    try:
                        rec = json.loads(raw)
                    except ValueError:
                        continue
                    ev = str(rec.get('event') or '')
                    sid = str(rec.get('conversation_id') or 'antigravity-hook')
                    if sid in self.subagent_ids:
                        continue
                    s = self.sessions.setdefault(sid, Session(title='Antigravity 对话', message='等待 Antigravity 新消息'))
                    s.updated = now_m
                    if ev in ('SessionStart', 'PreInvocation'):
                        self.pending_complete.pop(sid, None)
                        s.done = False
                        s.state = 'thinking'
                        s.message = 'Antigravity 正在思考…'
                        s.display = '正在思考'
                        self.last_active_wall = max(self.last_active_wall, time.time())
                        events.append(self._status_event(sid, s, activity='thinking', turn_started=(ev == 'SessionStart'), clear_unread=True))
                    elif ev == 'PreToolUse':
                        self.pending_complete.pop(sid, None)
                        tool = str(rec.get('tool_name') or 'tool')
                        kinds = operation_kinds({'name': tool}) or ['tool']
                        s.done = False
                        s.state = 'working'
                        s.message = operation_label(kinds, finished=False)
                        s.display = s.message
                        self.last_active_wall = max(self.last_active_wall, time.time())
                        events.append(self._status_event(sid, s, activity=kinds[0], clear_unread=True))
                    elif ev == 'PostToolUse':
                        self.pending_complete.pop(sid, None)
                        tool = str(rec.get('tool_name') or 'tool')
                        kinds = operation_kinds({'name': tool}) or ['tool']
                        s.done = False
                        s.state = 'working'
                        s.message = operation_label(kinds, finished=True)
                        s.display = s.message
                        self.last_active_wall = max(self.last_active_wall, time.time())
                        events.append(self._status_event(sid, s, activity=kinds[0], clear_unread=True))
                    elif ev == 'Stop':
                        turn_key = s.turn or str(rec.get('ts', ''))
                        events.extend(self._schedule_complete(sid, s, turn_key, 'Antigravity 任务已完成', now_m))
        except OSError:
            pass
        return events

    def stale_unread_keys(self, pending: list[list[str]], max_idle_seconds: float = 600.0) -> list[tuple[str, str]]:
        """Return unread (session, turn) entries that should be auto-cleared for Antigravity.

        Because Antigravity Desktop has no read-receipt file like Codex, we clear:
          1. Any session currently active again (resumed working/thinking);
          2. Any known subagent conversation;
          3. Any old Antigravity conversation whose transcript is idle > max_idle_seconds
             once newer Antigravity activity has occurred (or whose transcript is gone).
        """
        if not pending:
            return []
        now_w = time.time()
        known_mtime: dict[str, float] = {}
        for tf in self.files:
            try:
                known_mtime[tf.parents[2].name] = tf.stat().st_mtime
            except OSError:
                continue
        seen: list[tuple[str, str]] = []
        for pair in pending:
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                continue
            sid, turn = str(pair[0]), str(pair[1])
            if not sid or not turn:
                continue
            s = self.sessions.get(sid)
            if sid in self.subagent_ids:
                seen.append((sid, turn))
                continue
            if s is not None and not s.done:
                seen.append((sid, turn))
                continue
            mtime = known_mtime.get(sid)
            if mtime is not None:
                idle_age = now_w - mtime
                if idle_age > max_idle_seconds:
                    seen.append((sid, turn))
        return seen

    def poll(self) -> list[dict]:
        now_m = time.monotonic()
        self._refresh_subagents(now_m)
        files = _discover_transcripts(self.home, limit=16)
        self.files = files
        events: list[dict] = []
        historical = not self.seeded

        for tf in files:
            sid = tf.parents[2].name
            if sid in self.subagent_ids:
                continue
            key = str(tf)
            try:
                st = tf.stat()
                size = st.st_size
                mtime = st.st_mtime
            except OSError:
                continue
            offset = self.offsets.get(key)
            if offset is None:
                # On first seed, inspect only the tail (~48KB) so startup stays instant even on large transcripts
                start = max(0, size - 49152)
                try:
                    with tf.open('rb') as f:
                        f.seek(start)
                        if start > 0:
                            f.readline()
                        for raw in f:
                            if not raw.endswith(b'\n'):
                                break
                            offset = f.tell()
                            try:
                                obj = json.loads(raw)
                            except ValueError:
                                continue
                            events.extend(self._apply_transcript_line(sid, obj, historical=True))
                        self.offsets[key] = f.tell()
                    # If this session is actively running right now on startup, immediately surface its live state!
                    s = self.sessions.get(sid)
                    if s is not None and not s.done and (time.time() - mtime) < 180.0:
                        events.append(self._status_event(sid, s, activity='thinking' if s.state == 'thinking' else 'tool', clear_unread=True))
                except OSError:
                    continue
                continue

            if size < offset:
                offset = 0
            if size == offset:
                continue
            try:
                with tf.open('rb') as f:
                    f.seek(offset)
                    for raw in f:
                        if not raw.endswith(b'\n'):
                            break
                        offset = f.tell()
                        try:
                            obj = json.loads(raw)
                        except ValueError:
                            continue
                        events.extend(self._apply_transcript_line(sid, obj, historical=historical))
                    self.offsets[key] = offset
            except OSError:
                continue

        events.extend(self._poll_hooks())
        self.seeded = True

        # Flush debounced completions whose settle window elapsed without resumed work
        now_m = time.monotonic()
        for sid, item in list(self.pending_complete.items()):
            queued_at, turn_key, _title, message = item
            if self.running_steps.get(sid):
                self.pending_complete.pop(sid, None)
                continue
            if now_m - queued_at >= self.complete_settle_seconds:
                self.pending_complete.pop(sid, None)
                s = self.sessions.get(sid)
                if s is not None:
                    events.extend(self._commit_complete(sid, s, turn_key, message))

        # Auto-expire stale active sessions if transcript & hooks stopped updating > 300s ago
        for sid, s in list(self.sessions.items()):
            if not s.done and sid not in self.pending_complete and (now_m - s.updated) > 300.0:
                self.running_steps.pop(sid, None)
                s.done = True
                s.state = 'idle'
                s.message = '等待 Antigravity 新消息'
                s.display = s.message
                events.append(self._status_event(sid, s))

        if files or hooks_installed():
            self.health = sample('available', 'ok' if files else 'logs_idle', time.time())
        else:
            self.health = sample('degraded', 'logs_missing')
        return events


class AntigravityTokenIndex:
    """Incremental local token counter for Antigravity Desktop transcripts (compatible with TokenUsageIndex snapshots)."""

    def __init__(self, db_path: Path, home: str | Path | None = None) -> None:
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.home = antigravity_home(home)

    def connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=5)
        db.execute('CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, offset INTEGER, highwater INTEGER)')
        db.execute('CREATE TABLE IF NOT EXISTS usage (fingerprint TEXT PRIMARY KEY, stamp REAL, tokens INTEGER)')
        db.execute('CREATE INDEX IF NOT EXISTS usage_stamp ON usage(stamp)')
        migrate_analytics(db)
        return db

    def _scan_transcript(self, db: sqlite3.Connection, tf: Path, stop) -> bool:
        key = str(tf.resolve())
        size = tf.stat().st_size
        row = db.execute(
            'SELECT offset, highwater, session, model, turn, input_water, output_water FROM files WHERE path=?',
            (key,),
        ).fetchone()
        offset, previous, sid, model, turn, pi, po = row or (0, 0, tf.parents[2].name, UNKNOWN, '', 0, 0)
        if size < offset:
            offset, previous, sid, model, turn, pi, po = 0, 0, tf.parents[2].name, UNKNOWN, '', 0, 0
        if size == offset and row:
            return True

        with tf.open('rb') as stream:
            stream.seek(offset)
            while not stop():
                line = stream.readline(4 * 1024 * 1024)
                if not line:
                    break
                if not line.endswith(b'\n'):
                    if len(line) < 4 * 1024 * 1024:
                        break
                    while line and not line.endswith(b'\n') and not stop():
                        line = stream.readline(4 * 1024 * 1024)
                    if not line.endswith(b'\n'):
                        break
                    offset = stream.tell()
                    continue
                offset = stream.tell()
                if b'PLANNER_RESPONSE' not in line and b'USER_INPUT' not in line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(obj, dict):
                    continue
                stamp = safe_time(obj.get('created_at'))
                typ = obj.get('type')
                step_idx = obj.get('step_index', '')
                if typ == 'USER_INPUT':
                    fp = hashlib.sha256(f'ag:msg:{sid}:{step_idx}:user'.encode()).hexdigest()
                    db.execute('INSERT OR IGNORE INTO messages VALUES (?,?,?,?)', (fp, stamp, sid, 'user'))
                    continue
                if typ != 'PLANNER_RESPONSE':
                    continue
                fp_a = hashlib.sha256(f'ag:msg:{sid}:{step_idx}:assistant'.encode()).hexdigest()
                db.execute('INSERT OR IGNORE INTO messages VALUES (?,?,?,?)', (fp_a, stamp, sid, 'assistant'))

                in_tok = counter(obj.get('input_tokens')) or 0
                cache_tok = counter(obj.get('cache_read_tokens')) or 0
                out_tok = counter(obj.get('output_tokens')) or 0
                total_in = in_tok + cache_tok
                total = total_in + out_tok
                if total <= 0:
                    continue
                m = model_name(obj.get('model')) or model or UNKNOWN
                model = m
                fp_u = hashlib.sha256(f'ag:tok:{sid}:{step_idx}:{total_in}:{out_tok}'.encode()).hexdigest()
                db.execute(
                    'INSERT OR IGNORE INTO usage (fingerprint, stamp, tokens, session, model, input_tokens, output_tokens, known) '
                    'VALUES (?, ?, ?, ?, ?, ?, ?, 1)',
                    (fp_u, stamp, total, sid, m, total_in, out_tok),
                )
        db.execute('INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?, ?, ?, ?, ?)', (key, offset, previous, sid, model, turn, pi, po))
        return True

    def poll(self, now: float | None = None, stop=lambda: False) -> dict:
        now = time.time() if now is None else now
        files = _discover_transcripts(self.home)
        errors = 0
        readable = 0
        with closing(self.connect()) as db, db:
            for tf in files:
                if stop():
                    break
                try:
                    self._scan_transcript(db, tf, stop)
                    readable += 1
                except OSError:
                    errors += 1
            start, _ = month_bounds(now)
            days = {f'{start:%Y-%m}-{day:02}': 0 for day in range(1, calendar.monthrange(start.year, start.month)[1] + 1)}
            history = dict(db.execute(
                "SELECT date(stamp,'unixepoch','localtime'), SUM(tokens) FROM usage WHERE stamp<=? GROUP BY date(stamp,'unixepoch','localtime')",
                (now,),
            ))
            for day, val in history.items():
                if day in days:
                    days[day] = val
            current = datetime.fromtimestamp(now)
            midnight = current.replace(hour=0, minute=0, second=0, microsecond=0)
            hours = [0] * 24
            for hour, val in db.execute(
                "SELECT strftime('%H',stamp,'unixepoch','localtime'), SUM(tokens) FROM usage WHERE stamp>=? AND stamp<=? "
                "GROUP BY strftime('%H',stamp,'unixepoch','localtime')",
                (midnight.timestamp(), now),
            ):
                hours[int(hour)] = val
            result = {
                'report': report_snapshot(db, now),
                'month': start.strftime('%Y-%m'),
                'days': days,
                'total': sum(days.values()),
                'history_days': history,
                'history_start': min(history, default=None),
                'all_total': sum(history.values()),
                'today': current.strftime('%Y-%m-%d'),
                'hours': hours,
                'checked': now,
                'partial': bool(errors),
                'source': '本机 Antigravity 会话日志',
                'log_files': len(files),
                'readable_files': readable,
                'format_unknown': False,
            }
            if not readable and not history:
                result['unavailable'] = True
                result['report'] = {}
            return result


def check_antigravity_connection(
    home: str | Path | None = None,
    bucket: str = 'gemini',
    cancel: threading.Event | None = None,
) -> dict:
    from desktop_core import VERSION

    root = antigravity_home(home)
    app_paths = antigravity_app_paths()
    desktop_open = antigravity_desktop_open()
    cli_path = find_agy_cli()
    transcripts = _discover_transcripts(root)
    hooks_on = hooks_installed()
    windows, q_source, q_code = read_antigravity_quota(root, bucket=bucket, live=True, max_cache_age=20.0, cancel=cancel)
    known_quota = any(isinstance(w.get('remaining'), (int, float)) for w in windows)
    groups = read_antigravity_all_groups() if known_quota else {}

    caps = {
        'tasks': sample('available' if (transcripts or hooks_on) else 'degraded', 'ok' if transcripts else 'logs_idle', time.time() if transcripts else None),
        'completion': sample('available' if (transcripts or hooks_on) else 'degraded', 'ok' if transcripts else 'logs_idle', time.time() if transcripts else None),
        'read': sample('degraded', 'ag_read_manual'),
        'tokens': sample('available' if transcripts else 'unavailable', 'ok' if transcripts else 'token_missing', time.time() if transcripts else None),
        'quota': sample('available' if known_quota else 'degraded', q_code, time.time() if known_quota else None),
        'compaction': sample('available' if hooks_on else 'degraded', 'ok' if hooks_on else 'ag_hooks_optional', time.time() if hooks_on else None),
    }

    def _fmt_group(items: list[dict]) -> str:
        parts = []
        for w in items:
            rem = w.get('remaining')
            pct = f'{rem:g}%' if isinstance(rem, (int, float)) else '—'
            parts.append(f"{w['name']} {pct}")
        return ' / '.join(parts)

    quota_line = '账户剩余额度%：'
    if known_quota and groups:
        seg = []
        if 'gemini' in groups:
            seg.append('Gemini（' + _fmt_group(groups['gemini']) + '）')
        if '3p' in groups:
            seg.append('Claude & GPT（' + _fmt_group(groups['3p']) + '）')
        quota_line += f'已通过 {q_source} 实时获取 — ' + '；'.join(seg)
    elif known_quota:
        quota_line += f'已通过 {q_source} 读取（' + _fmt_group(windows) + '）'
    else:
        quota_line += '暂未获取到剩余%（安装官方 agy CLI 并登录即可自动同步）'

    cm_dir = context_meter_state_dir()
    cm_detected = cm_dir.is_dir()
    cm_proxy = read_context_meter_proxy() if cm_detected else {}
    cm_snap, _ = read_context_meter_quota() if cm_detected else (None, 0.0)

    lines = [
        'Antigravity 连接检查',
        '桌面应用：' + ('已运行' if desktop_open is True else '已安装（未运行）' if app_paths else ('未检测到 Antigravity.exe' if sys.platform == 'win32' else '未检测到 /Applications/Antigravity.app')),
        '官方 agy CLI（后台查额度）：' + (f'已找到（{cli_path}）' if cli_path else '未安装（安装后可自动读取官方剩余%）'),
        f'本地会话日志：已发现 {len(transcripts)} 个对话记录（支持实时状态与本地 Token 统计）',
        '官方 Hooks 实时推送：' + ('已启用（毫秒级状态同步）' if hooks_on else '未启用（可点上方按钮一键启用；未启用时自动轮询本地日志）'),
        quota_line,
        '数据目录：' + str(root),
    ]
    if cm_detected:
        cm_tags = []
        if cm_proxy:
            cm_tags.append('已继承免 TUN 代理')
        if cm_snap:
            cm_tags.append('已兼容本机配额快照')
        if not cm_tags:
            cm_tags.append('已兼容 CLI 包装与 Hooks 共存')
        lines.insert(-1, f'Antigravity Context Meter 兼容：已检测（{" / ".join(cm_tags)}）')
    return dict(
        version=VERSION,
        checked=time.time(),
        provider='antigravity',
        desktop_open=desktop_open,
        cli_found=bool(cli_path),
        home=str(root),
        transcript_count=len(transcripts),
        hooks_installed=hooks_on,
        quota_windows=windows,
        quota_groups=groups,
        quota_source=q_source,
        quota_read=known_quota,
        capabilities=caps,
        summary='\n'.join(lines),
    )
