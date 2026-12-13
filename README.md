# Forma BI

Nền tảng AI Business Intelligence (BI) theo mô hình dùng API key cá nhân (BYOK - Bring Your Own Key với **Google Gemini** và **OpenAI**), kết hợp động cơ tính toán **DuckDB** trên máy tại `http://127.0.0.1:8765`. Trợ lý AI sử dụng **Function Calling đa bước** để tra cứu tài liệu, gọi công cụ truy vấn số liệu thật, phân tích ngữ cảnh hội thoại và dựng dashboard đa ngành; toàn bộ phép tính số liệu được biên dịch và thực thi an toàn trên DuckDB (không cho phép LLM sinh hoặc chạy SQL tự do, không bịa số liệu). Khi chưa nhập API key, ứng dụng vẫn có chế độ cục bộ theo quy tắc để tra cứu cơ bản.

---

## Tính năng chính

### 1. Trợ lý AI bằng API key cá nhân (Google Gemini và OpenAI)
- **Function Calling đa bước (tối đa 4 vòng lặp, 8 lần gọi công cụ):** Tách biệt 3 công cụ độc lập cho AI chủ động điều phối:
  - `query_data`: Chạy truy vấn 1 chiều hoặc 2 chiều trên DuckDB và trả số liệu thật về cho AI để AI tự đọc, phân tích và trả lời trực tiếp bằng tiếng Việt đúng trọng tâm.
  - `search_docs`: Tra cứu Kho tri thức (BM25 + Vector) khi cần định nghĩa chỉ số hoặc quy tắc nghiệp vụ.
  - `create_dashboard`: Chỉ kích hoạt khi người dùng yêu cầu tạo hoặc thiết kế dashboard (hoặc xác nhận đề xuất ở lượt trước), dựng bản nháp gồm KPI và biểu đồ đa góc nhìn đã xác thực số liệu thật.
- **Hiểu ngữ cảnh hội thoại nối tiếp:** Lưu đầy đủ lịch sử hỏi - đáp để xử lý tự nhiên các yêu cầu nối tiếp, đào sâu hoặc xác nhận ngắn.
- **Tự động dò model khả dụng (Gemini) và kiểm tra kết nối:** Nút **Kiểm tra kết nối** trong Cài đặt xác thực khóa, tự dò danh sách model Gemini đang mở cho API key hiện tại và tự động chuyển dự phòng khi gặp lỗi `404`, `429`, `503` hoặc `504`.
- **AI gợi ý ngữ nghĩa và KPI cho dữ liệu mới:** Đọc metadata bảng, thống kê Auto-EDA và vài giá trị mẫu (không gửi toàn bộ dữ liệu thô) để đề xuất lĩnh vực, grain từng dòng, giải thích cột viết tắt và các KPI khởi đầu.
- **Lưu API key mã hóa an toàn (Windows DPAPI):** Cho phép lưu khóa mã hóa gắn với tài khoản Windows hiện tại (`storage/forma/ai_settings.json`), tự nhớ nhà cung cấp và model đang dùng sau khi khởi động lại ứng dụng.
- **Kho tri thức lai (RAG):** Hỗ trợ tải tài liệu TXT, Markdown, PDF có văn bản và DOCX; tìm kiếm theo từng workspace bằng SQLite FTS5/BM25 kết hợp vector đa ngôn ngữ (`paraphrase-multilingual-MiniLM-L12-v2`).

### 2. Nhập dữ liệu đa nguồn (Tệp cục bộ và SQL qua URL)
- **Tệp cục bộ:** CSV, TSV, Excel (`.xlsx`, mỗi sheet thành một bảng), Parquet, JSON, JSONL, SQLite (`.sqlite`, `.sqlite3`, `.db`) và gói ZIP chứa nhiều tệp bảng.
- **Cơ sở dữ liệu SQL chỉ đọc qua URL:** Kết nối trực tiếp MySQL / MariaDB và PostgreSQL ngay trên giao diện bằng URL kết nối (`mysql://...`, `postgresql://...`), hỗ trợ tìm kiếm bảng, chọn giới hạn số dòng sao chép (5.000 đến 500.000 dòng/bảng) và luôn chạy trong giao dịch `READ ONLY`. Mật khẩu trong URL không được lưu lại.

### 3. Cổng kiểm tra chất lượng (Data Readiness Gate) và Tự động làm sạch
- **Lưu tách biệt dữ liệu gốc và dữ liệu phân tích:** Mỗi bảng lưu đồng thời `raw_records` (nguyên bản) và `records` (đã làm sạch) trong DuckDB, cho phép áp dụng, tùy chỉnh hoặc khôi phục dữ liệu gốc bất cứ lúc nào.
- **Auto-EDA và phân loại 3 mức sẵn sàng:**
  - **Sẵn sàng:** Đủ điều kiện phân tích trực tiếp.
  - **Cần tối ưu nhẹ:** Tự phát hiện chuỗi rỗng (`N/A`, `null`, `-`), số dính ký hiệu tiền tệ (`đ`, `VND`, `$`) hoặc dấu phân cách hàng nghìn, ngày lỗi định dạng, khoảng trắng và chữ hoa/thường gây tách nhóm giả, dòng trống, dòng trùng lặp, cột trống, và dòng `Tổng cộng / Total` ở cuối bảng. Hỗ trợ làm sạch bằng một nút bấm (**Tự động tối ưu**) hoặc tùy chỉnh từng quy tắc và kiểu cột.
  - **Cần chỉnh file gốc:** Cảnh báo sớm các lỗi cấu trúc nặng như tiêu đề gộp ô nhiều tầng (`Unnamed`), bảng ngang dạng Pivot hoặc bảng trống quá nhiều.

### 4. Mô hình dữ liệu nhiều bảng và Gộp dọc (Union)
- **Tự động dò liên kết giữa nhiều tệp CSV (Value Overlap):** Phát hiện quan hệ `N -> 1` và `1 <-> 1` dựa trên tỷ lệ khớp giá trị thực tế trên DuckDB, hoạt động ngay cả khi tên cột khóa khác nhau hoặc lệch kiểu dữ liệu (`number` và `category`).
- **Tự đồng bộ khóa khi liên kết:** Hỗ trợ đồng bộ kiểu chuỗi cho cột khóa và khử trùng lặp/ô trống phía `1` ngay khi xác nhận liên kết.
- **Đọc khóa ngoại SQL tự động:** Tự nhận diện khóa ngoại một cột khi nhập từ SQLite, MySQL hoặc PostgreSQL.
- **Phát hiện và Gộp dọc (Union):** Tự nhận diện các bảng có cấu trúc cột tương đồng (ví dụ các tệp tách theo tháng/chi nhánh) để gộp thành một bảng duy nhất kèm cột `Nguồn dữ liệu`.

### 5. Phân tích 1 chiều, 2 chiều và 13 loại biểu đồ
- **1 chiều:** Thẻ KPI (`kpi`), Đường (`line`), Miền (`area`), Thanh ngang (`bar`), Cột (`column`), Vòng (`donut`), Tròn (`pie`), Treemap tỷ trọng (`treemap`), Bảng (`table`).
- **2 chiều (`dimension` x `dimension2`):** Cột chồng (`stacked` cho đại lượng cộng được), Cột nhóm (`grouped`), Bản đồ nhiệt (`heatmap`), Bảng chéo Pivot (`pivot`) và Đường/Miền đa chuỗi.
- **Tính tổng chuẩn grain:** Trong truy vấn nối bảng và bảng Pivot, mọi tổng hàng, tổng cột và tổng chung đều được DuckDB tính lại từ dữ liệu gốc, tránh sai số cộng dồn tỷ lệ, trung bình hoặc số đếm duy nhất.
- **Chỉ số nghiệp vụ (Semantic Layer):** Hỗ trợ 13 phép tính cấu hình sẵn kèm **điều kiện lọc mặc định** (`eq`, `ne`, `gt`, `gte`, `lt`, `lte`, `in`, `not_in`, `contains`, `is_null`, `not_null`), từ đồng nghĩa và mô tả cột.
- **Minh bạch chất lượng:** Hiển thị ghi chú chất lượng dữ liệu trực tiếp trên biểu đồ khi truy vấn chạm cột thiếu nhiều dữ liệu hoặc liên kết có dòng không khớp khóa; hỗ trợ xem SQL đã chạy và xuất CSV (gồm cả định dạng ma trận cho Pivot).

### 6. Trình sửa Dashboard
- Kéo thả, thay đổi kích thước theo lưới hoặc nhập tọa độ `X`, `Y`, `Rộng`, `Cao` theo pixel, xếp chồng lớp (`Lên trước`, `Ra sau`), bộ lọc toàn trang, chèn thẻ văn bản và hình ảnh.

---

## Chuẩn dữ liệu đầu vào

Để phân tích chính xác, người dùng cần đảm bảo 4 điều kiện cấu trúc cơ bản:
1. Bảng phẳng có đúng 1 hàng tiêu đề duy nhất (không gộp ô nhiều tầng, không dùng bảng ma trận/pivot có cột trải ngang theo tháng).
2. Mỗi tệp CSV hoặc mỗi sheet Excel chỉ chứa 1 bảng dữ liệu duy nhất.
3. Mỗi cột giữ một ý nghĩa thống nhất; không dùng màu tô Excel để biểu thị trạng thái nghiệp vụ.
4. Với nhiều bảng cần liên kết, cần có cột mã chung (không bắt buộc giống tên cột) và bảng danh mục nên có mã duy nhất; với nhiều tệp cần gộp dọc, giữ tên cột giống nhau.

Các lỗi hình thức phổ biến (ký hiệu tiền tệ, dấu phẩy hàng nghìn, chuỗi `N/A`/`-`, khoảng trắng thừa, chênh lệch hoa/thường, dòng trống/trùng lặp, dòng `Tổng cộng`, lệch kiểu cột khóa) sẽ do hệ thống tự phát hiện và hỗ trợ tối ưu.

### Giới hạn hệ thống

| Hạng mục | Giới hạn |
|---|---|
| Dung lượng mỗi lần tải tệp | 80 MB |
| Kích thước mỗi bảng | 500.000 dòng, 180 cột |
| Số bảng mỗi workspace | 24 bảng |
| Ảnh tải lên | 5 MB (PNG, JPEG, WebP) |
| Tài liệu Kho tri thức | 10 MB / tệp, 120.000 ký tự / tệp, 500.000 ký tự / workspace |

---

## Cài đặt và Khởi động

Yêu cầu: Python 3.11+ (đã kiểm thử trên Python 3.13 64-bit) và Node.js 20+ (nếu cần build lại giao diện React).

### Khởi động nhanh trên Windows
1. Nhấp đúp `Start-Forma.bat` tại thư mục gốc. Script tự tạo môi trường `.venv` (nếu chưa có), cài đặt gói Python, build giao diện (nếu thiếu `frontend/dist`), dừng tiến trình cũ trên cổng `8765` và khởi chạy máy chủ tại `http://127.0.0.1:8765`.
2. Mở mục **Cài đặt** trên giao diện web, chọn **Gemini** hoặc **OpenAI**, dán API key của bạn (tích chọn lưu mã hóa bằng Windows DPAPI để không mất khi mở lại), sau đó bấm **Kiểm tra kết nối** để bắt đầu dùng Trợ lý AI.
3. Để bật tìm kiếm vector cục bộ cho Kho tri thức, chạy `Setup-Vector.bat` một lần rồi khởi động lại ứng dụng (tải PyTorch, Sentence Transformers và mô hình MiniLM). Khi chưa có mô hình vector, tìm kiếm BM25 vẫn hoạt động bình thường.

### Cài đặt và chạy thủ công (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
.\.venv\Scripts\python.exe run.py
```

Chạy không tự mở trình duyệt:

```powershell
.\.venv\Scripts\python.exe run.py --no-browser
```

Phát triển giao diện với hot-reload (giữ FastAPI chạy ở cổng `8765`, mở terminal thứ hai):

```powershell
npm.cmd --prefix frontend run dev
```

Tài liệu API tương tác (Swagger UI): `http://127.0.0.1:8765/api/docs`.

---

## Cấu hình AI, Cơ sở dữ liệu và Bảo mật

- **API key và Model:** Cấu hình trực tiếp tại mục **Cài đặt** (hỗ trợ nút **Kiểm tra kết nối** và đổi tên model). Trên Windows, có tùy chọn lưu API key mã hóa bằng **Windows DPAPI** (`storage/forma/ai_settings.json`, gắn với tài khoản Windows hiện tại) để không phải nhập lại khi khởi động lại máy chủ.
- **Biến môi trường hỗ trợ:**
  - `GEMINI_API_KEY`, `GEMINI_MODEL`
  - `OPENAI_API_KEY`, `OPENAI_MODEL`
  - `FORMA_MYSQL_URL`, `FORMA_POSTGRESQL_URL` (URL SQLAlchemy chỉ đọc mặc định trên máy chủ)
  - `FORMA_DATA` (thư mục lưu trữ dữ liệu ứng dụng, mặc định `storage/forma`)
  - `FORMA_APP_DB` (chuỗi kết nối DB metadata, mặc định SQLite trong `FORMA_DATA`)
  - `FORMA_VECTOR=0` (tắt nạp mô hình vector)
- **Phạm vi bảo mật:** Máy chủ chỉ lắng nghe `127.0.0.1`, phục vụ môi trường cục bộ một người dùng. Không đưa khóa API vào mã nguồn và không mở cổng trực tiếp ra Internet. Khi bật Gemini hoặc OpenAI, backend chỉ gửi ngữ cảnh cấu trúc bảng, thống kê mô tả, giá trị mẫu ngắn, định nghĩa KPI, trích đoạn tài liệu liên quan và kết quả tổng hợp từ công cụ cho nhà cung cấp.

---

## Bộ dữ liệu mẫu và Kiểm thử

Ứng dụng khởi tạo sẵn 2 workspace mẫu (**Olist Commerce** từ `samples/olist.sqlite3` và **Marketing Lab** từ `samples/marketing.csv`), đồng thời đi kèm 6 bộ dữ liệu kiểm thử đa ngành tại `samples/test_datasets/`:

| Thư mục | Nội dung | Mục đích kiểm thử |
|---|---|---|
| `1_ban_le_nhieu_csv` | `don_hang.csv`, `khach_hang.csv`, `san_pham.csv` | Tự dò liên kết nhiều CSV khác tên cột, lệch kiểu và trùng khóa |
| `2_du_lieu_ban_de_test_lam_sach` | `doanh_so_ban_hang_ban.csv` | Cổng Readiness mức Vàng và chức năng Tự động tối ưu 1-click |
| `3_gop_nhieu_thang_union` | `quang_cao_2025_T01.csv` đến `T03.csv` | Phát hiện và gộp dọc (Union) nhiều tệp cùng cấu trúc |
| `4_nhan_su_excel` | `nhan_su_doanh_nghiep.xlsx` | Excel nhiều sheet ngành Nhân sự và phân tích 2 chiều |
| `5_file_loi_cau_truc_do` | `bao_cao_pivot_loi.csv` | Cổng Readiness mức Đỏ cảnh báo bảng Pivot và tiêu đề lỗi |
| `6_sql_van_tai_sqlite` | `van_tai_logistics.sqlite3` | SQLite 4 bảng có khóa ngoại SQL 2 tầng ngành Vận tải |

Ngoài ra, màn hình **Thêm nguồn dữ liệu** tích hợp sẵn nút điền nhanh 2 URL cơ sở dữ liệu SQL công khai chỉ đọc của EMBL-EBI (`Rfam` MySQL và `RNAcentral` PostgreSQL) để kiểm thử nhập dữ liệu SQL trực tiếp qua URL.

---

## Cấu trúc mã nguồn

| Tệp | Trách nhiệm |
|---|---|
| `backend/main.py` | FastAPI endpoints, xác thực đầu vào, SSE streaming, phục vụ frontend tĩnh |
| `backend/models.py` | Pydantic schemas cho Query (1D/2D), Metric, CleaningRecipe, Board, Snapshot |
| `backend/db.py` | SQLAlchemy lưu metadata workspace trong SQLite |
| `backend/ingest.py` | Đọc tệp đa định dạng, kết nối MySQL/PostgreSQL chỉ đọc qua URL, khởi tạo DuckDB |
| `backend/quality.py` | Auto-EDA, đánh giá mức sẵn sàng dữ liệu và bộ áp dụng quy tắc làm sạch không phá gốc |
| `backend/relations.py` | Tự dò liên kết nhiều CSV bằng khớp giá trị trên DuckDB và gộp dọc Union |
| `backend/profiles.py` | Nhận diện vai trò cột, đề xuất cấu hình phân tích bảng và cảnh báo nghiệp vụ |
| `backend/analytics.py` | Xác thực cột/phép tính, tìm đường nối, biên dịch SQL 1 chiều và ma trận 2 chiều trên DuckDB |
| `backend/rag.py` | Truy xuất tri thức theo workspace bằng FTS5/BM25 kết hợp vector đa ngôn ngữ |
| `backend/assistant.py` | Bộ phân tích cục bộ và vòng lặp AI Function Calling cho Gemini / OpenAI |
| `backend/secrets_store.py` | Lưu cấu hình AI và mã hóa API key bằng Windows DPAPI |
| `frontend/src/main.jsx`, `store.js` | React Router, Redux Toolkit, quản lý workspace, chủ đề và SSE |
| `frontend/src/data.jsx`, `quality.jsx` | Nhập tệp/SQL URL, hướng dẫn chuẩn dữ liệu, làm sạch, mô hình quan hệ và chỉ số |
| `frontend/src/analysis.jsx` | Xác nhận grain bảng, xem trước dashboard và AI gợi ý ngữ nghĩa |
| `frontend/src/assistant.jsx` | Giao diện trò chuyện AI, bản nháp dashboard, kho tri thức và cài đặt API |
| `frontend/src/dashboard.jsx`, `charts.jsx`, `layout.js` | Trình sửa bố cục pixel, 13 loại biểu đồ ECharts/Pivot, kiểm tra SQL và xuất CSV |
| `tests/test_app.py`, `tests/layout.test.mjs` | Kiểm thử tích hợp API backend và kiểm thử bố cục frontend |

---

## Chạy kiểm thử

```powershell
.\.venv\Scripts\python.exe -m pytest -q
node --test tests/layout.test.mjs
```

Bộ kiểm thử chạy trên thư mục dữ liệu tạm tách biệt (`FORMA_DATA`), tắt nạp mô hình vector và không gọi ra dịch vụ AI bên ngoài.
