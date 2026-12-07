"""Check the Windows frozen OpenSSL pair before loading Qt or Python TLS, and ensure macOS CA & proxy defaults."""
import ctypes
import errno
import http.client
import os
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path

MACOS_CA_CANDIDATES = (
    '/etc/ssl/cert.pem',
    '/private/etc/ssl/cert.pem',
    '/opt/homebrew/etc/openssl@3/cert.pem',
    '/usr/local/etc/openssl@3/cert.pem',
)

OPENSSL_PAIRS = (
    ('libcrypto-3-x64.dll', 'libssl-3-x64.dll'),
    ('libcrypto-3.dll', 'libssl-3.dll'),
)
OPENSSL_DLLS = OPENSSL_PAIRS[0]


def find_openssl_pair(directory: Path) -> tuple[Path, Path] | None:
    for base in (directory, directory / '_internal'):
        for pair in OPENSSL_PAIRS:
            if all((base / name).is_file() for name in pair):
                return (base / pair[0], base / pair[1])
    return None


def _pair_present(directory: Path) -> bool:
    return find_openssl_pair(directory) is not None


def find_ca_bundle() -> str | None:
    """Locate a readable CA certificate bundle for TLS on non-Windows systems."""
    env_ca = os.environ.get('SSL_CERT_FILE')
    if env_ca and Path(env_ca).is_file():
        return env_ca
    if sys.platform == 'win32':
        return None
    default_ca = ssl.get_default_verify_paths().cafile
    if default_ca and Path(default_ca).is_file():
        return default_ca
    try:
        import certifi
        certifi_ca = certifi.where()
        if certifi_ca and Path(certifi_ca).is_file():
            return certifi_ca
    except Exception:
        pass
    for candidate in MACOS_CA_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    return None


def ensure_ca_bundle() -> str | None:
    """Ensure SSL_CERT_FILE points to a valid CA bundle on non-Windows hosts."""
    ca = find_ca_bundle()
    if sys.platform != 'win32' and ca:
        env_ca = os.environ.get('SSL_CERT_FILE')
        if not (env_ca and Path(env_ca).is_file()):
            os.environ['SSL_CERT_FILE'] = ca
    return ca


def default_ssl_context() -> ssl.SSLContext:
    """Build a standard verifying SSLContext backed by an available CA bundle."""
    ca = ensure_ca_bundle()
    ctx = ssl.create_default_context(cafile=ca) if ca else ssl.create_default_context()
    # OpenSSL 3.x raises SSLEOFError when proxies/CDNs drop the TCP connection
    # without a TLS close_notify; callers verify Content-Length/SHA-256.
    ignore_eof = getattr(ssl, 'OP_IGNORE_UNEXPECTED_EOF', 0)
    if ignore_eof:
        ctx.options |= ignore_eof
    return ctx


_TRANSIENT_ERRNOS = frozenset(
    getattr(errno, name, None)
    for name in ('ECONNRESET', 'ECONNABORTED', 'EPIPE', 'ETIMEDOUT', 'ENETRESET', 'EHOSTUNREACH', 'ENETUNREACH')
    if getattr(errno, name, None) is not None
)


def is_transient_network_error(exc: BaseException) -> bool:
    """Return True for retryable TLS/socket disconnects, never for HTTP or cert verification errors."""
    if isinstance(exc, (urllib.error.HTTPError, ssl.SSLCertVerificationError)):
        return False
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, ssl.SSLCertVerificationError):
            return False
        if isinstance(reason, BaseException):
            return is_transient_network_error(reason)
        return True
    if isinstance(
        exc,
        (
            ssl.SSLEOFError,
            TimeoutError,
            ConnectionResetError,
            ConnectionAbortedError,
            BrokenPipeError,
            http.client.IncompleteRead,
            http.client.RemoteDisconnected,
        ),
    ):
        return True
    if isinstance(exc, ssl.SSLError):
        msg = str(exc).lower()
        if any(token in msg for token in ('eof', 'unexpected_eof', 'reset', 'timed out')):
            return True
        if getattr(exc, 'errno', None) in _TRANSIENT_ERRNOS:
            return True
    return False


def effective_proxies() -> dict[str, str] | None:
    """Return merged macOS sysconf proxies when NO_PROXY alone would suppress _scproxy."""
    env_p = urllib.request.getproxies_environment()
    if 'http' in env_p or 'https' in env_p:
        return None
    if sys.platform == 'darwin' and env_p:
        try:
            sys_p = urllib.request.getproxies_macosx_sysconf()
        except Exception:
            return None
        merged = dict(env_p)
        for key in ('http', 'https'):
            if key in sys_p:
                merged[key] = sys_p[key]
        if 'no' not in merged and 'no' in sys_p:
            merged['no'] = sys_p['no']
        if 'http' in merged or 'https' in merged:
            return merged
    return None


def build_https_opener(*handlers) -> urllib.request.OpenerDirector:
    """Build a urllib OpenerDirector with verified CA bundle and effective proxy config."""
    items = []
    proxies = effective_proxies()
    if proxies is not None:
        items.append(urllib.request.ProxyHandler(proxies))
    items.append(urllib.request.HTTPSHandler(context=default_ssl_context()))
    items.extend(handlers)
    return urllib.request.build_opener(*items)


def check_startup() -> bool:
    ensure_ca_bundle()
    if sys.platform != 'win32' or not getattr(sys, 'frozen', False):
        return True
    directory = Path(sys.executable).resolve().parent
    if _pair_present(directory):
        return True
    missing = [
        name for name in OPENSSL_DLLS
        if not (directory / name).is_file() and not (directory / '_internal' / name).is_file()
    ]
    message = (
        '白龙桌宠缺少随包 OpenSSL 文件，无法安全启动。\n\n'
        '请重新下载并完整解压新版免安装包后再运行。\n\n'
        '缺少文件：' + '、'.join(missing) + '\n程序目录：' + str(directory)
    )
    ctypes.windll.user32.MessageBoxW(None, message, '白龙桌宠 · 需要修复文件', 0x10)
    return False
