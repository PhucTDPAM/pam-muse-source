"""Điều khiển Muse (muse.ai) bằng Chrome ẩn: mỗi tài khoản một hồ sơ Chrome riêng, cookie riêng, proxy riêng.

Selector và cách nhận lỗi lấy từ công cụ cũ (Ai Agent/tools/muse_chrome.py, dò 11-12/2026).
Mỗi đối tượng PhienMuse chỉ được dùng trong đúng một luồng (Playwright sync không dùng chung giữa các luồng).
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import time
from pathlib import Path

import kho

O_NHAP = 'textarea[aria-label="Message"]'
O_TEP = "input[type=file]"
NUT_GO_TEP = '[aria-label*="Remove attachment" i]'
MEDIA = {"anh": '[aria-label^="Open generated image"]',
         "video": '[data-testid="hatch-chat-attachment-presentation-video"]'}

DAU_HIEU_DANG_XUAT = ["text=Muse is disconnected", "text=We disconnected Muse to protect your information",
                      "text=Log in or create an account", 'input[placeholder*="Mobile number or email" i]',
                      "text=Choose a Meta Account to log in", "text=Use another account"]

MAU = {
    "gioi_han": [
        r"rate[\s-]?limit(ed| exceeded| reached)", r"too many (requests|attempts|videos|generations)",
        r"try again (later|in \d+|tomorrow)", r"(usage|daily|weekly|monthly|generation|video) limit (has been |was )?(reached|exceeded|hit)",
        r"(reached|hit|exceeded|used up) (your|the|our)( \w+)? (limit|quota|cap|allowance)", r"quota (has been |was )?(reached|exceeded|used up)",
        r"limit (reached|exceeded)", r"you('ve| have) (run out of|used (up )?all( of)? your)", r"come back (later|tomorrow)",
        r"out of (credits|tokens|generations|video generations)", r"insufficient credits", r"thử lại sau",
        r"(đã )?(đạt|vượt quá|hết) (giới hạn|hạn mức|lượt)", r"hết credit",
    ],
    # Muse không cho tài khoản/khu vực này tạo video (lỗi 403 video_not_available) — KHÔNG phải hết lượt, không tạo ra gì
    "khu_vuc": [
        r"video_not_available", r"quốc gia\s*/\s*khu vực", r"(country|countries) or region", r"in your (country|region)",
        r"tạo (video|ảnh)[^.\n]{0,40}không khả dụng", r"video generation[^.\n]{0,20}không khả dụng", r"không khả dụng (cho|với) tài khoản",
        r"(not|isn'?t|is not|currently un)\s*available (for this account|in your (country|region))",
        r"video generation (is )?(not|isn'?t|currently not|currently un)\s*available",
        r"(lỗi|error)\s*403", r"403\s*(error|forbidden)", r"downstream status 403",
    ],
    "bo_qua_gioi_han": [r"resets? (on|in|at|every)\b", r"\d+(\.\d+)?\s*% used", r"tokens? left", r"never expires",
                        r"\b(upgrade|free plan|pro plan|plan:)"],
    "captcha": [r"captcha", r"verify (that )?you('re| are) (a )?(human|not a robot)", r"are you a (robot|human)", r"security check",
                r"confirm (it'?s|that it'?s|that this is) you", r"unusual activity", r"xác minh (bạn|danh tính|tài khoản)",
                r"hoạt động bất thường", r"kiểm tra bảo mật"],
    "dang_xuat": [r"(log ?in|sign in) to (continue|use|get started)", r"log in or sign up to", r"session (has )?expired",
                  r"you('ve| have) been logged out", r"muse is disconnected", r"we disconnected muse", r"log in or create an account",
                  r"choose a meta account to log in", r"đăng nhập để tiếp tục", r"phiên .*hết hạn"],
    "qua_tai": [r"quá tải", r"\b503\b", r"overloaded", r"at capacity", r"high demand", r"service (is )?unavailable",
                r"gửi lại yêu cầu (này )?sau"],
    "tu_choi": [r"something went wrong", r"(can'?t|cannot|couldn'?t|could not|unable to|not able to|won'?t be able to) (help with|create|generate|make|produce|process)",
                r"(violates?|against|doesn'?t meet) (our )?(policies|policy|guidelines|community standards|terms)", r"(generation|video) failed",
                r"failed to (generate|create|load)", r"please try a different prompt", r"đã (xảy ra|có) lỗi", r"không thể (tạo|xử lý)",
                r"vi phạm (chính sách|tiêu chuẩn)", r"didn.?t come through", r"hit an? unexpected error",
                r"no file was (made|created|produced)", r"generation errored"],
}

JS_HOI_THOAI = r"""() => {
  const o = document.querySelector('textarea[aria-label="Message"]') || document.querySelector('textarea');
  const r = o ? o.getBoundingClientRect() : {left: 300, right: 1080};
  const loai = 'nav, aside, header, footer, [role="navigation"], [role="complementary"], [role="banner"], [role="menu"], [role="listbox"]';
  if (!document.body) return '';  // trang đang chuyển hướng (vd bị đăng xuất)
  const ds = []; const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (w.nextNode()) {
    const n = w.currentNode, t = n.textContent.trim();
    if (!t || !n.parentElement || n.parentElement.closest(loai) || n.parentElement.closest('textarea')) continue;
    const b = n.parentElement.getBoundingClientRect();
    if (b.width === 0 || b.right < r.left - 60 || b.left > r.right + 60) continue;
    ds.push(t);
  }
  return ds.join('\n');
}"""

JS_PHAN_TRAM = r"""() => {
  for (const pb of document.querySelectorAll('[role="progressbar"][aria-valuenow], progress[value]')) {
    const v = Number(pb.getAttribute('aria-valuenow') ?? pb.value), mx = Number(pb.getAttribute('aria-valuemax') ?? pb.max ?? 100) || 100;
    if (!isNaN(v)) return Math.round(v / mx * 100);
  }
  return null;
}"""

JS_ANH_LON = """async (nho) => {
  const ds = [...document.querySelectorAll('img')].filter(m => m.naturalWidth > Math.max(nho, 900)).sort((a, b) => b.naturalWidth - a.naturalWidth);
  if (!ds.length) return null;
  const r = await fetch(ds[0].currentSrc || ds[0].src); const bl = await r.blob();
  return await new Promise(ok => { const fr = new FileReader(); fr.onload = () => ok(fr.result); fr.readAsDataURL(bl); });
}"""

JS_RANH = r"""() => {
  // rảnh = trạng thái "Connected" VÀ ô soạn tin đang hiện nút ghi âm (lúc Muse làm việc nút này đổi thành nút dừng)
  const o = document.querySelector('textarea[aria-label="Message"]'); let f = o; for (let i = 0; i < 6 && f; i++) f = f.parentElement;
  const ghiAm = !!f && [...f.querySelectorAll('button')].some(b => b.getAttribute('aria-label') === 'Dictate a message');
  const dung = !!f && [...f.querySelectorAll('button')].some(b => /stop|cancel|dừng/i.test(b.getAttribute('aria-label') || ''));
  return ghiAm && !dung && [...document.querySelectorAll('div,span')].some(e => e.childElementCount <= 2 && (e.innerText || '').trim() === 'Connected');
}"""

JS_TAI_MEDIA = """async (e, loai) => {
  // video: CHỈ nhận thẻ video (ảnh bìa trong khung video không phải kết quả)
  const m = loai === 'video' ? (e.matches('video') ? e : e.querySelector('video'))
          : (e.matches('video,img') ? e : (e.querySelector('video') || e.querySelector('img')));
  if (!m) return null;
  let url = m.currentSrc || m.src || (m.querySelector('source') && m.querySelector('source').src) || '';
  if (!url) return null;  // khung giữ chỗ: video chưa nạp
  if (m.tagName === 'IMG' && m.srcset) {
    const ds = m.srcset.split(',').map(x => x.trim().split(/\\s+/)).map(([u, w]) => [u, parseFloat(w) || 0]).sort((a, b) => b[1] - a[1]);
    if (ds.length && ds[0][0]) url = ds[0][0];
  }
  const r = await fetch(url); const bl = await r.blob();
  return await new Promise(ok => { const fr = new FileReader(); fr.onload = () => ok(fr.result); fr.readAsDataURL(bl); });
}"""

JS_LINH_VAT = """async () => {
  const v = document.querySelector('video[data-hatch-media-owner="avatar-layer"][data-hatch-avatar-slot="current"]')
         || document.querySelector('video[data-hatch-media-owner="avatar-layer"]');
  if (!v || !(v.currentSrc || v.src)) return null;
  const bl = await (await fetch(v.currentSrc || v.src)).blob();
  if (bl.size < 20000 || bl.size > 8000000) return null;
  return await new Promise(ok => { const fr = new FileReader(); fr.onload = () => ok(fr.result); fr.readAsDataURL(bl); });
}"""

JS_DO_DAI_VIDEO = """async (e) => {
  const v = e.matches('video') ? e : e.querySelector('video'); if (!v) return -1;
  if (v.readyState < 1) { v.preload = 'metadata'; await new Promise(r => { v.onloadedmetadata = r; setTimeout(r, 8000); }); }
  return isFinite(v.duration) ? v.duration : -1; }"""


class DungTaiKhoan(RuntimeError):
    """Lỗi của TÀI KHOẢN (hết lượt, mất đăng nhập, CAPTCHA, bị khoá): tài khoản này dừng, cảnh chuyển cho tài khoản khác."""


class ChanVideo(DungTaiKhoan):
    """Muse không cho tài khoản này tạo video ở quốc gia/khu vực hiện tại: tài khoản vẫn làm ảnh được, chỉ bỏ các mục video."""


class DaDung(RuntimeError):
    """Người dùng bấm Dừng."""


def tim_mau(chu: str, nhom: str) -> str | None:
    for m in MAU[nhom]:
        k = re.search(m, chu, re.I)
        if k:
            if nhom == "gioi_han":
                dong = next((d for d in chu.splitlines() if k.group(0).lower() in d.lower()), "")
                if any(re.search(x, dong, re.I) for x in MAU["bo_qua_gioi_han"]):
                    continue
            return k.group(0)
    return None


def kiem_ip(proxy_chu: str, td_key: str = "") -> dict:
    """Mở trình duyệt CỦA TÀI KHOẢN (sạch, không đụng hồ sơ) qua proxy, trả IP và quốc gia đi ra.
    Phải đúng trình duyệt: VPN chia luồng (split tunneling) chỉ áp cho một số chrome.exe."""
    from playwright.sync_api import sync_playwright
    import trinh_duyet
    px = kho.doc_proxy(proxy_chu)
    td = trinh_duyet.chon(td_key or "tu_dong")
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True, **({"executable_path": td["exe"]} if td else {}), **({"proxy": px} if px else {}))
        try:
            pg = b.new_page()
            pg.goto("https://ipinfo.io/json", timeout=30000)
            dl = json.loads(pg.inner_text("body"))
            return {"ip": dl.get("ip"), "quoc_gia": dl.get("country"), "thanh_pho": dl.get("city"), "mui_gio": dl.get("timezone")}
        finally:
            b.close()


class PhienMuse:
    """Một cửa sổ trình duyệt cho một tài khoản: hồ sơ riêng, cookie riêng, proxy riêng."""

    def __init__(self, tk: dict, cd: dict, log, dung=None):
        self.tk, self.cd, self.log = tk, cd, log
        self.dung = dung  # threading.Event: người dùng bấm Dừng
        self.hoi_sep = None  # (tin_goc, tra_loi_muse, loai) -> (câu trả lời | None, lý do): nhờ tài khoản Sếp trả lời hộ
        self.p = self.ctx = self.pg = None
        self.da_dang_nhap = False  # chỉ lưu ngược cookie về khi chắc chắn phiên còn đăng nhập
        self.trinh_duyet: dict | None = None

    # ---------- mở / đóng ----------
    def mo(self, cua_so: str | None = None, sach: bool = False) -> None:
        """cua_so: an (ẩn hẳn) | thu_nho | hien | tay (cửa sổ thật để người dùng tự thao tác).
        sach: hồ sơ mới tinh, KHÔNG nạp cookie cũ — để người dùng tự đăng nhập, phiên sinh ra gắn với IP proxy của tài khoản."""
        from playwright.sync_api import sync_playwright
        import trinh_duyet
        cua_so = cua_so or self.cd.get("cua_so", "an")
        td = trinh_duyet.chon(self.tk.get("trinh_duyet") or self.cd.get("trinh_duyet", "tu_dong"))
        if not td:
            raise RuntimeError("Máy chưa có trình duyệt nhân Chromium nào — cài Chrome/Edge hoặc tải Chromium riêng")
        self.trinh_duyet = td
        # mỗi trình duyệt một hồ sơ (cookie mã hoá theo từng trình duyệt); đổi trình duyệt thì nạp lại cookie đã lưu
        ho_so = kho.thu_muc_tk(self.tk["id"]) / f"ho-so-{td['key']}"
        if self.tk.get("cookie_moi") or sach:  # cookie mới / đăng nhập sạch: mọi hồ sơ của tài khoản làm lại từ đầu (như một cửa sổ ẩn danh mới)
            import shutil
            for d in kho.thu_muc_tk(self.tk["id"]).glob("ho-so-*"):
                shutil.rmtree(d, ignore_errors=True)
        ho_so.mkdir(parents=True, exist_ok=True)
        args = ["--disable-blink-features=AutomationControlled", "--no-first-run", "--no-default-browser-check"]
        if cua_so == "thu_nho":
            args.append("--start-minimized")
        tuy_chon = dict(user_data_dir=str(ho_so), executable_path=td["exe"], headless=(cua_so == "an"),
                        locale="en-US", accept_downloads=True, args=args)
        if cua_so == "tay":
            tuy_chon["no_viewport"] = True
        else:
            tuy_chon["viewport"] = {"width": 1440, "height": 900}
        px = kho.doc_proxy(self.tk.get("proxy", ""))
        if px:
            tuy_chon["proxy"] = px
            mg = self.tk.get("mui_gio")  # múi giờ của IP proxy (lấy khi Kiểm tra IP): trình duyệt khớp với nơi IP đi ra
            if mg:
                tuy_chon["timezone_id"] = mg
        self.p = sync_playwright().start()
        try:
            self.ctx = self.p.chromium.launch_persistent_context(**tuy_chon)
        except Exception:
            self.dong()
            raise
        self.pg = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        self.token_401, self.token_ok = 0, False  # Muse từ chối cấp token phiên (thường do proxy / IP bị Muse chặn) → trang treo, không tạo được gì
        self.ctx.on("response", self._theo_token)
        self._sua_user_agent()
        if cua_so == "thu_nho":
            try:
                cdp = self.ctx.new_cdp_session(self.pg)
                wid = cdp.send("Browser.getWindowForTarget")["windowId"]
                cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": "minimized"}})
            except Exception:
                pass
        dau = ho_so / ".da_nap_cookie"
        if sach:  # không nạp cookie cũ; đánh dấu để lần mở sau dùng phiên người dùng vừa đăng nhập
            dau.write_text("1")
            if self.tk.get("cookie_moi"):
                kho.cap_nhat_tk(self.tk["id"], cookie_moi=False)
        elif self.tk.get("cookie_moi") or not dau.exists():
            self._nap_cookie()
            dau.write_text("1")
            if self.tk.get("cookie_moi") and cua_so != "tay":
                self._tach_phien()
            if self.tk.get("cookie_moi"):  # cookie mới dán: các hồ sơ trình duyệt khác cũng phải nạp lại
                for d in kho.thu_muc_tk(self.tk["id"]).glob("ho-so-*/.da_nap_cookie"):
                    if d != dau:
                        d.unlink(missing_ok=True)
                kho.cap_nhat_tk(self.tk["id"], cookie_moi=False)

    def _theo_token(self, r) -> None:
        try:
            if "/api/hatch/token" in r.url:
                if r.status in (401, 403):
                    self.token_401 += 1
                elif r.status < 300:
                    self.token_401, self.token_ok = 0, True
        except Exception:
            pass

    def _kiem_token(self) -> None:
        if getattr(self, "token_401", 0) >= 3:
            qua = "qua proxy này" if self.tk.get("proxy") else "từ IP hiện tại"
            raise DungTaiKhoan(f"Muse từ chối phiên {qua} (api/hatch/token 401) — trang treo, không tạo được. "
                               + ("Gỡ hoặc đổi proxy rồi thử lại." if self.tk.get("proxy") else "Thử lại sau hoặc dán cookie mới."))

    def _sua_user_agent(self) -> None:
        try:
            ua = self.pg.evaluate("navigator.userAgent")
            if "HeadlessChrome" in ua:
                cdp = self.ctx.new_cdp_session(self.pg)
                cdp.send("Network.setUserAgentOverride", {"userAgent": ua.replace("HeadlessChrome", "Chrome"),
                                                          "acceptLanguage": "en-US,en;q=0.9", "platform": "Win32"})
        except Exception:
            pass

    def _nap_cookie(self) -> None:
        tep = kho.tep_cookie(self.tk["id"])
        if not tep.exists():
            return
        cks = json.loads(tep.read_text(encoding="utf-8"))
        self.ctx.clear_cookies()
        ok = 0
        for c in cks:  # nạp từng cái: một cookie lỗi không làm hỏng cả bộ
            try:
                self.ctx.add_cookies([c])
                ok += 1
            except Exception:
                pass
        self.log(f"nạp {ok}/{len(cks)} cookie")

    def luu_cookie(self) -> None:
        """Lưu ngược phiên hiện tại (đã được Muse làm mới) về cookies.json — chỉ khi đang đăng nhập."""
        if not (self.ctx and self.da_dang_nhap):
            return
        try:
            ra = []
            for c in self.ctx.cookies():
                ck = {k: c[k] for k in ("name", "value", "domain", "path", "httpOnly", "secure", "sameSite") if k in c}
                if c.get("expires", -1) and c.get("expires", -1) > 0:
                    ck["expires"] = c["expires"]
                ra.append(ck)
            if ra:
                tep = kho.tep_cookie(self.tk["id"])
                tep.parent.mkdir(parents=True, exist_ok=True)
                tep.write_text(json.dumps(ra, ensure_ascii=False), encoding="utf-8")
                kho.cap_nhat_tk(self.tk["id"], so_cookie=len(ra))
        except Exception:
            pass

    def dong(self) -> None:
        self.luu_cookie()
        for x in (self.ctx, self.p):
            try:
                x.close() if x is self.ctx else x.stop()
            except Exception:
                pass
        self.ctx = self.p = self.pg = None

    # ---------- tiện ích ----------
    def _cho(self, ms: int) -> None:
        if self.dung and self.dung.is_set():
            raise DaDung("đã dừng")
        self.pg.wait_for_timeout(ms)

    def dang_xuat(self) -> bool:
        try:
            if self.pg.locator("input[type=password]").count() > 0:
                return True
            return any(self.pg.locator(s).count() > 0 for s in DAU_HIEU_DANG_XUAT)
        except Exception:
            return False

    # ---------- tự đăng nhập lại ----------
    _CHON_TK = re.compile(r"\*{3,}.*@|@.*\*{3,}|other profiles?$")   # thẻ tài khoản Meta đã nhớ (email bị che)
    _NUT_TIEP = re.compile(r"^(continue|continue as .+|log ?in|log in with .+|tiếp tục|tiếp tục dưới tên .+|đăng nhập)$", re.I)

    def tu_dang_nhap(self) -> bool:
        """Muse bị đăng xuất nhưng Meta vẫn nhớ tài khoản trên hồ sơ này ("Choose a Meta Account to log in"):
        bấm vào tài khoản đó để đăng nhập lại — tạo phiên MỚI của riêng app, không cần mật khẩu.
        Không bao giờ bấm "Use another account"; gặp ô mật khẩu / mã xác minh thì dừng (cần người làm)."""
        pg, thu = self.pg, kho.thu_muc_tk(self.tk["id"])
        han, buoc, loi_cuoi = time.time() + 90, 0, ""
        while time.time() < han and buoc < 8:
            try:
                if pg.locator(O_NHAP).count() and not self.dang_xuat():
                    self.da_dang_nhap = True
                    self.log("✓ tự đăng nhập lại Muse thành công (phiên mới của app)")
                    return True
                if pg.locator("input[type=password]").count() or pg.locator('input[autocomplete="one-time-code"]').count():
                    self.log("tự đăng nhập lại: Meta đòi mật khẩu / mã xác minh — cần đăng nhập tay (Mở trình duyệt)")
                    pg.screenshot(path=str(thu / "tu-dang-nhap-loi.png"))
                    return False
                o = None
                # Muse 12/2026: thẻ tài khoản đã nhớ là một nút trong suốt phủ lên trên ("Log in as d***@…")
                nut_tk = pg.locator('button[data-pel-click="login_saved_account_click"]').or_(
                    pg.get_by_role("button", name=re.compile(r"^(log in as|continue as|đăng nhập (với|dưới tên)|tiếp tục dưới tên) ", re.I)))
                for i in range(nut_tk.count()):
                    if nut_tk.nth(i).is_visible() and "another" not in (nut_tk.nth(i).get_attribute("aria-label") or "").lower():
                        o = nut_tk.nth(i)
                        break
                the = pg.get_by_text(self._CHON_TK) if o is None else None
                for i in range(the.count() if the else 0):
                    if the.nth(i).is_visible() and "another account" not in (the.nth(i).inner_text() or "").lower():
                        o = the.nth(i)
                        break
                if o is None:  # bấm đúng chữ "Log in" / "Continue" (vùng bấm của thẻ lớn hơn nút, bấm giữa thẻ không ăn)
                    nut = pg.get_by_text(self._NUT_TIEP)
                    for i in range(nut.count()):
                        if nut.nth(i).is_visible():
                            o = nut.nth(i)
                            break
                if o is None:
                    nut = pg.get_by_role("button", name=self._NUT_TIEP).or_(pg.get_by_role("link", name=self._NUT_TIEP))
                    for i in range(nut.count()):
                        if nut.nth(i).is_visible():
                            o = nut.nth(i)
                            break
                if o is not None:
                    buoc += 1
                    o.click(timeout=8000)
                    self._cho(5000)
                    continue
            except DaDung:
                raise
            except Exception as e:
                loi_cuoi = str(e).splitlines()[0][:160]
            self._cho(2000)
        try:
            pg.screenshot(path=str(thu / "tu-dang-nhap-loi.png"))
        except Exception:
            pass
        self.log("tự đăng nhập lại không được — cần đăng nhập tay (Mở trình duyệt) hoặc dán cookie mới"
                 + (f" [{loi_cuoi}]" if loi_cuoi else ""))
        return False

    def _tach_phien(self) -> None:
        """Cookie dán từ Chrome là phiên DÙNG CHUNG với Chrome (logout Chrome là app mất theo). Tách ra: bỏ cookie phiên
        hatch_sess, dùng thẻ đăng nhập một chạm để đăng nhập lại trong hồ sơ riêng → Meta cấp phiên MỚI chỉ app giữ."""
        sao = self.ctx.cookies()
        ten = {c["name"] for c in sao}
        if "hatch_sess" not in ten:
            return
        if "__Host-hatch_one_tap" not in ten:
            self.log("cookie không có thẻ đăng nhập một chạm — tạm dùng chung phiên với Chrome (đừng logout Chrome)")
            kho.cap_nhat_tk(self.tk["id"], phien_rieng=False)
            return
        ok = False
        try:
            self.ctx.clear_cookies(name="hatch_sess")
            self.pg.goto(self.cd["url"], wait_until="domcontentloaded", timeout=60000)
            for _ in range(24):  # ô soạn tin (vẫn đăng nhập) HOẶC màn hình đăng nhập — cái nào ra trước thì đi tiếp
                if self.pg.locator(O_NHAP).count() or self.dang_xuat():
                    break
                self._cho(500)
            ok = (self.pg.locator(O_NHAP).count() > 0 and not self.dang_xuat()) or self.tu_dang_nhap()
            ok = ok and any(c["name"] == "hatch_sess" for c in self.ctx.cookies())
        except DaDung:
            raise
        except Exception:
            ok = False
        if ok:
            self.da_dang_nhap = True
            self.luu_cookie()
            kho.cap_nhat_tk(self.tk["id"], phien_rieng=True, phien_rieng_luc=time.time())
            self.log("✓ đã tạo phiên đăng nhập riêng cho app (hồ sơ riêng) — logout trên Chrome không ảnh hưởng")
        else:
            self.ctx.clear_cookies()
            self.ctx.add_cookies(sao)
            kho.cap_nhat_tk(self.tk["id"], phien_rieng=False)
            self.log("không tạo được phiên riêng — tạm dùng chung phiên với Chrome (logout Chrome sẽ làm app mất đăng nhập)")

    def _mat_dang_nhap(self) -> None:
        """Bị đăng xuất giữa chừng: thử tự đăng nhập lại; được thì báo lỗi tạm (mục chạy lại), không được thì dừng tài khoản."""
        if self.tu_dang_nhap():
            raise RuntimeError("Muse đăng xuất giữa chừng — đã tự đăng nhập lại, mục này chạy lại")
        raise DungTaiKhoan("mất đăng nhập và không tự đăng nhập lại được — bấm Mở trình duyệt để đăng nhập, hoặc dán cookie mới")

    def kiem_dang_nhap(self, chup: Path | None = None) -> bool:
        self.pg.goto(self.cd["url"], wait_until="domcontentloaded", timeout=60000)
        try:
            self.pg.locator(O_NHAP).first.wait_for(timeout=25000)
        except Exception:
            pass
        if self.dang_xuat() and self.tu_dang_nhap():
            self.pg.goto(self.cd["url"], wait_until="domcontentloaded", timeout=60000)
            try:
                self.pg.locator(O_NHAP).first.wait_for(timeout=25000)
            except Exception:
                pass
        for i in range(25):  # chờ trang gọi api/hatch/token: được cấp (ổn) hay bị từ chối liên tục (proxy / IP bị chặn)
            if self.token_ok or self.token_401 >= 3 or (i >= 5 and self.token_401 == 0):
                break  # 5 giây không thấy bị từ chối: trang đang dùng token cũ, coi như ổn (không chờ thêm vô ích)
            self._cho(1000)
        if chup:
            chup.parent.mkdir(parents=True, exist_ok=True)
            self.pg.screenshot(path=str(chup))
        self._kiem_token()
        self.da_dang_nhap = (not self.dang_xuat()) and self.pg.locator(O_NHAP).count() > 0
        return self.da_dang_nhap

    def _gui_tin(self, tin: str) -> None:
        o = self.pg.locator(O_NHAP).first
        o.fill(tin, timeout=15000)
        self.pg.keyboard.press("Enter")
        self._cho(3000)

    # ---------- đính kèm tệp ----------
    # Muse (12/2026) bỏ qua tệp nạp thẳng vào input[type=file] của trang; chỉ nhận tệp được DÁN hoặc KÉO-THẢ
    # vào ô soạn tin. Cách làm: nạp tệp vào một ô chọn tệp riêng do app chèn vào trang (Playwright truyền tệp
    # trực tiếp, không mã hoá base64 nên video lớn vẫn được), rồi bắn đúng MỘT sự kiện paste / drop.
    _JS_GAN = r"""(kieu) => {
      const tam = document.getElementById('__dp_tep'); const o = document.querySelector('textarea[aria-label="Message"]');
      if (!tam || !o) return 'thieu';
      const dt = new DataTransfer(); for (const f of tam.files) dt.items.add(f);
      if (kieu === 'paste') { o.focus(); o.dispatchEvent(new ClipboardEvent('paste', {bubbles:true, cancelable:true, clipboardData:dt})); }
      else { const dich = o.closest('form') || o.parentElement;
        for (const ev of ['dragenter', 'dragover', 'drop']) dich.dispatchEvent(new DragEvent(ev, {bubbles:true, cancelable:true, dataTransfer:dt})); }
      return 'ok'; }"""

    def _gan_tep(self, tep: list[str]) -> None:
        pg = self.pg
        truoc = pg.locator(NUT_GO_TEP).count()
        can = truoc + len(tep)
        for lan in range(2):  # trang có thể vẽ lại / chuyển hướng làm mất ô tệp tạm: chèn lại một lần
            pg.evaluate("""() => { let i = document.getElementById('__dp_tep');
              if (!i) { i = document.createElement('input'); i.type = 'file'; i.multiple = true; i.id = '__dp_tep';
                        i.style.cssText = 'position:fixed;left:-9999px;top:0;width:1px;height:1px;opacity:0'; document.body.appendChild(i); } }""")
            try:
                pg.locator("#__dp_tep").set_input_files(tep, timeout=10000)
                break
            except Exception:
                if self.dang_xuat():
                    self._mat_dang_nhap()
                if lan:
                    raise RuntimeError("không nạp được ảnh đính kèm (trang Muse vẽ lại giữa chừng)")

        def cho_du(giay: float) -> bool:
            han = time.time() + giay
            while time.time() < han:
                if pg.locator(NUT_GO_TEP).count() >= can:
                    return True
                self._cho(500)
            return pg.locator(NUT_GO_TEP).count() >= can

        cach = ""
        for kieu in ("paste", "drop"):
            if pg.locator(NUT_GO_TEP).count() > truoc:
                break  # cách trước đã vào một phần — không bắn thêm kẻo nhân đôi ảnh
            pg.evaluate(self._JS_GAN, kieu)
            if cho_du(8 if kieu == "paste" else 6):
                cach = kieu
                break
        if not cach and pg.locator(NUT_GO_TEP).count() == truoc:  # dự phòng: cách cũ (input của trang)
            pg.locator(O_TEP).first.set_input_files(tep)
            if cho_du(8):
                cach = "input"
        if not cach and not cho_du(20):  # tệp lớn (video) có thể tải lên chậm
            co = pg.locator(NUT_GO_TEP).count() - truoc
            raise RuntimeError(f"ảnh đính kèm không vào được ô soạn tin ({max(co, 0)}/{len(tep)} tệp)")
        thua = pg.locator(NUT_GO_TEP).count() - can
        if thua > 0:  # lỡ vào trùng: gỡ bớt phần thừa ở cuối
            for _ in range(thua):
                pg.locator(NUT_GO_TEP).last.click()
                self._cho(300)
        self._cho(2500)

    def _lay_linh_vat(self, loai: str) -> None:
        """Linh vật Muse đổi video theo trạng thái (đang tạo ảnh / video). Lấy một lần về web/ để app chiếu đúng như trên web."""
        dich = kho.GOC / "web" / f"linh-vat-{loai}.mp4"
        if dich.exists():
            return
        try:
            d = self.pg.evaluate(JS_LINH_VAT)
            if not d:
                return
            du_lieu = base64.b64decode(d.split(",", 1)[1])
            nghi = kho.GOC / "web" / "linh-vat.mp4"
            if nghi.exists() and hashlib.md5(nghi.read_bytes()).digest() == hashlib.md5(du_lieu).digest():
                return  # vẫn là video lúc rảnh
            dich.write_bytes(du_lieu)
            self.log(f"lưu linh vật Muse lúc đang tạo {loai} → {dich.name}")
        except Exception:
            pass

    def _tra_loi_sau(self, tin: str, moc_chu: int) -> str:
        """Phần Muse viết SAU tin nhắn mình gửi (không tính chính tin nhắn của mình)."""
        moi = " ".join(((self.pg.evaluate(JS_HOI_THOAI) or "")[moc_chu:]).split())
        duoi = " ".join(tin.split())[-40:]
        k = moi.rfind(duoi)
        return moi[k + len(duoi):].strip() if k >= 0 else ""

    def hoi_chu(self, tin: str, han_giay: int = 300) -> str:
        """Gửi tin trong một chat MỚI và lấy câu trả lời bằng chữ (dùng cho tài khoản Sếp)."""
        pg = self.pg
        pg.goto(self.cd["url"], wait_until="domcontentloaded", timeout=60000)
        pg.locator(O_NHAP).first.wait_for(timeout=45000)
        if self.dang_xuat():
            self._mat_dang_nhap()
        moc = len(pg.evaluate(JS_HOI_THOAI) or "")
        self._gui_tin(tin)
        han, cu, on_luc = time.time() + han_giay, -1, time.time()
        while time.time() < han:
            self._kiem_token()
            if self._hop_quyen():
                pg.get_by_role("button", name="Deny", exact=True).last.click()
            try:
                dai = len(pg.evaluate(JS_HOI_THOAI) or "")
                ranh = pg.evaluate(JS_RANH)
            except Exception:
                dai, ranh = cu, False
            if dai != cu or not ranh:
                cu, on_luc = dai, time.time()
            elif time.time() - on_luc > 8:
                tl = self._tra_loi_sau(tin, moc)
                if tl:
                    return tl
            self._cho(2000)
        raise RuntimeError("Sếp không trả lời kịp")

    def _hop_quyen(self) -> bool:
        try:
            return (self.pg.get_by_text(re.compile(r"Allow Muse to ", re.I)).count() > 0
                    and self.pg.get_by_role("button", name="Deny", exact=True).last.is_visible())
        except Exception:
            return False

    # ---------- tạo một cảnh ----------
    def tao(self, loai: str, tin: str, tep_dinh_kem: list[str], dich_khong_duoi: Path, giay: float,
            tien_do=lambda pt, ghi_chu=None: None) -> Path:
        """Gửi một yêu cầu trong một chat mới, chờ media mới, lưu về dich_khong_duoi + đuôi. Trả về đường dẫn tệp."""
        pg, chon = self.pg, MEDIA[loai]
        self.token_401 = 0
        pg.goto(self.cd["url"], wait_until="domcontentloaded", timeout=60000)
        try:
            pg.locator(O_NHAP).first.wait_for(timeout=45000)
        except Exception:
            if not self.dang_xuat():
                raise RuntimeError("không thấy ô nhập tin của Muse (trang chưa tải xong?)")
            if not self.tu_dang_nhap():
                raise DungTaiKhoan("mất đăng nhập và không tự đăng nhập lại được — bấm Mở trình duyệt để đăng nhập, hoặc dán cookie mới")
            pg.goto(self.cd["url"], wait_until="domcontentloaded", timeout=60000)
            pg.locator(O_NHAP).first.wait_for(timeout=45000)
        for _ in range(12):  # ảnh nháp còn sót trong ô soạn tin (nếu có) → gỡ hết để không gửi nhầm
            if not pg.locator(NUT_GO_TEP).count():
                break
            pg.locator(NUT_GO_TEP).first.click()
            self._cho(300)
        if tep_dinh_kem:
            self._gan_tep(tep_dinh_kem)
        o = pg.locator(O_NHAP).first
        o.fill(tin, timeout=15000)
        if len(o.input_value()) < len(tin) * 0.95:
            raise RuntimeError("câu lệnh không điền đủ vào ô soạn tin")
        so_media = pg.locator(chon).count()
        moc_chu = len(pg.evaluate(JS_HOI_THOAI) or "")
        pg.keyboard.press("Enter")

        han = time.time() + int(self.cd["cho_video" if loai == "video" else "cho_anh"])
        lan_sua = lan_quyen = lan_sep = 0
        tin_cuoi = tin  # tin nhắn mình gửi gần nhất (lệnh gốc, hoặc câu Sếp trả lời hộ)
        dai_cu, doi_luc = -1, time.time()   # Muse trả lời xong mà không tạo (hỏi lại / đề xuất) → bỏ sớm, không chờ hết giờ
        while pg.locator(chon).count() <= so_media:
            if time.time() > han:
                raise RuntimeError("hết giờ chờ Muse trả kết quả")
            self._kiem_token()
            try:
                dai = len(pg.evaluate(JS_HOI_THOAI) or "")
                if dai != dai_cu or not pg.evaluate(JS_RANH):
                    dai_cu, doi_luc = dai, time.time()
                elif time.time() - doi_luc > (60 if self.hoi_sep else 150) and len(tra_loi := self._tra_loi_sau(tin_cuoi, moc_chu)) >= 80:
                    cuoi = tra_loi[:220]
                    if self.hoi_sep and lan_sep < 2:  # nhờ Sếp đọc câu hỏi và trả lời hộ ngay trong cuộc trò chuyện này
                        lan_sep += 1
                        tien_do(None, f"Muse hỏi lại → đang hỏi Sếp (lần {lan_sep})")
                        tl, ly_do = self.hoi_sep(tin, tra_loi, loai)
                        if not tl:
                            raise RuntimeError(f"Muse hỏi lại, Sếp không trả lời hộ được ({ly_do}): \"{cuoi}\" — xem và trả lời trên Muse: {pg.url}")
                        moc_chu = len(pg.evaluate(JS_HOI_THOAI) or "")
                        self._gui_tin(tl)
                        tin_cuoi = tl
                        dai_cu, doi_luc = -1, time.time()
                        han = max(han, time.time() + int(self.cd["cho_video" if loai == "video" else "cho_anh"]))
                        tien_do(None, f"Sếp đã trả lời hộ: {tl[:80]}")
                        continue
                    raise RuntimeError(f"Muse trả lời mà không tạo {'video' if loai == 'video' else 'ảnh'} (hỏi lại / đề xuất phương án): "
                                       f"\"{cuoi}\" — xem và trả lời trên Muse: {pg.url}")
            except RuntimeError:
                raise
            except Exception:
                pass
            if self._hop_quyen():  # Muse xin dùng dịch vụ ngoài (Runway…): luôn Deny, nhờ tự tạo
                lan_quyen += 1
                if lan_quyen > 2:
                    raise RuntimeError("Muse cứ đòi quyền dịch vụ ngoài")
                pg.get_by_role("button", name="Deny", exact=True).last.click()
                self._cho(2500)
                self._gui_tin("Do not use Runway or any external app or connector. Create this with Muse's own "
                              "built-in generation instead, same scene and prompt, without asking again.")
                moc_chu = len(pg.evaluate(JS_HOI_THOAI) or "")
                continue
            chu_moi = (pg.evaluate(JS_HOI_THOAI) or "")[moc_chu:]
            k = tim_mau(chu_moi, "khu_vuc") if loai == "video" else None
            if k:
                raise ChanVideo(f"Muse không cho tài khoản này tạo video ở quốc gia/khu vực hiện tại (\"{k}\") — "
                                "không có video nào được tạo, không tốn lượt. Thử proxy nước khác hoặc tài khoản khác")
            for nhom, ten in (("gioi_han", "hết lượt / bị giới hạn"), ("captcha", "đòi xác minh (CAPTCHA)"),
                              ("dang_xuat", "mất đăng nhập")):
                k = tim_mau(chu_moi, nhom)
                if k:
                    if nhom == "dang_xuat":
                        self._mat_dang_nhap()
                    raise DungTaiKhoan(f"Muse báo {ten}: \"{k}\"")
            if self.dang_xuat():
                self._mat_dang_nhap()
            k = tim_mau(chu_moi, "qua_tai")
            if k:
                raise RuntimeError(f"Muse quá tải (\"{k}\")")
            k = tim_mau(chu_moi, "tu_choi")
            if k:
                if lan_sua >= 1:
                    raise RuntimeError(f"Muse từ chối: \"{k}\"")
                lan_sua += 1
                tien_do(None, f"Muse báo \"{k}\", nhờ Muse tự sửa")
                self._gui_tin(f"Yêu cầu vừa rồi bị từ chối hoặc lỗi: \"{k}\". Hãy sửa câu lệnh ở mức tối thiểu để hợp lệ, "
                              "giữ nguyên cảnh, nhân vật và phong cách, rồi tạo luôn, không hỏi lại.")
                moc_chu = len(pg.evaluate(JS_HOI_THOAI) or "")
                continue
            tien_do(pg.evaluate(JS_PHAN_TRAM))
            if time.time() > han - int(self.cd["cho_video" if loai == "video" else "cho_anh"]) + 12:
                self._lay_linh_vat(loai)
            self._cho(4000)
        self._cho(3000)
        self.da_dang_nhap = True
        return self._luu(loai, so_media, dich_khong_duoi, giay)

    TIN_THU_VIDEO = ("Tạo video dài 5 giây (khung hình 16:9): một quả bóng màu đỏ lăn chậm trên sàn gỗ. "
                     "Không chữ, không logo. Chỉ trả về đúng MỘT video.")

    def thu_video(self, han_giay: int = 75) -> tuple[str, str]:
        """Thử nhanh tài khoản có tạo được video không. Trả về (kết quả, chi tiết):
        ok | het_luot | khu_vuc | dang_xuat | captcha | khong_ro. Muse bắt đầu tạo thì bấm dừng ngay (tài khoản tạo được
        có thể vẫn bị Muse tính 1 lượt); bị từ chối thì không tốn lượt."""
        pg = self.pg
        pg.goto(self.cd["url"], wait_until="domcontentloaded", timeout=60000)
        try:
            pg.locator(O_NHAP).first.wait_for(timeout=45000)
        except Exception:
            if self.dang_xuat() and not self.tu_dang_nhap():
                return "dang_xuat", "mất đăng nhập, không tự đăng nhập lại được"
            pg.goto(self.cd["url"], wait_until="domcontentloaded", timeout=60000)
            pg.locator(O_NHAP).first.wait_for(timeout=45000)
        so_media = pg.locator(MEDIA["video"]).count()
        moc_chu = len(pg.evaluate(JS_HOI_THOAI) or "")
        self._gui_tin(self.TIN_THU_VIDEO)
        bd, ranh_tu = time.time(), None
        while time.time() - bd < han_giay:
            self._cho(2500)
            chu_moi = (pg.evaluate(JS_HOI_THOAI) or "")[moc_chu:]
            for nhom, kq in (("khu_vuc", "khu_vuc"), ("gioi_han", "het_luot"), ("captcha", "captcha"), ("dang_xuat", "dang_xuat")):
                if tim_mau(chu_moi, nhom):
                    return kq, self._tra_loi_sau(self.TIN_THU_VIDEO, moc_chu)[:200]
            if self.dang_xuat():
                return "dang_xuat", "Muse đăng xuất giữa chừng"
            if pg.locator(MEDIA["video"]).count() > so_media or pg.evaluate(JS_PHAN_TRAM) is not None:
                self._dung_tao()
                return "ok", f"Muse đã bắt đầu tạo video sau {time.time() - bd:.0f}s (đã bấm dừng)"
            if self._hop_quyen():
                pg.get_by_role("button", name="Deny", exact=True).last.click()
            # Muse rảnh hẳn VÀ đã có câu trả lời (không phải trang còn trống) mà không khớp mẫu nào → hỏi lại / đề xuất
            tra_loi = self._tra_loi_sau(self.TIN_THU_VIDEO, moc_chu)
            ranh = pg.evaluate(JS_RANH) and len(tra_loi) >= 30
            ranh_tu = (ranh_tu or time.time()) if ranh else None
            if ranh_tu and time.time() - ranh_tu > 8:
                return "khong_ro", tra_loi[:200]
        # không bị từ chối, Muse vẫn đang làm sau han_giay → coi như đang tạo được
        self._dung_tao()
        return "ok", f"Muse không từ chối, vẫn đang tạo sau {han_giay}s (đã bấm dừng)"

    def _dung_tao(self) -> None:
        try:
            nut = self.pg.locator('button[aria-label*="stop" i], button[aria-label*="cancel" i]')
            if nut.count():
                nut.last.click(timeout=3000)
                self._cho(1500)
        except Exception:
            pass

    def _luu(self, loai: str, so_media: int, dich_khong_duoi: Path, giay: float) -> Path:
        pg = self.pg
        ds = pg.locator(MEDIA[loai])
        o = ds.last
        if loai == "video" and giay and ds.count() - so_media > 1:  # Muse gửi nhiều video: lấy cái gần số giây nhất
            dai = []
            for k in range(so_media, ds.count()):
                try:
                    dai.append((k, ds.nth(k).evaluate(JS_DO_DAI_VIDEO)))
                except Exception:
                    pass
            dai = [x for x in dai if x[1] and x[1] > 0]
            if dai:
                o = ds.nth(min(dai, key=lambda x: abs(x[1] - giay))[0])
        # khung kết quả xuất hiện trước, video/ảnh thật nạp sau (và chỉ nạp khi nằm trong màn hình):
        # cuộn tới, chờ, thử lại tới 90 giây — không bỏ cuộc rồi bắt tài khoản khác tạo lại (tốn lượt)
        han, du_lieu, loi = time.time() + 90, None, ""
        while time.time() < han:
            try:
                o.scroll_into_view_if_needed(timeout=5000)
                if loai == "anh":
                    du_lieu = self._anh_ban_lon(o)
                du_lieu = du_lieu or o.evaluate(JS_TAI_MEDIA, loai)
                if du_lieu and len(du_lieu) > 2000 and (loai != "video" or du_lieu.startswith("data:video")
                                                          or du_lieu.startswith("data:application/octet")):
                    break
                du_lieu = None
                if loai == "video":  # khung chỉ có ảnh bìa: rê chuột / bấm vào để trang gắn video thật
                    o.hover(timeout=3000)
                    if not o.locator("video").count():
                        o.click(timeout=3000)
                        self._cho(1500)
                        if pg.locator('[role="dialog"] video').count():
                            o = pg.locator('[role="dialog"] video').last
            except DaDung:
                raise
            except Exception as e:
                loi = str(e).splitlines()[0][:120]
            self._cho(3000)
        if not du_lieu:
            raise RuntimeError(f"không lấy được tệp kết quả từ trang sau 90 giây ({loi or 'khung chưa có video'}) — "
                               f"tệp vẫn nằm trên Muse: {pg.url}")
        kieu, b64 = du_lieu.split(",", 1)
        duoi = ".mp4" if "mp4" in kieu or ("video" in kieu and "webm" not in kieu) else ".webm" if "webm" in kieu \
            else ".png" if "png" in kieu else ".webp" if "webp" in kieu else ".jpg"
        bytes_ = base64.b64decode(b64)
        dich = dich_khong_duoi.with_name(dich_khong_duoi.name + duoi)
        dich.parent.mkdir(parents=True, exist_ok=True)
        bam = hashlib.md5(bytes_).hexdigest()
        for cu in dich.parent.glob(dich_khong_duoi.name + ".*"):
            if cu.suffix == duoi and hashlib.md5(cu.read_bytes()).hexdigest() == bam:
                raise RuntimeError("Muse trả lại tệp cũ (trùng bản đã có), không phải bản mới")
        dich.write_bytes(bytes_)
        return dich

    def lay_link(self, url: str, tat_ca: bool, dich_goc: Path) -> list[Path]:
        """Mở một thread Muse (của tài khoản này) và tải video/ảnh trong đó về. tat_ca=False: chỉ video cuối (không có thì ảnh cuối)."""
        pg = self.pg
        pg.goto(url, wait_until="domcontentloaded", timeout=60000)
        han = time.time() + 40
        while time.time() < han:
            if self.dang_xuat():
                if not self.tu_dang_nhap():
                    raise DungTaiKhoan("mất đăng nhập Muse")
                pg.goto(url, wait_until="domcontentloaded", timeout=60000)
            if pg.locator(MEDIA["video"]).count() or pg.locator(MEDIA["anh"]).count():
                break
            self._cho(1500)
        self._cho(2500)
        ds = [("video", i) for i in range(pg.locator(MEDIA["video"]).count())]
        ds_anh = [("anh", i) for i in range(pg.locator(MEDIA["anh"]).count())]
        if not ds and not ds_anh:
            chu = (pg.evaluate(JS_HOI_THOAI) or "")[:4000]
            if re.search(r"(not found|doesn.?t exist|no longer available|don.?t have access|không tìm thấy|không có quyền)", chu, re.I):
                raise RuntimeError("thread không thuộc tài khoản này hoặc đã bị xoá")
            raise RuntimeError("không thấy video/ảnh nào trong thread (thread của tài khoản khác?)")
        chon = (ds + ds_anh) if tat_ca else ([ds[-1]] if ds else [ds_anh[-1]])
        ra = []
        for k, (loai, i) in enumerate(chon, 1):
            o = pg.locator(MEDIA[loai]).nth(i)
            du_lieu = (self._anh_ban_lon(o) if loai == "anh" else None) or o.evaluate(JS_TAI_MEDIA)
            if not du_lieu:
                continue
            kieu, b64 = du_lieu.split(",", 1)
            duoi = ".mp4" if "mp4" in kieu or ("video" in kieu and "webm" not in kieu) else ".webm" if "webm" in kieu                 else ".png" if "png" in kieu else ".webp" if "webp" in kieu else ".jpg"
            dich = dich_goc.with_name(dich_goc.name + (f"-{k}" if len(chon) > 1 else "") + duoi)
            dich.parent.mkdir(parents=True, exist_ok=True)
            dich.write_bytes(base64.b64decode(b64))
            ra.append(dich)
        if not ra:
            raise RuntimeError("không tải được tệp nào từ thread")
        self.da_dang_nhap = True
        return ra

    def _anh_ban_lon(self, o) -> str | None:
        """Chat chỉ hiện ảnh thu nhỏ; bấm vào ảnh mở trình xem có bản gốc."""
        try:
            nho = o.evaluate("e => { const m = e.matches('img') ? e : e.querySelector('img'); return m ? m.naturalWidth : 0 }") or 0
            o.click()
            for _ in range(10):
                self.pg.wait_for_timeout(1000)
                du = self.pg.evaluate(JS_ANH_LON, nho)
                if du:
                    return du
        except Exception:
            pass
        finally:
            try:
                self.pg.keyboard.press("Escape")
                self.pg.wait_for_timeout(800)
            except Exception:
                pass
        return None

    def chup(self, tep: Path) -> None:
        try:
            tep.parent.mkdir(parents=True, exist_ok=True)
            self.pg.screenshot(path=str(tep))
        except Exception:
            pass
