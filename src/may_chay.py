"""Máy chạy của nhóm: chạy ngầm trên máy bên ngoài, nhận việc tạo ảnh của nhóm từ máy chủ Pam Muse qua mạng,
tạo bằng trình duyệt của chính máy này rồi gửi ảnh về. Máy chủ chỉ giữ phân quyền, hàng đợi và kho ảnh.

Bật khi có tệp may-chay.json (cạnh Pam Muse.exe hoặc trong data/): {"may_chu": "https://...", "khoa": "pm_..."}.
Trang trạng thái nhỏ: http://127.0.0.1:8796/
"""
from __future__ import annotations

import json
import os
import random
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cap_nhat
import kho
import muse

CONG_MAY = 8796
TEP_CAU_HINH = [kho.GOC / "may-chay.json", kho.DATA / "may-chay.json"]


def tim_cau_hinh() -> Path | None:
    return next((p for p in TEP_CAU_HINH if p.is_file()), None)


def chi_may_chay() -> bool:
    """Gói gửi cho nhóm bên ngoài có tệp đánh dấu này: luôn chạy chế độ máy chạy, không bao giờ mở giao diện Pam Muse đầy đủ."""
    return any((d / "chi-may-chay").exists() for d in (Path(getattr(sys, "_MEIPASS", kho.GOC)), kho.GOC))


def doc_khoa(chu: str) -> dict:
    """Kiểm nội dung may-chay.json: {"may_chu": "https://...", "khoa": "pm_..."}."""
    try:
        ch = json.loads(chu)
    except Exception:
        raise ValueError("Nội dung không phải tệp may-chay.json") from None
    may_chu, khoa = str(ch.get("may_chu") or "").strip().rstrip("/"), str(ch.get("khoa") or "").strip()
    if not may_chu.startswith(("http://", "https://")) or not khoa.startswith("pm_"):
        raise ValueError("Tệp may-chay.json thiếu địa chỉ máy chủ hoặc khoá")
    return {"may_chu": may_chu, "khoa": khoa}


class _DungMuc:
    """Sự kiện dừng của một mục: dừng chung (tắt máy chạy) hoặc máy chủ báo người dùng bấm dừng mục này."""

    def __init__(self, chung: threading.Event):
        self.chung, self.rieng = chung, threading.Event()

    def is_set(self) -> bool:
        return self.chung.is_set() or self.rieng.is_set()

    def set(self) -> None:
        self.rieng.set()

    def wait(self, t: float | None = None) -> bool:
        het = time.time() + (t or 0)
        while not self.is_set():
            if t is not None and time.time() >= het:
                return False
            time.sleep(min(0.5, max(0.01, het - time.time())) if t is not None else 0.5)
        return True


class MayChay:
    def __init__(self, tep: Path):
        ch = doc_khoa(tep.read_text(encoding="utf-8-sig"))
        self.may_chu, self.khoa = ch["may_chu"], ch["khoa"]
        self.dung = threading.Event()
        self.nhat_ky: list[str] = []
        self.ket_noi = {"ok": False, "loi": "", "luc": 0.0, "ten_nhom": ""}
        self.tk: dict[str, dict] = {}  # tk_id -> thông tin máy chủ gửi
        self.tt: dict[str, dict] = {}  # tk_id -> {trang_thai, ghi_chu}
        self.tho: dict[str, threading.Thread] = {}
        self.cd: dict = {}
        self.khoa_tl = threading.Lock()
        self.da_mo: dict[str, float] = {}  # tk_id -> lúc của yêu cầu "đăng nhập thủ công" đã xử lý

    # ---------- tiện ích ----------
    def log(self, s: str) -> None:
        dong = f"{time.strftime('%H:%M:%S')} {s}"
        try:
            print(dong, flush=True)
        except Exception:  # exe không có cửa sổ dòng lệnh / bảng mã không có chữ Việt
            pass
        with self.khoa_tl:
            self.nhat_ky.append(dong)
            del self.nhat_ky[:-300]

    def goi(self, duong: str, dl: dict | None = None, than: bytes | None = None, q: dict | None = None,
            tho: bool = False, cho: float = 60):
        url = self.may_chu + duong + ("?" + urllib.parse.urlencode(q) if q else "")
        du = than if than is not None else (json.dumps(dl or {}).encode() if dl is not None else None)
        rq = urllib.request.Request(url, data=du, method="POST" if du is not None else "GET",
                                    headers={"X-Pam-May": self.khoa, "User-Agent": f"PamMuse-MayChay/{cap_nhat.PHIEN_BAN}",
                                             "Content-Type": "application/octet-stream" if than is not None else "application/json"})
        try:
            with urllib.request.urlopen(rq, timeout=cho) as r:
                b = r.read()
        except urllib.error.HTTPError as e:
            try:
                loi = json.loads(e.read()).get("loi")
            except Exception:
                loi = None
            raise RuntimeError(loi or f"máy chủ trả lỗi {e.code}") from None
        return b if tho else json.loads(b or b"{}")

    def _dat(self, tk_id: str, trang_thai: str, ghi_chu: str = "", **them) -> None:
        cu = self.tt.get(tk_id, {})
        self.tt[tk_id] = {"trang_thai": trang_thai, "ghi_chu": ghi_chu[:200], "luc": time.time(),
                          "so_xong": cu.get("so_xong", 0), "cho_den": cu.get("cho_den", 0), **them}

    def _ngu(self, giay: float, tk_id: str, ly_do: str, kieu: str = "ngan") -> None:
        self._dat(tk_id, "nghi", ly_do, nghi_den=time.time() + giay, nghi_tong=round(giay), nghi_kieu=kieu)
        self.dung.wait(giay)

    # ---------- đồng bộ tài khoản ----------
    def _dong_bo(self, ds: list[dict]) -> None:
        dang = {t["id"]: t for t in kho.ds_tai_khoan()}
        for t in ds:
            cu = dang.get(t["id"])
            if not cu:
                with kho._khoa:
                    kho._ghi(kho.TEP_TK, kho.ds_tai_khoan() + [{"id": t["id"], "ten": t["ten"], "bat": t["bat"], "proxy": "", "vai_tro": "anh"}])
            kho.cap_nhat_tk(t["id"], ten=t["ten"], bat=t["bat"])
            ck = kho.tep_cookie(t["id"])
            if t.get("cookie_ban") and (not cu or (cu.get("cookie_ban") or 0) != t["cookie_ban"] or not ck.exists()):
                if t["id"] in self.tho and self.tho[t["id"]].is_alive():
                    continue  # đang chạy: đổi cookie sau khi xong lượt này
                try:
                    du = self.goi("/api/may/cookie", q={"tk": t["id"]}, tho=True)
                    ck.parent.mkdir(parents=True, exist_ok=True)
                    ck.write_bytes(du)
                    kho.cap_nhat_tk(t["id"], cookie_ban=t["cookie_ban"], cookie_moi=True)
                    self.log(f"[{t['ten']}] nhận cookie mới từ máy chủ")
                except Exception as e:
                    self.log(f"[{t['ten']}] ✗ không lấy được cookie: {e}")
        # tài khoản đã bị gỡ khỏi nhóm: xoá khỏi máy này
        moi = {t["id"] for t in ds}
        for tk_id in dang:
            if tk_id not in moi and not (tk_id in self.tho and self.tho[tk_id].is_alive()):
                kho.xoa_tk(tk_id)
                self.tt.pop(tk_id, None)
        self.tk = {t["id"]: t for t in ds}

    def _nhip(self) -> None:
        bay = time.time()  # gửi số giây còn lại (đồng hồ hai máy có thể lệch nhau)
        tt = {k: {"trang_thai": v["trang_thai"], "ghi_chu": v["ghi_chu"], "so_xong": v.get("so_xong", 0),
                  **({"nghi_con": max(0, round(v["nghi_den"] - bay)), "nghi_tong": v.get("nghi_tong"), "nghi_kieu": v.get("nghi_kieu")}
                     if v["trang_thai"] == "nghi" and v.get("nghi_den") else {}),
                  **({"tam_dung_con": round(v["cho_den"] - bay)} if v.get("cho_den", 0) > bay else {})}
              for k, v in self.tt.items()}
        kq = self.goi("/api/may/nhip", {"phien_ban": cap_nhat.PHIEN_BAN, "tk": tt}, cho=30)
        if not self.ket_noi["ok"]:
            self.log(f"✓ đã kết nối máy chủ · nhóm {kq.get('ten_nhom')} · {len(kq.get('tai_khoan') or [])} tài khoản Muse")
        self.ket_noi.update(ok=True, loi="", sai_khoa=False, luc=time.time(), ten_nhom=kq.get("ten_nhom", ""))
        self.cd = {**kho.cai_dat(), **(kq.get("cai_dat") or {})}
        self._dong_bo(kq.get("tai_khoan") or [])
        for t in self.tk.values():
            ym = t.get("yeu_cau_mo")
            if ym and self.da_mo.get(t["id"]) != ym.get("luc") and not (t["id"] in self.tho and self.tho[t["id"]].is_alive()):
                self.da_mo[t["id"]] = ym.get("luc")
                th = threading.Thread(target=self._mo_tay, args=(t["id"], bool(ym.get("sach"))), daemon=True)
                self.tho[t["id"]] = th
                th.start()
            elif t.get("yeu_cau_kiem") and t["id"] not in self.tho:
                self._bat_dau(t["id"], kiem=True)

    # ---------- vòng chính ----------
    def chay(self) -> None:
        self.log(f"Máy chạy Pam Muse {cap_nhat.PHIEN_BAN} → {self.may_chu}")
        import trinh_duyet
        if not trinh_duyet.quet():
            self.log("Máy chưa có Chrome/Edge → tải Chromium riêng (vài phút)…")
            trinh_duyet.tai_chromium_nen()
        lan_cuoi = 0.0
        while not self.dung.is_set():
            try:
                self._nhip()
                lan_cuoi = time.time()
            except Exception as e:
                if self.ket_noi["ok"] or self.ket_noi["loi"] != str(e):
                    self.log(f"✗ không kết nối được máy chủ: {e}")
                self.ket_noi.update(ok=False, loi=str(e)[:200], sai_khoa="Khoá máy chạy" in str(e))
            self.tho = {k: t for k, t in self.tho.items() if t.is_alive()}
            if self.ket_noi["ok"] and time.time() - lan_cuoi < 60:
                so = max(1, int(self.cd.get("so_luong") or 1))
                for t in self.tk.values():
                    if len(self.tho) >= so:
                        break
                    if t["bat"] and t["id"] not in self.tho and t.get("con_luot", 1) > 0 \
                            and self.tt.get(t["id"], {}).get("cho_den", 0) < time.time():
                        self._bat_dau(t["id"])
            self.dung.wait(5)
        self.log("■ máy chạy đã dừng")

    def _bat_dau(self, tk_id: str, kiem: bool = False) -> None:
        th = threading.Thread(target=self._kiem if kiem else self._tho, args=(tk_id,), daemon=True)
        self.tho[tk_id] = th
        th.start()

    def _mo_tay(self, tk_id: str, sach: bool) -> None:
        """Admin nhóm bấm "Đăng nhập thủ công" trên web: mở cửa sổ Muse thật trên máy này (hồ sơ sạch như ẩn danh),
        người dùng đăng nhập xong đóng cửa sổ → kiểm tra, lưu phiên, gửi cookie mới về máy chủ."""
        tk = kho.lay_tk(tk_id)
        ten = tk["ten"]
        cd = {**kho.cai_dat(), **self.cd}
        self._dat(tk_id, "mo_td", "đăng nhập Muse trong cửa sổ vừa mở, xong thì đóng cửa sổ")
        self.log(f"[{ten}] mở cửa sổ đăng nhập thủ công" + (" (hồ sơ sạch)" if sach else ""))
        ph, ok, ghi = None, False, ""
        try:
            ph = muse.PhienMuse(tk, cd, lambda s: self.log(f"[{ten}] {s}"))
            ph.mo(cua_so="tay", sach=sach)
            ph.pg.goto(cd["url"], wait_until="domcontentloaded", timeout=60000)
            try:  # đưa cửa sổ lên trước
                ph.pg.bring_to_front()
            except Exception:
                pass
            het = time.time() + 1800
            while not self.dung.is_set() and time.time() < het:  # chờ người dùng đóng cửa sổ (tối đa 30 phút)
                try:
                    if not ph.ctx.pages:
                        break
                    ph.pg = ph.ctx.pages[0]
                    ph.pg.wait_for_timeout(1000)
                except Exception:
                    break
            ok = None
            try:
                if ph.ctx.pages and not ph.pg.is_closed():
                    ok = ph.kiem_dang_nhap()
            except Exception:
                ok = None
            if ok is None:  # cửa sổ đã đóng: mở ẩn bằng hồ sơ vừa đăng nhập để kiểm
                try:
                    ph.dong()
                except Exception:
                    pass
                ph = muse.PhienMuse(kho.lay_tk(tk_id) or tk, cd, lambda s: None)
                ph.mo(cua_so="an")
                ok = ph.kiem_dang_nhap(kho.thu_muc_tk(tk_id) / "kiem-tra.png")
            ghi = "" if ok else "chưa đăng nhập: cửa sổ đã đóng mà Muse chưa đăng nhập"
        except Exception as e:
            ok, ghi = False, str(e).splitlines()[0][:200]
        finally:
            if ph:
                try:
                    ph.dong()  # đã đăng nhập thì PhienMuse tự lưu cookie mới về tệp
                except Exception:
                    pass
        self.log(f"[{ten}] đăng nhập thủ công: " + ("✓ đã đăng nhập, đã lưu phiên" if ok else "✗ " + ghi))
        if ok:
            try:
                kq = self.goi("/api/may/cookie-len", than=kho.tep_cookie(tk_id).read_bytes(), q={"tk": tk_id})
                kho.cap_nhat_tk(tk_id, cookie_ban=kq.get("cookie_ban"))  # không tải lại chính cookie này
            except Exception as e:
                self.log(f"[{ten}] ✗ không gửi được cookie mới về máy chủ: {e}")
        self._dat(tk_id, "xong" if ok else "loi", "đã đăng nhập" if ok else ghi)
        if ok:
            self.tt[tk_id]["cho_den"] = 0
        try:
            self.goi("/api/may/tk", {"tk": tk_id, "dang_nhap": ok, "ghi_chu": ghi, "mo_xong": True})
        except Exception as e:
            self.log(f"[{ten}] ✗ không báo được kết quả: {e}")

    def _kiem(self, tk_id: str) -> None:
        tk = kho.lay_tk(tk_id)
        ten = tk["ten"]
        self._dat(tk_id, "kiem", "kiểm tra đăng nhập")
        ph = muse.PhienMuse(tk, {**kho.cai_dat(), **self.cd}, lambda s: self.log(f"[{ten}] {s}"), self.dung)
        ok, ghi = False, ""
        try:
            ph.mo()
            ok = ph.kiem_dang_nhap(kho.thu_muc_tk(tk_id) / "kiem-tra.png")
            ghi = "" if ok else "chưa đăng nhập: cookie sai hoặc hết hạn"
        except Exception as e:
            ghi = str(e).splitlines()[0][:200]
        finally:
            ph.dong()
        self.log(f"[{ten}] kiểm tra: {'✓ đã đăng nhập' if ok else '✗ ' + ghi}")
        self._dat(tk_id, "xong" if ok else "loi", ghi or "đã đăng nhập")
        try:
            self.goi("/api/may/tk", {"tk": tk_id, "dang_nhap": ok, "ghi_chu": ghi})
        except Exception as e:
            self.log(f"[{ten}] ✗ không gửi được kết quả kiểm tra: {e}")

    def _tho(self, tk_id: str) -> None:
        """Một tài khoản: mở trình duyệt khi có việc, làm lần lượt tới khi hết việc của nhóm."""
        try:
            viec = self.goi("/api/may/nhan", {"tk": tk_id}).get("viec")
        except Exception as e:
            self.log(f"✗ nhận việc: {e}")
            return
        if not viec:
            return
        tk = kho.lay_tk(tk_id)
        ten = tk["ten"]
        nhan = f"[{ten}]"
        cd = {**kho.cai_dat(), **self.cd}
        ph = None
        da_lam = 0
        try:
            self._dat(tk_id, "khoi_dong", "mở trình duyệt")
            ph = muse.PhienMuse(tk, cd, lambda s: self.log(f"{nhan} {s}"), self.dung)
            ph.mo()
            ok = ph.kiem_dang_nhap(kho.thu_muc_tk(tk_id) / "dang-nhap.png")
            try:
                self.goi("/api/may/tk", {"tk": tk_id, "dang_nhap": ok, "ghi_chu": "" if ok else "chưa đăng nhập: cookie sai hoặc hết hạn"})
            except Exception:
                pass
            if not ok:
                raise muse.DungTaiKhoan("chưa đăng nhập: cookie sai hoặc hết hạn — dán cookie mới cho tài khoản này")
            while viec and not self.dung.is_set():
                self._lam_mot(ph, tk_id, nhan, viec)
                viec = None  # đã báo kết quả về máy chủ
                da_lam += 1
                if self.dung.is_set():
                    break
                cd = {**kho.cai_dat(), **self.cd}
                if cd.get("nghi_sau") and da_lam % int(cd["nghi_sau"]) == 0:
                    self._ngu(random.uniform(*cd["nghi"]), tk_id, f"sau {da_lam} mục", "dai")
                else:
                    self._ngu(random.uniform(*cd["gian_cach"]), tk_id, "giãn cách giữa hai mục")
                if self.dung.is_set():
                    break
                viec = self.goi("/api/may/nhan", {"tk": tk_id}).get("viec")
            self._dat(tk_id, "xong", "hết việc" if not self.dung.is_set() else "đã dừng")
        except muse.DaDung:
            self._dat(tk_id, "xong", "đã dừng")
        except muse.DungTaiKhoan as e:
            self.log(f"{nhan} ■ dừng tài khoản: {e}")
            self._dat(tk_id, "dung", str(e))
            self.tt[tk_id]["cho_den"] = time.time() + 1800  # tạm dừng 30 phút rồi mới nhận việc lại
            if viec:
                self._bao_loi(viec, tk_id, "dung_tk", str(e))
        except Exception as e:
            loi = str(e).splitlines()[0][:200] if str(e) else type(e).__name__
            self.log(f"{nhan} ✗ lỗi tài khoản: {loi}")
            self._dat(tk_id, "loi", loi)
            self.tt[tk_id]["cho_den"] = time.time() + 300
            if viec:
                self._bao_loi(viec, tk_id, "loi", loi)
        finally:
            if ph:
                ph.dong()

    def _bao_loi(self, viec: dict, tk_id: str, kieu: str, loi: str) -> None:
        try:
            self.goi("/api/may/loi", {"id": viec["id"], "tk": tk_id, "kieu": kieu, "loi": loi})
        except Exception as e:
            self.log(f"✗ không báo lỗi được về máy chủ: {e}")

    def _lam_mot(self, ph, tk_id: str, nhan: str, viec: dict) -> None:
        """Làm một mục. Lỗi thường: báo về máy chủ rồi trả lại (không ném). Lỗi tài khoản: ném ra cho _tho."""
        so, loai = viec["so"], viec.get("loai") or "anh"
        ten_l = {"anh": "ảnh", "video": "video", "sua_video": "sửa video", "link": "tải link"}.get(loai, loai)
        self._dat(tk_id, "dang_chay", f"{ten_l} #{so}")
        self.log(f"{nhan} → {ten_l} #{so} ({len(viec['kem'])} tệp kèm)")
        tam = kho.thu_muc_tk(tk_id) / "viec"
        tam.mkdir(parents=True, exist_ok=True)
        for p in tam.glob("*"):
            try:
                p.unlink()
            except OSError:
                pass
        kem = []
        for i, duoi in enumerate(viec["kem"]):
            p = tam / f"kem-{i}{duoi}"
            p.write_bytes(self.goi("/api/may/tep", q={"id": viec["id"], "i": i, "tk": tk_id}, tho=True, cho=600))
            kem.append(str(p))
        dm = _DungMuc(self.dung)
        ph.dung = dm
        dl_cuoi = [0.0]

        def tien_do(pt, ghi_chu=None):
            if ghi_chu:
                self.log(f"{nhan} #{so}: {ghi_chu}")
            if pt is not None or ghi_chu:
                self.tt[tk_id]["ghi_chu"] = f"{ten_l} #{so}" + (f" · {pt}%" if pt is not None else "") + (f" · {ghi_chu}" if ghi_chu else "")
            if time.time() - dl_cuoi[0] < 3 and not ghi_chu:
                return
            dl_cuoi[0] = time.time()
            try:
                if self.goi("/api/may/tien-do", {"id": viec["id"], "tk": tk_id, "pt": pt, "ghi_chu": ghi_chu or ""}, cho=20).get("dung"):
                    dm.set()
            except Exception:
                pass

        # báo nhịp đều kể cả lúc Muse chưa gửi tiến độ, để máy chủ biết mục vẫn đang làm
        xong = threading.Event()

        def giu_nhip():
            while not xong.wait(60):
                tien_do(None)
        threading.Thread(target=giu_nhip, daemon=True).start()
        t0 = time.time()
        try:
            if loai == "link":
                ds_tep = ph.lay_link(viec["url"], viec.get("tat_ca"), tam / f"link-{so:03d}")
            else:
                ds_tep = [ph.tao("video" if loai in ("video", "sua_video") else "anh", viec["tin"], kem, tam / f"kq-{so:03d}", viec["giay"], tien_do)]
            xong.set()
            for i, tep in enumerate(ds_tep):
                if Path(tep).stat().st_size > 95 * 1024 * 1024:
                    raise RuntimeError(f"tệp {Path(tep).name} lớn hơn 95 MB — không gửi được về máy chủ")
                self.goi("/api/may/xong", than=Path(tep).read_bytes(), cho=900,
                         q={"id": viec["id"], "tk": tk_id, "duoi": Path(tep).suffix, "i": i, "n": len(ds_tep)})
            self.log(f"{nhan} ✓ {ten_l} #{so} xong · {time.time() - t0:.0f}s · đã gửi về máy chủ" + (f" ({len(ds_tep)} tệp)" if len(ds_tep) > 1 else ""))
            self.tt[tk_id]["so_xong"] = self.tt[tk_id].get("so_xong", 0) + 1
        except muse.DaDung:
            xong.set()
            self._bao_loi(viec, tk_id, "da_dung", "")
            viec.clear()
            self.log(f"{nhan} ■ đã dừng #{so}")
            if self.dung.is_set():
                raise
        except muse.ChanVideo as e:  # Muse không cho tài khoản này làm video ở khu vực này: mục chuyển tài khoản khác, tài khoản vẫn làm tiếp
            xong.set()
            self.log(f"{nhan} ⚠ {e}")
            self._bao_loi(viec, tk_id, "chan_video", str(e))
        except muse.DungTaiKhoan:
            xong.set()
            raise
        except Exception as e:
            xong.set()
            loi = str(e).splitlines()[0][:200] if str(e) else type(e).__name__
            try:
                ph.chup(tam / f"loi-{so:03d}.png")
            except Exception:
                pass
            self.log(f"{nhan} ✗ #{so}: {loi}")
            self._bao_loi(viec, tk_id, "loi", loi)
            if "quá tải" in loi or "hết giờ" in loi:
                self._ngu(random.uniform(120, 240), tk_id, "Muse chậm/quá tải", "dai")
        finally:
            ph.dung = self.dung


# ---------- trang trạng thái nhỏ trên máy này ----------
_TRANG = """<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8"><title>Pam Muse · Máy chạy</title>
<style>body{font:14px system-ui,sans-serif;margin:24px;background:#f6f6f8;color:#222}h1{font-size:18px}
.the{background:#fff;border-radius:10px;padding:14px 18px;margin:10px 0;box-shadow:0 1px 3px #0001}
table{border-collapse:collapse;width:100%}td,th{padding:6px 8px;border-bottom:1px solid #eee;text-align:left}
pre{background:#111;color:#ddd;padding:10px;border-radius:8px;max-height:360px;overflow:auto;font-size:12px}
button{padding:7px 14px;border-radius:7px;border:1px solid #ccc;background:#fff;cursor:pointer}.do{color:#b00}.xanh{color:#080}</style></head>
<body><h1>Pam Muse · Máy chạy của nhóm</h1>
<div class="the" id="hop_khoa" style="display:none"><b>Kết nối với nhóm</b><p style="margin:6px 0 10px;color:#555">Admin nhóm vào trang web Pam Muse → <b>Quản trị</b> → <b>Máy chạy của nhóm</b> → <b>Tạo khoá kết nối</b> để tải tệp <b>may-chay.json</b>, rồi chọn tệp đó ở đây.</p>
<input type="file" id="tep_khoa" accept=".json,application/json"> <span id="loi_khoa" class="do"></span></div>
<div class="the" id="kn"></div><div class="the"><table id="tk"></table></div>
<div class="the"><label><input type="checkbox" id="td"> Tự chạy khi bật máy</label> &nbsp; <button id="tat" class="do">Tắt máy chạy</button></div>
<pre id="nk"></pre><script>
async function ve(){const r=await fetch('/tt');const d=await r.json();
hop_khoa.style.display=d.can_khoa||d.ket_noi.sai_khoa?'':'none';
if(d.can_khoa){kn.innerHTML='<b class=do>● Chưa có khoá kết nối</b>';tk.innerHTML='';nk.textContent=d.nhat_ky.join('\\n');td.checked=d.tu_chay;return}
kn.innerHTML=(d.ket_noi.ok?'<b class=xanh>● Đã kết nối</b> · nhóm <b>'+d.ket_noi.ten_nhom+'</b>':'<b class=do>● Chưa kết nối</b> · '+(d.ket_noi.loi||'đang thử…'))+'<br>Máy chủ: '+d.may_chu+' · phiên bản '+d.phien_ban;
tk.innerHTML='<tr><th>Tài khoản Muse</th><th>Bật</th><th>Còn lượt ảnh</th><th>Trạng thái</th></tr>'+d.tk.map(t=>'<tr><td>'+t.ten+'</td><td>'+(t.bat?'✓':'–')+'</td><td>'+t.con_luot+'</td><td>'+(t.trang_thai||'')+' '+(t.ghi_chu||'')+'</td></tr>').join('');
td.checked=d.tu_chay;nk.textContent=d.nhat_ky.join('\\n');nk.scrollTop=1e9}
tep_khoa.onchange=async()=>{const f=tep_khoa.files[0];if(!f)return;loi_khoa.textContent='';
const r=await fetch('/khoa',{method:'POST',body:await f.text()});const d=await r.json();if(!r.ok)loi_khoa.textContent=d.loi||'Lỗi';tep_khoa.value='';ve()};
td.onchange=()=>fetch('/tu-chay',{method:'POST',body:td.checked?'1':'0'});
tat.onclick=async()=>{if(confirm('Tắt máy chạy? Nhóm sẽ không tạo được ảnh tới khi bật lại.')){await fetch('/tat',{method:'POST'});document.body.innerHTML='<h1>Đã tắt máy chạy.</h1>'}};
ve();setInterval(ve,3000)</script></body></html>"""


def _loi_tat_khoi_dong() -> Path:
    return Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup/Pam Muse - May chay.lnk"


def _dat_tu_chay(bat: bool) -> None:
    lnk = _loi_tat_khoi_dong()
    if not bat:
        lnk.unlink(missing_ok=True)
        return
    import subprocess
    exe = sys.executable if getattr(sys, "frozen", False) else ""
    if not exe:
        raise RuntimeError("Chỉ đặt được khi chạy bằng Pam Muse.exe")
    ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{lnk}');$s.TargetPath='{exe}';"
          f"$s.Arguments='--an';$s.WorkingDirectory='{Path(exe).parent}';$s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=30)


def _may_tat_san() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{CONG_MAY}/tt", timeout=2):
            return True
    except Exception:
        return False


def main(tep: Path | None) -> None:
    """tep None: chưa có khoá → trang trạng thái hiện ô chọn tệp may-chay.json."""
    import webbrowser
    if _may_tat_san():  # đã có một máy chạy: chỉ mở trang trạng thái
        webbrowser.open(f"http://127.0.0.1:{CONG_MAY}/")
        return
    hien = {"may": None}
    nhat_ky_dau: list[str] = []

    def khoi_chay(t: Path) -> None:
        cu = hien["may"]
        if cu:
            cu.dung.set()
        m = MayChay(t)
        hien["may"] = m
        threading.Thread(target=lambda: _chay_an_toan(m), daemon=True).start()

    class XL(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _gui(self, ma, than: bytes, kieu="application/json; charset=utf-8"):
            self.send_response(ma)
            self.send_header("Content-Type", kieu)
            self.send_header("Content-Length", str(len(than)))
            self.end_headers()
            self.wfile.write(than)

        def do_GET(self):
            may = hien["may"]
            if self.path == "/tt" and not may:
                self._gui(200, json.dumps({"can_khoa": True, "ket_noi": {}, "nhat_ky": nhat_ky_dau, "tu_chay": _loi_tat_khoi_dong().exists()},
                                          ensure_ascii=False).encode())
            elif self.path == "/tt":
                ds = [{"ten": t["ten"], "bat": t["bat"], "con_luot": t.get("con_luot"), **may.tt.get(k, {})} for k, t in may.tk.items()]
                self._gui(200, json.dumps({"ket_noi": may.ket_noi, "may_chu": may.may_chu, "phien_ban": cap_nhat.PHIEN_BAN,
                                           "tk": ds, "nhat_ky": may.nhat_ky[-200:], "tu_chay": _loi_tat_khoi_dong().exists()},
                                          ensure_ascii=False).encode())
            else:
                self._gui(200, _TRANG.encode(), "text/html; charset=utf-8")

        def do_POST(self):
            if self.headers.get("Origin") not in (None, f"http://127.0.0.1:{CONG_MAY}"):
                return self._gui(403, b"{}")
            n = int(self.headers.get("Content-Length") or 0)
            than = self.rfile.read(n) if n else b""
            may = hien["may"]
            if self.path == "/khoa":
                try:
                    ch = doc_khoa(than.decode("utf-8-sig"))
                    t = kho.GOC / "may-chay.json"
                    t.write_text(json.dumps(ch, indent=2), encoding="utf-8")
                    khoi_chay(t)
                    self._gui(200, b"{}")
                except Exception as e:
                    self._gui(400, json.dumps({"loi": str(e)}, ensure_ascii=False).encode())
            elif self.path == "/tat":
                self._gui(200, b"{}")
                if may:
                    may.dung.set()
                threading.Thread(target=lambda: (time.sleep(1.5), os._exit(0)), daemon=True).start()  # tắt cả biểu tượng khay
            elif self.path == "/tu-chay":
                try:
                    _dat_tu_chay(than == b"1")
                    self._gui(200, b"{}")
                except Exception as e:
                    self._gui(400, json.dumps({"loi": str(e)}).encode())
            else:
                self._gui(404, b"{}")

    try:
        sv = ThreadingHTTPServer(("127.0.0.1", CONG_MAY), XL)
    except OSError:
        print(f"Cổng {CONG_MAY} đang bận — không mở được trang trạng thái.")
        return
    # lần đầu chạy bản exe: tự bật "chạy cùng Windows" để máy chạy luôn sẵn sàng (tắt được ở biểu tượng khay)
    dau = kho.DATA / "da-dat-tu-chay"
    if getattr(sys, "frozen", False) and not dau.exists():
        try:
            _dat_tu_chay(True)
            kho.DATA.mkdir(parents=True, exist_ok=True)
            dau.write_text("1")
        except Exception:
            pass
    if tep:
        try:
            khoi_chay(tep)
        except Exception as e:
            nhat_ky_dau.append(f"✗ {tep.name} không dùng được: {e} — chọn lại tệp may-chay.json")
    if not hien["may"] and "--khong-mo" not in sys.argv:  # chưa có khoá: mở trang để chọn tệp may-chay.json
        threading.Timer(1.0, lambda: webbrowser.open(f"http://127.0.0.1:{CONG_MAY}/")).start()
    if "--khong-khay" in sys.argv or not _khay(hien, sv):
        try:
            sv.serve_forever()
        except KeyboardInterrupt:
            pass
    if hien["may"]:
        hien["may"].dung.set()
    time.sleep(2)


def _anh_khay(mau: str):
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((2, 2, 62, 62), 14, fill=(255, 106, 26))
    d.ellipse((40, 40, 62, 62), fill=mau, outline=(255, 255, 255), width=3)
    try:
        d.text((15, 4), "P", fill="white", font_size=44)
    except TypeError:  # Pillow cũ
        d.text((26, 22), "P", fill="white")
    return im


def _khay(hien: dict, sv) -> bool:
    """Biểu tượng ở khay hệ thống (góc phải thanh taskbar). Chạy ở luồng chính; HTTP chạy nền. False nếu không có pystray."""
    try:
        import pystray
    except Exception:
        return False
    import webbrowser
    threading.Thread(target=sv.serve_forever, daemon=True).start()

    def tt():
        m = hien["may"]
        if not m:
            return "Chưa có khoá kết nối"
        if m.ket_noi.get("ok"):
            dang = sum(1 for v in m.tt.values() if v.get("trang_thai") == "dang_chay")
            return f"Đã kết nối · nhóm {m.ket_noi.get('ten_nhom')}" + (f" · đang tạo {dang} ảnh" if dang else "")
        return "Chưa kết nối máy chủ"

    def tat(icon, _=None):
        if hien["may"]:
            hien["may"].dung.set()
        icon.stop()
        threading.Thread(target=sv.shutdown, daemon=True).start()

    def doi_tu_chay(icon, _=None):
        try:
            _dat_tu_chay(not _loi_tat_khoi_dong().exists())
        except Exception:
            pass

    menu = pystray.Menu(
        pystray.MenuItem(lambda _: "Pam Muse · " + tt(), None, enabled=False),
        pystray.MenuItem("Xem trạng thái", lambda i, _: webbrowser.open(f"http://127.0.0.1:{CONG_MAY}/"), default=True),
        pystray.MenuItem("Tự chạy khi bật máy", doi_tu_chay, checked=lambda _: _loi_tat_khoi_dong().exists()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Tắt máy chạy", tat))
    anh = {"xanh": _anh_khay((40, 200, 90)), "xam": _anh_khay((150, 150, 150))}
    icon = pystray.Icon("pam_muse_may_chay", anh["xam"], "Pam Muse · Máy chạy", menu)

    def cap_nhat_bieu_tuong():
        while not sv_dung.is_set():
            m = hien["may"]
            ok = bool(m and m.ket_noi.get("ok"))
            try:
                icon.icon = anh["xanh" if ok else "xam"]
                icon.title = "Pam Muse · " + tt()
                icon.update_menu()
            except Exception:
                pass
            sv_dung.wait(5)
    sv_dung = threading.Event()
    threading.Thread(target=cap_nhat_bieu_tuong, daemon=True).start()
    icon.run()
    sv_dung.set()
    return True


def _chay_an_toan(may: MayChay) -> None:
    try:
        may.chay()
    except Exception:
        may.log("✗ " + traceback.format_exc().splitlines()[-1])
