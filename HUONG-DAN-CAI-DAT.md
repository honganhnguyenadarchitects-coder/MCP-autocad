# Hướng dẫn cài đặt AutoCAD MCP (tiếng Việt)

Bộ công cụ này cho phép Claude (Claude Desktop hoặc Claude Code) **vẽ trực tiếp trong AutoCAD** theo lệnh bằng lời:
đường, đa tuyến, hình chữ nhật, đường tròn, chữ, kích thước, layer, block, và các đối tượng kiến trúc
như **tường, cửa đi, cửa sổ, lưới trục, cột, phòng có tên và diện tích**.

## 1. AutoCAD nào dùng được?

| Bạn đang có | Cách kết nối | Ghi chú |
|---|---|---|
| **AutoCAD bản đầy đủ** (2018 trở lên, kể cả Architecture/Civil) | COM (ActiveX) | Ổn định nhất, không cần cài thêm gì trong AutoCAD |
| **AutoCAD LT 2024 trở lên** (Windows) | File IPC + AutoLISP | LT không có COM; LT 2023 trở về trước **không dùng được** vì chưa có AutoLISP |
| Không có AutoCAD / máy Mac | Xuất file DXF | Claude vẽ ra file `.dxf`, bạn mở bằng AutoCAD sau |

Chế độ mặc định `auto` tự chọn theo thứ tự: AutoCAD đầy đủ → AutoCAD LT → xuất DXF.

## 2. Cài đặt (Windows 10/11)

1. **Tải mã nguồn**: vào https://github.com/honganhnguyenadarchitects-coder/MCP-autocad → nút xanh **Code** → **Download ZIP**.
   Giải nén vào một thư mục cố định, ví dụ `C:\MCP\MCP-autocad` (không đặt trong Downloads để tránh xoá nhầm).
2. Mở thư mục đó, **nhấp đúp `cai-dat.bat`**. Script sẽ:
   - cài `uv` (trình quản lý Python) nếu máy chưa có, rồi tự tải Python 3.12;
   - cài các thư viện cần thiết vào thư mục `.venv` riêng (không ảnh hưởng Python khác trên máy);
   - thêm server `autocad` vào cấu hình Claude Desktop (file cũ được sao lưu `.bak-...`);
   - in ra lệnh để thêm vào Claude Code.
3. **Thoát hẳn Claude Desktop** (chuột phải biểu tượng Claude ở khay hệ thống → *Quit*) rồi mở lại.
   Trong ô chat, bấm biểu tượng công cụ (🔨 / *Search and tools*) sẽ thấy `autocad`.

> Nếu Windows chặn script: mở PowerShell trong thư mục và chạy
> `powershell -ExecutionPolicy Bypass -File install.ps1`

### Dùng với Claude Code

Chạy lệnh mà script in ra ở bước cuối, dạng:

```powershell
claude mcp add autocad -s user -e AUTOCAD_MCP_BACKEND=auto -- "C:\MCP\MCP-autocad\.venv\Scripts\python.exe" -m autocad_mcp
```

### Cấu hình thủ công (nếu không dùng script)

Mở `%APPDATA%\Claude\claude_desktop_config.json` (Claude Desktop → Settings → Developer → Edit Config) và thêm:

```json
{
  "mcpServers": {
    "autocad": {
      "command": "C:\\MCP\\MCP-autocad\\.venv\\Scripts\\python.exe",
      "args": ["-m", "autocad_mcp"],
      "env": { "AUTOCAD_MCP_BACKEND": "auto" }
    }
  }
}
```

Giá trị `AUTOCAD_MCP_BACKEND`: `auto` (mặc định), `com` (bắt buộc AutoCAD đầy đủ, tự mở AutoCAD nếu chưa chạy),
`file_ipc` (AutoCAD LT), `ezdxf` (chỉ xuất DXF).

## 3. Thêm bước cho AutoCAD LT

1. Mở AutoCAD LT và một bản vẽ `.dwg`.
2. `OPTIONS` → tab **Files** → **Trusted Locations** → *Add* thư mục `...\MCP-autocad\lisp-code`
   (để AutoCAD không hỏi mỗi lần nạp file LISP).
3. Server tự nạp `mcp_dispatch.lsp` khi cần. Thư mục trao đổi lệnh mặc định là `C:\temp` (script đã tạo sẵn).

## 4. Bắt đầu sử dụng

1. Mở AutoCAD và một bản vẽ (đơn vị **mm**, khuyên dùng template `acadiso.dwt`).
2. Hỏi Claude: **"Kiểm tra kết nối AutoCAD"** → Claude gọi `system status`, phải thấy `backend: com` (hoặc `file_ipc`).
3. Ra lệnh vẽ. Một số câu mẫu:

- *"Tạo các layer kiến trúc chuẩn và đặt tỉ lệ kích thước 1/100."*
- *"Vẽ lưới trục: trục ngang 3600, 4200, 3600; trục dọc 4500, 3000; có ghi kích thước."*
- *"Đặt cột 220x220 tại tất cả các giao điểm lưới trục."*
- *"Vẽ tường bao dày 220 theo lưới trục, kín. Cạnh dưới có cửa đi 2 cánh rộng 1400 cách trục 1 là 1200, ký hiệu D1; cửa sổ 1800 cách trục 1 là 5000, ký hiệu S1. Hatch tường ANSI31."*
- *"Vẽ phòng ngủ 3600x4500 ở góc dưới trái, tường 200, cửa đi 900 ở cạnh trên mở vào trong, cửa sổ 1200 ở giữa cạnh trái, ghi tên PHÒNG NGỦ."*
- *"Tính diện tích đa giác (0,0) (5000,0) (5000,4000) (0,4000)."*
- *"Zoom toàn bộ và chụp màn hình cho tôi xem."*
- *"Lưu bản vẽ vào D:\\DuAn\\matbang.dwg."*

### Các nhóm công cụ

| Công cụ | Dùng để |
|---|---|
| `architecture` | Kiến trúc: `setup` (layer + DIMSCALE), `wall` (tường có lỗ cửa), `room`, `grid` (lưới trục), `columns`, `room_label`, `dimension_chain`, `area` |
| `entity` | Line, polyline, chữ nhật, tròn, cung, ellipse, mtext, hatch; copy/move/rotate/scale/mirror/offset/array/xoá |
| `layer` | Tạo layer, đặt layer hiện hành, màu, kiểu đường, khoá/đóng băng |
| `block` | Định nghĩa block, chèn block, thuộc tính (attribute) |
| `annotation` | Chữ, kích thước thẳng/nghiêng/góc/bán kính, leader |
| `drawing` | Tạo/mở/lưu bản vẽ, xuất DXF, in PDF, undo/redo |
| `view` | Zoom, chụp màn hình |
| `system` | Kiểm tra trạng thái, chạy AutoLISP |

### Quy ước của công cụ kiến trúc

- Đơn vị **mm**, góc tính bằng **độ**.
- Toạ độ tường là **đường tim tường**; `justify: left/right` để vẽ tường lệch về một phía.
- Lỗ cửa trên `wall`: `segment` là số thứ tự đoạn (đếm từ 0), `offset` là khoảng cách từ đầu đoạn đến mép lỗ cửa.
- Trên `room`: `side` = `bottom/right/top/left`, `offset` tính từ đầu trái (cạnh trên/dưới) hoặc đầu dưới (cạnh trái/phải).
- Layer chuẩn: `A-TUONG`, `A-HATCH-TUONG`, `A-COT`, `A-CUA`, `A-TRUC` (nét CENTER), `A-KICHTHUOC`, `A-CHU`, `A-THIETBI`.
- Giới hạn hiện tại: các bức tường vẽ bằng **các lệnh khác nhau** sẽ không tự cắt nhau tại chỗ giao chữ T
  (dùng `TRIM` hoặc vẽ tường bao bằng một đường kín, tường ngăn vẽ sau).

## 4b. Gọi Claude ngay trong AutoCAD (lệnh CLAUDE)

Không muốn chuyển qua lại Claude Desktop? Nạp `lisp-code\claude.lsp` rồi gõ **`CLAUDE`** trên dòng lệnh AutoCAD,
viết yêu cầu, Claude vẽ luôn vào bản vẽ. Cần AutoCAD bản đầy đủ và API key của Anthropic
(`cai-dat.bat` sẽ hỏi). Chi tiết: **[HUONG-DAN-CLAUDE-LISP.md](HUONG-DAN-CLAUDE-LISP.md)**.

## 5. Xử lý sự cố

| Hiện tượng | Cách xử lý |
|---|---|
| Claude không thấy công cụ `autocad` | Thoát hẳn Claude Desktop rồi mở lại; kiểm tra đường dẫn `python.exe` trong file cấu hình có tồn tại |
| `backend: ezdxf` dù đã mở AutoCAD | AutoCAD LT cũ hơn 2024, hoặc AutoCAD chưa mở bản vẽ nào. Với AutoCAD đầy đủ, đặt `AUTOCAD_MCP_BACKEND=com` |
| "Call was rejected by callee" | AutoCAD đang bận (đang mở hộp thoại, đang chạy lệnh). Bấm `Esc` trong AutoCAD rồi thử lại |
| Chữ kích thước quá nhỏ | Gọi `architecture setup` với `dim_scale` = mẫu số tỉ lệ (100 cho 1/100) |
| Xem log | Claude Desktop → Settings → Developer → `autocad` → *Open Logs Folder* |

Cập nhật phiên bản mới: tải lại ZIP (hoặc `git pull`), chép đè, rồi chạy lại `cai-dat.bat`.
