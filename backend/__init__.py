"""
Jetson Nano AI Vision Search - Backend Package
"""
__version__ = "6.1.0"


def _ensure_ffmpeg_on_path():
    """
    Puts ffmpeg's folder on this process's PATH if ffmpeg is installed but not visible.

    On Windows a terminal opened before ffmpeg was installed (for example inside VS Code) keeps
    the old PATH, so every `subprocess.run(["ffmpeg", ...])` fails with WinError 2. This reads
    the current PATH from the registry and, failing that, looks in the winget package folder.
    Does nothing when ffmpeg is already found or on other systems.
    """
    import os
    import shutil

    if os.name != "nt" or shutil.which("ffmpeg"):
        return
    candidates = []
    try:
        import winreg
        for root, key in ((winreg.HKEY_CURRENT_USER, r"Environment"),
                          (winreg.HKEY_LOCAL_MACHINE,
                           r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
            try:
                with winreg.OpenKey(root, key) as k:
                    value, _ = winreg.QueryValueEx(k, "Path")
                    candidates += [os.path.expandvars(p) for p in value.split(";") if p]
            except OSError:
                pass
    except ImportError:
        pass
    winget = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet")
    candidates.append(os.path.join(winget, "Links"))
    packages = os.path.join(winget, "Packages")
    if os.path.isdir(packages):
        for name in os.listdir(packages):
            if "ffmpeg" in name.lower():
                for dirpath, _dirs, files in os.walk(os.path.join(packages, name)):
                    if "ffmpeg.exe" in files:
                        candidates.append(dirpath)
    for folder in candidates:
        if os.path.isfile(os.path.join(folder, "ffmpeg.exe")):
            os.environ["PATH"] = folder + os.pathsep + os.environ.get("PATH", "")
            print(f"[startup] ffmpeg found at {folder}; added to PATH for this server")
            return


_ensure_ffmpeg_on_path()
