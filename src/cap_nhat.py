"""Tự cập nhật Pam Muse từ GitHub Releases (repo công khai PhucTDPAM/pam-muse).

Kiểm tra bản mới lúc mở app và mỗi 6 giờ. Người dùng bấm Cập nhật thì tải gói zip của bản mới, giải nén vào
data/cap-nhat/, rồi giao cho một script PowerShell chạy độc lập: chờ app thoát → thay _app/, web/, exe → mở lại app.
data/ (tài khoản, cookie, cài đặt) và output/ không bị đụng tới.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

import kho

PHIEN_BAN = "1.0.2"
REPO = "PhucTDPAM/pam-muse"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
THU = kho.DATA / "cap-nhat"
DONG_GOI = getattr(sys, "frozen", False)
# chỉ tự thay file ở bản exe phát hành; thư mục mã nguồn (có src/app.py) thì không đụng
DUOC_PHEP = DONG_GOI and not any((kho.GOC / p).exists() for p in ("src/app.py", "app.py"))

trang_thai: dict = {"hien_tai": PHIEN_BAN, "moi": None, "ghi_chu": "", "url": "", "co": 0, "trang": "",
                    "kiem_luc": 0, "dang": False, "pt": 0, "buoc": "", "loi": "", "duoc_phep": DUOC_PHEP}


def _so(v: str) -> tuple:
    return tuple(int(x) for x in "".join(c if c.isdigit() or c == "." else "" for c in v).split(".") if x)


def _mo(url: str, timeout: int = 20):
    rq = urllib.request.Request(url, headers={"User-Agent": "PamMuse-updater", "Accept": "application/vnd.github+json"})
    return urllib.request.urlopen(rq, timeout=timeout)


def kiem() -> dict:
    """Hỏi GitHub bản phát hành mới nhất; có bản mới hơn thì ghi vào trang_thai['moi']."""
    try:
        with _mo(API) as r:
            rel = json.load(r)
        tag = rel.get("tag_name") or ""
        zipf = next((a for a in rel.get("assets", []) if a.get("name", "").lower().endswith(".zip")), None)
        trang_thai.update(kiem_luc=time.time(), loi="" if not trang_thai["dang"] else trang_thai["loi"])
        if zipf and _so(tag) > _so(PHIEN_BAN):
            trang_thai.update(moi=tag.lstrip("v"), ghi_chu=(rel.get("body") or "")[:3000], url=zipf["browser_download_url"],
                              co=zipf.get("size", 0), trang=rel.get("html_url", ""))
        else:
            trang_thai.update(moi=None)
    except Exception as e:
        trang_thai.update(kiem_luc=time.time(), loi_kiem=str(e)[:200])
    return trang_thai


def kiem_nen() -> None:
    def lap():
        time.sleep(5)
        while True:
            kiem()
            time.sleep(6 * 3600)
    threading.Thread(target=lap, daemon=True).start()


_SCRIPT = r"""param([int]$P, [string]$Moi, [string]$Goc, [string]$Exe)
$log = Join-Path $Goc 'data\cap-nhat\cap-nhat.log'
function Ghi($m) { Add-Content -Path $log -Value ("{0} {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m) -Encoding UTF8 }
Ghi "chờ Pam Muse (PID $P) thoát"
for ($i = 0; $i -lt 120; $i++) { if (-not (Get-Process -Id $P -ErrorAction SilentlyContinue)) { break }; Start-Sleep 1 }
Start-Sleep 2
$ok = $true
robocopy "$Moi\_app" "$Goc\_app" /MIR /R:5 /W:1 /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { $ok = $false; Ghi "lỗi chép _app (robocopy $LASTEXITCODE)" }
robocopy "$Moi\web" "$Goc\web" /E /R:5 /W:1 /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { $ok = $false; Ghi "lỗi chép web (robocopy $LASTEXITCODE)" }
for ($i = 0; $i -lt 10; $i++) {
  try { Copy-Item -LiteralPath "$Moi\Pam Muse.exe" -Destination "$Goc\$Exe" -Force -ErrorAction Stop; break }
  catch { if ($i -eq 9) { $ok = $false; Ghi "lỗi chép exe: $_" }; Start-Sleep 1 }
}
if ($ok) { Ghi "đã cập nhật xong"; Remove-Item -LiteralPath $Moi -Recurse -Force -ErrorAction SilentlyContinue }
Start-Process -FilePath "$Goc\$Exe" -WorkingDirectory $Goc
"""


def cap_nhat(tat_app, ban: bool) -> None:
    """Tải và cài bản mới ở luồng nền. tat_app(): đóng hẳn app (dừng tài khoản, đóng cửa sổ, thoát)."""
    if not DUOC_PHEP:
        raise RuntimeError("Đây là bản chạy từ mã nguồn — không tự cập nhật (chỉ bản exe phát hành mới tự cập nhật)")
    if ban:
        raise RuntimeError("Đang chạy hàng đợi / tài khoản đang bận — dừng hoặc chờ xong rồi cập nhật")
    if trang_thai["dang"]:
        raise RuntimeError("Đang cập nhật")
    if not trang_thai.get("moi"):
        kiem()
        if not trang_thai.get("moi"):
            raise RuntimeError("Đang dùng bản mới nhất")

    def chay():
        trang_thai.update(dang=True, pt=0, buoc="Đang tải bản mới…", loi="")
        try:
            shutil.rmtree(THU, ignore_errors=True)
            THU.mkdir(parents=True, exist_ok=True)
            goi = THU / "goi.zip"
            with _mo(trang_thai["url"], timeout=60) as r, open(goi, "wb") as f:
                tong, da = int(r.headers.get("Content-Length") or trang_thai["co"] or 0), 0
                while chunk := r.read(1 << 20):
                    f.write(chunk)
                    da += len(chunk)
                    if tong:
                        trang_thai["pt"] = min(99, da * 100 // tong)
            trang_thai.update(buoc="Đang giải nén…", pt=99)
            moi = THU / "moi"
            with zipfile.ZipFile(goi) as z:
                z.extractall(moi)
            exe_moi = next(moi.rglob("Pam Muse.exe"), None)
            if not exe_moi or not (exe_moi.parent / "_app").is_dir():
                raise RuntimeError("gói cập nhật thiếu Pam Muse.exe / _app")
            goi.unlink(missing_ok=True)
            ps1 = THU / "cap-nhat.ps1"
            ps1.write_text(_SCRIPT, encoding="utf-8-sig")  # PowerShell 5.1 cần BOM để đọc tiếng Việt
            import os
            lenh = (f'powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{ps1}" '
                    f'-P {os.getpid()} -Moi "{exe_moi.parent}" -Goc "{kho.GOC}" -Exe "{Path(sys.executable).name}"')
            # tạo tiến trình qua WMI: không phải tiến trình con của app nên không bị đóng theo khi app tự thoát
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                "(Invoke-CimMethod -ClassName Win32_Process -MethodName Create "
                                "-Arguments @{CommandLine=$env:PAM_CN}).ReturnValue"],
                               capture_output=True, text=True, timeout=30, env={**os.environ, "PAM_CN": lenh},
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.stdout.strip() != "0":
                raise RuntimeError(f"không khởi chạy được trình cập nhật ({(r.stdout or r.stderr).strip()[:120]})")
            trang_thai.update(buoc="Đang khởi động lại…", pt=100)
            time.sleep(1)
            tat_app()
        except Exception as e:
            trang_thai.update(dang=False, loi=str(e).splitlines()[0][:200], buoc="")
    threading.Thread(target=chay, daemon=True).start()
