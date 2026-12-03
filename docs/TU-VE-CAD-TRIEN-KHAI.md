# Tự vẽ CAD triển khai / Automated construction drawings

Công cụ MCP `trien_khai` gộp các script nháp (mặt bằng từ số liệu phác thảo, mặt bằng và mặt đứng quầy, rà soát hồ sơ, ghi chú PDF) thành một module: `src/autocad_mcp/tu_ve_cad_trien_khai.py`.

The `trien_khai` MCP tool merges the draft scripts (plan from sketch data, counter plan and elevation, drawing review, PDF markup) into one module.

## Thao tác / Operations

| Operation | EN | VI |
| --- | --- | --- |
| `setup` | Create NCS v5 layers with EN/VI descriptions; `A-ANNO-NPLT` is non-plotting | Tạo layer chuẩn NCS v5; `A-ANNO-NPLT` không in |
| `check_dimensions` | Check segment dimensions against the overall dimension | Kiểm tra kích thước thành phần so với phủ bì |
| `sketch_plan` | Rectangle from sketch numbers, with dimension strings, module lines, warnings and notes | Hình chữ nhật từ số liệu phác thảo, kèm kích thước, đường chia module, cảnh báo, ghi chú |
| `counters` | Counter modules in plan and front elevation, with toe kick or counter overhang | Module quầy ở mặt bằng và mặt đứng, có khoảng lùi chân quầy |
| `qc_rules` | The QA/QC checklist in English and Vietnamese | Bộ tiêu chí kiểm soát hồ sơ song ngữ |
| `qc_check` | Check numeric rules: toilet rooms, main aisle, counter recess, parking | Kiểm tra tiêu chí định lượng: WC, lối đi chính, khoảng lùi quầy, bãi xe |
| `issue_log` | Export findings to JSON and Excel (bilingual headers) or CSV | Xuất danh mục lỗi ra JSON và Excel (tiêu đề song ngữ) hoặc CSV |
| `markup_pdf` | Add findings to the PDF as real comments that can be replied to and closed in Acrobat | Ghi lỗi lên PDF dưới dạng comment thật, trả lời và đóng được trong Acrobat |

## Điểm khác so với script nháp / What changed from the drafts

- Một đường vẽ duy nhất: cùng một lệnh vẽ được trên AutoCAD bản đầy đủ (COM), AutoCAD LT và file DXF. Không còn hai bản code vẽ trùng nhau.
- Kích thước luôn được kiểm tra trước khi vẽ; nếu lệch thì vẫn vẽ, nhưng cảnh báo nằm trên layer không in.
- Quầy bar vẽ trên `A-FLOR-CSWK`, không phải layer tường. Khoảng lùi chân quầy chỉ ở phía khách; chiều sâu và chiều cao là hai thông số riêng.
- Đường chia module dừng ở mép trong tường.
- Không cần Gemini hay API key thứ hai: Claude đọc PDF, áp dụng tiêu chí "review" từ `qc_rules`, rồi gọi `issue_log` và `markup_pdf`. Mỗi lỗi cần đúng một số trang PDF (`page`).
- Chữ trên bản vẽ viết không dấu để font SHX của AutoCAD hiển thị được; comment trên PDF và file Excel giữ đủ dấu.

## Ví dụ / Example

```json
{"operation": "sketch_plan", "data": {
  "width_mm": 2170, "depth_mm": 2595, "wall_thickness_mm": 100, "element": "counter",
  "segments_x_mm": [335, 790, 445, 600], "segments_y_mm": [650, 650, 650, 645],
  "notes": ["POS counter front 2085 mm (410/790/885) / Mat truoc quay POS 2085 mm"],
  "output_dxf": "C:/MCP/MCP-autocad/output/quay_bar_dieu_chinh.dxf"}}
```
