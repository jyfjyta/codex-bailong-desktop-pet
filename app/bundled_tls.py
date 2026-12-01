"""Check the Windows frozen OpenSSL pair before loading Qt or Python TLS."""
import ctypes
import sys
from pathlib import Path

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


def check_startup() -> bool:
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
