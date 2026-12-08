"""Windows foreground context and editable-focus inspection (pure ctypes, no extra deps)."""
from __future__ import annotations

import ctypes
import re
from ctypes import wintypes
from pathlib import Path

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
ole32 = ctypes.windll.ole32
oleacc = ctypes.windll.oleacc
oleaut32 = ctypes.windll.oleaut32
oleaut32.SysFreeString.argtypes = [ctypes.c_void_p]

user32.GetForegroundWindow.restype = ctypes.c_void_p
user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
user32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
user32.GetClassNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t
user32.SendMessageTimeoutW.argtypes = [
    ctypes.c_void_p, wintypes.UINT, ctypes.c_size_t, ctypes.c_void_p,
    wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t),
]
kernel32.OpenProcess.restype = ctypes.c_void_p
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_wchar_p, ctypes.POINTER(wintypes.DWORD)]
kernel32.CloseHandle.argtypes = [ctypes.c_void_p]

NON_EDIT_CLASSES = {
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "NotifyIconOverflowWindow",
    "TopLevelWindowForOverflowXamlIsland",
}
TERMINAL_OR_EDITOR_PROCS = {
    "windowsterminal.exe",
    "cmd.exe",
    "powershell.exe",
    "pwsh.exe",
    "code.exe",
    "cursor.exe",
    "antigravity.exe",
    "mintty.exe",
    "wezterm-gui.exe",
    "alacritty.exe",
}
SENSITIVE_PROCS = {
    "1password.exe",
    "bitwarden.exe",
    "keepass.exe",
    "keepassxc.exe",
    "lastpass.exe",
    "dashlane.exe",
}
SENSITIVE_TITLE_RE = re.compile(
    r"incognito|inprivate|private browsing|password|passkey|vault|bank|كلمة المرور|حساب بنكي",
    re.IGNORECASE,
)

# UIAutomation constants
_UIA_EDIT = 50004
_UIA_DOCUMENT = 50030
_UIA_COMBOBOX = 50003
_UIA_PANE = 50033
_UIA_CUSTOM = 50025
_UIA_GROUP = 50026
_UIA_PROP_CONTROL_TYPE = 30003
_UIA_PROP_IS_VALUE_PAT = 30043
_UIA_PROP_VALUE_READONLY = 30046
_UIA_PROP_IS_TEXT_EDIT_PAT = 30149
_UIA_PROP_IS_PASSWORD = 30019
_UIA_VALUE_PATTERN_ID = 10002
_UIA_TEXT_PATTERN_ID = 10014
_IID_VALUE_PATTERN = (0xA94CD8B1, 0x0844, 0x4CD6, (0x9D, 0x2D, 0x64, 0x05, 0x37, 0xAB, 0x39, 0xE9))
_IID_TEXT_PATTERN = (0x32EBA289, 0x3583, 0x42C9, (0x9C, 0x59, 0x3B, 0x6D, 0x9A, 0x1E, 0x9B, 0x6A))


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_ulong),
        ("Data2", ctypes.c_ushort),
        ("Data3", ctypes.c_ushort),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _VARIANT(ctypes.Structure):
    _fields_ = [
        ("vt", ctypes.c_ushort),
        ("r1", ctypes.c_ushort),
        ("r2", ctypes.c_ushort),
        ("r3", ctypes.c_ushort),
        ("val", ctypes.c_longlong),
        ("pad", ctypes.c_longlong),
    ]


class _GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", ctypes.c_void_p),
        ("hwndFocus", ctypes.c_void_p),
        ("hwndCapture", ctypes.c_void_p),
        ("hwndMenuOwner", ctypes.c_void_p),
        ("hwndMoveSize", ctypes.c_void_p),
        ("hwndCaret", ctypes.c_void_p),
        ("rcCaret", wintypes.RECT),
    ]


_CLSID_CUIAutomation = _GUID(0xFF48DBA4, 0x60EF, 0x4201, (ctypes.c_ubyte * 8)(0xAA, 0x87, 0x54, 0x10, 0x3E, 0xEF, 0x59, 0x4E))
_IID_IUIAutomation = _GUID(0x30CBE57D, 0xD9D0, 0x452A, (ctypes.c_ubyte * 8)(0xAB, 0x13, 0x7A, 0xC5, 0xAC, 0x48, 0x25, 0xEE))
_IID_IACCESSIBLE = _GUID(0x618736E0, 0x3C3D, 0x11CF, (ctypes.c_ubyte * 8)(0x81, 0x0C, 0x00, 0xAA, 0x00, 0x38, 0x9B, 0x71))
_IID_IUIAutomationTextPattern = _GUID(
    _IID_TEXT_PATTERN[0], _IID_TEXT_PATTERN[1], _IID_TEXT_PATTERN[2], (ctypes.c_ubyte * 8)(*_IID_TEXT_PATTERN[3])
)
_IID_IUIAutomationValuePattern = _GUID(
    _IID_VALUE_PATTERN[0], _IID_VALUE_PATTERN[1], _IID_VALUE_PATTERN[2], (ctypes.c_ubyte * 8)(*_IID_VALUE_PATTERN[3])
)


def _window_class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(128)
    user32.GetClassNameW(hwnd, buf, 128)
    return buf.value


def _window_title(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(hwnd, buf, 256)
    return buf.value


def _process_name(hwnd: int) -> str:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    handle = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = wintypes.DWORD(512)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return Path(buf.value).name
        return ""
    finally:
        kernel32.CloseHandle(handle)


def get_active_context(hwnd: int | None = None) -> tuple[str, str]:
    """Return privacy-filtered (process_name, window_title) for the foreground window."""
    hwnd = hwnd or user32.GetForegroundWindow()
    if not hwnd:
        return "", ""
    proc = _process_name(hwnd)
    title = _window_title(hwnd)
    if proc.lower() in SENSITIVE_PROCS or (title and SENSITIVE_TITLE_RE.search(title)):
        return "private_app", ""
    return proc, title[:120]


def _has_msaa_caret(hwnd: int) -> bool:
    obj = ctypes.c_void_p()
    if oleacc.AccessibleObjectFromWindow(ctypes.c_void_p(hwnd), ctypes.c_long(-8), ctypes.byref(_IID_IACCESSIBLE), ctypes.byref(obj)) != 0 or not obj:
        return False
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    acc_location = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *[ctypes.POINTER(ctypes.c_long)] * 4, _VARIANT)(vtbl[22])
    release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
    x, y, w, h = (ctypes.c_long() for _ in range(4))
    try:
        hr = acc_location(obj, ctypes.byref(x), ctypes.byref(y), ctypes.byref(w), ctypes.byref(h), _VARIANT(vt=3))
    finally:
        release(obj)
    return hr >= 0 and h.value > 0 and (x.value, y.value) != (0, 0)


def _uia_prop_bool(el: ctypes.c_void_p, get_prop, prop_id: int) -> bool | None:
    v = _VARIANT()
    if get_prop(el, prop_id, ctypes.byref(v)) != 0:
        return None
    if v.vt == 11:  # VT_BOOL
        return bool(ctypes.c_short(v.val & 0xFFFF).value != 0)
    return None


def _uia_prop_int(el: ctypes.c_void_p, get_prop, prop_id: int) -> int | None:
    v = _VARIANT()
    if get_prop(el, prop_id, ctypes.byref(v)) != 0:
        return None
    if v.vt in (3, 22, 19, 23):  # VT_I4 / VT_INT / VT_UI4 / VT_UINT
        return int(ctypes.c_int(v.val & 0xFFFFFFFF).value)
    return None


def _with_focused_element(callback, default=None):
    """Run callback(el, ev, get_prop) on the focused UIA element, releasing all COM pointers safely."""
    ole32.CoInitializeEx(None, 2)
    uia = ctypes.c_void_p()
    hr = ole32.CoCreateInstance(
        ctypes.byref(_CLSID_CUIAutomation), None, 1, ctypes.byref(_IID_IUIAutomation), ctypes.byref(uia)
    )
    if hr != 0 or not uia:
        return default
    uia_vtbl = ctypes.cast(uia, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    uia_release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(uia_vtbl[2])
    get_focused = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(uia_vtbl[8])
    el = ctypes.c_void_p()
    try:
        if get_focused(uia, ctypes.byref(el)) != 0 or not el:
            return default
        ev = ctypes.cast(el, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        el_release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(ev[2])
        get_prop = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(_VARIANT))(ev[10])
        try:
            return callback(el, ev, get_prop)
        finally:
            el_release(el)
    finally:
        uia_release(uia)


def _range_text(rng: ctypes.c_void_p, max_chars: int) -> str:
    rv = ctypes.cast(rng, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    rng_release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(rv[2])
    get_text = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(rv[12])
    bstr = ctypes.c_void_p()
    try:
        if get_text(rng, max_chars, ctypes.byref(bstr)) == 0 and bstr:
            return ctypes.wstring_at(bstr.value)
        return ""
    finally:
        if bstr:
            oleaut32.SysFreeString(bstr)
        rng_release(rng)


def _range_array_text(arr: ctypes.c_void_p, index: int, max_chars: int) -> str:
    av = ctypes.cast(arr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    arr_release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(av[2])
    get_len = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int))(av[3])
    get_item = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(av[4])
    try:
        cnt = ctypes.c_int()
        if get_len(arr, ctypes.byref(cnt)) != 0 or cnt.value <= 0:
            return ""
        idx = cnt.value - 1 if index < 0 else index
        if idx < 0 or idx >= cnt.value:
            return ""
        rng = ctypes.c_void_p()
        if get_item(arr, idx, ctypes.byref(rng)) != 0 or not rng:
            return ""
        return _range_text(rng, max_chars)
    finally:
        arr_release(arr)


def tail_lines(raw: str, max_lines: int = 2, max_chars: int = 300) -> str:
    """Keep only the last max_lines non-empty lines, capped cleanly to max_chars."""
    if not raw:
        return ""
    lines = [ln.rstrip() for ln in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n") if ln.strip()]
    if not lines:
        return ""
    joined = "\n".join(lines[-max_lines:]).strip()
    if len(joined) <= max_chars:
        return joined
    sliced = joined[-max_chars:]
    if " " in sliced and len(sliced) > 20:
        sliced = sliced.split(" ", 1)[1]
    return sliced.strip()


def get_uia_selected_text(max_chars: int = 4000) -> str:
    """Read currently selected text via UI Automation without touching the clipboard. Returns '' if unavailable."""
    def _read(el, ev, get_prop):
        if _uia_prop_bool(el, get_prop, _UIA_PROP_IS_PASSWORD):
            return ""
        get_pat_as = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)
        )(ev[17])
        pat = ctypes.c_void_p()
        if get_pat_as(el, _UIA_TEXT_PATTERN_ID, ctypes.byref(_IID_IUIAutomationTextPattern), ctypes.byref(pat)) != 0 or not pat:
            return ""
        pv = ctypes.cast(pat, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        pat_release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(pv[2])
        get_sel = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(pv[5])
        arr = ctypes.c_void_p()
        try:
            if get_sel(pat, ctypes.byref(arr)) != 0 or not arr:
                return ""
            return _range_array_text(arr, 0, max_chars)
        finally:
            pat_release(pat)

    try:
        return _with_focused_element(_read, "") or ""
    except Exception:
        return ""


def get_textbox_tail(hwnd: int | None = None, max_lines: int = 2, max_chars: int = 300) -> str:
    """Read the last ~2 lines of the focused editable text box for spelling/name context.
    Strictly blocked in private_app windows and password fields (UIA IsPassword or Win32 ES_PASSWORD)."""
    hwnd = hwnd or user32.GetForegroundWindow()
    if not hwnd:
        return ""
    proc, _ = get_active_context(hwnd)
    if proc == "private_app":
        return ""

    def _read(el, ev, get_prop):
        if _uia_prop_bool(el, get_prop, _UIA_PROP_IS_PASSWORD):
            return ""
        ctype = _uia_prop_int(el, get_prop, _UIA_PROP_CONTROL_TYPE)
        if ctype not in (_UIA_EDIT, _UIA_DOCUMENT, _UIA_COMBOBOX):
            return ""
        get_pat_as = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)
        )(ev[17])
        # Try TextPattern (visible range first, then document range capped to 2500 chars)
        pat = ctypes.c_void_p()
        if get_pat_as(el, _UIA_TEXT_PATTERN_ID, ctypes.byref(_IID_IUIAutomationTextPattern), ctypes.byref(pat)) == 0 and pat:
            pv = ctypes.cast(pat, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            pat_release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(pv[2])
            get_vis = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(pv[6])
            get_doc = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(pv[7])
            try:
                arr = ctypes.c_void_p()
                if get_vis(pat, ctypes.byref(arr)) == 0 and arr:
                    txt = _range_array_text(arr, -1, 2000)
                    if txt and txt.strip():
                        return tail_lines(txt, max_lines, max_chars)
                doc = ctypes.c_void_p()
                if get_doc(pat, ctypes.byref(doc)) == 0 and doc:
                    txt = _range_text(doc, 2500)
                    if txt and txt.strip():
                        return tail_lines(txt, max_lines, max_chars)
            finally:
                pat_release(pat)

        # Try ValuePattern (single-line inputs, search bars, classic edit boxes)
        vpat = ctypes.c_void_p()
        if get_pat_as(el, _UIA_VALUE_PATTERN_ID, ctypes.byref(_IID_IUIAutomationValuePattern), ctypes.byref(vpat)) == 0 and vpat:
            vpv = ctypes.cast(vpat, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            vpat_release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vpv[2])
            get_val = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(vpv[4])
            bstr = ctypes.c_void_p()
            try:
                if get_val(vpat, ctypes.byref(bstr)) == 0 and bstr:
                    return tail_lines(ctypes.wstring_at(bstr.value), max_lines, max_chars)
            finally:
                if bstr:
                    oleaut32.SysFreeString(bstr)
                vpat_release(vpat)
        return ""

    try:
        txt = _with_focused_element(_read, "") or ""
        if txt:
            return txt
    except Exception:
        pass

    # Classic Win32 Edit control fallback (checks ES_PASSWORD 0x20)
    try:
        tid = user32.GetWindowThreadProcessId(hwnd, None)
        gi = _GUITHREADINFO(cbSize=ctypes.sizeof(_GUITHREADINFO))
        if user32.GetGUIThreadInfo(tid, ctypes.byref(gi)) and gi.hwndCaret:
            style = user32.GetWindowLongW(gi.hwndCaret, -16)
            if style & 0x0020:  # ES_PASSWORD
                return ""
            buf = ctypes.create_unicode_buffer(2048)
            res = ctypes.c_size_t()
            if user32.SendMessageTimeoutW(gi.hwndCaret, 0x000D, 2048, buf, 0x0002, 50, ctypes.byref(res)):
                return tail_lines(buf.value, max_lines, max_chars)
    except Exception:
        pass
    return ""


def is_editable_focus(hwnd: int | None = None) -> bool:
    """True when the user's focus is inside an editable text field or terminal."""
    hwnd = hwnd or user32.GetForegroundWindow()
    if not hwnd:
        return False
    cls = _window_class(hwnd)
    if cls in NON_EDIT_CLASSES:
        return False

    tid = user32.GetWindowThreadProcessId(hwnd, None)
    gi = _GUITHREADINFO(cbSize=ctypes.sizeof(_GUITHREADINFO))
    if user32.GetGUIThreadInfo(tid, ctypes.byref(gi)) and gi.hwndCaret:
        return True
    if _has_msaa_caret(hwnd):
        return True

    proc = _process_name(hwnd).lower()

    def _check(el, _ev, get_prop):
        ctype = _uia_prop_int(el, get_prop, _UIA_PROP_CONTROL_TYPE)
        is_val = _uia_prop_bool(el, get_prop, _UIA_PROP_IS_VALUE_PAT)
        readonly = _uia_prop_bool(el, get_prop, _UIA_PROP_VALUE_READONLY)
        text_edit = _uia_prop_bool(el, get_prop, _UIA_PROP_IS_TEXT_EDIT_PAT)

        if ctype in (_UIA_EDIT, _UIA_DOCUMENT):
            if is_val and readonly and not text_edit:
                return False
            return True
        if ctype == _UIA_COMBOBOX:
            return bool(text_edit or (is_val and not readonly))
        if ctype in (_UIA_PANE, _UIA_CUSTOM, _UIA_GROUP):
            if text_edit:
                return True
            return proc in TERMINAL_OR_EDITOR_PROCS
        if ctype is not None:
            return False
        return True

    return bool(_with_focused_element(_check, True))
