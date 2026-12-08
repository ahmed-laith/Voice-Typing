"""Is F1 currently owned by a running Voice Typing? Tries to register F1 itself: failure 1409 means it is taken."""
import ctypes

u, k = ctypes.windll.user32, ctypes.windll.kernel32
if u.RegisterHotKey(None, 99, 0x4000, 0x70):
    u.UnregisterHotKey(None, 99)
    print("F1 is FREE: no program owns it right now (Voice Typing is not holding it)")
else:
    err = k.GetLastError()
    print("F1 is TAKEN (error %d): the running app owns it" % err if err == 1409 else "RegisterHotKey failed, error %d" % err)
