# Kế hoạch vẽ (`ke_hoach`): kiểm tra trước, vẽ một lần, sai thì xoá lại

Dùng khi vẽ quầy / mặt bằng từ thư viện module (block). Mục tiêu: bắt lỗi **trước** khi có nét
nào trên bản vẽ, thay vì vẽ xong mới phát hiện lệch.

## Quy trình
1. `ke_hoach operation=mau` — lấy mẫu kế hoạch.
2. Lập kế hoạch từ hình mẫu: `modules` (kích thước module: `w, h` tính từ điểm chèn, hoặc `bbox`),
   `steps` (từng bước vẽ, theo đúng thứ tự), `gaps` (khoảng hở cần giữ, ví dụ lối đi ≥ 900).
3. `ke_hoach operation=kiem_tra data={plan}` — chỉ đọc, không vẽ. Báo `loi` (phải sửa) và
   `canh_bao` (cần xem).
4. Hết lỗi thì `ke_hoach operation=chay data={plan}` — vẽ đúng thứ tự; một bước lỗi thì xoá hết
   những gì lần chạy này đã vẽ (`rollback`, mặc định bật).
5. Lấy `doi_chieu_spec` trong kết quả, chạy `doi_chieu verify` (PR #7) để đọc lại bản vẽ trước khi
   báo xong.

## `kiem_tra` bắt những lỗi gì
- Đơn vị không phải mm; số thiếu hoặc không phải số.
- Tên block không có trong bản vẽ (gợi ý tên gần giống), sai chữ hoa/thường.
- Block scale khác 1 (trừ khi `allow_scale=true`).
- Bước là chữ/nhãn (`text`, `mtext`, `label`, `leader`) khi `no_labels=true` (mặc định).
- Thiếu layer hoặc vẽ lên layer 0.
- Module chồng lên nhau (chạm mép thì được), trừ khi `allow_overlap=true`.
- Khoảng hở nhỏ hơn `min_mm` hoặc lớn hơn `max_mm`.
- Rectangle/line thiếu 2 điểm góc (`x1,y1,x2,y2`), polyline < 2 điểm, circle r ≤ 0.

Cảnh báo (không chặn): góc trông giống radian, toạ độ lẻ mm, layer chưa có (sẽ được tạo), chưa
biết kích thước module (bỏ qua kiểm chồng lấn cho bước đó).

## Kích thước module
- Ghi trong `modules` là chuẩn (người dùng nhập từ thư viện).
- Backend ezdxf tự đo từ block nếu thiếu. COM / File IPC chưa tự đo (giai đoạn sau).

## Giới hạn hiện tại
- Nhóm undo một lần chỉ có ở backend COM. File IPC (AutoCAD LT) và ezdxf dựa vào xoá lại theo handle.
- Chưa thử trên AutoCAD thật trong PR này; test chạy bằng ezdxf.
