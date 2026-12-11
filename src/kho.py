"""Lưu trữ: tài khoản (cookie + proxy), cài đặt, đọc cookie và proxy ở nhiều định dạng."""
from __future__ import annotations

import json
import re
import sys
import threading
import time
import uuid
from datetime import date
from pathlib import Path
from urllib.parse import unquote

# Bản exe (PyInstaller): dữ liệu nằm cạnh "Pam Muse.exe"
GOC = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent  # mã nguồn ở src/, dữ liệu ở thư mục gốc
DATA = GOC / "data"
TK_DIR = DATA / "tai-khoan"
OUTPUT = GOC / "output"
TEP_TK = DATA / "tai-khoan.json"
TEP_CAI_DAT = DATA / "cai-dat.json"
TEP_LUOT = DATA / "luot.json"
TEP_TV = DATA / "thu-vien.json"
_khoa = threading.Lock()

CAI_DAT_MAC_DINH = {
    "so_luong": 3,                 # số tài khoản chạy cùng lúc
    "gian_cach": [3, 3],           # giây chờ giữa 2 cảnh của CÙNG một tài khoản (có kết quả xong 3 giây là gửi tiếp)
    "lech_khoi_dong": [3, 3],      # giây lệch giữa lúc các tài khoản bắt đầu (không gửi dồn một lúc)
    "nghi_sau": 0,                 # mỗi tài khoản: sau N cảnh thì nghỉ dài (0 = không nghỉ dài)
    "nghi": [180, 300],
    "thu_muc_video": "",           # thư mục lưu VIDEO HOÀN THIỆN (rỗng = không chép) — ảnh xem trước / thư viện không chép
    "video_theo_du_an": True,      # tạo thư mục con theo tên dự án
    "so_lan_thu": 2,               # số lần thử tối đa cho một cảnh (lần sau ưu tiên tài khoản khác)
    "cho_anh": 600,                # giây chờ tối đa một ảnh
    "cho_video": 900,              # giây chờ tối đa một video
    "cua_so": "an",                # an = ẩn hẳn | thu_nho = thu nhỏ | hien = hiện cửa sổ
    "trinh_duyet": "tu_dong",      # tu_dong | chrome | msedge | brave | coccoc | vivaldi | opera | chromium
    "tu_chuyen": True,
    "mo_mang": False,              # cho máy khác (LAN / Tailscale / Cloudflare Tunnel) vào giao diện web — phải đăng nhập
    "sep_chon_phuong_an": False,   # Sếp được chọn phương án thay thế do chính Muse đề xuất khi Muse từ chối (mặc định: không, báo người dùng)             # hết lượt: chuyển cảnh sang tài khoản khác (tắt = dừng cả đợt)
    "url": "https://muse.ai/thread/new",
    "mau_anh": "Tạo 1 ảnh (khung hình {ty_le}, không chữ, không logo, không watermark) đúng theo mô tả sau, "
               "giữ nguyên ngoại hình nhân vật như mô tả: {prompt}",
    "mau_video_co_anh": "Tạo video dài {giay} giây từ ảnh đính kèm (ảnh 1 là khung mở đầu). Giữ nguyên chi tiết, "
                        "nhân vật, bối cảnh và phong cách của ảnh. Không phụ đề, không chữ, không logo, không nhạc nền. "
                        "Chỉ trả về đúng MỘT video mới cho riêng cảnh này. Diễn biến: {prompt}",
    "mau_sua_video": "Chỉnh sửa video đính kèm (video 1) theo yêu cầu dưới đây. Giữ nguyên mọi thứ không được nhắc tới: nhân vật, "
                     "bối cảnh, chuyển động, góc máy, thời lượng. Không phụ đề, không chữ, không logo. Chỉ trả về đúng MỘT video mới "
                     "đã chỉnh sửa. Yêu cầu: {prompt}",
    "mau_nhan_vat": "Thiết kế nhân vật (character sheet) toàn thân, nhìn chính diện, nền trắng trơn, rõ khuôn mặt, màu sắc và trang phục, "
                    "không chữ, không logo: {prompt}",
    "mau_dao_cu": "Thiết kế đạo cụ / đồ vật đặt giữa khung, nền trắng trơn, rõ hình dạng, chất liệu và màu sắc, không chữ: {prompt}",
    "mau_boi_canh": "Vẽ bối cảnh / phông nền toàn cảnh (khung hình {ty_le}) để dùng lại cho nhiều cảnh: KHÔNG có nhân vật, không người, "
                    "không động vật, không chữ, không logo; rõ không gian, kiến trúc, đồ vật cố định, màu sắc và ánh sáng. Bối cảnh: {prompt}",
    "mau_storyboard": "Vẽ khung hình storyboard (khung hình {ty_le}, không chữ, không logo) cho cảnh sau, đúng bố cục, góc máy và nhân vật: {prompt}",
    "mau_video_khong_anh": "Tạo video dài {giay} giây (khung hình {ty_le}) theo mô tả sau. Không phụ đề, không chữ, "
                           "không logo, không nhạc nền. Chỉ trả về đúng MỘT video mới cho riêng cảnh này. Mô tả: {prompt}",
}


def _doc(tep: Path, mac_dinh):
    try:
        return json.loads(tep.read_text(encoding="utf-8"))
    except Exception:
        return mac_dinh


def _ghi(tep: Path, du_lieu) -> None:
    tep.parent.mkdir(parents=True, exist_ok=True)
    tam = tep.with_suffix(".tmp")
    tam.write_text(json.dumps(du_lieu, ensure_ascii=False, indent=1), encoding="utf-8")
    tam.replace(tep)


# ---------------- cài đặt ----------------

def cai_dat() -> dict:
    return {**CAI_DAT_MAC_DINH, **_doc(TEP_CAI_DAT, {})}


def luu_cai_dat(moi: dict) -> dict:
    with _khoa:
        cd = cai_dat()
        for k, v in moi.items():
            if k in CAI_DAT_MAC_DINH:
                cd[k] = v
        cd["so_luong"] = max(1, int(cd["so_luong"]))  # không giới hạn trên
        if cd["cua_so"] not in ("an", "thu_nho", "hien"):
            cd["cua_so"] = "an"
        _ghi(TEP_CAI_DAT, cd)
        return cd


# ---------------- tài khoản ----------------

def ds_tai_khoan() -> list[dict]:
    return _doc(TEP_TK, [])


def lay_tk(tk_id: str) -> dict | None:
    return next((t for t in ds_tai_khoan() if t["id"] == tk_id), None)


def thu_muc_tk(tk_id: str) -> Path:
    return TK_DIR / tk_id


def tep_cookie(tk_id: str) -> Path:
    return thu_muc_tk(tk_id) / "cookies.json"


def luu_tk(du_lieu: dict) -> dict:
    """Thêm/sửa tài khoản. cookie (chuỗi) chỉ ghi khi có gửi lên; proxy rỗng = đi thẳng."""
    with _khoa:
        ds = ds_tai_khoan()
        tk = next((t for t in ds if t["id"] == du_lieu.get("id")), None)
        if tk is None:
            tk = {"id": uuid.uuid4().hex[:8], "ten": "", "proxy": "", "bat": True, "cookie_moi": False, "so_cookie": 0,
                  "nhan_vien": "", "uu_tien": False, "trinh_duyet": "", "tao_luc": time.time()}
            ds.append(tk)
        if "ten" in du_lieu:
            tk["ten"] = (du_lieu["ten"] or "").strip() or f"TK {len(ds)}"
        if "bat" in du_lieu:
            tk["bat"] = bool(du_lieu["bat"])
        if "uu_tien" in du_lieu:
            tk["uu_tien"] = bool(du_lieu["uu_tien"])
        if "nhan_vien" in du_lieu:
            tk["nhan_vien"] = (du_lieu["nhan_vien"] or "").strip()
        if "trinh_duyet" in du_lieu:
            tk["trinh_duyet"] = (du_lieu["trinh_duyet"] or "").strip()
        if "nhom" in du_lieu:  # "" = tài khoản của chủ máy · id nhóm = tài khoản riêng của nhóm bên ngoài (chỉ làm việc của nhóm đó)
            tk["nhom"] = str(du_lieu["nhom"] or "")
        if "vai_tro" in du_lieu:  # "" = tạo cả ảnh và video · "anh" = chỉ tạo ảnh · "video" = chỉ tạo video (tải link: vai trò nào cũng làm)
            tk["vai_tro"] = du_lieu["vai_tro"] if du_lieu["vai_tro"] in ("anh", "video", "sep") else ""
        if "proxy" in du_lieu:
            px = (du_lieu["proxy"] or "").strip()
            if px:
                doc_proxy(px)  # báo lỗi sớm nếu sai định dạng
            if px != tk.get("proxy"):
                tk.update(ip=None, quoc_gia=None, mui_gio=None, loi_mang=None, chan_video="")  # đổi đường mạng: kết quả cũ không còn đúng
            tk["proxy"] = px
        if (du_lieu.get("cookie") or "").strip():
            cks = doc_cookie(du_lieu["cookie"])
            if not cks:
                raise ValueError("Không đọc được cookie nào")
            _ghi(tep_cookie(tk["id"]), cks)
            tk["cookie_moi"] = True   # lần mở Chrome tới: hồ sơ mới tinh, nạp cookie rồi tách thành phiên riêng của app
            tk["chan_video"] = ""
            tk["phien_rieng"] = None
            tk["so_cookie"] = len(cks)
        _ghi(TEP_TK, ds)
        return tk


def cap_nhat_tk(tk_id: str, **truong) -> None:
    with _khoa:
        ds = ds_tai_khoan()
        for t in ds:
            if t["id"] == tk_id:
                t.update(truong)
        _ghi(TEP_TK, ds)


def xoa_tk(tk_id: str) -> None:
    import shutil
    with _khoa:
        _ghi(TEP_TK, [t for t in ds_tai_khoan() if t["id"] != tk_id])
    shutil.rmtree(thu_muc_tk(tk_id), ignore_errors=True)


def gan_proxy_loat(ids: list[str], ds_proxy: list[str], vong: bool = True) -> int:
    """Gán proxy theo thứ tự cho các tài khoản đã chọn. vong=True: hết danh sách thì quay lại đầu."""
    ds_proxy = [x.strip() for x in ds_proxy if x.strip()]
    for x in ds_proxy:
        doc_proxy(x)
    if not ds_proxy:
        raise ValueError("Danh sách proxy trống")
    n = 0
    for i, tk_id in enumerate(ids):
        if i >= len(ds_proxy) and not vong:
            break
        luu_tk({"id": tk_id, "proxy": ds_proxy[i % len(ds_proxy)]})
        n += 1
    return n


# ---------------- lượt dùng trong ngày ----------------

def _hom_nay() -> str:
    return date.today().isoformat()


def luot_hom_nay(tk_id: str) -> dict:
    d = _doc(TEP_LUOT, {})
    return {"anh": 0, "video": 0, **d.get(_hom_nay(), {}).get(tk_id, {})}


def cong_luot(tk_id: str, loai: str) -> None:
    loai = "video" if loai == "sua_video" else loai
    if loai not in ("anh", "video"):
        return
    with _khoa:
        d = _doc(TEP_LUOT, {})
        ngay = _hom_nay()
        d = {k: v for k, v in d.items() if k >= ngay[:8] + "01" or k == ngay}  # giữ trong tháng
        o = d.setdefault(ngay, {}).setdefault(tk_id, {"anh": 0, "video": 0})
        o[loai] = o.get(loai, 0) + 1
        _ghi(TEP_LUOT, d)


def con_luot(tk_id: str, loai: str, cd: dict | None = None) -> int:
    cd = cd or cai_dat()
    if loai == "sua_video":
        loai = "video"
    if loai not in ("anh", "video"):  # tải từ link: không tốn lượt tạo
        return 9999
    tk = lay_tk(tk_id) or {}
    if tk.get("vai_tro") == "sep":  # Sếp không nhận cảnh, chỉ trả lời hộ các tài khoản bị Muse hỏi lại
        return 0
    if tk.get("vai_tro") in ("anh", "video") and tk["vai_tro"] != loai:  # vai trò: chỉ tạo ảnh / chỉ tạo video
        return 0
    if tk.get("het_luot_ngay") == f"{_hom_nay()}:{loai}":
        return 0
    return 9999  # không giới hạn số lượt trong ngày (chỉ dừng khi chính Muse báo hết lượt / chặn)


# ---------- thư viện dự án: nhân vật, đạo cụ, storyboard ----------

def chuan_the(ten: str) -> str:
    """Tên → thẻ dùng trong prompt: 'Khỉ con' → 'khỉ_con'."""
    return re.sub(r"[^\w]+", "_", (ten or "").strip().lower(), flags=re.U).strip("_") or "anh"


def tv_lay(du_an: str) -> list[dict]:
    return [x for x in _doc(TEP_TV, {}).get(du_an, []) if Path(x["duong"]).is_file()]


def tv_ke_thua(du_an: str) -> list[dict]:
    """Thư viện dùng khi tạo: của chính tập + nhân vật/đạo cụ/bối cảnh của dự án mẹ (tên trùng thì tập con thắng)."""
    ds = tv_lay(du_an)
    co = {x["ten"] for x in ds if x["nhom"] != "storyboard"}
    phan = du_an.split("/")
    for i in range(len(phan) - 1, 0, -1):
        cha = "/".join(phan[:i])
        for x in tv_lay(cha):
            if x["nhom"] != "storyboard" and x["ten"] not in co:
                ds.append({**x, "goc": cha}); co.add(x["ten"])
    return ds


def ds_du_an() -> list[str]:
    """Dự án có thư mục trong output/ (2 cấp: dự án mẹ / tập con)."""
    bo = {"cu", "chup"}
    kq = []
    if OUTPUT.exists():
        for d in sorted(OUTPUT.iterdir()):
            if d.is_dir():
                kq.append(d.name)
                kq += [f"{d.name}/{c.name}" for c in sorted(d.iterdir()) if c.is_dir() and c.name not in bo]
    return kq


def tv_them(du_an: str, nhom: str, duong: str, ten: str = "", so: int | None = None) -> dict:
    if nhom not in ("nhan_vat", "dao_cu", "boi_canh", "storyboard"):
        raise ValueError("Nhóm thư viện sai")
    with _khoa:
        d = _doc(TEP_TV, {})
        ds = d.setdefault(du_an, [])
        if nhom == "storyboard":
            if not so:
                so = max([x.get("so") or 0 for x in ds if x["nhom"] == "storyboard"] + [0]) + 1
            ds[:] = [x for x in ds if not (x["nhom"] == "storyboard" and x.get("so") == so)]
            ten = f"canh_{so}"
        else:
            ten = chuan_the(ten or Path(duong).stem)
            cung = {x["ten"] for x in ds if x["nhom"] != "storyboard"}
            goc, i = ten, 2
            while ten in cung:
                ten, i = f"{goc}_{i}", i + 1
        muc = {"id": uuid.uuid4().hex[:8], "nhom": nhom, "ten": ten, "duong": duong, "so": so, "luc": time.time()}
        ds.append(muc)
        _ghi(TEP_TV, d)
        return muc


def tv_sua(du_an: str, muc_id: str, **truong) -> None:
    with _khoa:
        d = _doc(TEP_TV, {})
        for x in d.get(du_an, []):
            if x["id"] == muc_id:
                if "ten" in truong and x["nhom"] != "storyboard":
                    x["ten"] = chuan_the(truong["ten"])
                if "so" in truong and x["nhom"] == "storyboard":
                    so = int(truong["so"])
                    d[du_an] = [y for y in d[du_an] if not (y["nhom"] == "storyboard" and y.get("so") == so and y["id"] != muc_id)]
                    x.update(so=so, ten=f"canh_{so}")
        _ghi(TEP_TV, d)


def tv_xoa(du_an: str, ids: list[str]) -> None:
    with _khoa:
        d = _doc(TEP_TV, {})
        d[du_an] = [x for x in d.get(du_an, []) if x["id"] not in ids]
        _ghi(TEP_TV, d)


def chan_video_hom_nay(tk: dict) -> bool:
    """Muse báo "video không khả dụng cho tài khoản / khu vực": thực tế hay là hết hạn mức video trong ngày,
    nên chỉ chặn tới hết hôm nay (đổi proxy / dán cookie mới cũng gỡ ngay)."""
    if not tk.get("chan_video"):
        return False
    luc = tk.get("chan_video_luc")
    return bool(luc) and date.fromtimestamp(luc).isoformat() == _hom_nay()


def danh_dau_het_luot(tk_id: str, loai: str) -> None:
    cap_nhat_tk(tk_id, het_luot_ngay=f"{_hom_nay()}:{loai}")


def tk_cong_khai(tk: dict) -> dict:
    """Bản gửi lên giao diện: không có giá trị cookie, che mật khẩu proxy."""
    ra = {k: v for k, v in tk.items()}
    ra["proxy_hien"] = an_proxy(tk.get("proxy", ""))
    ra["proxy"] = ""
    ra["co_proxy"] = bool(tk.get("proxy"))
    ra["luot"] = luot_hom_nay(tk["id"])
    ra["het_luot_hom_nay"] = str(tk.get("het_luot_ngay") or "").startswith(_hom_nay())
    if not chan_video_hom_nay(tk):
        ra["chan_video"] = ""
    return ra


# ---------------- cookie ----------------

_SAME = {"strict": "Strict", "lax": "Lax", "none": "None", "no_restriction": "None", "unspecified": "Lax"}


def doc_cookie(chu: str) -> list[dict]:
    """Nhận: JSON (Cookie-Editor / EditThisCookie / {cookies:[...]}), Netscape cookies.txt, hoặc chuỗi 'a=1; b=2'."""
    chu = chu.strip().lstrip("﻿")
    ra: list[dict] = []
    if chu[:1] in "[{":
        dl = json.loads(chu)
        if isinstance(dl, dict):
            dl = dl.get("cookies", [dl])
        for c in dl:
            if not c.get("name"):
                continue
            mien = c.get("domain") or ".muse.ai"
            duong = c.get("path") or "/"
            ck = {"name": c["name"], "value": str(c.get("value", "")), "httpOnly": bool(c.get("httpOnly", False)),
                  "secure": bool(c.get("secure", True))}
            if c.get("hostOnly") or c["name"].startswith("__Host-"):
                ck["url"] = f"https://{mien.lstrip('.')}{'/' if c['name'].startswith('__Host-') else duong}"
            else:
                ck["domain"], ck["path"] = mien, duong
            het = c.get("expirationDate", c.get("expires"))
            try:
                if het and float(het) > 0:
                    ck["expires"] = float(het)
            except (TypeError, ValueError):
                pass
            ck["sameSite"] = _SAME.get(str(c.get("sameSite", "")).lower(), "Lax")
            if ck["sameSite"] == "None":
                ck["secure"] = True
            ra.append(ck)
    elif "\t" in chu:
        for dong in chu.splitlines():
            if not dong or (dong.startswith("#") and not dong.startswith("#HttpOnly_")):
                continue
            p = dong.split("\t")
            if len(p) < 7:
                continue
            ck = {"name": p[5], "value": p[6].strip(), "domain": p[0].replace("#HttpOnly_", ""), "path": p[2] or "/",
                  "secure": p[3].upper() == "TRUE", "httpOnly": dong.startswith("#HttpOnly_"), "sameSite": "Lax"}
            if p[4] not in ("", "0"):
                ck["expires"] = float(p[4])
            ra.append(ck)
    else:
        chu = re.sub(r"^cookie:\s*", "", chu, flags=re.I)
        for phan in chu.split(";"):
            if "=" in phan:
                k, v = phan.split("=", 1)
                if k.strip():
                    ra.append({"name": k.strip(), "value": v.strip(), "domain": ".muse.ai", "path": "/",
                               "secure": True, "httpOnly": False, "sameSite": "Lax"})
    return ra


# ---------------- proxy ----------------

def doc_proxy(chu: str) -> dict | None:
    """'host:port' | 'host:port:user:pass' | 'user:pass@host:port' | 'http(s)/socks5://[user:pass@]host:port'
    → proxy của Playwright {server, username?, password?}."""
    chu = (chu or "").strip()
    if not chu:
        return None
    m = re.fullmatch(r"(?:(https?|socks5h?|socks4)://)?(?:([^:@/]+):([^@/]*)@)?([A-Za-z0-9.\-]+):(\d{2,5})", chu)
    if m:
        kieu, user, mk, host, cong = m.groups()
    else:
        m = re.fullmatch(r"(?:(https?|socks5h?)://)?([A-Za-z0-9.\-]+):(\d{2,5}):([^:]+):(.+)", chu)
        if not m:
            raise ValueError("Proxy sai định dạng. Dùng host:port, host:port:user:pass, user:pass@host:port "
                             "hoặc http://user:pass@host:port")
        kieu, host, cong, user, mk = m.groups()
    kieu = (kieu or "http").replace("socks5h", "socks5")
    if kieu.startswith("socks") and user:
        raise ValueError("Chrome không hỗ trợ SOCKS5 có mật khẩu. Dùng proxy HTTP có mật khẩu, "
                         "hoặc SOCKS5 đã cho phép theo IP (không mật khẩu).")
    px = {"server": f"{kieu}://{host}:{cong}"}
    if user:
        px["username"], px["password"] = unquote(user), unquote(mk or "")
    return px


def an_proxy(chu: str) -> str:
    try:
        px = doc_proxy(chu)
    except ValueError:
        return "(sai định dạng)"
    if not px:
        return ""
    return px["server"] + (f" · {px['username']}:••••" if px.get("username") else "")


# ---------- phong cách / máy quay / giọng đọc (người dùng tự quản lý) ----------

TEP_PC = DATA / "phong-cach.json"
NHOM_PC = ("phong_cach", "may_quay", "giong")


def _pc(*ds):
    return [{"id": i, "ten": t, "mo_ta": m} for i, t, m in ds]


PC_MAC_DINH = {
    "phong_cach": _pc(
        ("hoat_hinh_3d", "Hoạt hình 3D chiếu rạp (kiểu phim hoạt hình)", "cinematic 3D animated feature film style, soft global illumination, expressive characters"),
        ("hoat_hinh_2d", "Hoạt hình 2D vẽ tay", "hand-drawn 2D cartoon animation style, clean outlines, flat vibrant colors"),
        ("anime", "Anime Nhật", "Japanese anime style, cel shading, detailed backgrounds"),
        ("dat_set", "Đất sét (claymation)", "claymation stop-motion style, handmade clay textures"),
        ("chibi", "Chibi dễ thương", "cute chibi style, big heads, small bodies, pastel colors"),
        ("truyen_tranh", "Truyện tranh", "comic book style, bold ink lines, halftone shading"),
        ("mau_nuoc", "Màu nước", "soft watercolor painting style"),
        ("son_dau", "Tranh sơn dầu", "oil painting style, visible brush strokes"),
        ("dien_anh", "Điện ảnh chân thực", "photorealistic cinematic live-action look, shallow depth of field, film grain"),
        ("tai_lieu", "Phim tài liệu", "documentary footage look, natural light, handheld realism"),
        ("low_poly", "Low-poly 3D", "low-poly 3D style, faceted geometry"),
        ("voxel", "Khối vuông (voxel)", "voxel block-world style, cubic shapes"),
        ("len_ni", "Búp bê len / nỉ", "felt and wool puppet style, stop-motion"),
        ("giay_cat", "Giấy cắt lớp", "layered paper-cut craft style"),
        ("neon", "Neon cyberpunk", "neon cyberpunk style, glowing lights, night city"),
        ("co_tich", "Tranh truyện cổ tích", "whimsical fairy-tale storybook illustration style"),
        ("retro", "Hoạt hình retro thập niên 90", "retro 1990s cartoon style, VHS colors"),
        ("den_trang", "Phim đen trắng cổ điển", "classic black-and-white film style"),
        ("quang_cao", "Quảng cáo sản phẩm", "premium product commercial style, studio lighting, clean background"),
        ("minh_hoa", "Minh hoạ sách thiếu nhi", "children's picture-book illustration style, gentle colors"),
    ),
    "may_quay": _pc(
        ("dung_yen", "Đứng yên", "static locked-off camera"),
        ("day_vao", "Đẩy vào chậm", "slow dolly-in toward the subject"),
        ("lui_ra", "Lùi ra toàn cảnh", "slow dolly-out revealing the scene"),
        ("lia", "Lia ngang", "smooth horizontal pan"),
        ("bay_quanh", "Bay vòng quanh", "slow orbit around the subject"),
        ("cam_tay", "Cầm tay rung nhẹ", "subtle handheld camera movement"),
        ("theo_sau", "Đi theo nhân vật", "tracking shot following the character"),
        ("tren_cao", "Flycam từ trên cao", "high aerial drone shot"),
    ),
    "giong": _pc(
        ("tre_em", "Giọng trẻ em vui tươi", "cheerful child voice"),
        ("nu_nhe", "Giọng nữ nhẹ nhàng", "gentle warm female voice"),
        ("nam_tram", "Giọng nam trầm ấm", "deep warm male voice"),
        ("ke_chuyen", "Giọng kể chuyện", "storyteller narrator voice, calm and clear"),
        ("khong_thoai", "Không lời thoại, chỉ âm thanh", "no dialogue, only natural sound effects"),
    ),
}


# phong cách cố định, luôn đứng đầu và không xoá được
PC_THAM_CHIEU = {"id": "theo_tham_chieu", "ten": "Theo tham chiếu", "co_dinh": True,
                 "mo_ta": "match exactly the art style of the attached reference images: same rendering technique, materials, "
                          "color palette, lighting and level of detail; do not switch to any other style"}


def pc_lay() -> dict:
    d = _doc(TEP_PC, {})
    kq = {n: d[n] if isinstance(d.get(n), list) else [dict(x) for x in PC_MAC_DINH[n]] for n in NHOM_PC}
    kq["phong_cach"] = [dict(PC_THAM_CHIEU)] + [x for x in kq["phong_cach"] if x.get("id") != PC_THAM_CHIEU["id"]]
    return kq


def pc_luu(nhom: str, ds: list) -> list[dict]:
    if nhom not in NHOM_PC:
        raise ValueError("Nhóm sai")
    sach, da = [], {PC_THAM_CHIEU["id"]}
    for i, x in enumerate([y for y in ds or [] if not y.get("co_dinh") and y.get("id") != PC_THAM_CHIEU["id"]], 1):
        ten, mo_ta = str(x.get("ten") or "").strip(), str(x.get("mo_ta") or "").strip()
        if not ten and not mo_ta:
            continue  # dòng trống: bỏ qua
        if not ten or not mo_ta:
            raise ValueError(f"Dòng {i}: cần cả tên hiển thị và mô tả gửi Muse")
        ma = re.sub(r"[^\w]", "", str(x.get("id") or ""))[:40]
        if not ma or ma in da:
            ma = uuid.uuid4().hex[:8]
        da.add(ma)
        sach.append({"id": ma, "ten": ten[:120], "mo_ta": mo_ta[:1000]})
    with _khoa:
        d = _doc(TEP_PC, {})
        d[nhom] = sach
        _ghi(TEP_PC, d)
    return sach


def pc_khoi_phuc(nhom: str) -> list[dict]:
    if nhom not in NHOM_PC:
        raise ValueError("Nhóm sai")
    with _khoa:
        d = _doc(TEP_PC, {})
        d.pop(nhom, None)
        _ghi(TEP_PC, d)
    return pc_lay()[nhom]


def pc_mo_ta(nhom: str, ma: str) -> str:
    if not ma:
        return ""
    return next((x["mo_ta"] for x in pc_lay().get(nhom, []) if x["id"] == ma), "")
