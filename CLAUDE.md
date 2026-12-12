# CLAUDE.md — MCP AutoCAD

Quy tắc cho Claude Code khi dùng repo này (máy chủ MCP điều khiển AutoCAD) để vẽ theo
hình mẫu của người dùng. Người dùng là kiến trúc sư nội thất (chuỗi Every Half). Họ đã
phải nhắc sửa nhiều lần vì bản vẽ không khớp hình mẫu: các bước dưới đây là bắt buộc,
không cần họ nhắc lại.

Viết cho người dùng bằng tiếng Việt.

## 1. Quy tắc vẽ đúng hình (bắt buộc)

### Trước khi vẽ: lập bảng kích thước
1. Đọc hết hình mẫu / PDF / ghi chú trước khi gọi bất kỳ lệnh vẽ nào.
2. Lập **bảng kích thước** (spec) theo mẫu của `doi_chieu operation=template`: mỗi đối tượng
   một dòng với `name`, `type`, `layer`, `block` (nếu là module thư viện), toạ độ góc dưới-trái
   `x, y` và `w, h` (hoặc `bbox`), `rotation`; các khoảng hở cần giữ đưa vào `gaps`.
   Lưu bảng thành file JSON cạnh bản vẽ (ví dụ `bang-kich-thuoc/<ten-ban-ve>.json`).
3. Mọi số phải lấy từ hình/ghi chú. **Thiếu số hoặc số mâu thuẫn thì hỏi người dùng, không
   tự đoán.** Chuỗi kích thước có tổng: kiểm bằng `trien_khai operation=check_dimensions`
   trước; lệch thì báo, không tự chia lại.
4. Gửi bảng cho người dùng xác nhận khi bản vẽ có từ 3 đối tượng trở lên hoặc có số nào
   phải suy ra. Chỉ vẽ sau khi họ đồng ý.

### Khi vẽ: từng phần, vẽ xong đọc lại
5. Vẽ từng phần (một quầy, một mặt đứng, một dãy tường...), không vẽ cả bản một lượt.
6. Sau **mỗi** phần: chạy `doi_chieu operation=verify` với bảng kích thước. Kết quả
   `ok=false` thì sửa ngay phần đó (xoá/vẽ lại hoặc move/rotate), rồi verify lại cho đến khi
   `ok=true`, xong mới sang phần tiếp theo.
7. Không tự thêm chi tiết không có trong hình (nhãn, mã, ghi chú, đường phụ, hatch...).
   Không bỏ bớt chi tiết có trong hình. `verify` báo `thua` = đã vẽ thừa, `thieu` = còn thiếu.
8. Không sửa, đảo thứ tự hay xáo trộn dữ liệu nguồn (bảng module, danh sách, file của người dùng).

### Trước khi báo xong
9. Chạy `doi_chieu verify` cho cả bản vẽ (không lọc layer) và xem ảnh
   (`include_screenshot=true` hoặc `view operation=get_screenshot`) so với hình mẫu.
10. Báo cho người dùng: `summary_vi` của verify, danh sách đối tượng lệch/thiếu/thừa còn lại
    (nếu có) và lý do. **Không được nói "đã xong" khi verify chưa `ok=true`**; nếu không sửa
    được thì nói rõ là chưa khớp.
11. AutoCAD LT / File IPC không đọc ngược được hình học trực tiếp: `drawing operation=save_as_dxf`
    rồi verify với `dxf_path`.

## 2. Bẫy hay làm vẽ sai

- **Đơn vị: mm.** Mọi toạ độ, kích thước truyền vào tool đều là mm. Không đổi sang m hay cm.
  Khi mở bản vẽ có sẵn, kiểm `drawing operation=get_variables` (INSUNITS phải là 4 = mm);
  khác 4 thì hỏi người dùng trước khi vẽ.
- **Góc: độ (degree)** ở mọi tool (rotate, arc, block insert, hatch); backend tự đổi sang
  radian. Không truyền radian. 0° = hướng +X, chiều dương ngược kim đồng hồ.
- **Trục Y hướng lên.** Toạ độ trong ảnh/PDF thường có Y hướng xuống: phải lật khi lấy số.
  Hộp markup PDF (`box`) thì dùng gốc trên-trái, điểm PDF, không phải mm.
- **Gốc toạ độ:** chọn một gốc (thường góc dưới-trái của mặt bằng = 0,0) và ghi vào bảng.
  Mặt đứng đặt lệch ra một khoảng cố định (ví dụ `elevation_offset_mm`), không vẽ chồng.
- **Rectangle/line nhận 2 góc** `x1,y1,x2,y2`, không phải `x, y, rộng, sâu`.
  Polyline nhận danh sách điểm tuyệt đối, không phải độ dài cạnh.
- **Block:** điểm chèn là gốc của block (thường góc dưới-trái, nhưng phải kiểm), xoay quanh
  điểm chèn. Sau khi chèn, kiểm `bbox` bằng verify. Giữ module là block, **không explode**.
- **Scale = 1** cho mọi block thư viện, trừ khi người dùng nói khác.
- **Layer:** dùng đúng layer NCS (`trien_khai operation=setup`); không vẽ lên layer 0.
- `entity operation=list` chỉ trả loại + layer; muốn biết vị trí/kích thước dùng
  `doi_chieu operation=extents`.

## 3. Quy tắc riêng cho quầy Every Half (người dùng đã nêu)

- Bản vẽ quầy chỉ thể hiện hình học từ thư viện module CAD/PDF của người dùng. **Không thêm
  nhãn hay mã số** lên mặt bằng/mặt đứng.
- Module thư viện chèn bằng block (`block operation=insert`), giữ là block.
- Lối đi giữa quầy trước và quầy sau tối thiểu **900 mm**: ghi vào `gaps` với `min_mm: 900`.
- `trien_khai operation=counters` vẽ hình chữ nhật kèm nhãn mã/tên, không phải block thư viện:
  chỉ dùng khi người dùng yêu cầu rõ.

## 4. Sửa code trong repo

- Thay đổi trên nhánh mới + PR, không push lên `main`.
- Tiết kiệm token: không đọc cả file lớn (`server.py`, `backends/*.py`, `ho_so_trien_khai.py`).
  Dùng `grep -n "def \|operation ==" <file>` để tìm, rồi `sed -n 'a,bp'` đọc đúng đoạn.
  Mỗi phiên một việc, nêu rõ file + hàm cần sửa. Không dán PDF/ảnh vào nếu không cần.
- Kiểm tra: `uv run pytest -q` và `uv run ruff check src/` (CI chạy ruff trên `src/`).
- Thêm operation mới thì cập nhật docstring của tool và test tương ứng trong `tests/`.
