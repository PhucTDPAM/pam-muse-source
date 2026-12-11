"""Dò các trình duyệt nhân Chromium trên máy (Chrome, Edge, Brave, Cốc Cốc, Vivaldi, Opera) và Chromium riêng của Playwright."""
from __future__ import annotations

import os
import re
import subprocess
import threading
from pathlib import Path

THU_TU = ["chrome", "msedge", "brave", "coccoc", "vivaldi", "opera", "chromium"]
TEN = {"chrome": "Google Chrome", "msedge": "Microsoft Edge", "brave": "Brave", "coccoc": "Cốc Cốc",
       "vivaldi": "Vivaldi", "opera": "Opera", "chromium": "Chromium riêng"}
_DUONG = {
    "chrome": [r"%ProgramFiles%\Google\Chrome\Application\chrome.exe", r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
               r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"],
    "msedge": [r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe", r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"],
    "brave": [r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe", r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"],
    "coccoc": [r"%LOCALAPPDATA%\CocCoc\Browser\Application\browser.exe", r"%ProgramFiles%\CocCoc\Browser\Application\browser.exe",
               r"%ProgramFiles(x86)%\CocCoc\Browser\Application\browser.exe"],
    "vivaldi": [r"%LOCALAPPDATA%\Vivaldi\Application\vivaldi.exe", r"%ProgramFiles%\Vivaldi\Application\vivaldi.exe"],
    "opera": [r"%LOCALAPPDATA%\Programs\Opera\opera.exe", r"%ProgramFiles%\Opera\opera.exe"],
}
_bo_nho: list[dict] | None = None
tai_chromium = {"dang": False, "loi": ""}


def _phien_ban(exe: Path) -> str:
    """Thư mục cài của trình duyệt Chromium có thư mục con mang tên phiên bản (158.0.8127.108)."""
    try:
        ds = [d.name for d in exe.parent.iterdir() if d.is_dir() and re.fullmatch(r"\d+(\.\d+){2,3}", d.name)]
        if ds:
            return max(ds, key=lambda v: tuple(int(x) for x in v.split(".")))
    except Exception:
        pass
    return ""


def _chromium_playwright() -> Path | None:
    goc = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright")
    ds = sorted(goc.glob("chromium-*/chrome-win*/chrome.exe"), reverse=True)
    return ds[0] if ds else None


def quet(lai: bool = False) -> list[dict]:
    global _bo_nho
    if _bo_nho is not None and not lai:
        return _bo_nho
    ra = []
    for k, ds in _DUONG.items():
        exe = next((Path(os.path.expandvars(x)) for x in ds if Path(os.path.expandvars(x)).is_file()), None)
        if exe:
            ra.append({"key": k, "ten": TEN[k], "exe": str(exe), "ban": _phien_ban(exe)})
    cr = _chromium_playwright()
    if cr:
        m = re.search(r"chromium-(\d+)", str(cr))
        ra.append({"key": "chromium", "ten": TEN["chromium"], "exe": str(cr), "ban": f"bản dựng {m.group(1)}" if m else ""})
    ra.sort(key=lambda x: THU_TU.index(x["key"]))
    _bo_nho = ra
    return ra


def chon(key: str) -> dict | None:
    """Trình duyệt theo key; 'tu_dong' hoặc rỗng = cái đầu tiên có trên máy theo thứ tự ưu tiên."""
    ds = quet()
    if key and key != "tu_dong":
        x = next((b for b in ds if b["key"] == key), None)
        if x:
            return x
    return ds[0] if ds else None


def tai_chromium_nen() -> None:
    if tai_chromium["dang"]:
        return

    def chay():
        tai_chromium.update(dang=True, loi="")
        try:
            # bản exe: sys.executable là Pam Muse.exe → gọi thẳng driver của Playwright (node + cli.js) đóng gói kèm
            from playwright._impl._driver import compute_driver_executable, get_driver_env
            node, cli = compute_driver_executable()
            r = subprocess.run([node, cli, "install", "chromium"], capture_output=True, text=True, env=get_driver_env(),
                               timeout=1800, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.returncode:
                tai_chromium["loi"] = (r.stderr or r.stdout)[-300:]
        except Exception as e:
            tai_chromium["loi"] = str(e)[:300]
        finally:
            tai_chromium["dang"] = False
            quet(lai=True)
    threading.Thread(target=chay, daemon=True).start()
