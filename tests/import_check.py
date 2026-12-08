import importlib

for mod in ("numpy", "sounddevice", "keyboard", "pyperclip", "PIL", "pystray", "tkinter",
            "huggingface_hub", "tokenizers", "onnxruntime", "ctranslate2", "av"):
    try:
        importlib.import_module(mod)
        print(f"{mod:16} OK")
    except Exception as e:
        print(f"{mod:16} BLOCKED/FAILED: {str(e)[:110]}")
