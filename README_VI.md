# MiLMMT Book Translator 1.0

Phần mềm dịch sách tiếng Trung sang tiếng Việt hoàn toàn local, dùng MiLMMT-46-4B-v0.1 bản GGUF Q4_K_M và llama.cpp.

## Điểm chính

- Tự tải model khoảng 3 GB và backend llama.cpp ở lần dịch đầu tiên.
- Tự dùng NVIDIA CUDA 12.4 khi phát hiện GPU NVIDIA; có Vulkan và CPU dự phòng. Tiến trình suy luận được đặt ưu tiên thấp hơn giao diện để máy vẫn phản hồi.
- SQLite WAL lưu từng đoạn ngay khi hoàn thành. Tắt máy, mất điện hoặc đóng ứng dụng vẫn tiếp tục được.
- Không nạp toàn bộ bản dịch vào RAM khi chạy. Mỗi lần chỉ lấy một batch nhỏ từ SQLite. TXT/Markdown cũng được nhập theo luồng và ghi từng lô 500 đoạn.
- Dịch batch để tăng tốc; nếu marker bị lỗi, tự động dịch lại từng đoạn.
- Khóa thuật ngữ bằng placeholder và kiểm tra thuật ngữ bị mất.
- Phát hiện kết quả rỗng, quá ngắn hoặc còn quá nhiều chữ Hán để thử lại. Nếu máy chủ local ngắt, ứng dụng tự khởi động lại và tiếp tục.
- Hỗ trợ Trung giản thể/phồn thể; TXT, Markdown, DOCX, PDF có lớp chữ. Dự án trên 6.000 đoạn được xuất Word thành nhiều phần để tránh Word/Python hết RAM.
- Nạp thuật ngữ CSV/XLSX/TXT hoặc thêm trực tiếp trên giao diện.

## Cấu hình khuyến nghị cho RTX 4060 8 GB

- Backend: Tự động hoặc NVIDIA CUDA 12.4
- Context: 4096
- Ký tự mỗi đoạn: 800
- Số đoạn mỗi batch: 2
- GPU layers: 99

## Chạy mã nguồn

Nhấp đúp `run_dev.bat`.

## Đóng gói tự động

Nhấp đúp `build_exe.bat`. Script sẽ:

1. Kiểm tra/cài Python 3.11 bằng winget nếu cần.
2. Tạo môi trường build riêng.
3. Cài thư viện.
4. Dựng ứng dụng bằng PyInstaller theo chế độ one-folder ổn định.
5. Tạo bản Portable ZIP.
6. Cài Inno Setup bằng winget nếu cần và tạo `release\MiLMMT_Book_Translator_Setup.exe`.

## Lưu ý quan trọng

- Model không được đóng kèm trong bộ cài để tránh bộ cài nhiều GB và để tuân thủ giấy phép. Ứng dụng tải model từ Hugging Face khi người dùng bắt đầu dịch lần đầu.
- PDF scan chỉ có ảnh sẽ không đọc được. Hãy OCR trước rồi nhập lại.
- Bản DOCX xuất mới giữ thứ tự và style đoạn cơ bản. Các bố cục phức tạp, textbox, chú thích cuối trang và định dạng theo từng run có thể không được giữ nguyên.
- Kiến trúc được thiết kế cho dự án hàng chục nghìn trang bằng checkpoint SQLite và xuất file theo phần; tổng thời gian vẫn phụ thuộc số lượng chữ và tốc độ GPU.
- Không nên đặt context/batch quá cao vì tốc độ không tăng tuyến tính và có thể làm hết VRAM.

## Dữ liệu

Dữ liệu nằm trong `%LOCALAPPDATA%\MiLMMTBookTranslator`:

- `translator.sqlite3`: dự án, checkpoint, thuật ngữ
- `models`: model tải về
- `llama_backend`: llama.cpp
- `logs`: log khởi động
- `exports`: thư mục xuất mặc định
