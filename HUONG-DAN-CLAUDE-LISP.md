# Lệnh CLAUDE trong AutoCAD (AutoLISP)

Gõ **`CLAUDE`** ngay trên dòng lệnh AutoCAD, viết yêu cầu bằng tiếng Việt, Claude sẽ vẽ thẳng vào bản vẽ đang mở.
Không cần mở Claude Desktop. Claude dùng đúng bộ công cụ của MCP-autocad (tường, cửa, phòng, lưới trục, cột,
layer, kích thước, chữ...).

| Lệnh | Tác dụng |
|---|---|
| `CLAUDE` | Hỏi Claude. Nếu **chọn đối tượng trước** rồi mới gõ `CLAUDE`, Claude biết các đối tượng đó ("dời các đối tượng đã chọn sang phải 1000"). |
| `CLAUDEMOI` | Bắt đầu cuộc hội thoại mới (Claude quên các yêu cầu trước). |
| `CLAUDELOG` | Mở nhật ký: Claude đã gọi công cụ gì, lỗi gì. |
| `CLAUDEPY` | Chọn lại file `python.exe` nếu bạn chuyển thư mục MCP-autocad. |

Mỗi lần `CLAUDE` là **một nhóm undo**: gõ `U` một lần là huỷ toàn bộ những gì Claude vừa vẽ.

## Yêu cầu

- **AutoCAD bản đầy đủ** trên Windows (lệnh này điều khiển AutoCAD qua COM nên **không** dùng được với AutoCAD LT).
  AutoCAD 2021 trở lên giữ nguyên dấu tiếng Việt khi gõ yêu cầu; bản cũ hơn có thể mất dấu (vẫn dùng được, nên gõ không dấu).
- Máy có Internet.
- Một **API key của Anthropic**. Lưu ý: API tính tiền theo lượng dùng, **riêng** với gói Claude Pro/Max trên claude.ai.
  Tạo key ở https://console.anthropic.com/settings/keys (nạp credit trong mục Billing).
  Nếu bạn đã đăng nhập bằng lệnh `ant auth login` trên máy này thì không cần key.

## Cài đặt

1. Cập nhật mã nguồn MCP-autocad (tải lại ZIP hoặc `git pull`), rồi **nhấp đúp `cai-dat.bat`**. Script sẽ:
   - cài thêm thư viện `anthropic`;
   - ghi đường dẫn `python.exe` để `claude.lsp` tìm thấy;
   - hỏi **API key** và lưu vào `%USERPROFILE%\.autocad-mcp\claude.json` (chỉ trên máy bạn, không nằm trong bản vẽ hay file LISP);
   - hỏi có **tự nạp lệnh CLAUDE** mỗi khi mở AutoCAD không (thêm 1 dòng vào `acaddoc.lsp`, file cũ được sao lưu).
2. Trong AutoCAD: `OPTIONS` → tab **Files** → **Trusted Locations** → *Add* thư mục `...\MCP-autocad\lisp-code`
   để AutoCAD không cảnh báo mỗi lần nạp.
3. Mở lại AutoCAD (hoặc mở bản vẽ mới). Dòng lệnh hiện *"Da nap claude.lsp: go CLAUDE ..."* là xong.

### Tự nạp bằng tay (nếu không dùng script hoặc script không tìm thấy AutoCAD)

**Cách 1, Startup Suite (dễ nhất):** gõ `APPLOAD` → bấm **Contents...** dưới hình chiếc cặp *Startup Suite* →
**Add...** → chọn `...\MCP-autocad\lisp-code\claude.lsp` → **Close**. Từ nay mỗi bản vẽ mở ra đều có lệnh `CLAUDE`.

**Cách 2, acaddoc.lsp:** mở (hoặc tạo) file `acaddoc.lsp` trong thư mục Support của AutoCAD, ví dụ
`%APPDATA%\Autodesk\AutoCAD 2024\R24.3\enu\Support\acaddoc.lsp`, thêm dòng (dùng dấu `/`):

```lisp
(load "C:/MCP/MCP-autocad/lisp-code/claude.lsp")
```

**Chỉ thử một lần:** `APPLOAD` → chọn `claude.lsp` → **Load**.

## Cách dùng

1. Mở bản vẽ (đơn vị **mm**).
2. Gõ `CLAUDE` → Enter → gõ yêu cầu → Enter. Ví dụ:
   - `ve phong ngu 3600x4500 tuong 200, cua di 900 canh tren, cua so 1200 giua canh trai`
   - `Vẽ lưới trục 3600, 4200, 3600 theo X và 4500, 3000 theo Y, đặt cột 220x220 ở các giao điểm`
   - (chọn mấy đối tượng) `CLAUDE` → `đổi các đối tượng đã chọn sang layer A-THIETBI`
   - `ghi tên và diện tích cho phòng vừa vẽ`
3. AutoCAD **không bị khoá** trong lúc Claude làm việc. Tiến trình và câu trả lời hiện trên dòng lệnh:
   ```
   Claude dang xu ly: ve phong ngu 3600x4500 ...
   Claude dang chay: architecture room ...
   Claude: Da ve phong ngu 3600x4500, tuong 200, 1 cua di D1, 1 cua so S1.
   ```
   Tránh chạy lệnh khác hoặc mở hộp thoại trong vài giây Claude đang vẽ (AutoCAD sẽ từ chối lệnh từ bên ngoài khi đang bận).
4. Yêu cầu tiếp theo được hiểu theo ngữ cảnh: `CLAUDE` → `dời cửa sổ đó sang trái 500`. Hội thoại tự làm mới sau 2 giờ không dùng,
   hoặc gõ `CLAUDEMOI`.

## Tuỳ chỉnh

Sửa `%USERPROFILE%\.autocad-mcp\claude.json`:

```json
{
  "api_key": "sk-ant-...",
  "model": "claude-opus-5-5",
  "effort": "medium"
}
```

- `effort`: `low` (nhanh, rẻ) · `medium` (mặc định) · `high` / `xhigh` (bài phức tạp như cả mặt bằng nhiều phòng, chậm và tốn hơn).
- Muốn thấy cửa sổ Python đang chạy (để gỡ lỗi): gõ trên dòng lệnh `(setq *claude-show-console* T)`.

## Cách hoạt động

```
AutoCAD: lệnh CLAUDE (claude.lsp)
   │  ghi yêu cầu + handle đối tượng đang chọn vào %TEMP%\autocad-claude\request.txt
   │  chạy python -m autocad_mcp.ask_claude (không chờ, AutoCAD vẫn rảnh)
   ▼
Python (ask_claude.py) ──► Claude API (claude-opus-5-5)
   ▲                         │ Claude chọn công cụ: architecture / entity / layer / annotation ...
   └── chạy công cụ qua COM ◄┘ vẽ vào bản vẽ đang mở, báo kết quả lên dòng lệnh
```

## Xử lý sự cố

| Hiện tượng | Cách xử lý |
|---|---|
| `Unknown command "CLAUDE"` | Chưa nạp `claude.lsp`: xem phần *Tự nạp*. |
| Gõ CLAUDE xong không thấy gì | Gõ `CLAUDELOG` xem lỗi. Hay gặp nhất: chưa có API key, hết credit, mất mạng. |
| *API key khong hop le* | Chạy lại `cai-dat.bat` hoặc sửa `claude.json`. |
| *khong ket noi duoc AutoCAD qua COM* | Đang dùng AutoCAD LT (không hỗ trợ), hoặc chưa mở bản vẽ nào. |
| *Claude dang xu ly yeu cau truoc* | Đợi câu trả lời. Nếu chắc chắn không còn chạy (máy vừa treo), chọn **Co** để gửi tiếp. |
| Mất dấu tiếng Việt | AutoCAD 2020 trở về trước: gõ không dấu. |
