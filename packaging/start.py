"""Run the isolated update helper only for a normal installed launch."""
import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def updating():
    if not getattr(sys, "frozen", False) or "--self-check" in sys.argv:
        return False
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    # Keep the handle open until process exit so setup never replaces a live app.
    handle = kernel.CreateMutexW(None, False, "Local\\InvoiceImport-4202F56E")
    if handle and ctypes.get_last_error() == 183:
        return True
    if not handle or "--after-update" in sys.argv:
        return False
    kernel.OpenMutexW.restype = ctypes.c_void_p
    if kernel.OpenMutexW(0x100000, False, "Local\\InvoiceImport-4202F56E-install"):
        return True
    try:
        folder = Path(tempfile.mkdtemp(prefix="InvoiceImport-update-"))
        helper = folder / "Updater.exe"
        shutil.copyfile(Path(sys.executable).with_name(helper.name), helper)
        env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
        with subprocess.Popen([helper, sys.executable, str(os.getpid())], env=env,
                              stdout=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW) as child:
            if child.stdout.readline().strip() == b"READY":
                os._exit(0)
        shutil.rmtree(folder, ignore_errors=True)
    except OSError:
        pass
    return False


if __name__ == "__main__" and not updating():
    from invoice_import.window import main
    main()
