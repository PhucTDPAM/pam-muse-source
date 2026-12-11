"""Điều phối: hàng đợi liên tục, N tài khoản (mặc định 3) chạy song song, mỗi tài khoản đúng MỘT mục một lúc.

Thêm prompt lúc nào cũng được (kể cả đang chạy); mục mới xếp cuối hàng. Tài khoản xong mục của mình thì nghỉ
giãn cách rồi lấy mục kế tiếp, tới khi hết hàng. Mục lỗi được thử lại (ưu tiên tài khoản khác). Tài khoản hết lượt /
mất đăng nhập / CAPTCHA thì dừng riêng tài khoản đó, mục của nó trả về hàng đợi.
Hàng đợi lưu ở data/hang-doi.json, mở lại app vẫn còn.
"""
from __future__ import annotations

import json
import random
import re
import shutil
import threading
import time
import uuid
from collections import deque
from datetime import datetime
from pathlib import Path

import kho
import muse

DUOI_ANH = (".png", ".jpg", ".jpeg", ".webp")
TEP_HANG = kho.DATA / "hang-doi.json"

class _DungMuc:
    """Cờ dừng cho một phiên: bật khi bấm Dừng chung, hoặc khi mục đang làm bị "Dừng mục này"."""
    def __init__(self, chung, huy: dict, muc_id: str):
        self.chung, self.huy, self.muc_id = chung, huy, muc_id

    def is_set(self) -> bool:
        return self.chung.is_set() or self.muc_id in self.huy


class DieuPhoi:
    def __init__(self):
        self.khoa = threading.RLock()
        self.dung = threading.Event()
        self.nhat_ky: deque[str] = deque(maxlen=400)
        self.tho: dict[str, threading.Thread] = {}      # tài khoản → luồng đang chạy hàng đợi
        self.tk_tt: dict[str, dict] = {}                # tài khoản → trạng thái trong lúc chạy
        self.tk_ban: set[str] = set()                   # tài khoản đang mở trình duyệt (chạy / kiểm tra / mở tay)
        self.kiem: dict[str, dict] = {}
        self.phien_mo: dict[str, object] = {}
        self.cua_so_tay: dict[str, threading.Event] = {}
        self.huy_muc: dict[str, str | None] = {}         # mục bị bấm "Dừng mục này" → tài khoản sẽ làm lại (None = giữ)
        self.tk_dung_luc: dict[str, float] = {}        # tài khoản → lúc bị dừng (lỗi / mất đăng nhập) trong lượt chạy
        self.sep_khoa = threading.Lock()                # mỗi lúc Sếp chỉ trả lời một câu
        self.sep_phien = None                           # phiên trình duyệt của tài khoản Sếp (mở khi cần)
        self.sep_id = ""
        self.giam_sat: threading.Thread | None = None   # luồng tự gọi thêm tài khoản rảnh khi hàng đợi đang chạy
        self.hang: list[dict] = self._nap()

    # ---------- lưu / nạp ----------
    def _nap(self) -> list[dict]:
        try:
            ds = json.loads(TEP_HANG.read_text(encoding="utf-8"))
        except Exception:
            return []
        for it in ds:
            if it.get("trang_thai") == "dang":
                it.update(trang_thai="cho", tk="", ten_tk="", pt=None)
        return ds

    def _ghi(self) -> None:
        with self.khoa:
            try:
                TEP_HANG.parent.mkdir(parents=True, exist_ok=True)
                tam = TEP_HANG.with_suffix(".tmp")
                tam.write_text(json.dumps(self.hang, ensure_ascii=False), encoding="utf-8")
                tam.replace(TEP_HANG)
            except Exception:
                pass

    def log(self, chu: str) -> None:
        dong = f"{datetime.now():%H:%M:%S} {chu}"
        self.nhat_ky.append(dong)
        print(dong, flush=True)
        try:
            kho.DATA.mkdir(parents=True, exist_ok=True)
            with (kho.DATA / "nhat-ky.log").open("a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%Y-%m-%d} {dong}\n")
        except Exception:
            pass

    def dang_chay(self) -> bool:
        return any(t.is_alive() for t in self.tho.values())

    def trang_thai(self) -> dict:
        with self.khoa:
            hang = json.loads(json.dumps(self.hang))
            tk_tt = json.loads(json.dumps(self.tk_tt))
        du_an: dict[str, int] = {}
        for it in hang:
            du_an[it["du_an"]] = du_an.get(it["du_an"], 0) + 1
        dang_lam = {k: v["trang_thai"] for k, v in tk_tt.items() if k in self.tho and self.tho[k].is_alive()}
        kiem = dict(self.kiem)
        cua_so_tay = set(self.cua_so_tay)
        for nhom, m in self.may_tt.items():  # tài khoản của nhóm đang chạy trên máy chạy của nhóm
            if time.time() - m["luc"] < 60:
                for k, v in m["tk"].items():
                    tt = v.get("trang_thai", "")
                    if tt in ("dang_chay", "khoi_dong", "nghi", "cho"):
                        dang_lam[k] = tt
                    if tt == "kiem":
                        kiem[k] = {"dang": True, "luc": m["luc"]}
                    if tt == "mo_td":
                        cua_so_tay.add(k)
                    ghi = v.get("ghi_chu", "")
                    if tt == "dang_chay":  # thêm dự án + % từ mục đang làm trên máy chủ
                        it = next((x for x in hang if x["trang_thai"] == "dang" and x.get("tk") == k), None)
                        if it:
                            ghi = f"{ {'anh': 'ảnh', 'video': 'video', 'sua_video': 'sửa video', 'link': 'tải link'}.get(it['loai'], it['loai'])} #{it['so']} · {it['du_an']}" + (f" · {it['pt']}%" if it.get("pt") is not None else "")                                   + (f" · {it['ghi_chu']}" if it.get("ghi_chu") else "")
                    tk_tt[k] = {"trang_thai": tt, "ghi_chu": ghi, "so_xong": v.get("so_xong", 0), "proxy": "máy chạy của nhóm",
                                **({"nghi_den": m["luc"] + v["nghi_con"], "nghi_tong": v.get("nghi_tong"), "nghi_kieu": v.get("nghi_kieu")}
                                   if v.get("nghi_con") is not None else {}),
                                **({"tam_dung_den": m["luc"] + v["tam_dung_con"]} if v.get("tam_dung_con") else {})}
        return {"dang_chay": self.dang_chay(), "hang": hang, "tk_tt": tk_tt, "tk_dang_lam": dang_lam, "du_an": du_an,
                "nhat_ky": list(self.nhat_ky)[-150:], "kiem": kiem, "tk_ban": sorted(self.tk_ban),
                "cua_so_tay": sorted(cua_so_tay),
                "may_chay": {k: {"luc": v["luc"], "ip": v["ip"], "phien_ban": v["phien_ban"]} for k, v in self.may_tt.items()}}

    def tim(self, it_id: str) -> dict | None:
        return next((x for x in self.hang if x["id"] == it_id), None)

    # ---------- thêm việc ----------
    @staticmethod
    def _du_an(ten: str) -> str:
        """'Dự Án Mới / Tập 1' → 'Dự Án Mới/Tập 1' (dấu / tách dự án mẹ và tập con, tối đa 2 cấp)."""
        phan = [re.sub(r'[<>:"|?*]+', "-", p.strip()).strip(". ") for p in re.split(r"[/\\]", ten or "")]
        return "/".join([p for p in phan if p][:2]) or "Mặc định"

    @staticmethod
    def _thuoc(it: dict, du_an: str) -> bool:
        """Mục thuộc dự án (chọn dự án mẹ thì gồm cả các tập con)."""
        return not du_an or it["du_an"] == du_an or it["du_an"].startswith(du_an + "/")

    def them(self, yc: dict) -> dict:
        """yc: du_an, loai (anh|video|sua_video|link), prompts (list), ty_le, giay, che_do (tu_do|nguoi_mau), giu_nhan_vat,
        dung_storyboard, phong_cach, may_quay, giong, duyet_truoc, anh_dau_dir, tu_chay,
        videos (sua_video: đường dẫn video cần sửa), links + tk_rieng + tat_ca (link),
        vao_tv {nhom, ten} (ảnh do Muse vẽ tự vào thư viện dự án)."""
        loai = yc.get("loai") if yc.get("loai") in ("anh", "video", "sua_video", "link") else "anh"
        du_an = self._du_an(yc.get("du_an"))
        prompts = [p.strip() for p in (yc.get("prompts") or []) if p and p.strip()]
        tv = kho.tv_ke_thua(du_an)
        # nhân vật + đạo cụ trước (giữ thứ tự @imageN như cũ), bối cảnh xếp sau
        nv = [x for x in tv if x["nhom"] in ("nhan_vat", "dao_cu")] + [x for x in tv if x["nhom"] == "boi_canh"]
        sb = {x["so"]: x["duong"] for x in tv if x["nhom"] == "storyboard"}
        ts = {k: yc.get(k) for k in ("che_do", "phong_cach", "may_quay", "giong")}
        ts["ty_le"] = yc.get("ty_le") or "16:9"
        ts["giay"] = float(yc.get("giay") or 10)
        ts["giu_nhan_vat"] = bool(yc.get("giu_nhan_vat", True))
        # loại trừ: các dòng gửi kèm mọi lệnh để chặn lỗi hay gặp (mỗi dòng một ý)
        ts["loai_tru"] = [str(x).strip()[:300] for x in (yc.get("loai_tru") or []) if str(x).strip()][:40]
        vao_tv = yc.get("vao_tv") or None
        moi = []
        with self.khoa:
            so0 = max([x["so"] for x in self.hang if x["du_an"] == du_an] + [0])
            if loai == "link":
                links = [x.strip() for x in (yc.get("links") or []) if x.strip()]
                if not links:
                    raise ValueError("Chưa có link nào")
                for i, u in enumerate(links):
                    if not re.match(r"https?://", u):
                        raise ValueError(f"Link không hợp lệ: {u}")
                    it = self._muc_rong(du_an, "link", u, so0 + i + 1, ts)
                    it.update(url=u, tat_ca=bool(yc.get("tat_ca")), tk_rieng=yc.get("tk_rieng") or "",
                              truc_tiep=not re.match(r"https?://([\w-]+\.)*muse\.ai/", u),
                              tin=f"Mở {u} và tải {'mọi video/ảnh' if yc.get('tat_ca') else 'video (hoặc ảnh) mới nhất'} trong đó về.")
                    moi.append(it)
            elif loai == "sua_video":
                videos = [v for v in (yc.get("videos") or []) if v]
                if not videos:
                    raise ValueError("Chưa chọn video cần sửa")
                if not prompts:
                    raise ValueError("Chưa nhập yêu cầu sửa")
                yeu_cau = "\n".join(prompts)
                for i, v in enumerate(videos):
                    if not Path(v).is_file():
                        raise ValueError(f"Không thấy video: {v}")
                    it = self._tao_muc(du_an, "sua_video", yeu_cau, so0 + i + 1, ts, nv, khung=v)
                    it["video_goc"] = v
                    moi.append(it)
            else:
                if not prompts:
                    raise ValueError("Chưa có prompt nào")
                anh_dau_dir = (yc.get("anh_dau_dir") or "").strip().strip('"')
                if anh_dau_dir and not Path(anh_dau_dir).is_dir():
                    raise ValueError(f"Không thấy thư mục ảnh mở đầu: {anh_dau_dir}")
                duyet_truoc = loai == "video" and bool(yc.get("duyet_truoc")) and not vao_tv
                # ảnh cần sửa (tạo ảnh): ảnh gốc + bản khoanh vùng đỏ đánh số
                sua = None
                if loai == "anh" and not vao_tv and (yc.get("anh_sua") or "").strip():
                    goc = yc["anh_sua"].strip()
                    if not Path(goc).is_file():
                        raise ValueError("Không thấy ảnh cần sửa — tải lại ảnh")
                    vung = []
                    for v in (yc.get("vung") or [])[:20]:
                        try:
                            vung.append({"so": int(v["so"]), **{k: min(1.0, max(0.0, float(v[k]))) for k in ("x", "y", "w", "h")}})
                        except (KeyError, TypeError, ValueError):
                            continue
                    dd = (yc.get("anh_danh_dau") or "").strip()
                    sua = {"goc": goc, "danh_dau": dd if vung and dd and Path(dd).is_file() else "", "vung": vung}
                for i, p in enumerate(prompts):
                    khung = sb.get(i + 1, "") if yc.get("dung_storyboard") else ""
                    if not khung and anh_dau_dir:
                        khung = self._tim_khung(Path(anh_dau_dir), i + 1)
                    vt = None
                    if vao_tv:
                        vt = {"nhom": vao_tv["nhom"], "ten": vao_tv.get("ten") or "", "so": i + 1 if vao_tv["nhom"] == "storyboard" else None}
                        it = self._tao_muc(du_an, "anh", p, so0 + i + 1, ts, nv if vt["nhom"] == "storyboard" else
                                           [x for x in nv if f"@{x['ten']}" in p.lower()], vao_tv=vt)
                    elif duyet_truoc:
                        it = self._tao_muc(du_an, "anh", p, so0 + i + 1, ts, nv, khung_vao_anh=khung)
                        it["cho_video"] = {"prompt": p, "tham_so": ts, "nv": nv}
                    elif sua:
                        it = self._tao_muc(du_an, "anh", p, so0 + i + 1, ts, nv, sua=sua)
                        it["anh_sua"] = sua["goc"]
                    else:
                        it = self._tao_muc(du_an, loai, p, so0 + i + 1, ts, nv, khung=khung if loai == "video" else "",
                                           khung_vao_anh=khung if loai == "anh" else "")
                    if vt:
                        it["vao_tv"] = vt
                    moi.append(it)
            nhom = str(yc.get("nhom") or "")
            for it in moi:
                it["nhom"] = nhom
            self.hang.extend(moi)
            self._ghi()
        ten_loai = {"anh": "ảnh", "video": "video", "sua_video": "sửa video", "link": "tải từ link"}[loai]
        self.log(f"+ Thêm {len(moi)} mục {ten_loai}{' (vào thư viện)' if vao_tv else ''} vào dự án '{du_an}'")
        kq = {"ok": True, "so": len(moi), "du_an": du_an, "ids": [x["id"] for x in moi]}
        for it in moi:
            if it.get("truc_tiep"):
                threading.Thread(target=self._tai_truc_tiep, args=(it,), daemon=True).start()
        if yc.get("nhom"):  # việc của nhóm bên ngoài: máy chạy của nhóm tự nhận, không chạy trên máy này
            m = self.may_tt.get(yc["nhom"])
            if not m or time.time() - m["luc"] > 60:
                kq["canh_bao"] = "Máy chạy của nhóm chưa kết nối — mục sẽ chờ tới khi máy chạy bật"
        elif yc.get("tu_chay", True) and any(not x.get("truc_tiep") for x in moi):
            try:
                self.chay()
            except Exception as e:
                kq["canh_bao"] = str(e)
        return kq

    def _tai_truc_tiep(self, it: dict) -> None:
        """Link tệp trực tiếp (không phải muse.ai): tải bằng máy, không cần tài khoản."""
        import urllib.request
        with self.khoa:
            it.update(trang_thai="dang", ten_tk="tải trực tiếp", bat_dau=time.time(), pt=None)
        t0 = time.time()
        try:
            yc = urllib.request.Request(it["url"], headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(yc, timeout=120) as r:
                kieu = r.headers.get("Content-Type", "")
                du_lieu = r.read()
            duoi = Path(it["url"].split("?")[0]).suffix.lower()
            if duoi not in (".mp4", ".webm", ".mov", *DUOI_ANH):
                duoi = ".mp4" if "video" in kieu else ".png" if "png" in kieu else ".jpg" if "image" in kieu else ""
            if not duoi or "text/html" in kieu:
                raise RuntimeError("link không phải tệp ảnh/video (trang web?)")
            dich = kho.OUTPUT / it["du_an"] / f"link-{it['so']:03d}{duoi}"
            dich.parent.mkdir(parents=True, exist_ok=True)
            dich.write_bytes(du_lieu)
            with self.khoa:
                it.update(trang_thai="xong", tep=str(dich), ds_tep=[str(dich)], giay_chay=round(time.time() - t0), xong_luc=time.time(),
                          ghi_chu="", pt=100)
            self.log(f"↓ link #{it['so']} → {dich.name}")
        except Exception as e:
            with self.khoa:
                it.update(trang_thai="loi", ghi_chu=str(e).splitlines()[0][:200], giay_chay=round(time.time() - t0))
            self.log(f"✗ link #{it['so']}: {str(e)[:160]}")
        finally:
            self._ghi()

    @staticmethod
    def _tim_khung(thu_muc: Path, so: int) -> str:
        for f in sorted(thu_muc.glob("*")):
            if f.suffix.lower() in DUOI_ANH and re.search(rf"(?<!\d)0*{so}(?!\d)", f.stem):
                return str(f)
        return ""

    def _muc_rong(self, du_an: str, loai: str, prompt: str, so: int, ts: dict) -> dict:
        return {"id": uuid.uuid4().hex[:10], "du_an": du_an, "so": so, "loai": loai, "prompt": prompt, "tin": "",
                "kem": [], "co_khung": False, "ty_le": ts["ty_le"], "giay": ts["giay"],
                "phong_cach": ts.get("phong_cach") or "", "may_quay": ts.get("may_quay") or "", "giong": ts.get("giong") or "",
                "loai_tru": ts.get("loai_tru") or [],
                "trang_thai": "cho", "tk": "", "ten_tk": "", "lan_thu": 0, "lam_lai": 0, "da_thu": [], "ghi_chu": "", "pt": None,
                "tep": "", "giay_chay": 0, "tao_luc": time.time(), "bat_dau": None, "xong_luc": None, "duyet": None}

    def _tao_muc(self, du_an: str, loai: str, prompt: str, so: int, ts: dict, nv: list[dict], khung: str = "",
                 khung_vao_anh: str = "", vao_tv: dict | None = None, sua: dict | None = None) -> dict:
        """Dựng câu lệnh thật gửi Muse + danh sách ảnh đính kèm cho một mục.
        nv: ảnh thư viện [{ten, duong}] (nhân vật + đạo cụ). khung: ảnh mở đầu (video) hoặc video gốc (sua_video)."""
        cd = kho.cai_dat()
        nv = [x if isinstance(x, dict) else {"ten": kho.chuan_the(Path(x).stem), "duong": x} for x in nv]
        thap = prompt.lower()
        # ảnh gửi kèm: thẻ @ten / @imageN (luôn), Người mẫu (tất cả), Giữ nguyên nhân vật (tên được nhắc trong prompt)
        chon: list[dict] = []
        for m in re.finditer(r"@([\w]+)", prompt, re.U):
            t = m.group(1).lower()
            x = next((y for y in nv if y["ten"] == t), None)
            if x is None and re.fullmatch(r"image\d+", t):
                n = int(t[5:])
                x = nv[n - 1] if 0 < n <= len(nv) else None
            if x and x not in chon:
                chon.append(x)
        if ts.get("che_do") == "nguoi_mau":
            chon += [x for x in nv if x not in chon and x.get("nhom") != "boi_canh"]
        elif ts.get("giu_nhan_vat"):
            for x in nv:
                if x not in chon and re.search(rf"(?<!\w){re.escape(x['ten'].replace('_', ' '))}(?!\w)", thap.replace("_", " ")):
                    chon.append(x)
        dau = [khung or khung_vao_anh] if (khung or khung_vao_anh) else []
        if sua:
            dau = [sua["goc"]] + ([sua["danh_dau"]] if sua["danh_dau"] else [])
        # bối cảnh: mỗi cảnh tối đa 1; bỏ khi đã có storyboard / ảnh mở đầu (ảnh đó đã giữ nền)
        bc = [x for x in chon if x.get("nhom") == "boi_canh"]
        chon = [x for x in chon if x.get("nhom") != "boi_canh"]
        if bc and not (dau and loai != "sua_video"):
            chon = chon[: 3 - len(dau)] + bc[:1] if len(chon) + len(dau) >= 4 else chon + bc[:1]
        kem_nv = chon[: 4 - len(dau)]
        kem = dau + [x["duong"] for x in kem_nv]
        vi_tri = {x["ten"]: kem.index(x["duong"]) + 1 for x in kem_nv}

        def doi(m):
            t = m.group(1).lower()
            x = next((y for y in nv if y["ten"] == t), None)
            if x is None and re.fullmatch(r"image\d+", t):
                n = int(t[5:])
                x = nv[n - 1] if 0 < n <= len(nv) else None
            if x is None:
                return m.group(0)
            return f"{x['ten'].replace('_', ' ')} (ảnh {vi_tri[x['ten']]})" if x["ten"] in vi_tri else x["ten"].replace("_", " ")
        chu = re.sub(r"@([\w]+)", doi, prompt, flags=re.U).strip()
        if vao_tv:
            mau = cd[{"nhan_vat": "mau_nhan_vat", "dao_cu": "mau_dao_cu", "boi_canh": "mau_boi_canh",
                      "storyboard": "mau_storyboard"}[vao_tv["nhom"]]]
        elif sua:
            mau = ("Sửa ảnh đính kèm (ảnh 1 là ảnh gốc). Giữ nguyên khung hình, bố cục, góc máy, nhân vật, bối cảnh, "
                   "ánh sáng và phong cách của ảnh gốc; chỉ thay đổi đúng những gì được yêu cầu sau, không chữ, không logo, "
                   "không watermark: {prompt}")
        elif loai == "anh":
            mau = cd["mau_anh"]
        elif loai == "sua_video":
            mau = cd["mau_sua_video"]
        else:
            mau = cd["mau_video_co_anh"] if khung else cd["mau_video_khong_anh"]
        bien = {"prompt": chu, "giay": f"{ts['giay']:g}", "ty_le": ts["ty_le"], "so": str(so)}
        tin = re.sub(r"\{(\w+)\}", lambda m: bien.get(m.group(1), m.group(0)), mau)
        dong = []
        if sua and sua["danh_dau"]:
            def _pt(a, b):
                return f"{round(a * 100)}%–{round(min(1, a + b) * 100)}%"
            ds_vung = "; ".join(f"vùng {v['so']} nằm khoảng {_pt(v['x'], v['w'])} chiều ngang, {_pt(v['y'], v['h'])} chiều dọc (tính từ góc trên bên trái)"
                                for v in sua["vung"])
            dong.append("Ảnh 2 là bản sao của ảnh gốc, các vùng cần sửa được khoanh bằng nét ĐỎ và đánh số: " + ds_vung + ". "
                        "Khi yêu cầu nhắc 'vùng N' là nói tới vùng khoanh đỏ số N. Chỉ sửa bên trong các vùng được nhắc, "
                        "phần còn lại của ảnh gốc giữ nguyên tuyệt đối. Ảnh kết quả là ảnh gốc đã sửa: KHÔNG có nét khoanh đỏ, "
                        "KHÔNG có con số đánh dấu.")
        if khung_vao_anh and loai == "anh":
            dong.append("Ảnh 1 là storyboard / bản phác: giữ đúng bố cục, góc máy và vị trí nhân vật, vẽ lại hoàn chỉnh theo phong cách yêu cầu.")
        vai = [f"ảnh {vi_tri[x['ten']]} là {'nhân vật' if x.get('nhom') != 'dao_cu' else 'đạo cụ'} {x['ten'].replace('_', ' ')}"
               for x in kem_nv if x.get("nhom") != "boi_canh"]
        for x in kem_nv:
            if x.get("nhom") == "boi_canh":
                dong.append(f"Ảnh {vi_tri[x['ten']]} là BỐI CẢNH {x['ten'].replace('_', ' ')} của cảnh này: giữ đúng nơi chốn, kiến trúc, "
                            "đồ vật cố định, màu sắc và ánh sáng; đặt nhân vật vào bối cảnh này với góc máy hợp với mô tả, "
                            "không thêm nhân vật có sẵn trong ảnh bối cảnh.")
        if vai:
            dong.append("Ảnh tham chiếu (chỉ để giữ đúng nhận dạng: khuôn mặt, màu sắc, trang phục, hình dạng, tỷ lệ; "
                        "không chép nền hay tư thế): " + ", ".join(vai) + ".")
        if ts.get("che_do") == "nguoi_mau" and vai:
            dong.append("Nhân vật chính của cảnh là nhân vật trong ảnh tham chiếu, giữ đúng khuôn mặt và dáng người.")
        pc, mq, gi = (kho.pc_mo_ta(n, ts.get(n) or "") for n in kho.NHOM_PC)
        if sua and (not pc or ts.get("phong_cach") == kho.PC_THAM_CHIEU["id"]):
            pc = ""
            dong.append("Giữ đúng phong cách vẽ của ảnh gốc; phần thay vào phải hoà hợp với ảnh gốc về chất liệu, màu sắc, ánh sáng và phối cảnh.")
        if pc:
            # đặt lên đầu để Muse ưu tiên; mọi cảnh cùng một câu này nên phong cách đồng nhất
            if loai == "sua_video":
                tin = ("Phong cách bắt buộc của video (giữ nguyên sau khi sửa, không đổi sang phong cách khác): "
                       + pc.rstrip(".") + ".\n" + tin)
            else:
                tin = ("Phong cách bắt buộc, đồng nhất cho mọi cảnh trong dự án: " + pc.rstrip(".") + ".\n" + tin)
        if loai == "video" and mq:
            dong.append("Máy quay: " + mq.rstrip(".") + ".")
        if loai == "video" and gi:
            dong.append("Giọng đọc / âm thanh: " + gi.rstrip(".") + ".")
        lt = ts.get("loai_tru") or []
        if lt:
            dong.append("Ràng buộc bắt buộc (loại trừ lỗi), tuân thủ nghiêm ngặt:\n" + "\n".join("- " + x.rstrip(".;") for x in lt))
        if dong:
            tin = tin + "\n" + "\n".join(dong)
        it = self._muc_rong(du_an, loai, prompt, so, ts)
        it.update(tin=tin, kem=kem, co_khung=bool(khung) and loai == "video")
        return it

    # ---------- thao tác trên mục ----------
    def _cat_tep_cu(self, it: dict) -> None:
        if it.get("tep") and Path(it["tep"]).exists():
            p = Path(it["tep"])
            cu = p.parent / "cu"
            cu.mkdir(exist_ok=True)
            shutil.move(str(p), str(cu / f"{p.stem}-{datetime.now():%m%d-%H%M%S}{p.suffix}"))
        it["tep"] = ""

    @staticmethod
    def _ten_tep(it: dict) -> str:
        tien_to = {"anh": "anh", "video": "video", "sua_video": "sua", "link": "link"}[it["loai"]]
        if it.get("vao_tv"):
            tien_to = {"nhan_vat": "nhan-vat", "dao_cu": "dao-cu", "boi_canh": "boi-canh", "storyboard": "storyboard"}[it["vao_tv"]["nhom"]]
        return f"{tien_to}-{int(it['so']):03d}"

    def ban_cu(self, muc_id: str) -> list[dict]:
        """Các bản cũ của một mục (bị cất vào cu/ mỗi lần bấm Tạo lại), mới nhất trước."""
        it = next((x for x in self.hang if x["id"] == muc_id), None)
        if not it:
            raise ValueError("Không có mục này")
        ten = self._ten_tep(it)
        thu = kho.OUTPUT / it["du_an"] / "cu"
        ds = [p for p in thu.glob(f"{ten}-*") if re.fullmatch(re.escape(ten) + r"-\d{4}-\d{6}", p.stem)] if thu.exists() else []
        ds.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return [{"tep": str(p), "luc": p.stat().st_mtime, "co": p.stat().st_size, "duoi": p.suffix.lstrip(".")} for p in ds]

    def chep_video(self, it: dict, im_lang: bool = False) -> Path | None:
        """Chép một video hoàn thiện ra thư mục người dùng chọn (Cài đặt → Lưu video về). Cảnh làm lại thì thay bản cũ."""
        cd = kho.cai_dat()
        goc = (cd.get("thu_muc_video") or "").strip()
        if not goc or it.get("loai") not in ("video", "sua_video") or it.get("vao_tv") or it.get("trang_thai") != "xong":
            return None
        tep = Path(it.get("tep") or "")
        if not tep.is_file() or tep.suffix.lower() not in (".mp4", ".webm", ".mov"):
            return None
        try:
            dich_dir = Path(goc) / ("/".join(re.sub(r'[<>:"/\\|?*]', "_", p) for p in it["du_an"].split("/")) if cd.get("video_theo_du_an", True) else "")
            dich_dir.mkdir(parents=True, exist_ok=True)
            dich = dich_dir / (self._ten_tep(it) + tep.suffix.lower())
            shutil.copy2(tep, dich)
            if not im_lang:
                self.log(f"⇩ đã lưu video #{it['so']} → {dich}")
            return dich
        except Exception as e:
            self.log(f"⚠ không chép được video #{it['so']} ra thư mục lưu: {str(e).splitlines()[0][:150]}")
            return None

    def chep_tat_ca(self, du_an: str = "") -> int:
        """Chép mọi video đã xong (của dự án, hoặc tất cả) ra thư mục lưu."""
        with self.khoa:
            ds = [dict(x) for x in self.hang if x["trang_thai"] == "xong" and self._thuoc(x, du_an)]
        n = sum(1 for x in ds if self.chep_video(x, im_lang=True))
        self.log(f"⇩ đã chép {n} video hoàn thiện ra thư mục lưu")
        return n

    def khoi_phuc(self, muc_id: str, tep: str) -> None:
        """Đưa một bản cũ trở lại làm kết quả của mục; bản hiện tại (nếu có) cất vào cu/. Mục đang chờ tạo lại thì huỷ tạo lại."""
        with self.khoa:
            it = next((x for x in self.hang if x["id"] == muc_id), None)
            if not it:
                raise ValueError("Không có mục này")
            if it["trang_thai"] == "dang":
                raise RuntimeError("Mục đang được làm — bấm Dừng hoặc chờ xong rồi khôi phục")
            p, ten = Path(tep), self._ten_tep(it)
            thu = kho.OUTPUT / it["du_an"] / "cu"
            if p.parent.resolve() != thu.resolve() or not p.stem.startswith(ten + "-") or not p.is_file():
                raise ValueError("Bản cũ không hợp lệ")
            self._cat_tep_cu(it)
            dich = kho.OUTPUT / it["du_an"] / (ten + p.suffix)
            if dich.exists():
                shutil.move(str(dich), str(thu / f"{dich.stem}-{datetime.now():%m%d-%H%M%S}{dich.suffix}"))
            shutil.move(str(p), str(dich))
            it.update(trang_thai="xong", tep=str(dich), ds_tep=[str(dich)], ghi_chu="đã khôi phục bản cũ", pt=100,
                      xong_luc=time.time(), tk="", ten_tk="")
            self._ghi()
        self.log(f"↺ Khôi phục bản cũ cho #{it['so']} → {dich.name}")
        self.chep_video(it)

    def lam_lai(self, ids: list[str], tk_rieng: str | None = None) -> int:
        """tk_rieng: None = giữ như cũ · "" = tài khoản nào cũng được · id = chỉ tài khoản này làm."""
        if tk_rieng and not kho.lay_tk(tk_rieng):
            raise ValueError("Không có tài khoản này")
        n = 0
        with self.khoa:
            for it in self.hang:
                if it["id"] in ids and it["trang_thai"] != "dang":
                    self._cat_tep_cu(it)
                    if tk_rieng is not None and it["loai"] != "link":
                        it["tk_rieng"] = tk_rieng
                    it.update(trang_thai="cho", lan_thu=0, da_thu=[], ghi_chu="", pt=None, tk="", ten_tk="", giay_chay=0,
                              lam_lai=it.get("lam_lai", 0) + 1, duyet=None, xong_luc=None, tao_luc=time.time())
                    n += 1
            self._ghi()
        if n:
            self.log(f"↻ Làm lại {n} mục" + (f" trên {kho.lay_tk(tk_rieng)['ten']}" if tk_rieng else ""))
            for it in self.hang:
                if it["id"] in ids and it.get("truc_tiep") and it["trang_thai"] == "cho":
                    threading.Thread(target=self._tai_truc_tiep, args=(it,), daemon=True).start()
            if any(x["id"] in ids and not x.get("truc_tiep") for x in self.hang):
                self._thu_chay()
        return n

    def xoa(self, ids: list[str]) -> int:
        with self.khoa:
            truoc = len(self.hang)
            self.hang = [x for x in self.hang if not (x["id"] in ids and x["trang_thai"] != "dang")]
            self._ghi()
            return truoc - len(self.hang)

    def duyet(self, ids: list[str], dat: bool) -> int:
        """Duyệt ảnh xem trước: đạt → tạo mục video dùng ảnh đó làm khung mở đầu; không đạt → vẽ lại ảnh."""
        n, lai = 0, []
        with self.khoa:
            for it in [x for x in self.hang if x["id"] in ids]:
                if it["loai"] != "anh" or it["trang_thai"] != "xong" or not it.get("cho_video"):
                    continue
                if not dat:
                    lai.append(it["id"])
                    continue
                if it.get("duyet") is True:
                    continue
                cv = it["cho_video"]
                v = self._tao_muc(it["du_an"], "video", cv["prompt"], it["so"], cv["tham_so"], cv["nv"], khung=it["tep"])
                v["tu_anh"] = it["id"]
                v["nhom"] = it.get("nhom") or ""
                it.update(duyet=True, video_id=v["id"])
                self.hang.append(v)
                n += 1
            self._ghi()
        if lai:
            self.lam_lai(lai)
        if n:
            self.log(f"✓ Duyệt {n} ảnh → thêm {n} video vào hàng đợi")
            self._thu_chay()
        return n + len(lai)

    def _thu_chay(self) -> None:
        try:
            self.chay()
        except Exception as e:
            self.log(f"⚠ Chưa chạy được: {e}")

    def lam_lai_loi(self, du_an: str = "") -> int:
        ids = [x["id"] for x in self.hang if x["trang_thai"] == "loi" and self._thuoc(x, du_an)]
        if not ids:
            raise RuntimeError("Không có mục lỗi")
        return self.lam_lai(ids)

    # ---------- chạy / dừng ----------
    def chay(self, tu_dong: bool = False) -> dict:
        """Mở thêm luồng cho các tài khoản rảnh (tới số song song) nếu hàng đợi còn mục chờ.
        tu_dong: do luồng giám sát gọi — chỉ lấy tài khoản đã đăng nhập, bỏ qua tài khoản vừa lỗi mà chưa kiểm tra lại."""
        with self.khoa:
            cho = [x for x in self.hang if x["trang_thai"] == "cho" and not x.get("truc_tiep")]
        if not cho:
            return {"ok": True, "mo_them": 0}
        if self.dung.is_set() and not self.dang_chay():
            self.dung.clear()
        if self.dung.is_set():
            raise RuntimeError("Đang dừng các tài khoản, chờ vài giây rồi chạy lại")
        cd = kho.cai_dat()
        song = [k for k, t in self.tho.items() if t.is_alive()]
        loai_can = {x["loai"] for x in cho}
        tks = [t for t in kho.ds_tai_khoan() if t.get("bat") and not t.get("nhom") and t["id"] not in self.tk_ban and t["id"] not in song
               and any(kho.con_luot(t["id"], x["loai"], cd) > 0 and x.get("tk_rieng") in (None, "", t["id"])
                       and (x.get("nhom") or "") == (t.get("nhom") or "") for x in cho)]
        if tu_dong:
            tks = [t for t in tks if t.get("dang_nhap") is True and self.tk_dung_luc.get(t["id"], 0) < (t.get("kiem_luc") or 0)
                   or t.get("dang_nhap") is True and t["id"] not in self.tk_dung_luc]
        rieng = {x.get("tk_rieng") for x in cho if x.get("tk_rieng")}
        tks.sort(key=lambda t: (t["id"] not in rieng, not t.get("uu_tien"), t.get("dang_nhap") is False))
        nhom_tk = {t["id"]: t.get("nhom") or "" for t in kho.ds_tai_khoan()}
        dem_nhom: dict[str, int] = {}
        for k in song:
            dem_nhom[nhom_tk.get(k, "")] = dem_nhom.get(nhom_tk.get(k, ""), 0) + 1
        chon = []
        for t in tks:  # số tài khoản song song tính riêng cho từng nhóm
            n = t.get("nhom") or ""
            if dem_nhom.get(n, 0) < int(cd["so_luong"]):
                chon.append(t); dem_nhom[n] = dem_nhom.get(n, 0) + 1
        tks = chon
        if not song and not tks:
            if tu_dong:
                return {"ok": True, "mo_them": 0}
            raise ValueError("Không có tài khoản nào dùng được: chưa bật, đang bận, hết lượt, hoặc không có tài khoản đúng vai trò "
                             f"({' / '.join(sorted({'video' if l in ('video', 'sua_video') else 'ảnh' if l == 'anh' else 'tải link' for l in loai_can}))})")
        lech_a, lech_b = cd["lech_khoi_dong"]
        for i, t in enumerate(tks):
            tre = 0 if (i == 0 and not song) else random.uniform(lech_a, lech_b) * (i + (1 if song else 0))
            th = threading.Thread(target=self._tho, args=(t, tre), daemon=True, name=f"tk-{t['ten']}")
            self.tho[t["id"]] = th
            self.tk_tt[t["id"]] = {"ten": t["ten"], "trang_thai": "cho", "ghi_chu": "", "so_xong": 0,
                                   "proxy": kho.an_proxy(t.get("proxy", "")) or "mạng máy"}
            self.tk_ban.add(t["id"])
            th.start()
        if tks:
            self.log(f"▶ {'Tự thêm tài khoản vừa sẵn sàng' if tu_dong else 'Chạy hàng đợi'}: {len(cho)} mục chờ · "
                     f"thêm {len(tks)} tài khoản ({', '.join(t['ten'] for t in tks)}) · đang chạy {len(song) + len(tks)}")
        if not (self.giam_sat and self.giam_sat.is_alive()):
            self.giam_sat = threading.Thread(target=self._giam_sat, daemon=True, name="giam-sat")
            self.giam_sat.start()
        return {"ok": True, "mo_them": len(tks)}

    def _giam_sat(self) -> None:
        """Trong lúc hàng đợi chạy: tài khoản nào vừa sẵn sàng (thêm mới, dán lại cookie, kiểm tra lại, bật lên, đổi vai trò)
        và còn mục hợp vai trò thì tự gọi vào, tới đủ số tài khoản song song."""
        time.sleep(5)
        while self.dang_chay() and not self.dung.is_set():
            try:
                self.chay(tu_dong=True)
            except Exception:
                pass
            time.sleep(8)

    def dung_muc(self, muc_id: str, tk_rieng: str | None = None) -> str:
        """Dừng riêng một mục. Đang làm: tài khoản bỏ mục này ở bước kế tiếp (vài giây) rồi làm tiếp mục khác.
        tk_rieng: chuyển mục cho tài khoản này làm lại ("" = ai cũng được, None = chỉ dừng và trả về hàng chờ)."""
        if tk_rieng and not kho.lay_tk(tk_rieng):
            raise ValueError("Không có tài khoản này")
        with self.khoa:
            it = next((x for x in self.hang if x["id"] == muc_id), None)
            if not it:
                raise ValueError("Không có mục này")
            if it["trang_thai"] == "dang":
                self.huy_muc[muc_id] = tk_rieng
                return "dang_dung"
        if tk_rieng is not None:
            self.lam_lai([muc_id], tk_rieng)
        return "xong"

    def dung_lai(self) -> None:
        if self.dang_chay():
            self.dung.set()
            self.log("■ Đã bấm Dừng: các tài khoản dừng sau bước hiện tại, mục đang làm trả về hàng chờ")

    def _dat_tk(self, tk_id: str, **truong) -> None:
        if truong.get("trang_thai") in ("dung", "loi"):
            self.tk_dung_luc[tk_id] = time.time()
        with self.khoa:
            self.tk_tt.setdefault(tk_id, {}).update(truong)

    def _con_tk_khac(self, tk_id: str) -> bool:
        nhom = (kho.lay_tk(tk_id) or {}).get("nhom") or ""
        return any(t.is_alive() and k != tk_id and self.tk_tt.get(k, {}).get("trang_thai") not in ("dung", "loi", "xong")
                   and ((kho.lay_tk(k) or {}).get("nhom") or "") == nhom for k, t in self.tho.items())

    def _lay_muc(self, tk_id: str, cd: dict) -> dict | None:
        """Mục chờ sớm nhất mà tài khoản này còn lượt và chưa thử. Chỉ còn mục nó đã thử lỗi: chờ tài khoản khác nhận;
        không còn tài khoản nào khác thì vẫn nhận."""
        while not self.dung.is_set():
            with self.khoa:
                cho = sorted((x for x in self.hang if x["trang_thai"] == "cho" and not x.get("truc_tiep")), key=lambda x: x["tao_luc"])
                nhom = ((kho.lay_tk(tk_id) or {}).get("nhom") or "")
                cho = [x for x in cho if kho.con_luot(tk_id, x["loai"], cd) > 0 and x.get("tk_rieng") in (None, "", tk_id)
                       and (x.get("nhom") or "") == nhom]
                if not cho:
                    return None
                it = next((x for x in cho if tk_id not in x["da_thu"]), None)
                if it is None and not self._con_tk_khac(tk_id):
                    it = cho[0]
                if it is not None:
                    it.update(trang_thai="dang", tk=tk_id, ten_tk=self.tk_tt[tk_id]["ten"], pt=None, bat_dau=time.time())
                    self._ghi()
                    return it
            time.sleep(3)
        return None

    def _ngu(self, giay: float, tk_id: str, ly_do: str, kieu: str = "ngan") -> None:
        """kieu: ngan (giãn cách giữa hai mục) | dai (nghỉ dài / Muse quá tải) | khoi_dong (chờ lệch giờ khởi động)."""
        self._dat_tk(tk_id, trang_thai="nghi", ghi_chu=ly_do, nghi_den=time.time() + giay, nghi_tong=round(giay), nghi_kieu=kieu)
        han = time.time() + giay
        while time.time() < han and not self.dung.is_set():
            time.sleep(1)

    def _tho(self, tk: dict, tre: float) -> None:
        tk_id = tk["id"]
        cd = kho.cai_dat()
        nhan = f"[{tk['ten']}]"
        phien = None
        try:
            if tre:
                self._ngu(tre, tk_id, "chờ lệch giờ khởi động", "khoi_dong")
            if self.dung.is_set():
                return
            self._dat_tk(tk_id, trang_thai="khoi_dong", ghi_chu="mở trình duyệt")
            tk = kho.lay_tk(tk_id) or tk
            phien = muse.PhienMuse(tk, cd, lambda s: self.log(f"{nhan} {s}"), self.dung)
            self.phien_mo[tk_id] = phien
            phien.mo()
            try:
                ok = phien.kiem_dang_nhap(kho.thu_muc_tk(tk_id) / "dang-nhap.png")
            except muse.DungTaiKhoan as e:  # Muse từ chối phiên (proxy / IP bị chặn)
                self._dat_tk(tk_id, trang_thai="loi", ghi_chu=str(e)[:200])
                self.log(f"{nhan} ✗ {e}")
                return
            kho.cap_nhat_tk(tk_id, dang_nhap=ok, kiem_luc=time.time())
            if not ok:
                self._dat_tk(tk_id, trang_thai="loi", ghi_chu="chưa đăng nhập: cookie sai hoặc hết hạn")
                self.log(f"{nhan} ✗ chưa đăng nhập Muse — dán cookie mới hoặc Mở trình duyệt để đăng nhập")
                return
            self.log(f"{nhan} đã đăng nhập, bắt đầu nhận việc")
            so_da_tao = 0
            while not self.dung.is_set():
                it = self._lay_muc(tk_id, cd)
                if it is None:
                    break
                loai = it["loai"]
                ten_l = {"anh": "ảnh", "video": "video", "sua_video": "sửa video", "link": "tải link"}[loai]
                self._dat_tk(tk_id, trang_thai="dang_chay", ghi_chu=f"{ten_l} #{it['so']} · {it['du_an']}")
                self.log(f"{nhan} → {loai} #{it['so']} ({it['du_an']}, {len(it['kem'])} ảnh kèm)")
                t0 = time.time()

                def tien_do(pt, ghi_chu=None, it=it):
                    with self.khoa:
                        if pt is not None:
                            it["pt"] = pt
                        if ghi_chu:
                            it["ghi_chu"] = ghi_chu
                            self.log(f"{nhan} #{it['so']}: {ghi_chu}")
                tin = it["tin"]
                if it["lan_thu"] or it.get("lam_lai"):
                    tin = "LÀM MỚI: hãy tạo bản MỚI hoàn toàn, không gửi lại tệp đã tạo trước đó. " + tin
                tien_to = {"anh": "anh", "video": "video", "sua_video": "sua", "link": "link"}[loai]
                if it.get("vao_tv"):
                    tien_to = {"nhan_vat": "nhan-vat", "dao_cu": "dao-cu", "boi_canh": "boi-canh", "storyboard": "storyboard"}[it["vao_tv"]["nhom"]]
                dich = kho.OUTPUT / it["du_an"] / f"{tien_to}-{it['so']:03d}"
                phien.dung = _DungMuc(self.dung, self.huy_muc, it["id"])  # Dừng chung, hoặc chỉ dừng riêng mục này
                co_sep = any(t.get("vai_tro") == "sep" and t.get("bat") and (t.get("nhom") or "") == (it.get("nhom") or "")
                             for t in kho.ds_tai_khoan())
                phien.hoi_sep = (lambda tin_goc, tra_loi, l, _it=it: self._hoi_sep(nhan, _it, tin_goc, tra_loi, l)) if co_sep else None
                try:
                    if loai == "link":
                        ds_tep = phien.lay_link(it["url"], it.get("tat_ca"), dich)
                        tep = ds_tep[-1] if not it.get("tat_ca") else ds_tep[0]
                    else:
                        kem = [p for p in it["kem"] if Path(p).is_file()]
                        tep = phien.tao("video" if loai in ("video", "sua_video") else "anh", tin, kem, dich, it["giay"], tien_do)
                        ds_tep = [tep]
                    kho.cong_luot(tk_id, loai)
                    if it.get("vao_tv"):
                        vt = it["vao_tv"]
                        m = kho.tv_them(it["du_an"], vt["nhom"], str(tep), vt.get("ten") or "", vt.get("so"))
                        self.log(f"{nhan} + thư viện '{it['du_an']}': @{m['ten']}")
                    with self.khoa:
                        it.update(trang_thai="xong", tep=str(tep), ds_tep=[str(x) for x in ds_tep], giay_chay=round(time.time() - t0),
                                  ghi_chu="" if len(ds_tep) < 2 else f"tải {len(ds_tep)} tệp", pt=100, xong_luc=time.time())
                        self.tk_tt[tk_id]["so_xong"] = self.tk_tt[tk_id].get("so_xong", 0) + 1
                        self._ghi()
                    self.log(f"{nhan} ✓ {loai} #{it['so']} xong · {time.time() - t0:.0f}s → {tep.name}")
                    self.chep_video(it)
                    so_da_tao += 1
                except muse.DaDung:
                    phien.dung = self.dung
                    if it["id"] in self.huy_muc and not self.dung.is_set():  # chỉ dừng mục này: tài khoản làm tiếp mục khác
                        tkr = self.huy_muc.pop(it["id"])
                        with self.khoa:
                            it.update(trang_thai="cho", tk="", ten_tk="", pt=None, lan_thu=0, da_thu=[tk_id] if tkr is None else [],
                                      ghi_chu=f"đã dừng trên {tk['ten']}" + (f" → chuyển sang {kho.lay_tk(tkr)['ten']}" if tkr else ""),
                                      **({"tk_rieng": tkr} if tkr is not None else {}))
                            self._ghi()
                        self.log(f"{nhan} ■ đã dừng #{it['so']}" + (f" → chuyển sang {kho.lay_tk(tkr)['ten']}" if tkr else ""))
                        threading.Thread(target=self._thu_chay, daemon=True).start()
                        continue
                    with self.khoa:
                        it.update(trang_thai="cho", tk="", ten_tk="", ghi_chu="đã dừng", pt=None)
                    break
                except muse.ChanVideo as e:
                    phien.chup(kho.OUTPUT / it["du_an"] / "chup" / f"{dich.name}-chan-video-{tk['ten']}.png")
                    # Không khoá tài khoản (người dùng tự quyết): chỉ mục này được chuyển cho tài khoản khác, hết đường thì báo lỗi.
                    with self.khoa:
                        it["da_thu"].append(tk_id)
                        if it.get("tk_rieng") == tk_id or not self._con_tk_khac(tk_id):
                            it.update(trang_thai="loi", tk="", ten_tk="", pt=None,
                                      ghi_chu=f"{tk['ten']}: Muse báo không tạo được video — bấm Tạo lại để thử lại")
                        else:
                            it.update(trang_thai="cho", tk="", ten_tk="", pt=None, ghi_chu=f"{tk['ten']}: Muse báo không tạo được video → thử tài khoản khác")
                        self._ghi()
                    self.log(f"{nhan} ⚠ {e}. Mục #{it['so']} " + ("báo lỗi (tài khoản vẫn chạy tiếp)." if it["trang_thai"] == "loi" else "chuyển cho tài khoản khác; tài khoản này vẫn chạy tiếp."))
                    continue
                except muse.DungTaiKhoan as e:
                    phien.chup(kho.OUTPUT / it["du_an"] / "chup" / f"{dich.name}-dung-{tk['ten']}.png")
                    with self.khoa:
                        it.update(trang_thai="cho", tk="", ten_tk="", ghi_chu=f"{tk['ten']}: {e}", pt=None)
                        it["da_thu"].append(tk_id)
                        self._ghi()
                    self._dat_tk(tk_id, trang_thai="dung", ghi_chu=str(e))
                    if "hết lượt" in str(e):
                        kho.danh_dau_het_luot(tk_id, loai)
                        kho.cong_luot(tk_id, loai)
                    elif "đăng nhập" in str(e):
                        kho.cap_nhat_tk(tk_id, dang_nhap=False, kiem_luc=time.time())
                    self.log(f"{nhan} ■ dừng tài khoản: {e}. Mục #{it['so']} trả về hàng đợi.")
                    if "hết lượt" in str(e) and not cd.get("tu_chuyen", True):
                        self.log("■ Tắt 'tự chuyển tài khoản khi hết lượt' → dừng cả hàng đợi")
                        self.dung.set()
                    return
                except Exception as e:
                    phien.chup(kho.OUTPUT / it["du_an"] / "chup" / f"{dich.name}-loi-{tk['ten']}.png")
                    loi = str(e).splitlines()[0][:200]
                    with self.khoa:
                        it["lan_thu"] += 0 if "tự đăng nhập lại" in str(e) else 1  # bị đăng xuất rồi tự vào lại: không tính lần thử
                        it["da_thu"].append(tk_id)
                        het = it["lan_thu"] >= (int(cd["so_lan_thu"]) if loai != "link" or it.get("tk_rieng")
                                                else max(int(cd["so_lan_thu"]), sum(1 for t in kho.ds_tai_khoan() if t.get("bat"))))
                        het = het or "cần bạn quyết định" in str(e)  # Sếp chuyển cho người: không thử lại vô ích
                        it.update(trang_thai="loi" if het else "cho", tk=tk_id if het else "", ghi_chu=loi,
                                  giay_chay=round(time.time() - t0), pt=None)
                        self._ghi()
                    self.log(f"{nhan} ✗ #{it['so']}: {loi}" + ("" if het else " → thử lại sau"))
                    if "quá tải" in loi or "hết giờ" in loi:
                        self._ngu(random.uniform(120, 240), tk_id, "Muse chậm/quá tải", "dai")
                        continue
                if self.dung.is_set():
                    break
                with self.khoa:
                    con = any(x["trang_thai"] == "cho" for x in self.hang)
                if not con:
                    break
                cd = kho.cai_dat()  # đọc lại: đổi nhịp chạy trong Cài đặt có hiệu lực ngay ở cảnh kế tiếp
                if cd["nghi_sau"] and so_da_tao and so_da_tao % int(cd["nghi_sau"]) == 0:
                    self._ngu(random.uniform(*cd["nghi"]), tk_id, f"sau {so_da_tao} mục", "dai")
                else:
                    self._ngu(random.uniform(*cd["gian_cach"]), tk_id, "giãn cách giữa hai mục", "ngan")
            het_viec = not self.dung.is_set()
            self._dat_tk(tk_id, trang_thai="xong", ghi_chu="hết việc" if het_viec else "đã dừng")
        except Exception as e:
            loi = str(e).splitlines()[0][:200]
            if "net::ERR" in loi and tk.get("proxy"):
                loi = f"không vào được Muse qua proxy ({loi.split('net::')[1].split()[0]}) — kiểm tra lại proxy"
            self._dat_tk(tk_id, trang_thai="loi", ghi_chu=loi)
            self.log(f"{nhan} ✗ lỗi tài khoản: {loi}")
        finally:
            if phien:
                phien.dong()
            self.phien_mo.pop(tk_id, None)
            self.tk_ban.discard(tk_id)
            with self.khoa:
                for x in self.hang:
                    if x["trang_thai"] == "dang" and x["tk"] == tk_id:
                        x.update(trang_thai="cho", tk="", ten_tk="", pt=None)
                self._ghi()
                con_ai = any(t.is_alive() for k, t in self.tho.items() if k != tk_id)
            if not con_ai:
                self._dong_sep()
                dem = {k: sum(1 for x in self.hang if x["trang_thai"] == k) for k in ("xong", "loi", "cho")}
                self.log(f"■ Hàng đợi dừng: {dem['xong']} xong, {dem['loi']} lỗi, {dem['cho']} còn chờ"
                         + (" (không còn tài khoản dùng được)" if dem["cho"] and not self.dung.is_set() else ""))

    # ---------- máy chạy của nhóm (chạy trên máy bên ngoài, nhận việc qua mạng) ----------
    may_tt: dict = {}  # nhóm -> {luc, ip, phien_ban, tk: {tk_id: {trang_thai, ghi_chu}}}

    def may_nhip(self, nhom: str, ip: str, phien_ban: str, tk: dict) -> None:
        with self.khoa:
            self.may_tt[nhom] = {"luc": time.time(), "ip": ip, "phien_ban": phien_ban, "tk": tk or {}}
            # mục đang làm mà máy chạy đã bỏ (mất kết nối / tắt máy) quá 6 phút → trả về hàng chờ
            for x in self.hang:
                if x["trang_thai"] == "dang" and (x.get("nhom") or "") == nhom and time.time() - x.get("nhip", x.get("bat_dau") or 0) > 360:
                    x.update(trang_thai="cho", tk="", ten_tk="", pt=None, ghi_chu="máy chạy mất kết nối → làm lại")
            self._ghi()

    def may_nhan(self, nhom: str, tk_id: str) -> dict | None:
        tk = kho.lay_tk(tk_id)
        if not tk or (tk.get("nhom") or "") != nhom or not tk.get("bat"):
            return None
        cd = kho.cai_dat()
        with self.khoa:
            cho = sorted((x for x in self.hang if x["trang_thai"] == "cho" and (x.get("nhom") or "") == nhom
                          and x.get("tk_rieng") in (None, "", tk_id) and kho.con_luot(tk_id, x["loai"], cd) > 0
                          and not (x["loai"] in ("video", "sua_video") and kho.chan_video_hom_nay(tk))),
                         key=lambda x: x["tao_luc"])
            if not cho:
                return None
            it = next((x for x in cho if tk_id not in x["da_thu"]), cho[0])
            it.update(trang_thai="dang", tk=tk_id, ten_tk=tk["ten"], pt=None, bat_dau=time.time(), nhip=time.time())
            self._ghi()
            tin = it["tin"]
            if it["lan_thu"] or it.get("lam_lai"):
                tin = "LÀM MỚI: hãy tạo bản MỚI hoàn toàn, không gửi lại tệp đã tạo trước đó. " + tin
            self.log(f"[{tk['ten']}] → {it['loai']} #{it['so']} ({it['du_an']}, {len(it['kem'])} tệp kèm) · máy chạy của nhóm")
            return {"id": it["id"], "so": it["so"], "loai": it["loai"], "tin": tin, "giay": it["giay"],
                    "url": it.get("url", ""), "tat_ca": bool(it.get("tat_ca")),
                    "kem": [Path(p).suffix.lower() or ".png" for p in it["kem"] if Path(p).is_file()]}

    def _muc_may(self, nhom: str, it_id: str, tk_id: str) -> dict:
        it = self.tim(it_id)
        if not it or (it.get("nhom") or "") != nhom or it.get("tk") != tk_id or it["trang_thai"] != "dang":
            raise ValueError("Mục không còn giao cho tài khoản này")
        return it

    def may_tien_do(self, nhom: str, it_id: str, tk_id: str, pt, ghi_chu: str = "") -> bool:
        """→ True nếu người dùng đã bấm dừng mục này."""
        with self.khoa:
            it = self._muc_may(nhom, it_id, tk_id)
            it["nhip"] = time.time()
            if pt is not None:
                it["pt"] = pt
            if ghi_chu:
                it["ghi_chu"] = ghi_chu
            return it_id in self.huy_muc

    def may_xong(self, nhom: str, it_id: str, tk_id: str, du_lieu: bytes, duoi: str, i: int = 0, n: int = 1) -> None:
        """Nhận tệp kết quả từ máy chạy. Tải link có thể nhiều tệp: gửi lần lượt i = 0..n-1, tệp cuối mới đánh dấu xong."""
        duoi = duoi if re.fullmatch(r"\.(png|jpe?g|webp|gif|mp4|webm|mov|mp3|m4a)", duoi or "") else ".png"
        with self.khoa:
            it = self._muc_may(nhom, it_id, tk_id)
        loai = it["loai"]
        tien_to = {"anh": "anh", "video": "video", "sua_video": "sua", "link": "link"}[loai]
        if it.get("vao_tv"):
            tien_to = {"nhan_vat": "nhan-vat", "dao_cu": "dao-cu", "boi_canh": "boi-canh", "storyboard": "storyboard"}[it["vao_tv"]["nhom"]]
        tep = kho.OUTPUT / it["du_an"] / f"{tien_to}-{it['so']:03d}{f'-{i + 1}' if n > 1 else ''}{duoi}"
        tep.parent.mkdir(parents=True, exist_ok=True)
        if tep.exists():
            cu = tep.parent / "cu"
            cu.mkdir(exist_ok=True)
            shutil.move(str(tep), str(cu / f"{tep.stem}-{datetime.now():%m%d-%H%M%S}{tep.suffix}"))
        tep.write_bytes(du_lieu)
        with self.khoa:
            it["nhip"] = time.time()
            it.setdefault("_tep_may", [])
            if i == 0:
                it["_tep_may"] = []
            it["_tep_may"].append(str(tep))
        if i < n - 1:
            return
        kho.cong_luot(tk_id, loai)
        if it.get("vao_tv"):
            vt = it["vao_tv"]
            kho.tv_them(it["du_an"], vt["nhom"], str(tep), vt.get("ten") or "", vt.get("so"))
        with self.khoa:
            ds_tep = it.pop("_tep_may", [str(tep)])
            it.update(trang_thai="xong", tep=ds_tep[0] if loai == "link" and it.get("tat_ca") else ds_tep[-1], ds_tep=ds_tep,
                      giay_chay=round(time.time() - (it.get("bat_dau") or time.time())),
                      ghi_chu="" if len(ds_tep) < 2 else f"tải {len(ds_tep)} tệp", pt=100, xong_luc=time.time())
            self._ghi()
        self.log(f"[{it.get('ten_tk')}] ✓ {loai} #{it['so']} xong → {tep.name} · máy chạy của nhóm")

    def may_loi(self, nhom: str, it_id: str, tk_id: str, kieu: str, loi: str) -> None:
        """kieu: da_dung (người dùng dừng) | dung_tk (hết lượt / mất đăng nhập — tài khoản nghỉ) | loi (lỗi thường)."""
        loi = (loi or "").splitlines()[0][:200] if loi else ""
        tk = kho.lay_tk(tk_id) or {}
        with self.khoa:
            it = self._muc_may(nhom, it_id, tk_id)
            if kieu == "da_dung":
                self.huy_muc.pop(it_id, None)
                it.update(trang_thai="cho", tk="", ten_tk="", pt=None, ghi_chu=f"đã dừng trên {tk.get('ten')}", da_thu=[tk_id])
            elif kieu == "dung_tk":
                it.update(trang_thai="cho", tk="", ten_tk="", pt=None, ghi_chu=f"{tk.get('ten')}: {loi}")
                it["da_thu"].append(tk_id)
            elif kieu == "chan_video":  # Muse không cho tài khoản này tạo video ở khu vực hiện tại: chuyển tài khoản khác
                it["da_thu"].append(tk_id)
                khac = any(t.get("bat") and t["id"] != tk_id and t["id"] not in it["da_thu"] and (t.get("nhom") or "") == nhom
                           for t in kho.ds_tai_khoan())
                if it.get("tk_rieng") == tk_id or not khac:
                    it.update(trang_thai="loi", tk="", ten_tk="", pt=None, ghi_chu=f"{tk.get('ten')}: Muse báo không tạo được video — bấm Tạo lại để thử lại")
                else:
                    it.update(trang_thai="cho", tk="", ten_tk="", pt=None, ghi_chu=f"{tk.get('ten')}: Muse báo không tạo được video → thử tài khoản khác")
            else:
                it["lan_thu"] += 1
                it["da_thu"].append(tk_id)
                het = it["lan_thu"] >= int(kho.cai_dat()["so_lan_thu"])
                it.update(trang_thai="loi" if het else "cho", tk=tk_id if het else "", pt=None, ghi_chu=loi)
            self._ghi()
        if kieu == "dung_tk" and "hết lượt" in loi:
            kho.danh_dau_het_luot(tk_id, "video" if it["loai"] in ("video", "sua_video") else "anh")
        if kieu == "dung_tk" and "đăng nhập" in loi:
            kho.cap_nhat_tk(tk_id, dang_nhap=False, kiem_luc=time.time())
        self.log(f"[{tk.get('ten')}] {'■' if kieu != 'loi' else '✗'} #{it['so']}: {loi or 'đã dừng'} · máy chạy của nhóm")

    # ---------- kiểm tra một tài khoản ----------
    def kiem_tra(self, tk_id: str, chi_ip: bool = False) -> None:
        if (kho.lay_tk(tk_id) or {}).get("nhom"):  # tài khoản của nhóm: máy chạy của nhóm tự kiểm tra
            kho.cap_nhat_tk(tk_id, yeu_cau_kiem=time.time())
            return
        if tk_id in self.tk_ban:
            raise RuntimeError("Tài khoản đang chạy, không kiểm tra được lúc này")
        tk = kho.lay_tk(tk_id)
        if not tk:
            raise ValueError("Không có tài khoản này")
        self.kiem[tk_id] = {"dang": True, "luc": time.time()}
        threading.Thread(target=self._kiem, args=(tk, chi_ip), daemon=True).start()

    _TEN_THU = {"ok": "✓ tạo được video", "het_luot": "✗ hết lượt video", "khu_vuc": "✗ Muse chặn video ở khu vực này",
                "dang_xuat": "✗ mất đăng nhập", "captcha": "✗ Muse đòi xác minh", "khong_ro": "? Muse trả lời mà không tạo",
                "loi": "✗ lỗi khi thử"}

    def thu_video(self, ids: list[str]) -> list[str]:
        """Thử nhanh khả năng tạo video của nhiều tài khoản cùng lúc (mỗi tài khoản 1 trình duyệt ẩn)."""
        chay = []
        for tk_id in ids:
            tk = kho.lay_tk(tk_id)
            if not tk or tk_id in self.tk_ban or tk.get("vai_tro") in ("anh", "sep"):
                continue
            self.tk_ban.add(tk_id)
            self.kiem[tk_id] = {"dang": True, "luc": time.time(), "thu_video": True}
            threading.Thread(target=self._thu_video, args=(tk,), daemon=True).start()
            chay.append(tk["ten"])
        if chay:
            self.log(f"🎬 Thử tạo video: {', '.join(chay)}")
        return chay

    def _thu_video(self, tk: dict) -> None:
        tk_id, kq, chi = tk["id"], "loi", ""
        phien = muse.PhienMuse(tk, kho.cai_dat(), lambda s: self.log(f"[{tk['ten']}] {s}"))
        self.phien_mo[tk_id] = phien
        try:
            phien.mo(cua_so="an")
            if not phien.kiem_dang_nhap():
                kq, chi = "dang_xuat", "chưa đăng nhập Muse"
            else:
                kq, chi = phien.thu_video()
        except Exception as e:
            chi = str(e).splitlines()[0][:200]
        finally:
            try:
                phien.dong()
            except Exception:
                pass
            self.phien_mo.pop(tk_id, None)
            chi = re.sub(r"(\s*(Message Muse|Message|Show in library|Copy|Retry|Share))+\s*$", "", chi).strip()
            truong = {"thu_video": {"kq": kq, "chi": chi, "luc": time.time()}}
            if kq == "het_luot":
                truong["het_luot_ngay"] = f"{kho._hom_nay()}:video"
            elif kq == "ok":
                truong.update(het_luot_ngay="", chan_video="")
            kho.cap_nhat_tk(tk_id, **truong)
            self.kiem[tk_id] = {"dang": False, "luc": time.time()}
            self.tk_ban.discard(tk_id)
            self.log(f"[{tk['ten']}] 🎬 {self._TEN_THU.get(kq, kq)}" + (f" — {chi}" if chi else ""))

    def _kiem(self, tk: dict, chi_ip: bool = False) -> None:
        tk_id, kq = tk["id"], {"dang": False, "luc": time.time()}
        self.tk_ban.add(tk_id)
        try:
            try:
                ip = muse.kiem_ip(tk.get("proxy", ""), tk.get("trinh_duyet") or kho.cai_dat().get("trinh_duyet", "tu_dong"))
                kq.update(ip)
                kho.cap_nhat_tk(tk_id, ip=ip.get("ip"), quoc_gia=ip.get("quoc_gia"), loi_mang=None, ip_luc=time.time(),
                                **({"mui_gio": ip.get("mui_gio")} if tk.get("proxy") else {}))
                if tk.get("proxy"):
                    tk["mui_gio"] = ip.get("mui_gio")
                if chi_ip:
                    self.log(f"[{tk['ten']}] IP {ip.get('ip')} · {ip.get('quoc_gia')} · {ip.get('thanh_pho')}")
                    return
            except Exception as e:
                kq["loi_ip"] = f"{'proxy' if tk.get('proxy') else 'mạng'} không kết nối được: {str(e).splitlines()[0][:120]}"
                kho.cap_nhat_tk(tk_id, loi_mang=kq["loi_ip"], ip=None, quoc_gia=None)
                self.kiem[tk_id] = kq
                self.log(f"[{tk['ten']}] kiểm tra: {kq['loi_ip']}")
                return
            phien = muse.PhienMuse(tk, kho.cai_dat(), lambda s: self.log(f"[{tk['ten']}] {s}"))
            self.phien_mo[tk_id] = phien
            try:
                phien.mo(cua_so="an")
                kq["dang_nhap"] = phien.kiem_dang_nhap(kho.thu_muc_tk(tk_id) / "kiem-tra.png")
            finally:
                phien.dong()
                self.phien_mo.pop(tk_id, None)
            kho.cap_nhat_tk(tk_id, dang_nhap=kq["dang_nhap"], kiem_luc=time.time())
            self.log(f"[{tk['ten']}] kiểm tra: IP {kq.get('ip')} ({kq.get('quoc_gia')}) · "
                     + ("ĐÃ đăng nhập Muse" if kq["dang_nhap"] else "CHƯA đăng nhập — cookie sai/hết hạn"))
        except Exception as e:
            kq["loi"] = str(e)[:200]
            self.log(f"[{tk['ten']}] kiểm tra lỗi: {str(e)[:200]}")
        finally:
            self.kiem[tk_id] = kq
            self.tk_ban.discard(tk_id)

    # ---------- mở trình duyệt thật cho người dùng (đăng nhập tay / xem) ----------
    def mo_tay(self, tk_id: str, sach: bool = False) -> None:
        """sach=True: đăng nhập thủ công — hồ sơ sạch, không nạp cookie cũ, đi qua proxy của tài khoản."""
        if (kho.lay_tk(tk_id) or {}).get("nhom"):  # tài khoản của nhóm: cửa sổ mở trên máy chạy của nhóm
            kho.cap_nhat_tk(tk_id, yeu_cau_mo={"luc": time.time(), "sach": bool(sach)})
            return
        if tk_id in self.tk_ban:
            raise RuntimeError("Tài khoản đang chạy hoặc đang kiểm tra")
        tk = kho.lay_tk(tk_id)
        if not tk:
            raise ValueError("Không có tài khoản này")
        ev = threading.Event()
        self.cua_so_tay[tk_id] = ev
        self.tk_ban.add(tk_id)

        def chay():
            phien = muse.PhienMuse(tk, kho.cai_dat(), lambda s: self.log(f"[{tk['ten']}] {s}"))
            try:
                phien.mo(cua_so="tay", sach=sach)
                # phiên đang có lúc mở (thường là phiên dùng chung với Chrome); đóng cửa sổ mà phiên đã khác → người dùng
                # vừa đăng nhập ngay trong hồ sơ của app → Meta cấp phiên MỚI chỉ app giữ = phiên riêng
                phien_truoc = {c["value"] for c in phien.ctx.cookies() if c["name"] == "hatch_sess"}
                phien.pg.goto(phien.cd["url"], wait_until="domcontentloaded", timeout=60000)
                if sach:
                    duong = f"qua proxy {tk['proxy'].split(':')[0]}" + (f" ({tk['quoc_gia']})" if tk.get("quoc_gia") else "") if tk.get("proxy") else "qua mạng máy (chưa gán proxy)"
                    self.log(f"[{tk['ten']}] đăng nhập thủ công: đã mở {phien.trinh_duyet['ten']} hồ sơ sạch {duong} — "
                             "đăng nhập Muse xong thì ĐÓNG cửa sổ, app tự lưu phiên mới")
                else:
                    self.log(f"[{tk['ten']}] đã mở {phien.trinh_duyet['ten']} — đăng nhập/xem xong thì ĐÓNG cửa sổ")
                while not ev.is_set():  # chờ người dùng đóng cửa sổ (wait_for_timeout để Playwright còn nhận sự kiện)
                    try:
                        if not phien.ctx.pages:
                            break
                        phien.pg = phien.ctx.pages[0]
                        phien.pg.wait_for_timeout(1000)
                    except Exception:
                        break
                # còn cửa sổ thì đọc trạng thái đăng nhập; đã đóng hết thì mở ẩn lại để kiểm
                try:
                    con_trang = bool(phien.ctx.pages) and not phien.pg.is_closed()
                except Exception:
                    con_trang = False
                ok = None
                if con_trang:
                    try:
                        ok = phien.kiem_dang_nhap()
                    except muse.DungTaiKhoan:
                        raise
                    except Exception:  # cửa sổ vừa bị đóng / Chrome thoát ngang → kiểm lại bằng trình duyệt ẩn
                        ok = None
                if ok is None:
                    try:
                        phien.dong()
                    except Exception:
                        pass
                    phien = muse.PhienMuse(kho.lay_tk(tk_id) or tk, kho.cai_dat(), lambda s: None)  # đọc lại: cookie_moi đã tắt
                    phien.mo(cua_so="an")
                    ok = phien.kiem_dang_nhap()
                try:
                    phien_sau = {c["value"] for c in phien.ctx.cookies() if c["name"] == "hatch_sess"}
                except Exception:
                    phien_sau = set()
                rieng = bool(ok) and (sach or bool(phien_sau - phien_truoc))
                truong = {"phien_rieng": True, "phien_rieng_luc": time.time()} if rieng else ({"phien_rieng": None} if sach else {})
                kho.cap_nhat_tk(tk_id, dang_nhap=ok, kiem_luc=time.time(), **truong)
                if rieng and not sach:
                    self.log(f"[{tk['ten']}] ✓ bạn vừa đăng nhập trong trình duyệt của app → phiên riêng (logout Chrome không ảnh hưởng)")
                self.log(f"[{tk['ten']}] đóng trình duyệt · " + ("ĐÃ đăng nhập, đã lưu phiên" + (" mới (gắn với IP proxy)" if sach else "") if ok else "CHƯA đăng nhập"))
            except Exception as e:
                self.log(f"[{tk['ten']}] mở trình duyệt lỗi: {str(e).splitlines()[0][:200]}")
            finally:
                phien.dong()
                self.cua_so_tay.pop(tk_id, None)
                self.tk_ban.discard(tk_id)
        threading.Thread(target=chay, daemon=True).start()

    # ---------- Sếp: trả lời hộ khi Muse hỏi lại / đề xuất phương án ----------
    _MAU_SEP = (
        "Bạn là trợ lý điều phối sản xuất video. Một tài khoản Muse khác đang được giao tạo {loai} theo LỆNH GỐC bên dưới, "
        "nhưng nó đã trả lời bằng câu hỏi / đề xuất thay vì tạo. Hãy viết MỘT câu trả lời ngắn (tối đa 3 câu) để gửi lại cho nó "
        "sao cho nó tạo ngay: giữ nguyên cảnh, nhân vật, phong cách, thời lượng và tỉ lệ của lệnh gốc; trả lời đúng điều nó hỏi "
        "bằng thông tin trong lệnh gốc; thiếu thông tin thì chọn phương án hợp lý nhất, sát lệnh gốc nhất; kết thúc bằng yêu cầu tạo luôn, không hỏi lại.\n"
        "{chinh_sach}\n"
        "TUYỆT ĐỐI không tạo ảnh hay video, không dùng công cụ — chỉ trả lời bằng chữ, đúng một trong hai dạng:\n"
        "TRA_LOI: <câu trả lời gửi cho tài khoản kia>\n"
        "CAN_NGUOI: <lý do ngắn vì sao cần người quyết định>\n\n"
        "=== LỆNH GỐC ===\n{goc}\n\n=== TÀI KHOẢN KIA TRẢ LỜI ===\n{tl}")
    _CS_CHON = ("Nếu nó từ chối vì chính sách nội dung / bản quyền nhân vật và CÓ tự đưa ra phương án thay thế hợp lệ, "
                "hãy chọn phương án thay thế giữ được nhiều nội dung nhất. Không tự nghĩ cách lách chính sách.")
    _CS_KHONG = ("Nếu nó từ chối vì chính sách nội dung / bản quyền nhân vật (kể cả khi nó đề xuất phương án thay thế), "
                 "KHÔNG chọn thay và KHÔNG tìm cách lách — trả lời CAN_NGUOI.")

    def _dong_sep(self) -> None:
        with self.sep_khoa:
            if self.sep_phien:
                try:
                    self.sep_phien.dong()
                except Exception:
                    pass
            self.sep_phien = None
            if self.sep_id:
                self.tk_ban.discard(self.sep_id)
            self.sep_id = ""

    def _hoi_sep(self, nhan: str, it: dict, tin_goc: str, tra_loi: str, loai: str) -> tuple[str | None, str]:
        sep = next((t for t in kho.ds_tai_khoan() if t.get("vai_tro") == "sep" and t.get("bat")
                    and (t.get("nhom") or "") == (it.get("nhom") or "")), None)
        if not sep:
            return None, "chưa có tài khoản nào vai trò Sếp"
        cd = kho.cai_dat()
        self.log(f"{nhan} Muse hỏi lại ở #{it['so']} → nhờ Sếp ({sep['ten']}): \"{' '.join(tra_loi.split())[:160]}\"")
        with self.sep_khoa:
            try:
                if self.sep_phien is None or self.sep_id != sep["id"]:
                    if sep["id"] in self.tk_ban:
                        return None, f"{sep['ten']} đang bận (kiểm tra / mở tay)"
                    self.tk_ban.add(sep["id"])
                    self.sep_id = sep["id"]
                    ph = muse.PhienMuse(sep, cd, lambda s: self.log(f"[Sếp {sep['ten']}] {s}"))
                    self.sep_phien = ph
                    ph.mo()
                    if not ph.kiem_dang_nhap():
                        raise RuntimeError("Sếp chưa đăng nhập Muse")
                cau = self._MAU_SEP.format(loai="video" if loai == "video" else "ảnh",
                                           chinh_sach=self._CS_CHON if cd.get("sep_chon_phuong_an") else self._CS_KHONG,
                                           goc=tin_goc.strip()[:3000], tl=" ".join(tra_loi.split())[:2000])
                ra = self.sep_phien.hoi_chu(cau)
            except Exception as e:
                try:
                    if self.sep_phien:
                        self.sep_phien.dong()
                except Exception:
                    pass
                self.sep_phien = None
                self.tk_ban.discard(sep["id"])
                self.sep_id = ""
                ly = str(e).splitlines()[0][:150]
                self.log(f"{nhan} Sếp lỗi: {ly}")
                return None, f"Sếp lỗi: {ly}"
        m = re.search(r"TRA_LOI\s*[:：]\s*(.+)", ra, re.S)
        n = re.search(r"CAN_NGUOI\s*[:：]\s*(.+)", ra, re.S)
        if m and not (n and n.start() < m.start()):
            tl = " ".join(m.group(1).split())[:700]
            tl = re.split(r"\s+CAN_NGUOI\s*[:：]", tl)[0].strip()
            for _ in range(3):  # chữ của giao diện Muse dính ở cuối (ô soạn tin, nút…)
                tl = re.sub(r"\s*(Message Muse|Message|Show in library|Copy|Retry|Share)\s*$", "", tl).strip()
            self.log(f"{nhan} Sếp trả lời hộ #{it['so']}: \"{tl[:200]}\"")
            return tl, ""
        ly = " ".join((n.group(1) if n else ra).split())[:200]
        for _ in range(3):
            ly = re.sub(r"\s*(Message Muse|Message|Show in library|Copy|Retry|Share)\s*$", "", ly).strip()
        self.log(f"{nhan} Sếp: cần bạn quyết định ở #{it['so']} — {ly}")
        return None, f"cần bạn quyết định: {ly}"

    def dong_tat_ca(self) -> None:
        """Dừng đợt chạy và đóng mọi cửa sổ trình duyệt do app mở."""
        if self.dang_chay():
            self.dung_lai()
        for ev in list(self.cua_so_tay.values()):
            ev.set()
        self._dong_sep()
