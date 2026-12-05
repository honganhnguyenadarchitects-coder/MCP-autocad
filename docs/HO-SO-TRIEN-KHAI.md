# Chuẩn bị hồ sơ triển khai (công cụ `ho_so`)

Công cụ MCP `ho_so` làm các bước một drafter và một admin CAD làm **trước khi vẽ** một bộ hồ sơ
triển khai, theo đúng thứ tự. Gọi `ho_so(operation="workflow")` để xem các bước.

> Các bước đánh dấu **[COM]** cần AutoCAD bản đầy đủ (AutoCAD 2023). Code AutoCAD mới chỉ được
> test bằng mô hình giả lập trên Linux: hãy chạy thử trên một **bản sao** file trước.
> Không tự xuất PDF. Không dùng file/thư mục có chữ "cũ" trong tên (code tự chặn).

## Trình tự

| Bước | Lệnh | Việc làm |
| --- | --- | --- |
| 1 | `survey` [COM] | Khảo sát DWG: layout, layer, xref, layer xref đã bind (`$0$`), block, đơn vị, hạng mục nhận ra được (thang, quầy, WC, đèn trang trí, đồ rời, bồn cây) |
| 2 | `brief` | Đánh giá thông tin đủ/thiếu, sinh câu hỏi (cao độ trần, FFL, vật liệu sàn, quầy, đèn treo...), suy luận được thì suy luận (bậc thang từ chênh cao, 2R+T≈630) |
| 3 | `cleanup` [COM] | Mặc định chỉ **báo cáo** bảng gộp layer; `apply=true` mới gộp + purge + audit |
| 4 | `setup` [COM] | Layer chuẩn NCS (mô tả tiếng Việt), text/dim style annotative, thêm tỷ lệ 1:25–1:75 |
| 5 | `export_xref` [COM] | WBLOCK model space ra XREF nền; khung tên là XREF riêng gắn trên từng layout |
| 6 | `sheet_plan` | Danh mục trang, số trang tự chạy theo hạng mục, báo trùng số / tên lẫn số layout |
| 7 | `layouts` [COM] | Mỗi trang một layout: khung tên, viewport đúng tỷ lệ, khoá viewport, tiêu đề + tỷ lệ hình; trang định vị đèn tự làm mờ layer trần |
| 8 | `sheet_set`, `sheet_list` [COM] | Tạo Sheet Set (.dst) theo hạng mục, bảng danh mục bản vẽ |
| 9 | `callout`, `refresh_refs` [COM] | Khung callout + "XEM TRANG VS-01"; đổi số trang thì chạy `refresh_refs` |
| 10 | `spec_read`, `spec_table`, `spec_sync` | Đọc spec Excel, ghi chú theo quy cách (không ghi màu/mẫu), bảng vật liệu cập nhật lại khi Excel đổi |

Công cụ phụ: `stair`, `arrange` (chọn tỷ lệ + dàn viewport), `pendants` (ghi `H=...` cạnh đèn trang trí),
`light_dims` (dim đèn tới đèn), `item_codes` (đánh mã đồ rời theo block giống nhau, hoặc theo file JSON
xuất từ SketchUp bằng `scripts/sketchup/xuat_do_roi.rb`), `detail_types` (mỗi loại chi tiết phải có hình
gì, ghi chú gì, đề xuất cấu tạo: quầy, vệ sinh, đồ rời, logo, tranh, bồn cây).

## Mã bộ bản vẽ (theo bộ mẫu NTD + yêu cầu 2026-12-05)

`HT` hiện trạng · `KT` kiến trúc xây mới (tường xây mới nét đỏ + FFL, bố trí vật dụng chỉ dim trục + dim tổng
và khoanh vùng chi tiết) · `TR` trần đèn (bố trí trần, chi tiết trần, định vị đèn) · `VS` vệ sinh ·
`QB`/`QP` quầy · `KT1` đồ liền tường · `NT` nội thất / đồ rời · `QC` logo, tranh · `CX` bồn cây ·
`DN`/`CN`/`DH` MEP. Các mã VS, CX, MEP đang chờ xác nhận.

## Tỷ lệ cho phép

Mặt bằng tổng 1/75 hoặc 1/100 @A3 · vệ sinh 1/40, 1/50 · quầy và mặt đứng 1/25, 1/30, 1/35, 1/40, 1/50 ·
đồ rời 1/10–1/25 · chi tiết phóng 1/1–1/10. Các hình trên cùng một trang dùng chung tỷ lệ.

## Spec Excel → bản vẽ

File Excel cần một cột **Mã** (vd F01, W01, C01). Bản vẽ chỉ ghi `Gạch 300x600, mẫu theo thiết kế chọn (F01)`,
không ghi màu hay mã sản phẩm, nên đổi mẫu trong Excel không làm bản vẽ sai. Bảng vật liệu trong CAD lưu đường
dẫn Excel trong file danh mục `.json`; sửa Excel xong chạy `spec_sync`.
