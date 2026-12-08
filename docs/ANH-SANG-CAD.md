# Ảnh bản vẽ sang CAD / Image to CAD

Công cụ MCP `anh_sang_cad` biến ảnh chụp, bản scan hoặc PDF mặt bằng (vẽ tay hay in) thành bản vẽ CAD, đơn vị mm.

## Ba bước

1. **view**: xem ảnh nhỏ gọn (1024 px) có lưới tọa độ theo pixel gốc. Chữ nhỏ thì zoom đúng vùng đó bằng `crop`, không gửi lại cả trang độ phân giải cao.
2. **trace**: Claude chấm các điểm gần đúng (px) và chép lại các kích thước ghi tay. Kích thước ghi là chuẩn: điểm tự bám vào mốc kích thước, nét gần thẳng được nắn vuông góc, khe hở nhỏ được nối lại. Kết quả là báo cáo ngắn kèm `trace_id` và danh sách câu hỏi (số không đọc được, tổng các đoạn không khớp phủ bì, hình vẽ lệch so với số ghi). **Hỏi người dùng trước khi vẽ.**
3. **draw**: chỉ gửi `trace_id`, không gửi lại dữ liệu. Vẽ tường, cửa đi, cửa sổ, đường kích thước lên layer NCS. Ảnh gốc được nắn phẳng, đúng tỷ lệ, đặt dưới làm nền trên layer `A-ANNO-NPLT` (không in) để đối chiếu.

## Hiệu chỉnh tỷ lệ

| Trường hợp | Cách khai |
| --- | --- |
| Ảnh chụp thẳng, scan | Hai đầu một kích thước ghi: `{"p1_px": [...], "p2_px": [...], "distance_mm": 3600}` |
| Ảnh chụp xiên | 4 góc một hình chữ nhật đã biết kích thước: `{"corners_px": [BL, BR, TR, TL], "width_mm": ..., "height_mm": ...}` |
| Biết tỷ lệ | `{"mm_per_px": 5}` |

## Vì sao ít tốn token

- Ảnh mặc định 1024 px, JPEG, thang xám: khoảng 1.000–1.400 token mỗi lần xem. Zoom chỉ vùng cần đọc.
- Không cần đo chính xác từng điểm: số ghi tay sửa hình, nên không phải zoom nhiều lần.
- Báo cáo `trace` chỉ có số lượng, kích thước bao và vấn đề; không trả về danh sách tọa độ.
- Ảnh đối chiếu (`preview`) chỉ gửi khi yêu cầu.
- `draw` dùng lại kết quả đã lưu trên server, không gửi lại dữ liệu.

## Giới hạn

- Kết quả dò lưu trong bộ nhớ server; tắt Claude Desktop thì phải chạy `trace` lại.
- Ảnh HEIC từ iPhone cần đổi sang JPG trước.
- AutoCAD LT (File IPC) chưa chèn được ảnh nền; COM và DXF thì được.
