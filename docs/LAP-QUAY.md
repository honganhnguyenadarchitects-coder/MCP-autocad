# Lắp quầy tự động (công cụ `quay`)

Từ luồng (flow) và kích thước khu quầy, công cụ tính vị trí từng module, vẽ mặt bằng + mặt đứng bằng block thư viện qua `ke_hoach`, rồi liên kết block mặt bằng với block mặt đứng của cùng module.

## Số liệu ở đâu

Repo này công khai, nên **không có kích thước module hay quy tắc của bạn trong code**. Mọi số liệu nằm trong một file cấu hình JSON bạn giữ riêng:

1. Tạo từ app 2D bố trí quầy (chép nguyên bảng, không sửa, giữ thứ tự):
   `quay cau_hinh_tu_app2d {"html_path": "...\\app2d.html", "luu": "...\\cau_hinh_quay.json"}`
2. Hoặc đặt biến môi trường `AUTOCAD_MCP_QUAY_CAU_HINH` trỏ tới file đó để khỏi truyền mỗi lần.

`quay mau` cho cấu hình mẫu (số giả) và giải thích từng trường.

## Các bước

| Operation | Làm gì | Có vẽ không |
|---|---|---|
| `thu_vien` | Đọc file JSON thư viện module, giữ nguyên thứ tự, báo chỗ lệch với cấu hình | Không |
| `bo_tri` | Xếp module theo luồng: thẳng hoặc góc (khi luồng có Pour), lấp đợt, kiểm lối đi | Không |
| `ke_hoach` | Như `bo_tri` + kế hoạch vẽ, kiểm block có trong bản vẽ, chồng lấn, lối đi | Không |
| `ve` | Vẽ đúng thứ tự, lỗi thì xoá lại, rồi ghi liên kết mặt bằng ↔ mặt đứng | Có |
| `lien_ket` | Liên kết các block đã có sẵn (theo handle) | Ghi dữ liệu |
| `lenh_lisp` | Lệnh `EHBMD`: chọn block → nhảy sang mặt đứng / mặt bằng | Nạp lệnh |

`thong_so`: `L`, `W`, `luong` (F1..F5), `bo_tri` (`auto` / `thang` / `goc`), `chon` (`tb`, `pu`, `sup`, `sink`), `kich_thuoc` ({KEY: rộng}), hoặc `tuyen` ({A, C, B}: danh sách mã nhập tay, `FILL:478` là đợt cố định).

## Quy ước đang dùng (theo file DXF app 2D xuất)

- Block mặt bằng `EHB_<KEY>_MB`, mặt đứng `EHB_<KEY>_MD`, layer `QUAY-MODULE`, scale 1, không phá block.
- Điểm chèn block mặt bằng ở góc trên-trái, mặt trước hướng xuống. Tuyến A xoay 0°, C xoay 180°, cột B xoay 90°.
- Mặt đứng mỗi tuyến một hàng dưới mặt bằng, nhìn từ lối đi, không lật.
- Chưa vẽ (chỉ liệt kê trong `chua_ve`): đợt di động, góc đợt gỗ, ghế bar, bàn pour, module co dãn. Cần quy ước block của bạn.

## Liên kết mặt bằng ↔ mặt đứng

Không sửa định nghĩa block thư viện. Mỗi block đã chèn được ghi:
- XData `EHB_LIENKET`: vai (MB/MD), mã, tuyến, handle block bên kia và khung nhìn quanh nó.
- Một view có tên + hyperlink tới view đó (Ctrl+click). Hyperlink cần thử trên AutoCAD thật.
- Lệnh `EHBMD` đọc XData, zoom sang block bên kia và chọn sẵn nó.

Cách khác khi có bộ CAD: block động với Visibility State để đổi hình chiếu bằng / đứng trong cùng một block.
