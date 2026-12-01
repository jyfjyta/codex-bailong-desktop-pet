"""Convert Win32 physical screen points through the actual HWND client area.

Never divide a global position by DPR: mixed-DPI monitors have distinct origins.
The client-size ratio also accounts for fractional-DPI rounding by Windows.
"""
import ctypes
from functools import lru_cache
from ctypes import wintypes

class MonitorInfo(ctypes.Structure):
    _fields_=[('size',wintypes.DWORD),('monitor',wintypes.RECT),
              ('work',wintypes.RECT),('flags',wintypes.DWORD)]

@lru_cache(maxsize=1)
def window_api():
    api=ctypes.WinDLL('user32',use_last_error=True)
    api.ScreenToClient.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.POINT)]
    api.ScreenToClient.restype=wintypes.BOOL
    api.GetClientRect.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.RECT)]
    api.GetClientRect.restype=wintypes.BOOL
    api.GetWindowRect.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.RECT)]
    api.GetWindowRect.restype=wintypes.BOOL
    api.GetDpiForWindow.argtypes=[wintypes.HWND]
    api.GetDpiForWindow.restype=wintypes.UINT
    api.SetWindowPos.argtypes=[wintypes.HWND,wintypes.HWND,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,wintypes.UINT]
    api.SetWindowPos.restype=wintypes.BOOL
    api.MonitorFromWindow.argtypes=[wintypes.HWND,wintypes.DWORD]
    api.MonitorFromWindow.restype=wintypes.HANDLE
    api.GetMonitorInfoW.argtypes=[wintypes.HANDLE,ctypes.POINTER(MonitorInfo)]
    api.GetMonitorInfoW.restype=wintypes.BOOL
    api.SetThreadDpiAwarenessContext.argtypes=[ctypes.c_void_p]
    api.SetThreadDpiAwarenessContext.restype=ctypes.c_void_p
    return api

def client_position(hwnd,x,y,width,height,api=None):
    api=window_api() if api is None else api
    point=wintypes.POINT(x,y);rect=wintypes.RECT()
    if not api.ScreenToClient(hwnd,ctypes.byref(point)) or not api.GetClientRect(hwnd,ctypes.byref(rect)):return None
    pixels_x,pixels_y=rect.right-rect.left,rect.bottom-rect.top
    if pixels_x<=0 or pixels_y<=0 or width<=0 or height<=0:return None
    return ((point.x-rect.left)*width/pixels_x,(point.y-rect.top)*height/pixels_y)

def keep_window_in_work_area(hwnd,api=None,*,logical_size=None,qt_ratio=None):
    """Correct stale window bounds on Windows (e.g. after RDP/DPI change), preserving center & feet."""
    api=window_api() if api is None else api
    previous=api.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    if not previous:return False
    try:
        monitor=api.MonitorFromWindow(hwnd,2)  # MONITOR_DEFAULTTONEAREST
        info=MonitorInfo();info.size=ctypes.sizeof(info)
        rect=wintypes.RECT()
        if not monitor or not api.GetMonitorInfoW(monitor,ctypes.byref(info)) or not api.GetWindowRect(hwnd,ctypes.byref(rect)):
            return False
        work=info.work
        width,height=rect.right-rect.left,rect.bottom-rect.top
        x,y=rect.left,rect.top
        flags=0x0214  # Preserve Z-order & focus.
        resize=False
        if logical_size is not None and qt_ratio is not None:
            dpi=api.GetDpiForWindow(hwnd)
            if dpi and abs(qt_ratio-dpi/96)<.01:
                if isinstance(logical_size,(tuple,list)) and len(logical_size)==2:
                    lw,lh=logical_size
                else:
                    lw=lh=logical_size
                pw=max(1,int(lw*qt_ratio+.5));ph=max(1,int(lh*qt_ratio+.5))
                if abs(width-pw)>1 or abs(height-ph)>1:
                    x+=(width-pw)//2
                    y=rect.bottom-ph
                    width,height=pw,ph
                    resize=True
        x=max(work.left,min(x,work.right-width))
        y=max(work.top,min(y,work.bottom-height))
        if not resize and (x,y)==(rect.left,rect.top):return False
        if not resize:flags|=0x0001  # SWP_NOSIZE
        return bool(api.SetWindowPos(hwnd,None,x,y,width if resize else 0,height if resize else 0,flags))
    finally:
        api.SetThreadDpiAwarenessContext(previous)

def message_position(lparam):
    return ctypes.c_short(lparam&0xffff).value,ctypes.c_short((lparam>>16)&0xffff).value
