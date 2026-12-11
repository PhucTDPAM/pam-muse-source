"""Người dùng web của Pam Muse: Quản trị / Nhân sự, phiên đăng nhập, nhật ký hoạt động.

- Chủ máy (mở app ngay trên máy chủ, qua 127.0.0.1) luôn là Quản trị, không cần đăng nhập.
- Người dùng từ máy khác (LAN / Tailscale / Cloudflare Tunnel) phải đăng nhập bằng tài khoản do Quản trị tạo.
- Nhân sự chỉ thấy dự án của mình: dự án của họ được lưu với tiền tố "[tên đăng nhập] " (vd "[lan] Robot/Tập 01").
- Nhóm bên ngoài (nhom != ""): Admin nhóm (qt_nhom) + Nhân sự nhóm; chỉ tạo ảnh, dùng tài khoản Muse riêng của nhóm.
  Admin nhóm thấy việc của mọi người trong nhóm, quản lý người dùng và tài khoản Muse của nhóm.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import threading
import time
import uuid

import kho

TEP_ND = kho.DATA / "nguoi-dung.json"
TEP_PHIEN = kho.DATA / "phien-dang-nhap.json"
TEP_HD = kho.DATA / "hoat-dong.jsonl"
TEP_NHOM = kho.DATA / "nhom.json"
VAI_TRO = ("nhan_su", "quan_tri", "qt_nhom")
QUYEN = ("anh", "video", "sua_video", "link")  # chức năng chủ máy mở cho từng nhóm bên ngoài (mặc định chỉ tạo ảnh)
HAN_PHIEN = 30 * 86400
_khoa = threading.Lock()

CHU_MAY = {"id": "chu_may", "ten_dn": "", "ten": "Chủ máy", "vai_tro": "quan_tri", "chu_may": True}


def _doc(tep, mac_dinh):
    try:
        return json.loads(tep.read_text(encoding="utf-8"))
    except Exception:
        return mac_dinh


def _ghi(tep, dl) -> None:
    tep.parent.mkdir(parents=True, exist_ok=True)
    tam = tep.with_suffix(".tmp")
    tam.write_text(json.dumps(dl, ensure_ascii=False, indent=1), encoding="utf-8")
    tam.replace(tep)


def _bam(mat_khau: str, muoi: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", mat_khau.encode("utf-8"), bytes.fromhex(muoi), 200_000).hex()


def tien_to(nd: dict) -> str:
    return f"[{nd['ten_dn']}] " if nd.get("vai_tro") in ("nhan_su", "qt_nhom") and nd.get("ten_dn") else ""


def cong_khai(nd: dict) -> dict:
    nh = lay_nhom(nd.get("nhom") or "")
    return {k: v for k, v in nd.items() if k not in ("bam", "muoi")} | {"tien_to": tien_to(nd), "nhom": nd.get("nhom") or "",
                                                                       "ten_nhom": nh["ten"] if nh else "",
                                                                       "quyen": quyen_nd(nd, nh)}


def quyen_nd(nd: dict, nh: dict | None = None) -> list[str]:
    """Chức năng người này được dùng: nội bộ = tất cả; người của nhóm = quyền của nhóm ∩ quyền riêng chủ máy đặt cho họ."""
    if not nd.get("nhom"):
        return list(QUYEN)
    nh = nh or lay_nhom(nd["nhom"])
    q = quyen_nhom(nh)
    rieng = nd.get("quyen_rieng")
    return [x for x in q if x in rieng] if isinstance(rieng, list) else q


def dat_quyen_nd(nd_id: str, quyen: list[str] | None) -> dict:
    """Chỉ chủ máy / quản trị gọi. quyen None = theo quyền của nhóm."""
    with _khoa:
        d = ds()
        nd = next((x for x in d if x["id"] == nd_id), None)
        if not nd or not nd.get("nhom"):
            raise ValueError("Chỉ đặt quyền riêng cho người của nhóm bên ngoài")
        if quyen is None:
            nd.pop("quyen_rieng", None)
        else:
            nd["quyen_rieng"] = [q for q in QUYEN if q in quyen]
        _ghi(TEP_ND, d)
    return cong_khai(nd)


def quyen_nhom(g: dict | None) -> list[str]:
    return [q for q in QUYEN if q in ((g or {}).get("quyen") or ["anh"])]


def dat_quyen_nhom(nhom_id: str, quyen: list[str]) -> dict:
    quyen = [q for q in QUYEN if q in (quyen or [])]
    if not quyen:
        raise ValueError("Nhóm phải có ít nhất một chức năng")
    with _khoa:
        d = ds_nhom()
        g = next((x for x in d if x["id"] == nhom_id), None)
        if not g:
            raise ValueError("Không có nhóm này")
        g["quyen"] = quyen
        _ghi(TEP_NHOM, d)
        return g


def vung(nd: dict) -> tuple[str, ...]:
    """Các tiền tố dự án người này được thấy: nhân sự = của mình; admin nhóm = mọi người trong nhóm."""
    if nd.get("vai_tro") == "qt_nhom" and nd.get("nhom"):
        return tuple(tien_to(x) for x in ds() if x.get("nhom") == nd["nhom"]) or (tien_to(nd),)
    return (tien_to(nd),)


# ---------- nhóm bên ngoài ----------

def ds_nhom() -> list[dict]:
    return _doc(TEP_NHOM, [])


def lay_nhom(nhom_id: str) -> dict | None:
    return next((x for x in ds_nhom() if x["id"] == nhom_id), None) if nhom_id else None


def tao_nhom(ten: str) -> dict:
    ten = (ten or "").strip()
    if not ten:
        raise ValueError("Nhập tên nhóm")
    with _khoa:
        d = ds_nhom()
        if any(x["ten"].lower() == ten.lower() for x in d):
            raise ValueError(f"Nhóm '{ten}' đã có")
        x = {"id": "n" + uuid.uuid4().hex[:7], "ten": ten[:60], "tao_luc": time.time()}
        d.append(x)
        _ghi(TEP_NHOM, d)
        return x


def tao_khoa_may(nhom_id: str) -> str:
    """Khoá kết nối cho máy chạy của nhóm (chỉ hiện một lần; lưu bản băm). Tạo khoá mới thì khoá cũ hết hiệu lực."""
    khoa = "pm_" + secrets.token_urlsafe(32)
    with _khoa:
        d = ds_nhom()
        for x in d:
            if x["id"] == nhom_id:
                x["khoa_may"] = hashlib.sha256(khoa.encode()).hexdigest()
                x["khoa_may_luc"] = time.time()
        _ghi(TEP_NHOM, d)
    return khoa


def nhom_theo_khoa(khoa: str | None) -> dict | None:
    if not khoa:
        return None
    b = hashlib.sha256(khoa.encode()).hexdigest()
    return next((x for x in ds_nhom() if x.get("khoa_may") and hmac.compare_digest(x["khoa_may"], b)), None)


def xoa_nhom(nhom_id: str) -> None:
    if any(x.get("nhom") == nhom_id for x in ds()):
        raise ValueError("Nhóm còn người dùng — xoá người dùng của nhóm trước")
    with _khoa:
        _ghi(TEP_NHOM, [x for x in ds_nhom() if x["id"] != nhom_id])


# ---------- tài khoản người dùng ----------

def ds() -> list[dict]:
    return _doc(TEP_ND, [])


def lay(nd_id: str) -> dict | None:
    return next((x for x in ds() if x["id"] == nd_id), None)


def tao(ten_dn: str, ten: str, mat_khau: str, vai_tro: str = "nhan_su", nhom: str = "") -> dict:
    ten_dn = (ten_dn or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9._-]{2,24}", ten_dn):
        raise ValueError("Tên đăng nhập 2–24 ký tự: chữ thường không dấu, số, dấu . _ -")
    if len(mat_khau or "") < 6:
        raise ValueError("Mật khẩu tối thiểu 6 ký tự")
    _kiem_vai_tro(vai_tro, nhom)
    with _khoa:
        d = ds()
        if any(x["ten_dn"] == ten_dn for x in d):
            raise ValueError(f"Tên đăng nhập '{ten_dn}' đã có")
        muoi = secrets.token_hex(16)
        nd = {"id": uuid.uuid4().hex[:8], "ten_dn": ten_dn, "ten": (ten or ten_dn).strip(), "vai_tro": vai_tro, "nhom": nhom or "",
              "bat": True, "tao_luc": time.time(), "dang_nhap_cuoi": None, "muoi": muoi, "bam": _bam(mat_khau, muoi)}
        d.append(nd)
        _ghi(TEP_ND, d)
        return cong_khai(nd)


def _kiem_vai_tro(vai_tro: str, nhom: str) -> None:
    if vai_tro not in VAI_TRO:
        raise ValueError("Vai trò sai")
    if nhom and not lay_nhom(nhom):
        raise ValueError("Không có nhóm này")
    if nhom and vai_tro == "quan_tri":
        raise ValueError("Người trong nhóm bên ngoài chỉ là Admin nhóm hoặc Nhân sự")
    if not nhom and vai_tro == "qt_nhom":
        raise ValueError("Admin nhóm phải thuộc một nhóm")


def sua(nd_id: str, **truong) -> dict:
    with _khoa:
        d = ds()
        nd = next((x for x in d if x["id"] == nd_id), None)
        if not nd:
            raise ValueError("Không có người dùng này")
        if "ten" in truong and truong["ten"].strip():
            nd["ten"] = truong["ten"].strip()
        if "bat" in truong:
            nd["bat"] = bool(truong["bat"])
        if truong.get("vai_tro"):
            _kiem_vai_tro(truong["vai_tro"], nd.get("nhom") or "")
            nd["vai_tro"] = truong["vai_tro"]
        if truong.get("mat_khau"):
            if len(truong["mat_khau"]) < 6:
                raise ValueError("Mật khẩu tối thiểu 6 ký tự")
            nd["muoi"] = secrets.token_hex(16)
            nd["bam"] = _bam(truong["mat_khau"], nd["muoi"])
        _ghi(TEP_ND, d)
    if "mat_khau" in truong or truong.get("bat") is False:
        dang_xuat_het(nd_id)  # đổi mật khẩu / khoá → các phiên đang mở phải đăng nhập lại
    return cong_khai(nd)


def xoa(nd_id: str) -> None:
    with _khoa:
        _ghi(TEP_ND, [x for x in ds() if x["id"] != nd_id])
    dang_xuat_het(nd_id)


# ---------- phiên đăng nhập ----------

def dang_nhap(ten_dn: str, mat_khau: str) -> tuple[str, dict]:
    ten_dn = (ten_dn or "").strip().lower()
    nd = next((x for x in ds() if x["ten_dn"] == ten_dn), None)
    if not nd or not hmac.compare_digest(_bam(mat_khau or "", nd["muoi"]), nd["bam"]):
        time.sleep(0.8)  # làm chậm dò mật khẩu
        raise PermissionError("Sai tên đăng nhập hoặc mật khẩu")
    if not nd.get("bat"):
        raise PermissionError("Tài khoản đã bị khoá — liên hệ quản trị")
    tok = secrets.token_urlsafe(32)
    with _khoa:
        p = _doc(TEP_PHIEN, {})
        now = time.time()
        p = {k: v for k, v in p.items() if v.get("het", 0) > now}
        p[tok] = {"nd": nd["id"], "luc": now, "het": now + HAN_PHIEN}
        _ghi(TEP_PHIEN, p)
        d = ds()
        for x in d:
            if x["id"] == nd["id"]:
                x["dang_nhap_cuoi"] = now
        _ghi(TEP_ND, d)
    return tok, cong_khai(nd)


def theo_phien(tok: str | None) -> dict | None:
    if not tok:
        return None
    v = _doc(TEP_PHIEN, {}).get(tok)
    if not v or v.get("het", 0) < time.time():
        return None
    nd = lay(v["nd"])
    return cong_khai(nd) if nd and nd.get("bat") else None


def dang_xuat(tok: str | None) -> None:
    with _khoa:
        p = _doc(TEP_PHIEN, {})
        if tok in p:
            p.pop(tok)
            _ghi(TEP_PHIEN, p)


def dang_xuat_het(nd_id: str) -> None:
    with _khoa:
        p = _doc(TEP_PHIEN, {})
        _ghi(TEP_PHIEN, {k: v for k, v in p.items() if v.get("nd") != nd_id})


# ---------- nhật ký hoạt động ----------

def ghi_hd(nd: dict, hanh_dong: str, chi_tiet: str = "", ip: str = "") -> None:
    dong = {"luc": time.time(), "nd": nd.get("id"), "ten": nd.get("ten"), "ten_dn": nd.get("ten_dn", ""),
            "hd": hanh_dong, "ct": chi_tiet[:300], "ip": ip}
    with _khoa:
        TEP_HD.parent.mkdir(parents=True, exist_ok=True)
        with open(TEP_HD, "a", encoding="utf-8") as f:
            f.write(json.dumps(dong, ensure_ascii=False) + "\n")


def doc_hd(nd_id: str = "", so: int = 300) -> list[dict]:
    try:
        dong = TEP_HD.read_text(encoding="utf-8").splitlines()
    except Exception:
        return []
    kq = []
    for x in reversed(dong):
        try:
            v = json.loads(x)
        except Exception:
            continue
        if not nd_id or v.get("nd") == nd_id:
            kq.append(v)
            if len(kq) >= so:
                break
    return kq
