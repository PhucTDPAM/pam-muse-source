# Hướng dẫn cho AI agent (Antigravity, Claude Code, Cursor, Codex…)

Đọc tệp này trước khi làm bất cứ việc gì trong repo. Kiến trúc, dữ liệu, API và cách vận hành đầy đủ nằm trong `README.md`. Tệp này chỉ gồm những điều agent **phải biết** để làm việc an toàn.

## Dự án
- **Pam Muse:** ứng dụng Windows điều phối nhiều tài khoản Muse (muse.ai) để tạo ảnh, video, sửa video và tải link theo hàng đợi. Có giao diện web, phân quyền, nhóm bên ngoài và "máy chạy" của nhóm.
- **Công nghệ:** Python 3.12+ (`http.server`, Playwright, pystray, Pillow), đóng gói bằng PyInstaller. Giao diện là một tệp `web/index.html` (HTML + CSS + JS thuần, không framework, không bước build).
- **Máy chủ:** `127.0.0.1:8797` (biến môi trường `DPMUSE_PORT`). Chế độ máy chạy dùng cổng `8796`.

## Ngôn ngữ
- Trả lời người dùng bằng **tiếng Việt**.
- Tên biến, hàm, khoá JSON và thông báo trong code dùng **tiếng Việt không dấu** (`tai_khoan`, `hang_doi`, `dang_chay`…). Giữ đúng quy ước này, không đổi sang tiếng Anh.
- Từ viết tắt hay gặp:

  | Viết tắt | Nghĩa |
  |---|---|
  | `tk` | tài khoản Muse |
  | `nd` | người dùng |
  | `qt` | quản trị |
  | `cd` | cài đặt |
  | `it` | mục hàng đợi |
  | `kem` | tệp đính kèm |
  | `tho` | luồng của một tài khoản |
  | `may` | máy chạy |
  | `nhom` | nhóm bên ngoài |
  | `quyen` | chức năng được dùng |

## Bản đồ code
| Tệp | Sửa khi |
|---|---|
| `src/app.py` | Thêm/sửa API, phân quyền (`_nd`, `_api`, `_api_qt`, `_api_may`, `_loc_trang_thai`), khởi động, tunnel |
| `src/dieu_phoi.py` | Hàng đợi, chọn tài khoản, thử lại, nghỉ, giao thức máy chạy phía máy chủ (`may_*`) |
| `src/muse.py` | Muse đổi giao diện: selector, regex `MAU_*`, luồng gửi prompt và tải kết quả |
| `src/kho.py` | Đường dẫn dữ liệu, `CAI_DAT_MAC_DINH`, đọc cookie/proxy, lượt dùng, thư viện |
| `src/nguoi_dung.py` | Người dùng, phiên, nhóm, quyền (`QUYEN`, `quyen_nd`), khoá máy chạy |
| `src/may_chay.py` | Chế độ máy chạy trên máy của nhóm (khay, nhịp, nhận/làm/gửi việc) |
| `src/cap_nhat.py` | Tự cập nhật; `PHIEN_BAN` và `REPO` phát hành |
| `web/index.html` | Toàn bộ giao diện. `tai()` hỏi `/api/trang-thai` mỗi 2 giây rồi gọi các hàm `ve*()` |

## Quy tắc bắt buộc
1. **Không đọc, in hay commit dữ liệu bí mật.**
   - `data/` chứa cookie Muse, mật khẩu proxy, token phiên và người dùng.
   - Không in giá trị cookie, mật khẩu hay token ra màn hình. Không lặp lại email tài khoản.
   - Muốn xem cấu trúc dữ liệu thì chỉ in **tên khoá**.
   - `.gitignore` đã chặn `data/`, `output/`, `_app/`, `*.exe`. Không gỡ các dòng này.
2. **Không chạy tạo ảnh/video Muse thật khi chưa được người dùng đồng ý**, vì việc này tốn lượt của tài khoản thật. Muốn thử thì giả lập `muse.PhienMuse` (xem mục Kiểm thử).
3. **Không làm gián đoạn việc đang chạy.** Trước khi tắt hoặc build lại app, kiểm tra hàng đợi rảnh:
   ```bash
   curl -s http://127.0.0.1:8797/api/trang-thai
   ```
   Hàng đợi rảnh khi: `dang_chay` = false, `tk_ban` rỗng, không mục nào có `trang_thai` = `"dang"`.
4. **Không chạy `python src/app.py` khi app thật đang mở.** App khi khởi động **tự tắt bản cũ** trên cùng cổng. Chạy bản thử thì đặt `DPMUSE_PORT` khác và dùng một bản sao mã nguồn có `data/` riêng.
5. **Việc ra bên ngoài phải hỏi trước:** `git push`, tạo GitHub Release, đổi repo public, gửi dữ liệu ra dịch vụ ngoài.
6. Hướng dẫn hoặc tài liệu viết cho **nhóm bên ngoài** (người dùng máy chạy) chỉ nói về tạo ảnh và thao tác trên web. Không nhắc VPN, proxy hay video, trừ khi chủ dự án yêu cầu.

## Sau khi sửa code
- **Chỉ sửa `web/`:** không cần build. Người dùng bấm F5 là thấy.
  - Kiểm tra cú pháp JS bằng cách tách các khối `<script>` trong `web/index.html` ra tệp tạm rồi chạy `node --check`.
- **Sửa `src/`:** bản exe vẫn chạy code cũ cho tới khi build lại.
  1. Kiểm tra code: `python -m pyflakes src`.
  2. Khi hàng đợi rảnh, chạy `build\Build exe.bat`. Script này build, tắt bản cũ, thay `Pam Muse.exe` và `_app/`, đóng gói lại `data/goi-may-chay.zip` (bộ cài máy chạy) rồi mở app.
  3. Mở lại app cho người dùng xem. Chỉ được còn đúng một bản đang chạy.
- **Sửa giao thức máy chạy** (`/api/may/*` hoặc `may_chay.py`): máy chạy của các nhóm **không tự cập nhật**. Phải giữ tương thích ngược, hoặc báo người dùng để admin nhóm tải lại bộ cài trên web.
- **Phát hành bản cho người dùng:**
  1. Tăng `PHIEN_BAN` trong `src/cap_nhat.py`.
  2. Build, rồi đóng gói sạch chỉ gồm `Pam Muse.exe`, `_app/`, `web/`.
  3. Tạo Release với tag `v<PHIEN_BAN>` trên repo `REPO`.

  Xem README mục 4.

## Kiểm thử (không có test tự động)
1. Chép `src/` và `web/` sang một thư mục tạm, để `data/` trống.
2. Chạy với `DPMUSE_PORT=8798`.
3. Thay `muse.PhienMuse` bằng một lớp giả, có các phương thức `mo`, `dong`, `kiem_dang_nhap`, `tao`, `lay_link` trả về tệp mẫu.
4. Giả lập truy cập từ xa bằng header `X-Forwarded-For` (khi đó không được coi là chủ máy).
5. Giả lập máy chạy bằng header `X-Pam-May: <khoá>`.
6. Có thể dùng Playwright để mở giao diện và chụp màn hình kiểm tra.

## Những chỗ dễ sai
- `kho.GOC` là thư mục gốc dự án: chạy từ mã nguồn thì là cha của `src/`, chạy bản exe thì là thư mục chứa exe. Không dùng `__file__` để tìm `data/` hay `web/`.
- `cap_nhat.DUOC_PHEP` dựa vào việc có `src/app.py` để **không** tự cập nhật trên máy phát triển. Đừng xoá hay đổi tên `src/app.py`.
- Truy cập từ `127.0.0.1` mà không có header trung gian thì là **chủ máy** (toàn quyền). Mọi API mới phải tự kiểm tra quyền, vì ẩn nút trên giao diện chưa đủ.
- Nhân sự chỉ gọi được các API trong `NS_CHO_PHEP`. Người thuộc nhóm bị chặn theo `nd["quyen"]`. `/api/trang-thai` được lọc theo người xem trong `_loc_trang_thai`, nên trường mới có dữ liệu nhạy cảm phải lọc ở đó.
- Tài khoản Muse có `nhom` khác rỗng thuộc nhóm bên ngoài. Chúng chạy trên máy chạy của nhóm, **không bao giờ** chạy trên máy chủ, và giao diện của chủ máy tách chúng sang thư mục riêng.
- Tệp kết quả gửi qua Cloudflare bị giới hạn khoảng 95 MB mỗi request.
- Khi in tiếng Việt ra console Windows: đặt `PYTHONIOENCODING=utf-8`, nếu không sẽ gặp lỗi `UnicodeEncodeError` (cp1258). Bản exe chạy không có console, nên `print` phải được bọc `try`.
- Trong heredoc hoặc script Python dùng để sửa JS, `\n` có thể thành xuống dòng thật và làm hỏng chuỗi JS. Luôn chạy `node --check` sau khi sửa.
