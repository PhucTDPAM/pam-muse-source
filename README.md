# Pam Muse

Pam Muse là ứng dụng Windows dùng nhiều tài khoản **Muse** (muse.ai) cùng lúc để tạo ảnh, tạo video, sửa video và tải nội dung theo link, chạy theo hàng đợi. Ứng dụng có giao diện web, phân quyền nhân sự, cho phép **nhóm bên ngoài** dùng chung qua internet, và mỗi nhóm có **máy chạy** riêng: tài khoản Muse của nhóm chạy trên máy của nhóm đó.

> Dùng AI agent (Antigravity, Claude Code, Cursor…)? Agent tự đọc `AGENTS.md`, trong đó có quy tắc an toàn và cách build/kiểm thử.

Tài liệu này dành cho người tiếp nhận và vận hành mã nguồn. Đọc hết mục 1–5 là đủ để chạy, build và phát hành. Mục 6 trở đi là tài liệu tham khảo khi cần sửa code.

---

## Mục lục

1. [Tổng quan](#1-tổng-quan)
2. [Cấu trúc thư mục](#2-cấu-trúc-thư-mục)
3. [Cài đặt môi trường phát triển](#3-cài-đặt-môi-trường-phát-triển)
4. [Chạy, build và phát hành](#4-chạy-build-và-phát-hành)
5. [Vận hành hằng ngày](#5-vận-hành-hằng-ngày)
6. [Kiến trúc](#6-kiến-trúc)
7. [Mô tả từng module](#7-mô-tả-từng-module)
8. [Phân quyền](#8-phân-quyền)
9. [Nhóm bên ngoài và máy chạy](#9-nhóm-bên-ngoài-và-máy-chạy)
10. [Truy cập từ xa (Cloudflare Tunnel)](#10-truy-cập-từ-xa-cloudflare-tunnel)
11. [Dữ liệu trong `data/`](#11-dữ-liệu-trong-data)
12. [Cài đặt (`cai-dat.json`)](#12-cài-đặt-cai-datjson)
13. [Danh sách API](#13-danh-sách-api)
14. [Tự động hoá Muse (`muse.py`)](#14-tự-động-hoá-muse-musepy)
15. [Tự cập nhật](#15-tự-cập-nhật)
16. [Bảo mật](#16-bảo-mật)
17. [Xử lý sự cố](#17-xử-lý-sự-cố)
18. [Quy ước code](#18-quy-ước-code)
19. [Việc nên làm tiếp](#19-việc-nên-làm-tiếp)

---

## 1. Tổng quan

| | |
|---|---|
| Nền tảng | Windows 10/11 (dùng PowerShell, WMI, lối tắt `.lnk`, khay hệ thống) |
| Ngôn ngữ | Python 3.12+ (đang dùng 3.14); giao diện là một trang HTML/JS thuần, không framework |
| Thư viện chính | Playwright (điều khiển trình duyệt), pystray + Pillow (biểu tượng khay ở chế độ máy chạy), PyInstaller (đóng gói exe) |
| Máy chủ | `http.server` (ThreadingHTTPServer) của Python, cổng **8797**; chế độ máy chạy dùng cổng **8796** |
| Lưu trữ | Các tệp JSON / JSONL trong `data/`, không dùng cơ sở dữ liệu |
| Truy cập từ xa | Cloudflare Tunnel (`cloudflared`), app tự bật kèm |
| Phiên bản hiện tại | `PHIEN_BAN` trong `src/cap_nhat.py` (hiện là 1.0.2) |

**Chức năng chính:**
- **Tạo ảnh**, **tạo video** (có hoặc không có ảnh mở đầu), **sửa video**, **dán link** để tải nội dung về.
- **Hàng đợi liên tục.** N tài khoản chạy song song, mỗi tài khoản làm một mục một lúc. Mục lỗi được thử lại, ưu tiên tài khoản khác. Tài khoản hết lượt, mất đăng nhập hoặc gặp CAPTCHA thì chỉ tài khoản đó dừng.
- **Dự án và thư viện:** mỗi dự án có thư viện nhân vật / đạo cụ / bối cảnh, dùng trong prompt bằng thẻ `@ten_the`. Thư viện còn có phong cách và mẫu prompt.
- **Quản lý tài khoản Muse:** cookie, proxy, trình duyệt, vai trò (ảnh / video / Sếp), kiểm tra đăng nhập và IP, đăng nhập thủ công.
- **Phân quyền:** chủ máy, quản trị, nhân sự, admin nhóm bên ngoài. Bật/tắt từng chức năng cho nhóm và cho từng người.
- **Máy chạy cho nhóm bên ngoài:** tệp exe chạy ẩn ở khay trên máy của nhóm, nhận việc của nhóm từ máy chủ và gửi kết quả về.

---

## 2. Cấu trúc thư mục

```
DP Muse/
├─ src/                     Mã nguồn Python
│  ├─ app.py                Máy chủ HTTP, API, phân quyền, đường hầm, điểm vào
│  ├─ dieu_phoi.py          Hàng đợi và điều phối tài khoản (lõi nghiệp vụ)
│  ├─ muse.py               Điều khiển trang Muse bằng Playwright
│  ├─ kho.py                Đọc/ghi dữ liệu, cài đặt, lượt dùng, cookie/proxy
│  ├─ nguoi_dung.py         Người dùng, phiên đăng nhập, nhóm, quyền, khoá máy chạy
│  ├─ may_chay.py           Chế độ máy chạy (khay hệ thống)
│  ├─ trinh_duyet.py        Dò trình duyệt trên máy, tải Chromium
│  └─ cap_nhat.py           Tự cập nhật từ GitHub Releases
├─ web/                     Giao diện: index.html (toàn bộ HTML + CSS + JS), logo, linh vật
├─ build/
│  ├─ Build exe.bat         Build exe, thay bản đang chạy, đóng gói bộ cài máy chạy
│  ├─ ve_logo.py            Script vẽ logo (tham khảo)
│  └─ assets/               logo.ico, ảnh logo gốc, logo cũ (luu-tru/)
├─ Chay tu ma nguon.bat     Chạy app từ mã nguồn
├─ requirements.txt
├─ README.md
├─ AGENTS.md              Hướng dẫn cho AI agent (Antigravity, Claude Code, Cursor…)
└─ CLAUDE.md, GEMINI.md, .agent/rules/   Trỏ về AGENTS.md cho từng công cụ

Không có trong repo (sinh ra khi chạy, đã chặn bằng .gitignore):
├─ Pam Muse.exe, _app/      Bản build (PyInstaller onedir)
├─ data/                    Dữ liệu thật: tài khoản, cookie, người dùng, hàng đợi…  ← BÍ MẬT
└─ output/                  Ảnh / video đã tạo, theo dự án
```

Mọi đường dẫn đều tính từ **thư mục gốc** (`kho.GOC`):
- **Chạy từ mã nguồn:** thư mục cha của `src/`.
- **Chạy bản exe:** thư mục chứa `Pam Muse.exe`.

Vì vậy `data/`, `output/` và `web/` luôn nằm cạnh exe hoặc cạnh `src/`.

---

## 3. Cài đặt môi trường phát triển

**Yêu cầu:** Windows 10/11, Python 3.12+ (đã tick *Add to PATH*) và Git.

```bat
git clone <repo này>
cd <thư mục repo>
python -m pip install -r requirements.txt
python -m playwright install chromium
```

Cài thêm (không bắt buộc):
- **Trình duyệt thật** (Chrome / Edge / Cốc Cốc / Brave…). App tự dò, xem `trinh_duyet.py`. Dùng trình duyệt thật ít bị Muse nghi ngờ hơn Chromium.
- **cloudflared**, nếu cần truy cập từ xa. Xem [mục 10](#10-truy-cập-từ-xa-cloudflare-tunnel).

Lần chạy đầu, app tự tạo `data/` và `output/` với dữ liệu trống: chưa có tài khoản Muse, chưa có người dùng.

---

## 4. Chạy, build và phát hành

### Chạy từ mã nguồn
```bat
Chay tu ma nguon.bat
:: hoặc
python -B src\app.py              :: mở máy chủ + cửa sổ giao diện
python -B src\app.py --khong-mo   :: chỉ chạy máy chủ
```
- Giao diện: http://127.0.0.1:8797. Mở từ chính máy chủ thì được coi là **chủ máy** (quyền quản trị, không cần đăng nhập).
- Biến môi trường `DPMUSE_PORT` đổi được cổng.
- Khi khởi động, app **tự đóng bản cũ** đang chạy: gọi `/api/tat`, đóng cửa sổ giao diện mồ côi và cửa sổ console của bat. Muốn chạy bản thử song song thì đặt cổng khác.

### Build exe
```bat
build\Build exe.bat
```
Script làm lần lượt:
1. Chạy PyInstaller `--onedir --windowed --contents-directory _app --paths src src\app.py` (thư mục tạm trong `%TEMP%`).
2. Tắt Pam Muse đang chạy, thay `_app\` và `Pam Muse.exe` ở thư mục gốc.
3. Đóng gói **bộ cài máy chạy** `data\goi-may-chay.zip` (exe + `_app` + tệp đánh dấu `_app\chi-may-chay`). Admin nhóm tải bộ này trên web.
4. Mở lại app.

> Chỉ sửa `web/` thì **không cần build**: máy chủ đọc `web/index.html` từ đĩa, người dùng bấm F5 là thấy.
> Sửa `src/` thì phải build lại, nếu không bản exe vẫn chạy code cũ.

Nên build khi **hàng đợi đang rảnh**. Tắt app giữa chừng thì mục đang làm sẽ được trả về hàng đợi và làm lại.

### Phát hành bản mới (tự cập nhật cho máy người dùng)
Bản chạy được phát hành ở repo **public** `PhucTDPAM/pam-muse` (`REPO` trong `cap_nhat.py`). Repo đó chỉ có README và Release, không có mã nguồn.
1. Tăng `PHIEN_BAN` trong `src/cap_nhat.py`, ví dụ `1.0.3`.
2. Build exe.
3. Tạo một thư mục sạch chỉ gồm `Pam Muse.exe`, `_app/`, `web/`. **Không** đưa `data/` hay `output/` vào.
4. Chạy thử exe trong thư mục sạch đó (0 tài khoản).
5. Nén thành `Pam-Muse-v1.0.3.zip`, rồi:
   ```bat
   gh release create v1.0.3 Pam-Muse-v1.0.3.zip -R PhucTDPAM/pam-muse -t "v1.0.3" -n "Ghi chú thay đổi"
   ```
   Tag phải đúng `v` + `PHIEN_BAN`, nếu không app trên máy người dùng không nhận ra bản mới.

Khi bàn giao, nên chuyển repo phát hành sang tài khoản hoặc tổ chức của công ty rồi sửa `REPO`. Xem [mục 15](#15-tự-cập-nhật).

---

## 5. Vận hành hằng ngày

**Máy chủ** là máy chạy Pam Muse chính. Máy này phải luôn bật, vì hàng đợi, dữ liệu và đường link online đều nằm ở đây.

| Việc | Ở đâu |
|---|---|
| Thêm tài khoản Muse | Trang **Tài khoản** → *Thêm tài khoản*: dán cookie (JSON của Cookie-Editor / EditThisCookie, Netscape `cookies.txt` hoặc chuỗi `a=1; b=2`) và proxy (nếu có) |
| Kiểm tra đăng nhập / IP | Tick tài khoản → *Kiểm tra* / *Kiểm tra IP* |
| Đăng nhập lại khi cookie hỏng | Menu tài khoản → mở trình duyệt đăng nhập tay, xong thì đóng cửa sổ |
| Số tài khoản chạy cùng lúc | Thanh trên trang **Tạo**: nút − / +, hoặc bấm vào số để nhập (không giới hạn trên) |
| Tạo ảnh / video / sửa video / dán link | Thanh bên trái → chọn chức năng → nhập prompt → thêm vào hàng đợi |
| Thao tác với mục trong hàng đợi | **Chuột phải** vào mục: sửa ảnh, tải về, sao chép prompt, dừng, duyệt → làm video, tạo lại, xoá |
| Thư viện nhân vật / đạo cụ / bối cảnh | Trang Tạo → Thư viện; dùng trong prompt bằng `@ten_the`. Nút *Rút gọn tên thẻ* đổi tên dài thành tên ngắn |
| Người dùng, nhóm, quyền | Trang **Quản trị** |
| Cài đặt (giãn cách, nghỉ, thời gian chờ, mẫu prompt, thư mục lưu video, truy cập mạng) | Trang **Cài đặt** |

Kết quả lưu ở `output/<dự án>/[<tập>/]`. Nếu bật *Lưu video về*, video hoàn thiện được chép thêm vào thư mục đó.

---

## 6. Kiến trúc

```
                 ┌───────────────────────────── Máy chủ (Windows) ─────────────────────────────┐
 Trình duyệt ──► │ app.py  ThreadingHTTPServer :8797                                            │
 (web/index.html)│   ├─ phục vụ web/, /tep (ảnh/video trong output/)                            │
 poll 2 giây     │   ├─ /api/*  → phân quyền (nguoi_dung) → kho / dieu_phoi                     │
                 │   └─ /api/may/* ◄─────────── máy chạy của nhóm (X-Pam-May: khoá)            │
                 │ dieu_phoi.py  DieuPhoi (singleton `dp`)                                      │
                 │   ├─ hàng đợi data/hang-doi.json                                             │
                 │   ├─ mỗi tài khoản nội bộ = 1 luồng `_tho` ── muse.PhienMuse (Playwright)    │
                 │   └─ việc của nhóm bên ngoài: chờ máy chạy của nhóm nhận (`may_nhan`)        │
                 │ kho.py  JSON trong data/ (khoá threading.Lock)                               │
                 │ cloudflared (tuỳ chọn) ──► https://<tên miền>                                │
                 └──────────────────────────────────────────────────────────────────────────────┘
                                      ▲  HTTPS (qua tunnel)
                 ┌────────────────────┴──── Máy chạy của nhóm (Windows) ────────────────────────┐
                 │ Pam Muse.exe (bản có _app/chi-may-chay) → may_chay.main()                    │
                 │   ├─ khay hệ thống + trang trạng thái :8796                                  │
                 │   ├─ nhịp 5 giây /api/may/nhip, đồng bộ tài khoản + cookie                   │
                 │   └─ mỗi tài khoản của nhóm = 1 luồng → muse.PhienMuse → gửi tệp kết quả về │
                 └──────────────────────────────────────────────────────────────────────────────┘
```

**Luồng một mục:**
1. Giao diện gọi `POST /api/hang/them`.
2. `DieuPhoi.them()` tạo mục `cho` (chờ) và ghi `hang-doi.json`.
3. `chay()` mở luồng cho các tài khoản rảnh. Mỗi luồng `_tho` lặp: `_lay_muc` → `muse.PhienMuse.tao(...)` → lưu tệp vào `output/` → `xong` → nghỉ giãn cách → lấy mục tiếp.
4. Giao diện hỏi `/api/trang-thai` mỗi 2 giây để vẽ lại.

**Trạng thái mục:** `cho` → `dang` → `xong` / `loi`; `dung` là bị dừng. Ảnh chờ duyệt để làm video có trường `duyet` (`null` = chưa duyệt, `true` = đã duyệt, sẽ sinh mục video).

---

## 7. Mô tả từng module

### `src/app.py`
- **Khởi động** (`main`):
  - Nếu là bản exe có `_app/chi-may-chay`, hoặc có `may-chay.json` cạnh exe, thì chuyển sang `may_chay.main()` (chế độ máy chạy, không mở giao diện).
  - Còn lại: đóng bản cũ (`dong_ban_cu`), mở máy chủ, bật tunnel nếu đã cấu hình, mở cửa sổ giao diện (Chromium/Edge `--app`).
- **`Xu_ly` (BaseHTTPRequestHandler):**
  - `do_GET`: phục vụ `web/`, tệp kết quả `/tep?p=<đường dẫn>` (chỉ trong `output/`, `data/tai-khoan/`, `data/tham-chieu/`, kiểm tra quyền theo dự án) và `/api/trang-thai`.
  - `do_POST`: các API JSON. Tải tệp lên bằng body nhị phân và tên trong query.
  - `_nd()`: xác định người gọi.
    - Gọi từ `127.0.0.1` mà không qua tunnel: **chủ máy**.
    - Còn lại: đọc cookie phiên, và bắt buộc đã bật *Truy cập mạng*.
- **`_api`:** API chung. Nhân sự chỉ được gọi các API trong `NS_CHO_PHEP`. Người thuộc nhóm bên ngoài bị chặn những chức năng không có trong `nd["quyen"]`.
- **`_api_qt` / `_api_qtn`:** quản trị (người dùng, nhóm, quyền, khoá và bộ cài máy chạy).
- **`_api_tk_nhom`:** admin nhóm quản lý tài khoản Muse của nhóm mình.
- **`_api_may`:** giao thức máy chạy ([mục 9](#9-nhóm-bên-ngoài-và-máy-chạy)).
- **`_loc_trang_thai`:** lọc `/api/trang-thai` theo người xem. Nhân sự chỉ thấy dự án của mình. Admin nhóm thấy thêm tài khoản Muse của nhóm. Không bao giờ trả giá trị cookie.
- **Tunnel:** `chay_duong_ham()` chạy `cloudflared tunnel run` kèm app, nhật ký ở `data/duong-ham.log`.

### `src/dieu_phoi.py` — lớp `DieuPhoi` (một đối tượng `dp` dùng chung)
| Hàm | Việc |
|---|---|
| `them(yc)` | Tạo mục từ yêu cầu: tách nhiều prompt, gắn ảnh kèm, thẻ thư viện `@…`, phong cách, tỉ lệ, thời lượng. Việc của nội bộ thì gọi `chay()`; việc của nhóm thì chờ máy chạy |
| `chay(tu_dong)` | Chọn tài khoản rảnh (đúng vai trò, còn lượt, chưa bị chặn), tối đa `so_luong` tài khoản **cho mỗi nhóm**, mở luồng `_tho` lệch giờ `lech_khoi_dong` |
| `_tho(tk, tre)` | Vòng đời một tài khoản: mở `PhienMuse`, kiểm tra đăng nhập, làm từng mục, nghỉ ngắn/dài, xử lý `HetLuot` / `DungTaiKhoan` / `ChanVideo` / CAPTCHA |
| `_lay_muc` | Lấy mục kế tiếp hợp với tài khoản (vai trò, `tk_rieng`, `loai_tru`, lần thử) |
| `_tao_muc` | Ghép prompt cuối từ mẫu trong cài đặt + thư viện + phong cách |
| `lam_lai`, `xoa`, `duyet`, `dung_muc`, `dung_lai`, `ban_cu`, `khoi_phuc` | Thao tác trên hàng đợi và các bản cũ của một mục |
| `kiem_tra`, `thu_video`, `mo_tay` | Kiểm tra đăng nhập / IP, thử khả năng tạo video, mở trình duyệt đăng nhập tay |
| `may_nhip`, `may_nhan`, `may_tien_do`, `may_xong`, `may_loi` | Phía máy chủ của giao thức máy chạy |
| `_hoi_sep` | Tài khoản vai trò **Sếp**: khi Muse hỏi lại hoặc từ chối, hỏi tài khoản Sếp để chọn cách trả lời |
| `trang_thai()` | Ảnh chụp trạng thái cho giao diện. Gộp cả trạng thái từ máy chạy của nhóm |

Hàng đợi được ghi xuống đĩa sau mỗi thay đổi, nên mở lại app vẫn còn. Mục đang `dang` lúc tắt app sẽ được trả về `cho`.

### `src/muse.py` — lớp `PhienMuse`
Một phiên Playwright cho một tài khoản: trình duyệt thật hoặc Chromium, hồ sơ riêng ở `data/tai-khoan/<id>/`, cookie, proxy.
- `mo()` / `dong()`
- `kiem_dang_nhap()`
- `tao(loai, prompt, kem, ...)`: gửi prompt + tệp đính kèm, chờ kết quả, tải về. Báo tiến độ qua callback.
- `lay_link(url)`

Các lỗi được phân loại bằng ngoại lệ:
- `HetLuot`: hết lượt trong ngày.
- `DungTaiKhoan`: mất đăng nhập, CAPTCHA, token bị từ chối.
- `ChanVideo`: video bị chặn theo khu vực hoặc tài khoản.
- `DaDung`: người dùng bấm dừng.

Selector và mẫu nhận diện lỗi nằm ở đầu tệp (`MAU_*`). Muse đổi giao diện thì sửa ở đây. Xem [mục 14](#14-tự-động-hoá-muse-musepy).

### `src/kho.py`
- Hằng đường dẫn (`GOC`, `DATA`, `OUTPUT`, `TEP_*`) và `CAI_DAT_MAC_DINH`.
- Tài khoản: `ds_tai_khoan`, `luu_tk`, `xoa_tk`, `gan_proxy`, `tk_cong_khai` (bản gửi lên giao diện: bỏ cookie, che mật khẩu proxy).
- Cookie: `doc_cookie` đọc nhiều định dạng. Proxy: `doc_proxy` nhận `host:port`, `host:port:user:pass`, `user:pass@host:port`, `http(s)/socks5://…`.
- Lượt dùng trong ngày: `con_luot`, `dem_luot`, `chan_video_hom_nay`.
- Dự án và thư viện: `ds_du_an`, `tv_*` (thẻ nhân vật / đạo cụ / bối cảnh), phong cách `pc_*`.
- Ghi JSON an toàn: ghi ra tệp tạm rồi thay thế, có khoá `_khoa`.

### `src/nguoi_dung.py`
- Người dùng: mật khẩu băm **PBKDF2-SHA256** (200.000 vòng, muối riêng). Phiên đăng nhập là token ngẫu nhiên, hạn 30 ngày (`HAN_PHIEN`), lưu ở `phien-dang-nhap.json`.
- Vai trò: `quan_tri`, `nhan_su`, `qt_nhom` (admin nhóm). Chủ máy là `CHU_MAY`, chỉ có khi truy cập từ chính máy chủ.
- `vung(nd)`: tiền tố dự án mà người dùng được thấy. Nhân sự thấy dự án của mình, nhóm thấy dự án của nhóm.
- Nhóm bên ngoài: `tao_nhom`, `ds_nhom`, `quyen_nhom` / `dat_quyen_nhom`. Quyền từng người: `quyen_nd` (giao của quyền nhóm và `quyen_rieng`) / `dat_quyen_nd`.
- Khoá máy chạy: `tao_khoa_may` (sinh `pm_…`, chỉ lưu SHA-256) và `nhom_theo_khoa`.
- Nhật ký hoạt động: `ghi_hd` → `hoat-dong.jsonl`.

### `src/may_chay.py`
Chế độ máy chạy, chạy trên máy của nhóm bên ngoài. Chi tiết ở [mục 9](#9-nhóm-bên-ngoài-và-máy-chạy).

### `src/trinh_duyet.py`
Dò các trình duyệt nhân Chromium đã cài (Chrome, Edge, Brave, Cốc Cốc, Vivaldi, Opera) và Chromium của Playwright. Tải Chromium nếu thiếu: ở bản exe, gọi thẳng driver Playwright đóng gói kèm.

### `src/cap_nhat.py`
Kiểm tra GitHub Releases. Xem [mục 15](#15-tự-cập-nhật).

### `web/index.html`
Toàn bộ giao diện nằm trong một tệp: CSS biến màu (sáng/tối), biểu tượng SVG `<symbol>`, JS thuần.
- `tai()` gọi `/api/trang-thai` mỗi 2 giây rồi gọi các hàm `ve*()` để vẽ.
- Trang: `chay` (Tạo), `tk` (Tài khoản), `cd` (Cài đặt), `qt` (Quản trị).
- Hàm tiện ích: `api(url, body)`, `lam(fn)` (chặn bấm trùng, hiện lỗi), `bao(msg, loi)` (toast), `esc()`.

---

## 8. Phân quyền

| Vai trò | Ai | Thấy / làm được |
|---|---|---|
| **Chủ máy** | Người mở giao diện ngay trên máy chủ (`127.0.0.1`, không qua tunnel) | Toàn quyền, không cần đăng nhập |
| **Quản trị** (`quan_tri`) | Tài khoản do chủ máy tạo | Như chủ máy khi truy cập từ xa: tài khoản Muse, cài đặt, quản trị |
| **Nhân sự** (`nhan_su`) nội bộ | Nhân viên | Chỉ trang Tạo và hàng đợi; chỉ thấy dự án của mình; không thấy tài khoản Muse |
| **Admin nhóm** (`qt_nhom`) | Đại diện nhóm bên ngoài | Quản trị người dùng của nhóm, tài khoản Muse của nhóm, máy chạy của nhóm |
| **Nhân sự của nhóm** | Người dùng thuộc nhóm | Chỉ những chức năng nhóm và chính họ được mở |

**Quyền chức năng** (`QUYEN = anh, video, sua_video, link`):
- Chủ máy hoặc quản trị đặt quyền cho từng nhóm ở **Quản trị → Nhóm bên ngoài**. Mặc định nhóm chỉ được `anh`.
- Bấm tên nhóm sẽ thấy danh sách nhân sự. Chủ máy có thể **thu hẹp** quyền từng người (`quyen_rieng`).
- Admin nhóm **không** tự đổi được quyền.
- Quyền hiệu lực = quyền của nhóm ∩ quyền riêng. Máy chủ kiểm tra lại ở API, nên ẩn nút trên giao diện chỉ là phần hiển thị.

---

## 9. Nhóm bên ngoài và máy chạy

**Ý tưởng:** nhóm bên ngoài dùng giao diện web của máy chủ (qua tunnel). Ảnh và video của nhóm được tạo **trên máy của nhóm**, bằng tài khoản Muse và mạng của nhóm. Máy chủ chỉ giữ hàng đợi, phân quyền và lưu kết quả.

**Quy trình cho một nhóm mới:**
1. Chủ máy vào **Quản trị → Nhóm bên ngoài → Thêm nhóm**: tên nhóm và tài khoản admin nhóm. Tick chức năng được dùng.
2. Admin nhóm đăng nhập web:
   - thêm tài khoản Muse của nhóm (dán cookie);
   - vào **Máy chạy của nhóm** → **Tải bộ cài máy chạy**. Tệp zip tải về đã kèm `may-chay.json` (địa chỉ máy chủ + khoá).
3. Trên máy của nhóm: giải nén, mở `Pam Muse.exe`.
   - App chạy ẩn, có biểu tượng chữ **P** ở khay (chấm xanh = đã kết nối).
   - Lần đầu, app tự tạo lối tắt trong thư mục Startup, nên tự chạy khi bật máy.
4. Mỗi lần bấm *Tải bộ cài* sẽ tạo **khoá mới**, khoá cũ mất hiệu lực. Muốn cập nhật thì giải nén bộ mới đè lên bộ cũ.

**Giao thức** (máy chạy → máy chủ, header `X-Pam-May: <khoá>`; máy chủ chỉ lưu SHA-256 của khoá):

| API | Việc |
|---|---|
| `POST /api/may/nhip` | 5 giây/lần. Gửi phiên bản và trạng thái từng tài khoản (đang làm, %, nghỉ, số ảnh trong phiên…). Nhận danh sách tài khoản của nhóm, cài đặt, yêu cầu kiểm tra (`yeu_cau_kiem`) và yêu cầu mở cửa sổ đăng nhập (`yeu_cau_mo`) |
| `POST /api/may/cookie` | Lấy cookie của một tài khoản nhóm |
| `POST /api/may/cookie-len` | Gửi cookie mới sau khi đăng nhập thủ công |
| `POST /api/may/tk` | Báo kết quả kiểm tra đăng nhập của tài khoản |
| `POST /api/may/nhan` | Nhận một mục cho tài khoản (đúng loại, còn lượt). Trả về prompt, loại, danh sách tệp kèm |
| `GET /api/may/tep` | Tải tệp đính kèm của mục |
| `POST /api/may/tien-do` | Báo % và ghi chú |
| `POST /api/may/xong` | Gửi tệp kết quả (body nhị phân, tối đa 95 MB vì giới hạn 100 MB của Cloudflare). Mục ra nhiều tệp thì gửi với `i`/`n` |
| `POST /api/may/loi` | Báo lỗi theo `kieu`: `het_luot`, `dang_nhap`, `chan_video`, `loi`… Máy chủ quyết định thử lại hay chuyển tài khoản |

**Chế độ máy chạy nhận biết thế nào:** bản exe có tệp `_app/chi-may-chay` thì luôn chạy chế độ máy chạy và không bao giờ mở giao diện. Bản exe thường có `may-chay.json` cạnh nó cũng chạy chế độ này, trừ khi mở với `--giao-dien`.

**Trang trạng thái** của máy chạy: http://127.0.0.1:8796. Trang này cho xem kết nối, tài khoản và nhật ký, có nút tắt và ô tự chạy khi bật máy.

---

## 10. Truy cập từ xa (Cloudflare Tunnel)

1. Cài `cloudflared` vào `Program Files\cloudflared\`.
2. Đăng nhập và tạo tunnel trên máy chủ:
   ```bat
   cloudflared tunnel login
   cloudflared tunnel create pam-muse
   cloudflared tunnel route dns pam-muse muse.<tên-miền-của-công-ty>
   ```
3. Tạo `%USERPROFILE%\.cloudflared\config.yml`:
   ```yaml
   tunnel: <TUNNEL-ID>
   credentials-file: C:\Users\<user>\.cloudflared\<TUNNEL-ID>.json
   ingress:
     - hostname: muse.<tên-miền-của-công-ty>
       service: http://127.0.0.1:8797
     - service: http_status:404
   ```
4. Trong app vào **Quản trị** (hoặc Cài đặt), bật **Truy cập mạng**. App tự chạy `cloudflared tunnel run` kèm theo và tắt cùng app.

> Thư mục `.cloudflared` chứa thông tin xác thực của tunnel. **Không** đưa vào repo. Khi bàn giao, công ty nên tạo tunnel và tên miền riêng.
> Tên miền tunnel hiện tại là của người phát triển. Sau khi đổi sang tên miền mới, các máy chạy của nhóm phải tải lại bộ cài, vì `may-chay.json` lưu địa chỉ máy chủ.

Truy cập qua tunnel **luôn phải đăng nhập**. Chỉ truy cập trực tiếp `127.0.0.1` mới là chủ máy.

---

## 11. Dữ liệu trong `data/`

| Tệp / thư mục | Nội dung | Ghi chú |
|---|---|---|
| `tai-khoan.json` | Danh sách tài khoản Muse: `id, ten, bat, vai_tro (""/anh/video/sep), nhom, nhan_vien, proxy, trinh_duyet, dang_nhap, kiem_luc, loi_kiem, chan_video, het_luot_ngay, ip, quoc_gia, uu_tien, yeu_cau_kiem, yeu_cau_mo…` | Có mật khẩu proxy |
| `tai-khoan/<id>/` | Hồ sơ trình duyệt và **cookie** của từng tài khoản | **Bí mật** |
| `cai-dat.json` | Cài đặt ([mục 12](#12-cài-đặt-cai-datjson)) | |
| `hang-doi.json` | Hàng đợi: `id, so, du_an, loai (anh/video/sua_video/link), prompt, kem, trang_thai, tk, tk_rieng, lan_thu, pt, tep, ds_tep, ghi_chu, ty_le, giay, phong_cach, duyet, tao_luc, xong_luc…` | |
| `luot.json` | Số lượt đã dùng hôm nay của từng tài khoản, theo loại | |
| `thu-vien.json` | Thư viện thẻ theo dự án (nhân vật / đạo cụ / bối cảnh) | |
| `phong-cach.json` | Phong cách và mẫu prompt | |
| `nguoi-dung.json` | Người dùng: `id, ten, ten_dn, vai_tro, nhom, bam, muoi, bat, quyen_rieng, dang_nhap_cuoi` | Chỉ có mật khẩu đã băm |
| `phien-dang-nhap.json` | Token phiên đăng nhập web | **Bí mật** |
| `nhom.json` | Nhóm bên ngoài: `id, ten, quyen, khoa_may (SHA-256), khoa_may_luc` | |
| `hoat-dong.jsonl` | Nhật ký hoạt động người dùng (đăng nhập, tạo, quản trị…) | |
| `nhat-ky.log`, `app.log`, `duong-ham.log` | Nhật ký điều phối, app (bản exe) và tunnel | |
| `tham-chieu/` | Tệp người dùng tải lên làm ảnh/video tham chiếu | |
| `cua-so/` | Hồ sơ trình duyệt của cửa sổ giao diện | |
| `goi-may-chay.zip` | Bộ cài máy chạy gốc (do `Build exe.bat` tạo) | |

**Sao lưu:** chép toàn bộ `data/` (và `output/` nếu cần giữ kết quả) khi app đã tắt. **Chuyển máy chủ:** chép `Pam Muse.exe`, `_app/`, `web/`, `data/`, `output/` sang máy mới, cài cloudflared và cấu hình tunnel.

---

## 12. Cài đặt (`cai-dat.json`)

Giá trị mặc định nằm ở `kho.CAI_DAT_MAC_DINH`:

| Khoá | Mặc định | Ý nghĩa |
|---|---|---|
| `so_luong` | 3 | Số tài khoản chạy cùng lúc, tính riêng cho nội bộ và cho từng nhóm. Không có giới hạn trên |
| `gian_cach` | [3, 3] | Giây nghỉ giữa hai mục của cùng một tài khoản (ngẫu nhiên trong khoảng) |
| `lech_khoi_dong` | [3, 3] | Giây lệch giữa lúc các tài khoản bắt đầu |
| `nghi_sau`, `nghi` | 0, [180, 300] | Sau N mục thì nghỉ dài (0 = không nghỉ dài) |
| `so_lan_thu` | 2 | Số lần thử tối đa cho một mục |
| `cho_anh`, `cho_video` | 600, 900 | Giây chờ tối đa cho một ảnh / một video |
| `cua_so` | `an` | Cửa sổ trình duyệt Muse: `an` (ẩn) / `thu_nho` / `hien` |
| `trinh_duyet` | `tu_dong` | `chrome`, `msedge`, `brave`, `coccoc`, `vivaldi`, `opera`, `chromium` |
| `tu_chuyen` | true | Hết lượt thì chuyển mục sang tài khoản khác |
| `mo_mang` | false | Cho phép truy cập từ máy khác / qua tunnel (phải đăng nhập) |
| `sep_chon_phuong_an` | false | Tài khoản Sếp được chọn phương án Muse đề xuất khi Muse từ chối |
| `thu_muc_video`, `video_theo_du_an` | "", true | Chép video hoàn thiện ra thư mục ngoài, chia theo dự án |
| `url` | `https://muse.ai/thread/new` | Trang Muse để tạo |
| `mau_*` | | Mẫu prompt gửi Muse cho từng loại (`{prompt}`, `{ty_le}`, `{giay}`) |

---

## 13. Danh sách API

Mọi API trả về JSON. Lỗi trả `{"loi": "..."}` với mã 4xx/5xx. Gọi từ xa thì cần cookie phiên (đăng nhập qua `/api/dang-nhap`).

| Nhóm | Endpoint |
|---|---|
| Phiên | `/api/dang-nhap`, `/api/dang-xuat`, `/api/doi-mat-khau`, `/api/toi` |
| Trạng thái | `GET /api/trang-thai` (đã lọc theo người xem) |
| Hàng đợi | `/api/hang/them`, `/api/hang/chay`, `/api/chay`, `/api/dung`, `/api/hang/dung-muc`, `/api/hang/lam-lai`, `/api/hang/lam-lai-loi`, `/api/hang/xoa`, `/api/hang/duyet`, `/api/hang/ban-cu`, `/api/hang/khoi-phuc`, `/api/chep-video-xong` |
| Tệp | `/api/tai-len`, `/api/tai-len-tep`, `GET /tep?p=…`, `/api/mo-tep`, `/api/mo-thu-muc`, `/api/chon-thu-muc` (chỉ chủ máy) |
| Dự án / thư viện | `/api/du-an/tao`, `/api/thu-vien/them`, `/api/thu-vien/sua`, `/api/thu-vien/xoa`, `/api/phong-cach/luu`, `/api/phong-cach/khoi-phuc` |
| Tài khoản Muse | `/api/tk/luu`, `/api/tk/xoa`, `/api/tk/loat`, `/api/tk/kiem-tra`, `/api/tk/thu-video`, `/api/tk/gan-proxy`, `/api/tk/mo`, `/api/tk/phien-rieng`, `/api/tk/xoa-ho-so` |
| Cài đặt / hệ thống | `/api/cai-dat`, `/api/xoa-nhat-ky`, `/api/trinh-duyet/quet`, `/api/trinh-duyet/tai`, `/api/dong-trinh-duyet`, `/api/cap-nhat`, `/api/cap-nhat/kiem`, `/api/tat` |
| Quản trị | `/api/qt/tong-quan`, `/api/qt/nd/tao`, `/api/qt/nd/sua`, `/api/qt/nd/xoa`, `/api/qt/nd/quyen`, `/api/qt/nhom/tao`, `/api/qt/nhom/xoa`, `/api/qt/nhom/quyen`, `/api/qt/mang`, `/api/qt/may/khoa`, `/api/qt/may/goi` |
| Máy chạy | `/api/may/*` ([mục 9](#9-nhóm-bên-ngoài-và-máy-chạy)) |

Muốn biết chi tiết tham số, xem nhánh tương ứng trong `app.py` (tìm chuỗi endpoint).

---

## 14. Tự động hoá Muse (`muse.py`)

- Mỗi tài khoản có một hồ sơ trình duyệt riêng (`data/tai-khoan/<id>/`). App nạp cookie và đặt proxy cho Playwright (`launch_persistent_context`).
- **Gửi việc:** mở `url`, chọn chế độ (ảnh / video), đính kèm tệp, gõ prompt, gửi. Sau đó theo dõi phản hồi trên trang và các request mạng cho tới khi có ảnh/video, rồi tải về.
- **Nhận diện tình huống:** dùng các danh sách regex `MAU_*` ở đầu tệp:
  - hết lượt (`out of credits…`);
  - mất đăng nhập;
  - CAPTCHA;
  - video bị chặn theo khu vực;
  - Muse hỏi lại hoặc từ chối: chuyển cho tài khoản Sếp nếu có.
- **Token phiên:** theo dõi `/api/hatch/token`. Bị trả 401 liên tục nghĩa là proxy hoặc IP bị chặn, khi đó dừng tài khoản (`DungTaiKhoan`).
- **Khi Muse đổi giao diện:**
  1. Bật `cua_so = hien` trong Cài đặt để xem trình duyệt.
  2. Chạy thử một mục.
  3. Sửa selector hoặc regex tương ứng trong `muse.py`, rồi build lại.

> Lưu ý: tự động hoá dựa trên giao diện web của Muse, không phải API chính thức, nên có thể hỏng khi Muse cập nhật. Việc dùng nhiều tài khoản và tự động hoá cần tuân thủ điều khoản sử dụng của Muse.

---

## 15. Tự cập nhật

- `cap_nhat.py` đọc `https://api.github.com/repos/<REPO>/releases/latest`. Nếu tag mới hơn `PHIEN_BAN`, giao diện báo có bản mới.
- Người dùng đồng ý thì app tải zip về rồi chạy một script PowerShell (tạo qua WMI để sống sót khi app thoát). Script chờ app tắt, thay `_app/`, `web/`, exe rồi mở lại app.
- **Không bao giờ tự cập nhật** khi chạy từ mã nguồn, hoặc khi thư mục có `src/app.py`. Nhờ vậy máy phát triển không bị ghi đè.
- Máy chạy của nhóm **không** tự cập nhật. Nhóm phải tải lại bộ cài trên web.
- Khi bàn giao: chuyển hoặc tạo repo phát hành của công ty, sửa `REPO` trong `cap_nhat.py`, phát hành một bản mới từ repo cũ để các máy cập nhật sang bản trỏ về repo mới.

---

## 16. Bảo mật

- **Không commit `data/`.** Thư mục này chứa cookie Muse, mật khẩu proxy, token phiên và khoá máy chạy (dạng băm). `.gitignore` đã chặn.
- Giao diện không bao giờ nhận giá trị cookie (`tk_cong_khai`), và mật khẩu proxy bị che.
- Mật khẩu người dùng băm PBKDF2-SHA256 200k vòng. Cookie phiên `pm_phien` có `HttpOnly`, `SameSite=Strict`, thêm `Secure` khi truy cập qua HTTPS.
- Truy cập từ xa bắt buộc bật `mo_mang` và đăng nhập. Request có header trung gian (`Cf-Connecting-Ip`, `X-Forwarded-For`, `X-Real-Ip`, `Forwarded`) không bao giờ được coi là chủ máy, kể cả khi đến từ 127.0.0.1.
- Các API thao tác trên máy chủ (mở tệp, chọn thư mục, tắt app, tải Chromium) chỉ dành cho chủ máy.
- Khoá máy chạy chỉ lưu dạng SHA-256. Tạo khoá mới thì khoá cũ hết hiệu lực ngay.
- Tệp phục vụ qua `/tep` chỉ được nằm trong các thư mục cho phép, và nhân sự chỉ xem được tệp của dự án mình.

---

## 17. Xử lý sự cố

| Hiện tượng | Nguyên nhân thường gặp / cách xử lý |
|---|---|
| Mở exe không thấy gì | Có thể là bản máy chạy (biểu tượng ở khay), hoặc app đang chạy sẵn và chỉ mở lại cửa sổ. Xem `data/app.log` |
| Cổng 8797 bị chiếm | Một bản khác đang chạy. Mở lại app (app tự đóng bản cũ), hoặc đặt `DPMUSE_PORT` |
| Tài khoản "Chưa đăng nhập" | Cookie hết hạn: dán cookie mới, hoặc dùng đăng nhập thủ công |
| Tài khoản báo token 401 / trang treo | Proxy hoặc IP bị Muse chặn: đổi proxy hoặc bỏ proxy |
| "Video không khả dụng" | Muse chặn video theo khu vực hoặc hết hạn mức video trong ngày. App tự chặn tài khoản đó tới hết ngày. Đổi proxy hoặc cookie thì gỡ chặn ngay |
| Link online lỗi 502 | Tunnel chưa kết nối xong (chờ 10–20 giây) hoặc app đang tắt. Xem `data/duong-ham.log` |
| Máy chạy của nhóm "mất kết nối" | Máy nhóm tắt hoặc mất mạng, máy chủ tắt, hoặc khoá đã bị tạo mới. Cách xử lý: tải lại bộ cài |
| Gửi kết quả lỗi "quá 95 MB" | Giới hạn của Cloudflare cho mỗi request |
| Build xong vẫn chạy code cũ | Exe cũ chưa tắt hẳn: tắt trong Task Manager rồi chạy lại `Build exe.bat` |

---

## 18. Quy ước code

- Tên biến, hàm, khoá JSON và thông báo đều bằng **tiếng Việt không dấu** (`hang_doi`, `tai_khoan`, `dang_chay`…). Giữ nguyên quy ước này khi sửa.
- Một số từ hay gặp:

  | Từ | Nghĩa |
  |---|---|
  | `tk` | tài khoản |
  | `nd` | người dùng |
  | `qt` | quản trị |
  | `cd` | cài đặt |
  | `it` | mục trong hàng đợi |
  | `du_an` | dự án |
  | `kem` | tệp đính kèm |
  | `luot` | lượt dùng |
  | `nghi` | nghỉ |
  | `tho` | luồng làm việc của một tài khoản |
  | `may` | máy chạy |
  | `nhom` | nhóm bên ngoài |
  | `quyen` | quyền chức năng |

- Không có test tự động. Khi sửa luồng quan trọng, nên chạy một bản thử ở cổng khác với `data/` riêng (đặt `DPMUSE_PORT` và chép mã nguồn sang thư mục khác). Giả lập `muse.PhienMuse` để không tạo nội dung Muse thật.
- Trước khi build, kiểm tra nhanh:
  ```bat
  python -m pyflakes src
  ```
  Với JS trong `web/index.html`: tách phần `<script>` ra rồi chạy `node --check`.

---

## 19. Việc nên làm tiếp

- Tách `app.py` (~57 KB) và `dieu_phoi.py` (~76 KB) thành các module nhỏ hơn: API theo nhóm chức năng, giao thức máy chạy riêng.
- Chuyển lưu trữ JSON sang SQLite nếu số mục trong hàng đợi lớn.
- Viết test cho `dieu_phoi` với `PhienMuse` giả lập.
- Cho máy chạy tự cập nhật bằng cách tải bộ cài mới từ máy chủ.
- Chuyển repo phát hành, tên miền tunnel và tài khoản Cloudflare sang tài sản của công ty.
