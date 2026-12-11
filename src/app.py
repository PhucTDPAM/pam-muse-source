"""Pam Muse: máy chủ giao diện cục bộ (http://127.0.0.1:8797) + điều phối nhiều tài khoản Muse.

Chạy:  python src/app.py            (tự mở cửa sổ giao diện)
       python src/app.py --khong-mo  (chỉ chạy máy chủ)
"""
from __future__ import annotations

import json
import mimetypes
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

DONG_GOI = getattr(sys, "frozen", False)  # chạy từ "Pam Muse.exe"
if DONG_GOI:
    _goc = Path(sys.executable).resolve().parent
    (_goc / "data").mkdir(parents=True, exist_ok=True)
    if sys.stdout is None or sys.stderr is None:  # exe không có cửa sổ đen → ghi nhật ký ra tệp
        sys.stdout = sys.stderr = open(_goc / "data" / "app.log", "a", encoding="utf-8", buffering=1)
    # Playwright đóng gói mặc định tìm Chromium bên trong exe → trỏ về chỗ cài chuẩn
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright"))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)

import cap_nhat
import kho
import nguoi_dung as nd_mod
import trinh_duyet
from dieu_phoi import DieuPhoi

CONG = int(os.environ.get("DPMUSE_PORT", "8797"))
MO_MANG = bool(kho.cai_dat().get("mo_mang"))  # đọc lúc khởi động; đổi thì phải khởi động lại
WEB = kho.GOC / "web"
dp = DieuPhoi()


THAM_CHIEU = kho.DATA / "tham-chieu"


DUOI_NHAN = (".png", ".jpg", ".jpeg", ".webp", ".mp4", ".webm", ".mov")


def luu_tai_len(du_lieu: bytes, ten_goc: str) -> dict:
    import hashlib
    import re
    if len(du_lieu) > 500 * 1024 * 1024:
        raise ValueError("Tệp quá lớn (tối đa 500 MB)")
    goc = Path(ten_goc or "tep.png")
    duoi = goc.suffix.lower()
    if duoi not in DUOI_NHAN:
        raise ValueError(f"Không nhận tệp {duoi or 'không đuôi'} — chỉ ảnh (png/jpg/webp) hoặc video (mp4/webm/mov)")
    ten = re.sub(r"[^\w\-]+", "-", goc.stem, flags=re.U).strip("-")[:40] or "tep"
    THAM_CHIEU.mkdir(parents=True, exist_ok=True)
    tep = THAM_CHIEU / f"{hashlib.sha1(du_lieu).hexdigest()[:10]}-{ten}{duoi}"
    if not tep.exists():
        tep.write_bytes(du_lieu)
    return {"duong": str(tep), "ten": ten}


def tai_len(dl: dict) -> dict:
    """Ảnh tham chiếu kéo thả từ giao diện (dataURL) → data/tham-chieu/<băm>-<tên>.<đuôi>."""
    import base64
    import hashlib
    import re
    dau, b64 = str(dl["du_lieu"]).split(",", 1)
    du_lieu = base64.b64decode(b64)
    if len(du_lieu) > 30 * 1024 * 1024:
        raise ValueError("Ảnh quá lớn (tối đa 30 MB)")
    goc = Path(dl.get("ten") or "anh.png")
    duoi = goc.suffix.lower() if goc.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") else ".png"
    ten = re.sub(r"[^\w\-]+", "-", goc.stem, flags=re.U).strip("-")[:40] or "anh"
    THAM_CHIEU.mkdir(parents=True, exist_ok=True)
    tep = THAM_CHIEU / f"{hashlib.sha1(du_lieu).hexdigest()[:10]}-{ten}{duoi}"
    if not tep.exists():
        tep.write_bytes(du_lieu)
    return {"duong": str(tep), "ten": ten}


def _api_goc(duong: str, dl: dict):
    if duong == "/api/trang-thai":
        return {"tai_khoan": [kho.tk_cong_khai(t) for t in kho.ds_tai_khoan()], "cai_dat": kho.cai_dat(),
                "trinh_duyet": trinh_duyet.quet(), "tai_chromium": trinh_duyet.tai_chromium, "output": str(kho.OUTPUT),
                "thu_vien": {k: kho.tv_lay(k) for k in kho._doc(kho.TEP_TV, {})}, "ds_du_an": kho.ds_du_an(), "cap_nhat": cap_nhat.trang_thai, "phong_cach_ds": kho.pc_lay(),
                "ds_nhom": [{"id": g["id"], "ten": g["ten"], "may_luc": (dp.may_tt.get(g["id"]) or {}).get("luc")} for g in nd_mod.ds_nhom()],
                **dp.trang_thai()}
    if duong == "/api/tk/luu":
        if dl.get("id") and dl["id"] in dp.tk_ban and ("cookie" in dl or "proxy" in dl):
            raise RuntimeError("Tài khoản đang chạy, dừng trước khi đổi cookie/proxy")
        if not dl.get("id") and not (dl.get("ten") or "").strip():
            dl["ten"] = f"Muse {len(kho.ds_tai_khoan()) + 1}"
        if dl.get("id") and not dl.get("proxy_doi"):
            dl.pop("proxy", None)  # giao diện không gửi lại proxy cũ (đã che), chỉ đổi khi người dùng sửa
        moi = not dl.get("id")
        co_cookie = bool((dl.get("cookie") or "").strip())
        tk = kho.luu_tk(dl)
        # tự kiểm tra 1 lần: tài khoản mới, hoặc vừa đổi cookie / proxy
        tu_kiem = ""
        if moi or co_cookie or dl.get("proxy_doi"):
            tu_kiem = "day_du" if (co_cookie or tk.get("so_cookie") or tk.get("dang_nhap")) else "ip"
            try:
                dp.kiem_tra(tk["id"], chi_ip=tu_kiem == "ip")
            except Exception as e:
                dp.log(f"[{tk.get('ten')}] chưa tự kiểm tra được: {e}")
                tu_kiem = ""
        return {**kho.tk_cong_khai(tk), "tu_kiem": tu_kiem}
    if duong == "/api/tk/xoa":
        if dl["id"] in dp.tk_ban:
            raise RuntimeError("Tài khoản đang chạy")
        kho.xoa_tk(dl["id"])
        return {"ok": True}
    if duong == "/api/tk/thu-video":
        ids = dl.get("ids") or [t["id"] for t in kho.ds_tai_khoan() if t.get("bat") and not t.get("nhom")]
        return {"chay": dp.thu_video(ids)}
    if duong == "/api/tk/kiem-tra":
        dp.kiem_tra(dl["id"], chi_ip=bool(dl.get("chi_ip")))
        return {"ok": True}
    if duong == "/api/tk/mo":
        dp.mo_tay(dl["id"], sach=bool(dl.get("sach")))
        return {"ok": True}
    if duong == "/api/tk/gan-proxy":
        n = kho.gan_proxy_loat([i for i in dl["ids"] if i not in dp.tk_ban], str(dl.get("ds", "")).splitlines(), bool(dl.get("vong", True)))
        return {"ok": True, "so": n}
    if duong == "/api/tk/loat":
        ids, hd, loi = dl.get("ids") or [], dl.get("hanh_dong"), []
        for i in ids:
            try:
                if hd in ("bat", "tat"):
                    kho.luu_tk({"id": i, "bat": hd == "bat"})
                elif hd == "kiem":
                    dp.kiem_tra(i)
                elif hd == "kiem_ip":
                    dp.kiem_tra(i, chi_ip=True)
                elif hd == "nhan_vien":
                    kho.luu_tk({"id": i, "nhan_vien": dl.get("gia_tri", "")})
                elif hd == "trinh_duyet":
                    kho.luu_tk({"id": i, "trinh_duyet": dl.get("gia_tri", "")})
                elif hd == "vai_tro":
                    kho.luu_tk({"id": i, "vai_tro": dl.get("gia_tri", "")})
                elif hd == "xoa":
                    if i in dp.tk_ban:
                        raise RuntimeError("đang chạy")
                    kho.xoa_tk(i)
            except Exception as e:
                loi.append(f"{(kho.lay_tk(i) or {}).get('ten', i)}: {e}")
        return {"ok": True, "loi": loi}
    if duong == "/api/tk/phien-rieng":  # làm lại hồ sơ sạch + phiên đăng nhập riêng từ cookie đang lưu
        if dl["id"] in dp.tk_ban:
            raise RuntimeError("Tài khoản đang chạy")
        if not kho.tep_cookie(dl["id"]).exists():
            raise RuntimeError("Tài khoản chưa có cookie — dán cookie trước")
        kho.cap_nhat_tk(dl["id"], cookie_moi=True)
        dp.kiem_tra(dl["id"])
        return {"ok": True}
    if duong == "/api/tk/xoa-ho-so":
        import shutil
        if dl["id"] in dp.tk_ban:
            raise RuntimeError("Tài khoản đang chạy")
        for d in kho.thu_muc_tk(dl["id"]).glob("ho-so-*"):
            shutil.rmtree(d, ignore_errors=True)
        kho.cap_nhat_tk(dl["id"], dang_nhap=None)
        return {"ok": True}
    if duong == "/api/xoa-nhat-ky":
        dp.nhat_ky.clear()
        return {"ok": True}
    if duong == "/api/dong-trinh-duyet":
        dp.dong_tat_ca()
        return {"ok": True}
    if duong == "/api/trinh-duyet/quet":
        return {"ds": trinh_duyet.quet(lai=True)}
    if duong == "/api/trinh-duyet/tai":
        trinh_duyet.tai_chromium_nen()
        return {"ok": True}
    if duong == "/api/cai-dat":
        return kho.luu_cai_dat(dl)
    if duong == "/api/hang/them":
        return dp.them(dl)
    if duong in ("/api/hang/chay", "/api/chay"):
        return dp.chay()
    if duong == "/api/dung":
        dp.dung_lai()
        return {"ok": True}
    if duong == "/api/hang/lam-lai":
        return {"so": dp.lam_lai(dl.get("ids") or [], dl.get("tk_rieng"))}
    if duong == "/api/hang/dung-muc":
        return {"kq": dp.dung_muc(dl["id"], dl.get("tk_rieng"))}
    if duong == "/api/hang/ban-cu":
        return {"ds": dp.ban_cu(dl["id"])}
    if duong == "/api/hang/khoi-phuc":
        dp.khoi_phuc(dl["id"], dl["tep"])
        return {"ok": True}
    if duong == "/api/hang/lam-lai-loi":
        return {"so": dp.lam_lai_loi(dl.get("du_an", ""))}
    if duong == "/api/hang/xoa":
        return {"so": dp.xoa(dl.get("ids") or [])}
    if duong == "/api/hang/duyet":
        return {"so": dp.duyet(dl.get("ids") or [], bool(dl.get("dat", True)))}
    if duong == "/api/tai-len":
        return tai_len(dl)
    if duong == "/api/cap-nhat/kiem":
        return cap_nhat.kiem()
    if duong == "/api/cap-nhat":
        cap_nhat.cap_nhat(tat_ban_nay, ban=dp.dang_chay() or bool(dp.tk_ban))
        return {"ok": True}
    if duong == "/api/tat":
        threading.Thread(target=tat_ban_nay, daemon=True).start()
        return {"ok": True}
    if duong == "/api/phong-cach/luu":
        return {n: kho.pc_luu(n, dl[n]) for n in kho.NHOM_PC if isinstance(dl.get(n), list)}
    if duong == "/api/phong-cach/khoi-phuc":
        return {"ds": kho.pc_khoi_phuc(dl.get("nhom", ""))}
    if duong == "/api/thu-vien/them":
        return kho.tv_them(dp._du_an(dl.get("du_an")), dl["nhom"], dl["duong"], dl.get("ten") or "", dl.get("so"))
    if duong == "/api/thu-vien/sua":
        kho.tv_sua(dp._du_an(dl.get("du_an")), dl["id"], **{k: dl[k] for k in ("ten", "so") if k in dl})
        return {"ok": True}
    if duong == "/api/thu-vien/xoa":
        kho.tv_xoa(dp._du_an(dl.get("du_an")), dl.get("ids") or [])
        return {"ok": True}
    if duong == "/api/mo-tep":
        tep = Path(dl["duong"])
        if tep.is_file():
            subprocess.Popen(["explorer", "/select,", str(tep)])
        return {"ok": True}
    if duong == "/api/chon-thu-muc":  # hộp chọn thư mục của Windows (app chạy trên chính máy này)
        kq = {}
        def hoi():
            import tkinter
            from tkinter import filedialog
            r = tkinter.Tk(); r.withdraw(); r.attributes("-topmost", True)
            kq["p"] = filedialog.askdirectory(parent=r, title=dl.get("tieu_de") or "Chọn thư mục", initialdir=dl.get("tu") or str(Path.home()))
            r.destroy()
        t = threading.Thread(target=hoi); t.start(); t.join()
        return {"duong": str(Path(kq["p"])) if kq.get("p") else ""}
    if duong == "/api/chep-video-xong":
        return {"so": dp.chep_tat_ca(dl.get("du_an", ""))}
    if duong == "/api/du-an/tao":
        d = dp._du_an(dl.get("du_an"))
        (kho.OUTPUT / d).mkdir(parents=True, exist_ok=True)
        return {"du_an": d}
    if duong == "/api/mo-thu-muc":
        p = Path(dl.get("duong") or kho.OUTPUT)
        p.mkdir(parents=True, exist_ok=True)
        os.startfile(str(p))  # noqa: S606 — chỉ mở thư mục trong Explorer
        return {"ok": True}
    raise KeyError(duong)


# ---------- phân quyền web: Quản trị / Nhân sự ----------

NS_CHO_PHEP = {"/api/trang-thai", "/api/hang/them", "/api/hang/chay", "/api/chay", "/api/hang/lam-lai", "/api/hang/dung-muc",
               "/api/hang/ban-cu", "/api/hang/khoi-phuc", "/api/hang/lam-lai-loi", "/api/hang/xoa", "/api/hang/duyet",
               "/api/tai-len", "/api/thu-vien/them", "/api/thu-vien/sua", "/api/thu-vien/xoa", "/api/du-an/tao",
               "/api/cap-nhat/kiem"}


def _bo_tien_to(d: str, tt: str) -> str:
    return d[len(tt):] if tt and d.startswith(tt) else d


def _cua_ns(d: str, tt: str) -> str:
    """Tên dự án nhân sự gửi lên → luôn nằm trong vùng của họ: 'Robot/Tập 01' → '[lan] Robot/Tập 01'."""
    d = dp._du_an(d)
    return d if d.startswith(tt) else dp._du_an(tt + d)


def _la_cua(it: dict | None, vung) -> bool:
    """vung: một tiền tố hoặc tuple tiền tố (admin nhóm thấy mọi người trong nhóm)."""
    return bool(it) and it["du_an"].startswith(vung)


# admin nhóm: thêm các API tài khoản Muse của nhóm (kiểm quyền riêng trong _api)
QTN_TK = {"/api/tk/luu", "/api/tk/xoa", "/api/tk/kiem-tra", "/api/tk/loat", "/api/tk/mo"}


def _tk_nhom(nd: dict) -> list[dict]:
    return [t for t in kho.ds_tai_khoan() if nd.get("nhom") and (t.get("nhom") or "") == nd["nhom"]]


def _loc_trang_thai(kq: dict, nd: dict) -> dict:
    """Bản trạng thái cho nhân sự: chỉ dự án / mục của họ, không có thông tin tài khoản Muse.
    Admin nhóm: thêm việc của cả nhóm và tài khoản Muse của nhóm."""
    tt = nd_mod.vung(nd)
    nhom = nd.get("nhom") or ""
    tk = [t for t in kq.get("tai_khoan", []) if (t.get("nhom") or "") == nhom]
    tk_nhom = {t["id"] for t in tk} if nd["vai_tro"] == "qt_nhom" else set()
    ten_tk_nhom = [f"[{t['ten']}]" for t in tk if t["id"] in tk_nhom]
    kq["so_tk"] = {"tong": sum(1 for t in tk if t.get("bat") and t.get("vai_tro") != "sep"),
                   "san_sang": sum(1 for t in tk if t.get("bat") and t.get("dang_nhap") and not t.get("het_luot_hom_nay")
                                   and t.get("vai_tro") != "sep")}
    kq["tai_khoan"] = [t for t in tk if t["id"] in tk_nhom]
    kq["tk_tt"] = {k: v for k, v in kq.get("tk_tt", {}).items() if k in tk_nhom}
    kq["kiem"] = {k: v for k, v in kq.get("kiem", {}).items() if k in tk_nhom}
    kq["tk_dang_lam"] = {k: v for k, v in kq.get("tk_dang_lam", {}).items() if k in tk_nhom}
    kq["cua_so_tay"] = [k for k in kq.get("cua_so_tay", []) if k in tk_nhom]
    kq["trinh_duyet"], kq["tk_ban"], kq["output"] = [], [], ""
    kq["hang"] = [{k: v for k, v in it.items() if k not in ("tk", "tk_rieng", "da_thu")} for it in kq["hang"] if it["du_an"].startswith(tt)]
    kq["du_an"] = {k: v for k, v in kq["du_an"].items() if k.startswith(tt)}
    kq["thu_vien"] = {k: v for k, v in kq["thu_vien"].items() if k.startswith(tt)}
    kq["ds_du_an"] = [d for d in kq.get("ds_du_an", []) if d.startswith(tt)]
    kq["nhat_ky"] = [x for x in kq["nhat_ky"] if any(p in x for p in tt) or any(x[9:].startswith(n) for n in ten_tk_nhom)]
    kq["cai_dat"] = {k: v for k, v in kq["cai_dat"].items() if k not in ("thu_muc_video", "url")}
    kq.pop("ds_nhom", None)
    return kq


def _ip_lan() -> list[str]:
    import socket
    ds = set()
    try:
        for x in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ds.add(x[4][0])
    except Exception:
        pass
    return sorted(i for i in ds if not i.startswith("127.") and not i.startswith("169.254."))


def _thong_ke_nd(tt: str) -> dict:
    hom_nay = time.strftime("%Y-%m-%d")
    ds = [x for x in dp.hang if (x["du_an"].startswith(tt) if tt else not x["du_an"].startswith("["))]
    dem = {k: sum(1 for x in ds if x["trang_thai"] == k) for k in ("cho", "dang", "xong", "loi")}
    dem["tong"] = len(ds)
    dem["xong_hom_nay"] = sum(1 for x in ds if x["trang_thai"] == "xong" and x.get("xong_luc")
                              and time.strftime("%Y-%m-%d", time.localtime(x["xong_luc"])) == hom_nay)
    dem["video_xong"] = sum(1 for x in ds if x["trang_thai"] == "xong" and x["loai"] in ("video", "sua_video"))
    dem["du_an"] = sorted({_bo_tien_to(x["du_an"], tt) for x in ds})
    return dem


CF_DIR = Path.home() / ".cloudflared"
CF_EXE = next((p for p in (Path(os.environ.get("ProgramFiles(x86)", "")) / "cloudflared" / "cloudflared.exe",
                           Path(os.environ.get("ProgramFiles", "")) / "cloudflared" / "cloudflared.exe") if p.is_file()), None)     or (Path(shutil.which("cloudflared")) if shutil.which("cloudflared") else None)
duong_ham = {"chay": False, "dia_chi": "", "loi": ""}


def _dia_chi_ham() -> str:
    try:
        import re as _re
        m = _re.search(r"hostname:\s*(\S+)", (CF_DIR / "config.yml").read_text(encoding="utf-8"))
        return f"https://{m.group(1)}" if m else ""
    except Exception:
        return ""


def chay_duong_ham() -> None:
    """Truy cập mạng đang bật + đã cài cloudflared và cấu hình đường hầm → chạy kèm app (đóng app là đóng theo)."""
    duong_ham["dia_chi"] = _dia_chi_ham()
    if not (MO_MANG and CF_EXE and duong_ham["dia_chi"]):
        return
    _ps("Get-CimInstance Win32_Process -Filter \"Name='cloudflared.exe'\" | Where-Object { $_.CommandLine -like '*tunnel*run*' } | "
        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }")  # đường hầm sót của lần chạy trước
    try:
        log = open(kho.DATA / "duong-ham.log", "a", encoding="utf-8")
        subprocess.Popen([str(CF_EXE), "tunnel", "--no-autoupdate", "run"], stdout=log, stderr=log,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        duong_ham.update(chay=True, loi="")
    except Exception as e:
        duong_ham.update(chay=False, loi=str(e)[:200])


def khoi_dong_lai() -> None:
    """Mở bản mới (--moi) qua WMI; bản mới tự đóng bản này rồi chạy với cài đặt mạng mới."""
    lenh = f'"{sys.executable}" --moi' if DONG_GOI else f'"{sys.executable}" "{Path(__file__).resolve()}" --moi'
    _ps("(Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine=$env:PAM_CL}).ReturnValue",
        PAM_CL=lenh)


def _api_qt(duong: str, dl: dict, nd: dict, ip: str):
    """API trang Quản trị."""
    if duong == "/api/qt/tong-quan":
        nds = [nd_mod.cong_khai(x) | {"tk": _thong_ke_nd(nd_mod.tien_to(x))} for x in nd_mod.ds()]
        nhoms = [{k: v for k, v in x.items() if k != "khoa_may"} | {"quyen": nd_mod.quyen_nhom(x), "may_chay": dp.may_tt.get(x["id"], {}).get("luc"), "so_nd": sum(1 for y in nd_mod.ds() if y.get("nhom") == x["id"]),
                      "so_tk": sum(1 for t in kho.ds_tai_khoan() if (t.get("nhom") or "") == x["id"])} for x in nd_mod.ds_nhom()]
        return {"nguoi_dung": nds, "nhom": nhoms, "chu_may": _thong_ke_nd(""), "hoat_dong": nd_mod.doc_hd(dl.get("nd", ""), 300),
                "mang": {"mo": bool(kho.cai_dat().get("mo_mang")), "dang_mo": MO_MANG, "cong": CONG, "ip": _ip_lan(),
                         "online": duong_ham["dia_chi"] if duong_ham["chay"] else "", "online_loi": duong_ham["loi"]}}
    if duong == "/api/qt/nd/tao":
        x = nd_mod.tao(dl.get("ten_dn", ""), dl.get("ten", ""), dl.get("mat_khau", ""), dl.get("vai_tro", "nhan_su"), dl.get("nhom", ""))
        nd_mod.ghi_hd(nd, "Tạo người dùng", f"{x['ten']} ({x['ten_dn']}, {x['vai_tro']}{', ' + x['ten_nhom'] if x['ten_nhom'] else ''})", ip)
        return x
    if duong == "/api/qt/nhom/tao":  # nhóm bên ngoài + admin đầu tiên của nhóm
        g = nd_mod.tao_nhom(dl.get("ten", ""))
        try:
            x = nd_mod.tao(dl.get("ten_dn", ""), dl.get("ten_admin", ""), dl.get("mat_khau", ""), "qt_nhom", g["id"])
        except Exception:
            nd_mod.xoa_nhom(g["id"])
            raise
        nd_mod.ghi_hd(nd, "Tạo nhóm", f"{g['ten']} · admin {x['ten_dn']}", ip)
        return {"nhom": g, "admin": x}
    if duong == "/api/qt/nhom/quyen":  # chủ máy mở / khoá chức năng cho cả nhóm (admin nhóm + người dùng của nhóm)
        g = nd_mod.dat_quyen_nhom(dl["id"], dl.get("quyen") or [])
        q = nd_mod.quyen_nhom(g)
        co_video = any(x in q for x in ("video", "sua_video"))
        for t in kho.ds_tai_khoan():  # tài khoản Muse của nhóm: chỉ ảnh, hoặc nhận cả video khi nhóm được mở video
            if (t.get("nhom") or "") == g["id"] and t.get("vai_tro") != "sep":
                kho.cap_nhat_tk(t["id"], vai_tro="" if co_video else "anh")
        TEN = {"anh": "Tạo ảnh", "video": "Tạo video", "sua_video": "Sửa video", "link": "Dán link"}
        nd_mod.ghi_hd(nd, "Quyền nhóm", f"{g['ten']}: {', '.join(TEN[x] for x in q)}", ip)
        return {"ok": True, "quyen": q}
    if duong == "/api/qt/nd/quyen":  # chủ máy đặt chức năng riêng cho từng người của nhóm (không vượt quyền của nhóm)
        x = nd_mod.dat_quyen_nd(dl["id"], dl.get("quyen"))
        TEN = {"anh": "Tạo ảnh", "video": "Tạo video", "sua_video": "Sửa video", "link": "Dán link"}
        nd_mod.ghi_hd(nd, "Quyền người dùng", f"{x['ten']} ({x['ten_dn']}): " + (", ".join(TEN[q] for q in x["quyen"]) or "không có chức năng nào"), ip)
        return x
    if duong == "/api/qt/nhom/xoa":
        g = nd_mod.lay_nhom(dl["id"])
        if any((t.get("nhom") or "") == dl["id"] for t in kho.ds_tai_khoan()):
            raise ValueError("Nhóm còn tài khoản Muse — xoá tài khoản Muse của nhóm trước")
        nd_mod.xoa_nhom(dl["id"])
        nd_mod.ghi_hd(nd, "Xoá nhóm", g["ten"] if g else dl["id"], ip)
        return {"ok": True}
    if duong == "/api/qt/nd/sua":
        x = nd_mod.sua(dl["id"], **{k: dl[k] for k in ("ten", "bat", "vai_tro", "mat_khau") if k in dl})
        viec = "đổi mật khẩu" if dl.get("mat_khau") else ("khoá" if dl.get("bat") is False else "mở khoá" if dl.get("bat") else "sửa")
        nd_mod.ghi_hd(nd, "Sửa người dùng", f"{x['ten']} ({x['ten_dn']}): {viec}", ip)
        return x
    if duong == "/api/qt/nd/xoa":
        x = nd_mod.lay(dl["id"])
        nd_mod.xoa(dl["id"])
        nd_mod.ghi_hd(nd, "Xoá người dùng", f"{x['ten']} ({x['ten_dn']})" if x else dl["id"], ip)
        return {"ok": True}
    if duong == "/api/qt/mang":
        kho.luu_cai_dat({"mo_mang": bool(dl.get("mo"))})
        nd_mod.ghi_hd(nd, "Truy cập mạng", "bật" if dl.get("mo") else "tắt", ip)
        if dl.get("ap_dung"):
            if dp.dang_chay() or dp.tk_ban:
                raise RuntimeError("Đã lưu — đang chạy hàng đợi nên chưa khởi động lại; dừng rồi bấm Áp dụng")
            threading.Thread(target=lambda: (time.sleep(0.5), khoi_dong_lai()), daemon=True).start()
        return {"ok": True}
    raise KeyError(duong)


def _api_qtn(duong: str, dl: dict, nd: dict, ip: str):
    """Trang Quản trị của admin nhóm bên ngoài: chỉ người dùng / tài khoản Muse / hoạt động của nhóm mình."""
    nhom = nd["nhom"]
    cua_nhom = lambda nd_id: (lambda x: x if x and x.get("nhom") == nhom else None)(nd_mod.lay(nd_id))
    if duong == "/api/qt/tong-quan":
        thanh_vien = [x for x in nd_mod.ds() if x.get("nhom") == nhom]
        ids = {x["id"] for x in thanh_vien}
        hd = [h for h in nd_mod.doc_hd("", 2000) if h.get("nd") in ids]
        if dl.get("nd"):
            hd = [h for h in hd if h.get("nd") == dl["nd"]]
        g = nd_mod.lay_nhom(nhom) or {}
        return {"nguoi_dung": [nd_mod.cong_khai(x) | {"tk": _thong_ke_nd(nd_mod.tien_to(x))} for x in thanh_vien],
                "hoat_dong": hd[:300], "nhom_cua_toi": {"id": nhom, "ten": g.get("ten", ""), "co_khoa_may": bool(g.get("khoa_may")),
                                                         "khoa_may_luc": g.get("khoa_may_luc")},
                "may_chay": dp.may_tt.get(nhom) and {k: dp.may_tt[nhom][k] for k in ("luc", "ip", "phien_ban")},
                "may_chu": duong_ham["dia_chi"] if duong_ham["chay"] else ""}
    if duong == "/api/qt/may/goi":  # bộ cài máy chạy đã kèm khoá: giải nén là chạy
        goc = kho.DATA / "goi-may-chay.zip"
        if not goc.exists():
            raise ValueError("Chủ hệ thống chưa đặt bộ cài máy chạy — báo chủ hệ thống")
        import io
        import zipfile
        khoa = nd_mod.tao_khoa_may(nhom)
        may_chu = duong_ham["dia_chi"] if duong_ham["chay"] else str(dl.get("may_chu") or "")
        bo = io.BytesIO(goc.read_bytes())
        with zipfile.ZipFile(bo, "a") as z:
            z.writestr("Pam Muse/may-chay.json", json.dumps({"may_chu": may_chu, "khoa": khoa}, indent=2))
        nd_mod.ghi_hd(nd, "Máy chạy", "tải bộ cài kèm khoá mới", ip)
        return (bo.getvalue(), "application/zip", "Pam Muse - May chay.zip")
    if duong == "/api/qt/may/khoa":
        khoa = nd_mod.tao_khoa_may(nhom)
        nd_mod.ghi_hd(nd, "Máy chạy", "tạo khoá kết nối mới", ip)
        return {"khoa": khoa, "may_chu": duong_ham["dia_chi"] if duong_ham["chay"] else ""}
    if duong == "/api/qt/nd/tao":
        vt = dl.get("vai_tro") if dl.get("vai_tro") in ("nhan_su", "qt_nhom") else "nhan_su"
        x = nd_mod.tao(dl.get("ten_dn", ""), dl.get("ten", ""), dl.get("mat_khau", ""), vt, nhom)
        nd_mod.ghi_hd(nd, "Tạo người dùng", f"{x['ten']} ({x['ten_dn']}, {vt})", ip)
        return x
    if duong in ("/api/qt/nd/sua", "/api/qt/nd/xoa"):
        x = cua_nhom(dl.get("id", ""))
        if not x:
            raise PermissionError("Người dùng không thuộc nhóm của bạn")
        if x["id"] == nd["id"] and (duong.endswith("xoa") or dl.get("bat") is False or dl.get("vai_tro") == "nhan_su"):
            raise ValueError("Không tự xoá / khoá / hạ quyền chính mình")
        if duong.endswith("xoa"):
            nd_mod.xoa(x["id"])
            nd_mod.ghi_hd(nd, "Xoá người dùng", f"{x['ten']} ({x['ten_dn']})", ip)
            return {"ok": True}
        if dl.get("vai_tro") not in (None, "nhan_su", "qt_nhom"):
            raise PermissionError("Vai trò sai")
        y = nd_mod.sua(x["id"], **{k: dl[k] for k in ("ten", "bat", "vai_tro", "mat_khau") if k in dl})
        viec = "đổi mật khẩu" if dl.get("mat_khau") else ("khoá" if dl.get("bat") is False else "mở khoá" if dl.get("bat") else "sửa")
        nd_mod.ghi_hd(nd, "Sửa người dùng", f"{y['ten']} ({y['ten_dn']}): {viec}", ip)
        return y
    raise PermissionError("Chỉ quản trị")


def _api_tk_nhom(duong: str, dl: dict, nd: dict, ip: str):
    """Admin nhóm quản lý tài khoản Muse của nhóm: thêm bằng cookie, bật/tắt, kiểm tra, xoá. Chỉ tạo ảnh."""
    cua = {t["id"] for t in _tk_nhom(nd)}
    if duong == "/api/tk/luu":
        if dl.get("id") and dl["id"] not in cua:
            raise PermissionError("Tài khoản Muse không thuộc nhóm của bạn")
        dl = {k: dl[k] for k in ("id", "ten", "cookie", "bat") if k in dl}
        if not dl.get("id"):
            if not (dl.get("cookie") or "").strip():
                raise ValueError("Dán cookie đăng nhập Muse của tài khoản")
            co_video = any(x in (nd.get("quyen") or []) for x in ("video", "sua_video"))
            dl.update(nhom=nd["nhom"], vai_tro="" if co_video else "anh", ten=(dl.get("ten") or "").strip() or f"{nd['ten_nhom']} {len(cua) + 1}")
        kq = _api_goc(duong, dl)
        nd_mod.ghi_hd(nd, "Tài khoản Muse", f"{'thêm' if not dl.get('id') else 'sửa'} '{kq.get('ten')}'", ip)
        return kq
    ids = [dl["id"]] if dl.get("id") else dl.get("ids") or []
    if not ids or any(i not in cua for i in ids):
        raise PermissionError("Tài khoản Muse không thuộc nhóm của bạn")
    if duong == "/api/tk/loat" and dl.get("hanh_dong") not in ("bat", "tat", "kiem", "xoa"):
        raise PermissionError("Không có quyền")
    if duong == "/api/tk/mo":  # đăng nhập thủ công: cửa sổ mở trên MÁY CHẠY của nhóm (tài khoản nhóm không chạy trên máy chủ)
        m = dp.may_tt.get(nd["nhom"])
        if not m or time.time() - m["luc"] > 60:
            raise ValueError("Máy chạy của nhóm chưa kết nối — bật máy chạy rồi thử lại")
        kho.cap_nhat_tk(ids[0], yeu_cau_mo={"luc": time.time(), "sach": True})
        nd_mod.ghi_hd(nd, "Tài khoản Muse", f"đăng nhập thủ công: {(kho.lay_tk(ids[0]) or {}).get('ten', '')}", ip)
        return {"ok": True}
    kq = _api_goc(duong, dl)
    if duong in ("/api/tk/xoa", "/api/tk/loat"):
        nd_mod.ghi_hd(nd, "Tài khoản Muse", f"{dl.get('hanh_dong', 'xoa')}: {', '.join((kho.lay_tk(i) or {}).get('ten', i) for i in ids)}", ip)
    return kq


def _api_may(duong: str, g: dict, q: dict, than: bytes, ip: str):
    """Máy chạy của nhóm g: nhận tài khoản + việc của nhóm, báo tiến độ, gửi kết quả. Chỉ ảnh, chỉ trong nhóm."""
    nhom = g["id"]
    dl = json.loads(than or b"{}") if duong not in ("/api/may/xong", "/api/may/cookie-len") else {}
    tk_cua = {t["id"]: t for t in kho.ds_tai_khoan() if (t.get("nhom") or "") == nhom}
    tk_id = dl.get("tk") or q.get("tk") or ""
    if duong != "/api/may/nhip" and tk_id not in tk_cua:
        raise PermissionError("Tài khoản Muse không thuộc nhóm")
    if duong == "/api/may/nhip":
        dp.may_nhip(nhom, ip, str(dl.get("phien_ban", ""))[:20], {k: v for k, v in (dl.get("tk") or {}).items() if k in tk_cua})
        cd = kho.cai_dat()
        ds = []
        for t in tk_cua.values():
            ck = kho.tep_cookie(t["id"])
            ds.append({"id": t["id"], "ten": t["ten"], "bat": bool(t.get("bat")), "con_luot": kho.con_luot(t["id"], "anh", cd),
                       "cookie_ban": round(ck.stat().st_mtime) if ck.exists() else 0, "yeu_cau_kiem": t.get("yeu_cau_kiem") or 0,
                       "yeu_cau_mo": t["yeu_cau_mo"] if (t.get("yeu_cau_mo") or {}).get("luc", 0) > time.time() - 600 else None})
        return {"nhom": nhom, "ten_nhom": g["ten"], "tai_khoan": ds,
                "cai_dat": {k: cd[k] for k in ("so_luong", "gian_cach", "nghi", "nghi_sau", "lech_khoi_dong") if k in cd}}
    if duong == "/api/may/cookie":
        ck = kho.tep_cookie(tk_id)
        if not ck.exists():
            raise ValueError("Tài khoản chưa có cookie")
        return (ck.read_bytes(), "application/json")
    if duong == "/api/may/tk":  # kết quả kiểm tra đăng nhập trên máy chạy
        kho.cap_nhat_tk(tk_id, dang_nhap=dl.get("dang_nhap"), kiem_luc=time.time(), yeu_cau_kiem=None,
                        loi_kiem=str(dl.get("ghi_chu") or "")[:200], **({"yeu_cau_mo": None} if dl.get("mo_xong") else {}))
        return {"ok": True}
    if duong == "/api/may/cookie-len":  # sau khi đăng nhập thủ công trên máy chạy: lưu cookie mới làm bản gốc của nhóm
        if not than or len(than) > 2 * 1024 * 1024:
            raise ValueError("Cookie không hợp lệ")
        ds = json.loads(than)
        if not isinstance(ds, list) or not ds:
            raise ValueError("Cookie không hợp lệ")
        ck = kho.tep_cookie(tk_id)
        ck.parent.mkdir(parents=True, exist_ok=True)
        ck.write_bytes(than)
        kho.cap_nhat_tk(tk_id, so_cookie=len(ds))
        return {"cookie_ban": round(ck.stat().st_mtime)}
    if duong == "/api/may/nhan":
        return {"viec": dp.may_nhan(nhom, tk_id)}
    if duong == "/api/may/tep":
        it = dp.tim(q.get("id", ""))
        if not it or (it.get("nhom") or "") != nhom or it.get("tk") != tk_id:
            raise PermissionError("Mục không thuộc tài khoản này")
        kem = [p for p in it["kem"] if Path(p).is_file()]
        i = int(q.get("i", 0))
        if not 0 <= i < len(kem):
            raise ValueError("Không có tệp này")
        p = Path(kem[i])
        return (p.read_bytes(), mimetypes.guess_type(p.name)[0] or "application/octet-stream")
    if duong == "/api/may/tien-do":
        return {"dung": dp.may_tien_do(nhom, dl["id"], tk_id, dl.get("pt"), str(dl.get("ghi_chu") or "")[:200])}
    if duong == "/api/may/xong":
        if len(than) > 95 * 1024 * 1024:  # Cloudflare chặn thân yêu cầu > 100 MB
            raise ValueError("Tệp quá lớn")
        dp.may_xong(nhom, q["id"], tk_id, than, q.get("duoi", ".png").lower(), int(q.get("i", 0)), int(q.get("n", 1)))
        return {"ok": True}
    if duong == "/api/may/loi":
        kieu = dl.get("kieu") if dl.get("kieu") in ("da_dung", "dung_tk", "chan_video", "loi") else "loi"
        dp.may_loi(nhom, dl["id"], tk_id, kieu, str(dl.get("loi") or ""))
        return {"ok": True}
    raise KeyError(duong)


def _api(duong: str, dl: dict, nd: dict, ip: str = ""):
    """Cổng API có phân quyền. nd: người đang gọi (chủ máy / quản trị / nhân sự)."""
    if duong == "/api/toi":
        return {"dang_nhap": True, "nguoi": nd}
    if duong == "/api/doi-mat-khau":
        if nd.get("chu_may"):
            raise ValueError("Chủ máy không cần mật khẩu")
        cu = nd_mod.lay(nd["id"])
        nd_mod.dang_nhap(cu["ten_dn"], dl.get("cu", ""))  # kiểm mật khẩu cũ
        nd_mod.sua(nd["id"], mat_khau=dl.get("moi", ""))
        nd_mod.ghi_hd(nd, "Đổi mật khẩu", "", ip)
        return {"ok": True}
    if duong.startswith("/api/qt/"):
        if nd["vai_tro"] == "qt_nhom" and nd.get("nhom"):
            return _api_qtn(duong, dl, nd, ip)
        if nd["vai_tro"] != "quan_tri":
            raise PermissionError("Chỉ quản trị")
        return _api_qt(duong, dl, nd, ip)
    if nd["vai_tro"] == "quan_tri":
        kq = _api_goc(duong, dl)
        if duong == "/api/trang-thai":
            kq["nguoi"] = nd
        elif not nd.get("chu_may"):
            nd_mod.ghi_hd(nd, "API", duong.replace("/api/", ""), ip)
        return kq
    # ---- nhân sự / nhóm bên ngoài ----
    if nd["vai_tro"] == "qt_nhom" and nd.get("nhom") and duong in QTN_TK:
        return _api_tk_nhom(duong, dl, nd, ip)
    if duong not in NS_CHO_PHEP:
        raise PermissionError("Bạn không có quyền dùng chức năng này")
    tt = nd["tien_to"]
    vung = nd_mod.vung(nd)
    if nd.get("nhom"):  # nhóm bên ngoài: chỉ các chức năng chủ máy mở cho nhóm, chạy trên tài khoản Muse của nhóm
        q = nd.get("quyen") or ["anh"]
        TEN = {"anh": "Tạo ảnh", "video": "Tạo video", "sua_video": "Sửa video", "link": "Dán link"}
        if duong == "/api/hang/them":
            loai = dl.get("loai") if dl.get("loai") in TEN else "anh"
            if loai not in q:
                raise PermissionError(f"Tài khoản của bạn chưa được mở chức năng {TEN[loai]} — liên hệ quản trị")
            if "video" not in q:
                dl.pop("duyet_truoc", None)
        if duong == "/api/hang/duyet" and "video" not in q:
            raise PermissionError("Tài khoản của bạn chưa được mở chức năng Tạo video — liên hệ quản trị")
    if duong == "/api/hang/them":
        dl["nhom"] = nd.get("nhom") or ""
    if "du_an" in dl and duong != "/api/hang/lam-lai-loi":
        d = dp._du_an(dl.get("du_an") or "Mặc định")
        dl["du_an"] = d if d.startswith(vung) else _cua_ns(d, tt)
    for k in ("tk_rieng", "tk"):
        dl.pop(k, None)
    if "ids" in dl and duong.startswith("/api/hang/"):  # mục hàng đợi: chỉ của họ (thư viện đã khoá theo du_an ở trên)
        dl["ids"] = [i for i in dl.get("ids") or [] if _la_cua(dp.tim(i), vung)]
    # đường dẫn tệp trên máy chủ: nhân sự chỉ dùng được tệp họ tải lên hoặc tệp trong dự án của họ
    def _duong_ok(x: str) -> bool:
        p = Path(x or "").resolve()
        return p.is_relative_to(THAM_CHIEU.resolve()) or any(
            p.is_relative_to(d.resolve()) for d in kho.OUTPUT.glob("*") if d.name.startswith(tuple(v.strip() for v in vung)))
    dl.pop("anh_dau_dir", None)
    if "videos" in dl:
        dl["videos"] = [v for v in dl.get("videos") or [] if _duong_ok(v)]
    if "duong" in dl and not _duong_ok(dl["duong"]):
        raise PermissionError("Tệp không thuộc dự án của bạn")
    for k in ("anh_sua", "anh_danh_dau"):
        if dl.get(k) and not _duong_ok(dl[k]):
            raise PermissionError("Ảnh cần sửa không thuộc dự án của bạn")
    if "id" in dl and duong.startswith("/api/hang/") and not _la_cua(dp.tim(dl["id"]), vung):
        raise PermissionError("Không phải mục của bạn")
    if duong == "/api/trang-thai":
        kq = _loc_trang_thai(_api_goc(duong, dl), nd)
        kq["nguoi"] = nd
        return kq
    if duong == "/api/hang/lam-lai-loi":
        if dl.get("du_an"):
            d = dp._du_an(dl["du_an"])
            kq = {"so": dp.lam_lai_loi(d if d.startswith(vung) else _cua_ns(d, tt))}
        else:
            ids = [x["id"] for x in dp.hang if x["trang_thai"] == "loi" and x["du_an"].startswith(vung)]
            if not ids:
                raise RuntimeError("Không có mục lỗi")
            kq = {"so": dp.lam_lai(ids)}
    else:
        kq = _api_goc(duong, dl)
    # nhật ký hoạt động
    so = lambda: len(dl.get("ids") or [])
    muc = lambda: (lambda it: f"#{it['so']} ({_bo_tien_to(it['du_an'], tt)})" if it else "")(dp.tim(dl.get("id", "")))
    ten_da = _bo_tien_to(dl.get("du_an", ""), tt)
    viec = {"/api/hang/them": lambda: ("Thêm việc", f"{kq.get('so', 0)} mục {dl.get('loai', '')} vào '{ten_da}'"),
            "/api/hang/chay": lambda: ("Chạy hàng đợi", ""), "/api/chay": lambda: ("Chạy hàng đợi", ""),
            "/api/hang/lam-lai": lambda: ("Tạo lại", f"{so()} mục"), "/api/hang/xoa": lambda: ("Xoá mục", f"{so()} mục"),
            "/api/hang/duyet": lambda: ("Duyệt ảnh", f"{so()} mục"), "/api/hang/dung-muc": lambda: ("Dừng mục", muc()),
            "/api/hang/khoi-phuc": lambda: ("Khôi phục bản cũ", muc()),
            "/api/hang/lam-lai-loi": lambda: ("Tạo lại mục lỗi", f"{kq.get('so', 0)} mục"),
            "/api/thu-vien/them": lambda: ("Thư viện: thêm", f"{dl.get('nhom', '')} '{ten_da}'"),
            "/api/thu-vien/xoa": lambda: ("Thư viện: xoá", f"'{ten_da}'"), "/api/du-an/tao": lambda: ("Tạo dự án", f"'{ten_da}'")}
    if duong in viec:
        nd_mod.ghi_hd(nd, *viec[duong](), ip)
    return kq


class XuLy(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _gui(self, ma: int, than: bytes, kieu: str = "application/json; charset=utf-8") -> None:
        self.send_response(ma)
        self.send_header("Content-Type", kieu)
        self.send_header("Content-Length", str(len(than)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(than)

    def _gui_tep(self, p: Path) -> None:
        """Gửi tệp, hỗ trợ Range (video tua / đọc từng đoạn, không giữ kết nối tải cả tệp)."""
        import re as _re
        co = p.stat().st_size
        kieu = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        m = _re.match(r"bytes=(\d*)-(\d*)$", (self.headers.get("Range") or "").strip())
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                dau = int(m.group(1)); cuoi = min(int(m.group(2)) if m.group(2) else co - 1, co - 1)
            else:
                dau = max(0, co - int(m.group(2))); cuoi = co - 1
            if dau > cuoi or dau >= co:
                self.send_response(416); self.send_header("Content-Range", f"bytes */{co}"); self.send_header("Content-Length", "0")
                self.end_headers(); return
            cuoi = min(cuoi, dau + 8 * 1024 * 1024 - 1)  # mỗi lần tối đa 8 MB
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {dau}-{cuoi}/{co}")
        else:
            dau, cuoi = 0, co - 1
            self.send_response(200)
        self.send_header("Content-Type", kieu)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(cuoi - dau + 1))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        with open(p, "rb") as f:
            f.seek(dau)
            con = cuoi - dau + 1
            while con > 0:
                k = f.read(min(1 << 20, con))
                if not k:
                    break
                self.wfile.write(k); con -= len(k)

    def _json(self, ma: int, dl) -> None:
        self._gui(ma, json.dumps(dl, ensure_ascii=False).encode("utf-8"))

    def _la_chu_may(self) -> bool:
        """Mở ngay trên máy chủ (127.0.0.1, không qua tunnel/proxy) → chủ máy, quyền quản trị, không cần đăng nhập."""
        host = (self.headers.get("Host") or "").split(":")[0]
        goc = self.headers.get("Origin")
        qua_trung_gian = any(self.headers.get(h) for h in ("X-Forwarded-For", "Cf-Connecting-Ip", "X-Real-Ip", "Forwarded"))
        return (self.client_address[0] in ("127.0.0.1", "::1") and host in ("127.0.0.1", "localhost") and not qua_trung_gian
                and (not goc or goc in (f"http://127.0.0.1:{CONG}", f"http://localhost:{CONG}")))

    def _phien(self) -> str | None:
        from http.cookies import SimpleCookie
        try:
            c = SimpleCookie(self.headers.get("Cookie") or "")
            return c["pm_phien"].value if "pm_phien" in c else None
        except Exception:
            return None

    def _ip(self) -> str:
        return self.headers.get("Cf-Connecting-Ip") or (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip() \
            or self.client_address[0]

    def _nguoi(self) -> tuple[dict | None, bool]:
        """(người gọi, được phép vào). Máy khác chỉ vào được khi Quản trị bật Truy cập mạng; POST phải cùng nguồn."""
        if self._la_chu_may():
            return nd_mod.CHU_MAY, True
        if not MO_MANG:
            return None, False
        goc = self.headers.get("Origin")
        if goc and goc.split("://", 1)[-1] != (self.headers.get("Host") or ""):
            return None, False
        return nd_mod.theo_phien(self._phien()), True

    def _cookie(self, gia_tri: str, tuoi: int) -> str:
        an_toan = "; Secure" if (self.headers.get("X-Forwarded-Proto") or "").lower() == "https" else ""
        return f"pm_phien={gia_tri}; Path=/; HttpOnly; SameSite=Strict; Max-Age={tuoi}{an_toan}"

    def _may(self) -> bool:
        """Yêu cầu từ máy chạy của nhóm (header X-Pam-May). Trả True nếu đã xử lý."""
        u = urlparse(self.path)
        if not u.path.startswith("/api/may/"):
            return False
        if not (MO_MANG or self._la_chu_may()):
            self._gui(403, b"forbidden", "text/plain")
            return True
        g = nd_mod.nhom_theo_khoa(self.headers.get("X-Pam-May"))
        n = int(self.headers.get("Content-Length") or 0)
        than = self.rfile.read(n) if n else b""
        if not g:
            time.sleep(0.5)
            self._json(401, {"loi": "Khoá máy chạy không đúng hoặc đã bị thay — lấy khoá mới ở trang Quản trị của nhóm"})
            return True
        try:
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            kq = _api_may(u.path, g, q, than, self._ip())
            if isinstance(kq, tuple):
                self._gui(200, *kq)
            else:
                self._json(200, kq)
        except PermissionError as e:
            self._json(403, {"loi": str(e)})
        except Exception as e:
            self._json(400, {"loi": str(e).splitlines()[0][:300] if str(e) else type(e).__name__})
        return True

    def do_GET(self):
        if self._may():
            return
        nd, vao = self._nguoi()
        if not vao:
            return self._gui(403, b"forbidden", "text/plain")
        u = urlparse(self.path)
        if u.path.startswith("/api/"):
            if u.path == "/api/toi" and not nd:
                return self._json(200, {"dang_nhap": False})
            if not nd:
                return self._json(401, {"loi": "Cần đăng nhập", "can_dang_nhap": True})
            try:
                return self._json(200, _api(u.path, {}, nd, self._ip()))
            except PermissionError as e:
                return self._json(403, {"loi": str(e)})
            except Exception as e:
                return self._json(400, {"loi": str(e)})
        if u.path == "/tep":  # xem ảnh/video kết quả (chỉ trong output/ và data/tai-khoan/)
            if not nd:
                return self._gui(401, b"login required", "text/plain")
            q = parse_qs(u.query)
            p = Path(q.get("p", [""])[0]).resolve()
            if nd["vai_tro"] == "quan_tri":
                goc_cho_phep = (kho.OUTPUT, kho.TK_DIR, THAM_CHIEU)
                muc_cho_phep = dp.hang
            else:  # nhân sự: chỉ tệp trong dự án của họ (admin nhóm: của cả nhóm) + ảnh tải lên
                vung = nd_mod.vung(nd)
                goc_cho_phep = tuple(d for d in kho.OUTPUT.glob("*") if d.name.startswith(tuple(v.strip() for v in vung))) + (THAM_CHIEU,)
                muc_cho_phep = [it for it in dp.hang if it["du_an"].startswith(vung)]
            duoc = any(p.is_relative_to(g.resolve()) for g in goc_cho_phep) \
                or any(str(p) == str(Path(k).resolve()) for it in muc_cho_phep for k in it.get("kem", []) + it.get("ds_tep", []))
            if not duoc or not p.is_file():
                return self._gui(404, b"not found", "text/plain")
            if q.get("tai") and not nd.get("chu_may"):
                it = next((x for x in dp.hang if x.get("tep") and Path(x["tep"]).resolve() == p), None)
                nd_mod.ghi_hd(nd, "Tải xuống", f"#{it['so']} ({_bo_tien_to(it['du_an'], nd['tien_to'])})" if it else p.name, self._ip())
            return self._gui_tep(p)
        tep = WEB / ("index.html" if u.path in ("/", "") else u.path.lstrip("/"))
        if not tep.resolve().is_relative_to(WEB.resolve()) or not tep.is_file():
            return self._gui(404, b"not found", "text/plain")
        self._gui(200, tep.read_bytes(), mimetypes.guess_type(tep.name)[0] or "text/plain")

    def do_POST(self):
        if self._may():
            return
        nd, vao = self._nguoi()
        if not vao:
            return self._gui(403, b"forbidden", "text/plain")
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        if u.path == "/api/dang-nhap":
            try:
                dl = json.loads(self.rfile.read(n) or b"{}")
                tok, x = nd_mod.dang_nhap(dl.get("ten_dn", ""), dl.get("mat_khau", ""))
                nd_mod.ghi_hd(x, "Đăng nhập", "", self._ip())
                than = json.dumps({"ok": True, "nguoi": x}, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(than)))
                self.send_header("Set-Cookie", self._cookie(tok, nd_mod.HAN_PHIEN))
                self.end_headers()
                return self.wfile.write(than)
            except PermissionError as e:
                return self._json(401, {"loi": str(e)})
            except Exception as e:
                return self._json(400, {"loi": str(e)})
        if u.path == "/api/dang-xuat":
            if nd and not nd.get("chu_may"):
                nd_mod.ghi_hd(nd, "Đăng xuất", "", self._ip())
            nd_mod.dang_xuat(self._phien())
            self.send_response(200)
            self.send_header("Set-Cookie", self._cookie("", 0))
            self.send_header("Content-Length", "2")
            self.end_headers()
            return self.wfile.write(b"{}")
        if not nd:
            self.rfile.read(n)
            return self._json(401, {"loi": "Cần đăng nhập", "can_dang_nhap": True})
        if u.path == "/api/tai-len-tep":  # thân yêu cầu là nội dung tệp (ảnh/video lớn không qua base64)
            try:
                return self._json(200, luu_tai_len(self.rfile.read(n), parse_qs(u.query).get("ten", [""])[0]))
            except Exception as e:
                return self._json(400, {"loi": str(e)})
        try:
            dl = json.loads(self.rfile.read(n) or b"{}")
            kq = _api(u.path, dl, nd, self._ip())
            if isinstance(kq, tuple):  # tệp tải về: (nội dung, kiểu, tên)
                self.send_response(200)
                self.send_header("Content-Type", kq[1])
                self.send_header("Content-Length", str(len(kq[0])))
                self.send_header("Content-Disposition", f'attachment; filename="{kq[2]}"')
                self.end_headers()
                return self.wfile.write(kq[0])
            return self._json(200, kq)
        except KeyError as e:
            return self._json(404, {"loi": f"không có API {e}"})
        except PermissionError as e:
            return self._json(403, {"loi": str(e)})
        except Exception as e:
            return self._json(400, {"loi": str(e)})


# ---------- đóng bản cũ khi mở lại ----------

def _ps(lenh: str, **env) -> str:
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", lenh], capture_output=True, text=True,
                           timeout=25, env={**os.environ, **env}, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.stdout
    except Exception:
        return ""


def _giet(pid: int, cay: bool = True) -> None:
    subprocess.run(["taskkill", "/PID", str(pid), *(["/T"] if cay else []), "/F"], capture_output=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def dong_cua_so_ui() -> int:
    """Đóng các cửa sổ giao diện DP Muse (Chrome/Edge --app dùng hồ sơ data/cua-so)."""
    ra = _ps("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and $_.CommandLine.Contains($env:HS) "
             "-and $_.CommandLine.Contains('--app=') } | ForEach-Object { $_.ProcessId }", HS=str(kho.DATA / "cua-so"))
    ds = [int(x) for x in ra.split() if x.isdigit()]
    for pid in ds:
        _giet(pid)
    return len(ds)


def tat_ban_nay() -> None:
    """Bản đang chạy tự tắt: dừng tài khoản, đóng Chrome ẩn, cửa sổ giao diện, cửa sổ console của file bat."""
    time.sleep(0.3)  # cho kịp trả lời bản mới
    try:
        dp.dong_tat_ca()
    except Exception:
        pass
    time.sleep(1.5)
    dong_cua_so_ui()
    cha = os.getppid()
    if _ps(f"(Get-Process -Id {cha} -ErrorAction SilentlyContinue).ProcessName").strip().lower() == "cmd":
        _giet(cha, cay=False)  # cửa sổ đen của "Chay tu ma nguon.bat"
    _giet(os.getpid())  # cả cây: python + Playwright + Chrome ẩn còn sót
    os._exit(0)


def _cong_ban() -> bool:
    import socket
    with socket.socket() as so:
        return so.connect_ex(("127.0.0.1", CONG)) == 0


def _ban_cu_dang_chay() -> bool:
    """Bản đang mở có hàng đợi đang chạy không (để không giết cảnh đang tạo)."""
    try:
        rq = urllib.request.Request(f"http://127.0.0.1:{CONG}/api/trang-thai", headers={"Host": f"127.0.0.1:{CONG}"})
        return bool(json.loads(urllib.request.urlopen(rq, timeout=5).read()).get("dang_chay"))
    except Exception:
        return False


def dem_cua_so_ui() -> int:
    ra = _ps("Get-CimInstance Win32_Process -Filter \"Name='chrome.exe' OR Name='msedge.exe'\" | Where-Object { $_.CommandLine -and "
             "$_.CommandLine.Contains($env:HS) -and $_.CommandLine.Contains('--app=') } | Measure-Object | ForEach-Object { $_.Count }",
             HS=str(kho.DATA / "cua-so"))
    return int(ra.strip() or 0) if ra.strip().isdigit() else 1


def canh_cua_so(cua_so) -> None:
    """Đóng cửa sổ giao diện = thoát app (đang chạy hàng đợi thì chạy nền tới khi xong, mở lại exe để xem tiếp)."""
    if cua_so is not None:
        cua_so.wait()
    while True:
        time.sleep(15)
        if dp.dang_chay() or dem_cua_so_ui() > 0:
            continue
        time.sleep(5)
        if not dp.dang_chay() and dem_cua_so_ui() == 0:
            print("Cửa sổ đã đóng, hàng đợi rảnh → thoát.")
            tat_ban_nay()


def dong_ban_cu() -> None:
    """Có bản Pam Muse đang chạy thì đóng hẳn trước khi mở bản mới."""
    if _cong_ban():
        print("Đang đóng Pam Muse bản cũ…")
        try:
            rq = urllib.request.Request(f"http://127.0.0.1:{CONG}/api/tat", data=b"{}", method="POST",
                                        headers={"Content-Type": "application/json", "Host": f"127.0.0.1:{CONG}"})
            urllib.request.urlopen(rq, timeout=5).read()
        except Exception:
            pass
        for _ in range(40):
            if not _cong_ban():
                break
            time.sleep(0.25)
        if _cong_ban():  # bản cũ không tự tắt được (treo / bản quá cũ) → buộc đóng tiến trình giữ cổng
            ra = _ps(f"(Get-NetTCPConnection -LocalPort {CONG} -State Listen -ErrorAction SilentlyContinue).OwningProcess")
            for pid in {int(x) for x in ra.split() if x.isdigit()}:
                if pid != os.getpid():
                    cha = _ps(f"$p = Get-CimInstance Win32_Process -Filter 'ProcessId={pid}'; "
                              "$c = Get-CimInstance Win32_Process -Filter \"ProcessId=$($p.ParentProcessId)\"; "
                              "if ($c.Name -eq 'cmd.exe') { $c.ProcessId }").strip()
                    _giet(pid)
                    if cha.isdigit() and int(cha) != os.getppid():
                        _giet(int(cha), cay=False)
            for _ in range(20):
                if not _cong_ban():
                    break
                time.sleep(0.25)
    dong_cua_so_ui()  # cửa sổ giao diện mồ côi của lần chạy trước
    # cửa sổ đen của file bat còn treo ở "pause" (không còn python bên trong), trừ cửa sổ đang chạy bản này
    ra = _ps("$all = Get-CimInstance Win32_Process; $all | Where-Object { $_.Name -eq 'cmd.exe' -and $_.CommandLine -and "
             "($_.CommandLine.Contains('Chay tu ma nguon') -or $_.CommandLine.Contains('Chay DP Muse Multi')) -and $_.ProcessId -ne [int]$env:CHA } | "
             "Where-Object { $id = $_.ProcessId; -not ($all | Where-Object { $_.ParentProcessId -eq $id -and $_.Name -eq 'python.exe' }) } | "
             "ForEach-Object { $_.ProcessId }", CHA=str(os.getppid()))
    for pid in [int(x) for x in ra.split() if x.isdigit()]:
        _giet(pid, cay=False)


def mo_cua_so(url: str) -> None:
    """Mở giao diện thành cửa sổ ứng dụng (Chrome/Edge --app), không có thì mở trình duyệt mặc định."""
    ung_vien = [shutil.which("chrome"), shutil.which("msedge"),
                os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
                os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
                os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
                os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe")]
    exe = next((x for x in ung_vien if x and Path(x).is_file()), None)
    if exe:
        ho_so = kho.DATA / "cua-so"
        return subprocess.Popen([exe, f"--app={url}", f"--user-data-dir={ho_so}", "--window-size=1280,860", "--no-first-run"])
    else:
        import webbrowser
        webbrowser.open(url)


def main() -> None:
    kho.DATA.mkdir(parents=True, exist_ok=True)
    kho.OUTPUT.mkdir(parents=True, exist_ok=True)
    import may_chay
    tep_may = may_chay.tim_cau_hinh()
    if may_chay.chi_may_chay() or (tep_may and "--giao-dien" not in sys.argv):  # máy chạy của nhóm: chạy ngầm, nhận việc từ máy chủ
        may_chay.main(tep_may)
        return
    url = f"http://127.0.0.1:{CONG}/"
    if _cong_ban() and "--moi" not in sys.argv and _ban_cu_dang_chay():
        print("Pam Muse đang chạy hàng đợi → chỉ mở lại cửa sổ (không ngắt cảnh đang tạo).")
        mo_cua_so(url)
        return
    dong_ban_cu()
    try:
        sv = ThreadingHTTPServer(("0.0.0.0" if MO_MANG else "127.0.0.1", CONG), XuLy)
    except OSError:
        print(f"Cổng {CONG} vẫn bị chiếm bởi chương trình khác — không mở được Pam Muse.")
        return
    print(f"Pam Muse {cap_nhat.PHIEN_BAN} đang chạy: {url}")
    cap_nhat.kiem_nen()
    chay_duong_ham()
    if "--khong-mo" not in sys.argv:
        def _mo():
            time.sleep(0.8)
            cs = mo_cua_so(url)
            if cs is not None:  # mở bằng trình duyệt mặc định thì không theo dõi được cửa sổ → không tự thoát
                canh_cua_so(cs)
        threading.Thread(target=_mo, daemon=True).start()
    try:
        sv.serve_forever()
    except KeyboardInterrupt:
        dp.dung_lai()


if __name__ == "__main__":
    main()
