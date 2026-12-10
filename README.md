# Auto Data Pipeline

Auto Data Pipeline biến tệp CSV, Excel hoặc JSON thành **dữ liệu sạch, dashboard và báo cáo HTML**. Ứng dụng Streamlit tiếng Việt chạy cục bộ, phù hợp cho các công việc lặp lại như kiểm tra file bán hàng hằng tuần, xử lý ô thiếu hoặc dòng trùng, rồi chia sẻ số liệu với đồng nghiệp.

**Luồng sử dụng:** Nạp tệp → Kiểm tra dữ liệu gốc → Chọn quy tắc làm sạch → Xem Dashboard → Tải kết quả.

- **Kiểm tra dữ liệu:** Xem trước các dòng, kiểu dữ liệu suy luận, số ô thiếu, dòng trùng và ngoại lệ.
- **Làm sạch có thể kiểm tra lại:** Áp dụng quy tắc lên bản sao, so sánh chỉ số trước–sau và xem nhật ký thay đổi.
- **Phân tích và chia sẻ:** Chuyển giữa dashboard chất lượng dữ liệu và bán hàng. Tải CSV, XLSX, nhật ký CSV hoặc báo cáo HTML tương tác mở ngoại tuyến.

Giao diện có chế độ sáng cam đào và chế độ tối nền đen, với bố cục thích ứng cho màn hình hẹp.

## Cài đặt và chạy

Cần **Python 3.11 trở lên**. Sau khi clone repo, mở terminal ở thư mục gốc của dự án và chạy các lệnh tương ứng với hệ điều hành.

**macOS hoặc Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

**Windows PowerShell**

Kiểm tra `py -3 --version` trả về Python 3.11 trở lên trước khi tạo môi trường ảo.

```powershell
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m streamlit run app.py
```

Mở [http://127.0.0.1:8501](http://127.0.0.1:8501). Sau khi cài thư viện, ứng dụng và báo cáo HTML có thể dùng mà không cần kết nối Internet.

## Dùng thử với dữ liệu mẫu

1. Trong **Dữ liệu gốc**, chọn **Nạp dữ liệu mẫu** để mở 5.000 dòng bán hàng giả lập.
2. Chọn **Thiết lập làm sạch → Chạy làm sạch**. Với thiết lập mặc định, dữ liệu mẫu còn **4.950 dòng**. Xem chỉ số trước–sau và nhật ký ngay trên màn hình.
3. Chọn **Xem Dashboard**. Để thử lọc, mở **Bộ lọc dữ liệu**, chọn cột `city` rồi chọn `Ho Chi Minh`. Đổi **Loại báo cáo** sang **Bán hàng** để xem doanh thu và số đơn.
4. Mở **Báo cáo & tải về** để tải kết quả. Mở **Lịch sử** để xem tệp gốc, thời gian, số dòng và điểm chất lượng của các lần chạy đã lưu.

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

## Cách xử lý dữ liệu

- Các quy tắc làm sạch gồm chuẩn hóa tên cột, khoảng trắng và ký hiệu rỗng, xóa dòng và cột rỗng, chuyển kiểu, chuẩn hóa danh mục, xử lý giá trị thiếu theo kiểu cột, xử lý ngoại lệ rồi xóa dòng trùng.
- Điểm chất lượng trên thang 100 dựa trên bốn tỷ lệ. Trọng số là 40% cho ô thiếu, 25% cho dòng trùng, 20% cho ngoại lệ theo khoảng tứ phân vị (IQR) và 15% cho giá trị không phù hợp với kiểu suy luận. Mẫu số được mô tả trong [src/profiler.py](src/profiler.py).
- Mặc định, app điền ô thiếu bằng trung vị với cột số, giá trị phổ biến nhất với cột danh mục và `Unknown` với cột văn bản. App giữ nguyên ô thiếu ở cột ngày giờ, đúng/sai và mã định danh.
- Quy tắc chuyển kiểu đọc `12%` thành `0.12`, ưu tiên ngày ISO và đọc ngày số mơ hồ theo thứ tự ngày trước tháng. Định dạng số hỗ trợ dấu phẩy phân tách hàng nghìn và dấu chấm thập phân. Giá trị không đọc được trong cột số, ngày hoặc đúng/sai có thể thành ô thiếu trước bước điền. Nhật ký ghi lại số lượng.
- Ngoại lệ được đánh dấu mặc định, giúp bạn xem lại giá trị gốc. Các lựa chọn khác là bỏ qua, đưa giá trị về ngưỡng IQR hoặc xóa dòng có ngoại lệ.

## Dashboard và báo cáo HTML

| Loại báo cáo | Dùng để xem |
| --- | --- |
| **Chất lượng dữ liệu** *(mặc định)* | Điểm chất lượng, số dòng, tỷ lệ ô thiếu và dòng trùng. Có so sánh tỷ lệ thiếu trước–sau và các biểu đồ phân phối, xu hướng hoặc tương quan khi có cột phù hợp. |
| **Bán hàng** | Tổng doanh thu, số mã đơn duy nhất và giá trị đơn trung bình. Chọn cột **Ngày đơn**, **Mã đơn**, **Doanh thu**, và có thể thêm một cột phân nhóm để xem nhóm nào có doanh thu cao nhất. |

Cả hai chế độ có **Tóm tắt 60 giây**. Với dữ liệu mẫu, app gợi ý `order_date`, `order_id`, `total_amount` và `category` cho báo cáo bán hàng. Doanh thu được cộng theo từng dòng hợp lệ, còn mã đơn lặp được đếm một lần. Chọn cột thành tiền theo dòng và dùng cùng một đơn vị tiền trong cột đó.

**Phạm vi số liệu:** Bộ lọc giúp khám phá một phần dữ liệu trên Dashboard. Trong chế độ Chất lượng dữ liệu, tóm tắt và biểu đồ trước–sau vẫn dùng toàn bộ lần chạy. Mọi tệp tải về đều dùng toàn bộ lần chạy, kể cả khi Dashboard đang lọc. Nếu báo cáo bán hàng chưa có cột phù hợp hoặc không có dòng hợp lệ, chọn **Chất lượng dữ liệu** để xuất HTML.

## Lưu trữ và giới hạn

- DuckDB lưu dữ liệu sạch và thông tin lần chạy trong `data/pipeline.db` trên máy chạy ứng dụng. Các tệp xuất được tải qua trình duyệt.
- Pipeline xử lý dữ liệu trong bộ nhớ. Tệp XLSX nén có thể cần RAM lớn hơn nhiều so với kích thước tệp.
- Biểu đồ phân phối dùng tối đa 20.000 điểm mỗi cột. Biểu đồ so sánh ô thiếu hiển thị tối đa 12 cột và ma trận tương quan dùng tối đa 30 cột.

## Công nghệ và cấu trúc dự án

Dự án dùng Python, Streamlit, pandas, Plotly, DuckDB và Jinja2.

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

## Đóng góp và giấy phép

Xem [AGENTS.md](AGENTS.md) để biết quy ước chỉnh sửa, kiểm thử và đồng bộ tài liệu. Dùng dữ liệu giả lập trong ví dụ và ảnh minh họa. Giữ tệp tải lên, tệp xuất, cơ sở dữ liệu cục bộ và môi trường ảo ngoài commit.

Phát hành theo [giấy phép MIT](LICENSE).
