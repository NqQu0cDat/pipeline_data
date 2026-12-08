# Auto Data Pipeline

Ứng dụng Streamlit tiếng Việt để kiểm tra, làm sạch và phân tích dữ liệu dạng bảng trên máy cá nhân. Ứng dụng đọc CSV, XLSX và JSON, so sánh chất lượng dữ liệu trước và sau khi làm sạch, rồi xuất dữ liệu sạch, nhật ký và báo cáo HTML tương tác mở được ngoại tuyến.

## Cài đặt và chạy

Cần Python 3.11 trở lên. Chạy lệnh từ thư mục gốc của dự án.

**macOS hoặc Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

**Windows PowerShell**

```powershell
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m streamlit run app.py
```

Sau khi khởi động, mở [ứng dụng tại 127.0.0.1:8501](http://127.0.0.1:8501). Sau khi cài thư viện, ứng dụng có thể chạy ngoại tuyến.

## Dùng thử với dữ liệu mẫu

1. Trong **Dữ liệu gốc**, chọn **Nạp dữ liệu mẫu** để mở bộ dữ liệu bán hàng giả lập gồm 5.000 dòng. Màn hình hiển thị 100 dòng đầu, kiểu dữ liệu suy luận, số ô thiếu, số dòng trùng, thống kê số và ngoại lệ.
2. Chọn **Thiết lập làm sạch**, xem lại các quy tắc rồi bấm **Chạy làm sạch**. Với thiết lập mặc định, bộ dữ liệu mẫu còn 4.950 dòng sau khi loại dòng trùng. Xem chỉ số trước và sau cùng nhật ký ghi số dòng chịu tác động theo từng bước.
3. Chọn **Xem Dashboard**. Mở **Bộ lọc dữ liệu**, chọn cột `city` rồi chọn giá trị `Ho Chi Minh`. Để xem doanh thu và số đơn hàng, đổi **Loại báo cáo** sang **Bán hàng**.
4. Mở **Báo cáo & tải về** để tải CSV sạch, Excel sạch, nhật ký CSV hoặc báo cáo HTML. Tệp xuất sử dụng toàn bộ lần chạy, kể cả khi Dashboard đang lọc.
5. Mở **Lịch sử** để xem các lần làm sạch đã lưu. DuckDB lưu dữ liệu sạch và thông tin lần chạy trong `data/pipeline.db`.

Bộ dữ liệu mẫu có sẵn trong [sample_data/messy_sales.csv](sample_data/messy_sales.csv). Chạy `python scripts/generate_sample_data.py` để tạo lại tệp.

## Dữ liệu đầu vào

Tải tệp ở mục **Nguồn dữ liệu** trên thanh bên. Giới hạn mỗi tệp là 200 MiB.

| Định dạng | Cách đọc |
| --- | --- |
| CSV | Tự nhận diện bảng mã và dấu phân cách. Bộ nạp giữ giá trị ở dạng chuỗi để bảo toàn số 0 đầu của mã. |
| XLSX | Đọc một trang tính do người dùng chọn. |
| JSON | Đọc mảng các đối tượng phẳng, mã hóa UTF-8 và có thể có BOM. Mỗi đối tượng là một dòng. Khóa bị thiếu và giá trị `null` được tính là ô thiếu. |

Ví dụ dưới đây biểu diễn hai dòng dữ liệu JSON.

```json
[
  {"ma_don": "00123", "so_luong": 2},
  {"ma_don": "00124", "so_luong": null}
]
```

## Làm sạch và phân tích

- Các quy tắc làm sạch gồm chuẩn hóa tên cột, khoảng trắng và ký hiệu rỗng, xóa dòng và cột rỗng, chuyển kiểu, chuẩn hóa danh mục, xử lý giá trị thiếu theo kiểu cột, xử lý ngoại lệ rồi xóa dòng trùng.
- Điểm chất lượng trên thang 100 dựa trên bốn tỷ lệ. Trọng số là 40% cho ô thiếu, 25% cho dòng trùng, 20% cho ngoại lệ theo khoảng tứ phân vị (IQR) và 15% cho giá trị không phù hợp với kiểu suy luận. Mẫu số được mô tả trong [src/profiler.py](src/profiler.py).
- Quy tắc chuyển kiểu đọc `12%` thành `0.12`, ưu tiên ngày ISO và đọc ngày số mơ hồ theo thứ tự ngày trước tháng. Định dạng số hỗ trợ dấu phẩy phân tách hàng nghìn và dấu chấm thập phân. Giá trị không đọc được trong cột số, ngày hoặc đúng/sai có thể thành ô thiếu trước bước điền. Nhật ký ghi lại số lượng.
- Cách xử lý ngoại lệ mặc định là đánh dấu. Có thể chọn giữ nguyên, đưa giá trị về ngưỡng IQR hoặc xóa dòng có ngoại lệ.

### Dashboard và báo cáo HTML

- **Chất lượng dữ liệu** là mẫu mặc định. Dashboard có bộ lọc theo ngày và danh mục, cùng các biểu đồ phân phối, chuỗi thời gian và tương quan khi có cột phù hợp. Báo cáo HTML gồm chỉ số trước và sau, nhật ký và biểu đồ tương tác.
- **Bán hàng** yêu cầu chọn cột **Ngày đơn**, **Mã đơn** và **Doanh thu**. Có thể chọn thêm cột phân nhóm. Với dữ liệu mẫu, ứng dụng tự gợi ý `order_date`, `order_id`, `total_amount` và `category`.
- Chỉ số bán hàng cộng doanh thu theo dòng hợp lệ, đếm mã đơn duy nhất và tính giá trị đơn trung bình. Mỗi dòng cần có ngày, mã đơn và doanh thu hợp lệ. Dùng cùng một đơn vị tiền cho toàn bộ cột doanh thu.
- Dashboard và trang **Báo cáo & tải về** dùng chung mẫu và lựa chọn cột. Nếu chưa chọn đủ cột hoặc không có dòng bán hàng hợp lệ, chọn **Chất lượng dữ liệu** để xuất HTML.

### Giới hạn

- Pipeline xử lý dữ liệu trong bộ nhớ. Tệp XLSX nén có thể cần lượng RAM lớn hơn nhiều so với kích thước tệp.
- Biểu đồ phân phối dùng tối đa 20.000 điểm mỗi cột. Biểu đồ so sánh ô thiếu hiển thị tối đa 12 cột và ma trận tương quan dùng tối đa 30 cột.

## Cấu trúc dự án

| Đường dẫn | Nội dung |
| --- | --- |
| [app.py](app.py) | Giao diện Streamlit, điều hướng và trạng thái phiên |
| [src/](src/) | Đọc dữ liệu, lập hồ sơ, làm sạch, phân tích bán hàng, tạo biểu đồ và lưu DuckDB |
| [templates/](templates/) | Mẫu Jinja2 cho báo cáo HTML ngoại tuyến |
| [.streamlit/config.toml](.streamlit/config.toml), [assets/workspace.css](assets/workspace.css) | Giao diện sáng, tối và kiểu hiển thị |
| [sample_data/](sample_data/), [scripts/](scripts/) | Dữ liệu bán hàng giả lập và mã tạo dữ liệu mẫu |
| [tests/](tests/) | Kiểm thử dữ liệu, báo cáo và luồng sử dụng Streamlit |

## Kiểm thử

Chạy bộ kiểm thử từ thư mục gốc bằng Python trong môi trường ảo.

```bash
python -m pytest -q
```

## Trước khi đưa lên Git

Giữ tệp tải lên, tệp xuất, cơ sở dữ liệu cục bộ và môi trường ảo ngoài commit. [Danh sách loại trừ trong .gitignore](.gitignore) đã bao gồm `data/`, `*.db` và `.venv/`. Dùng dữ liệu giả lập trong ví dụ và ảnh minh họa.

Kiểm tra danh sách tệp trong thư mục làm việc và các thay đổi đã được đưa vào vùng staging trước khi commit.

```bash
git status --short
git diff --cached --stat
```
