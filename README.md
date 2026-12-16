# ChatBDU — Trợ lý sinh viên Trường Đại học Bình Dương

ChatBDU là ứng dụng web hỗ trợ tra cứu học phí, học bổng, tuyển sinh, quy chế và thủ tục học vụ. Hệ thống kết hợp mô hình ngôn ngữ với kỹ thuật Retrieval-Augmented Generation (RAG) để tạo câu trả lời dựa trên tài liệu của trường và cung cấp nguồn tham khảo.

**Phiên bản:** 1.0-stable

## Chức năng chính

- Hỏi đáp tiếng Việt, xử lý câu hỏi nối tiếp và hiển thị nguồn tham khảo.
- Đăng ký, đăng nhập, quản lý hồ sơ, lịch sử hội thoại và phản hồi câu trả lời.
- Quản trị người dùng, tài liệu, cấu hình RAG, mô hình ngôn ngữ và prompt.

## Công nghệ

| Thành phần | Công nghệ |
| --- | --- |
| Giao diện | React, Vite, Tailwind CSS |
| API và cơ sở dữ liệu | FastAPI, SQLite |
| Truy xuất | BM25, FAISS, BGE-M3, Weighted RRF, BGE Reranker |
| Mô hình mặc định | Qwen 3.8 27B (`qwen3.8:27b`) |
| Mô hình thay thế | Gemma 4 26B QAT (`gemma4:26b-a4b-it-qat`) |
| Suy luận | Ollama |

## Cấu trúc dự án

```text
chatbot-bdu-rag/
├── backend/             # API, xác thực, quản trị và kiểm thử
├── frontend/            # Mã nguồn giao diện web
├── rag_engine/          # Lõi truy xuất và sinh câu trả lời
├── scripts/             # Khởi chạy, kiểm tra, sao lưu dữ liệu
├── data/                # Dữ liệu nền, cung cấp riêng
│   ├── bdu-knowledge-v1/
│   └── bdu-vector-v1/
├── docs/                # Kiến trúc và hướng dẫn triển khai
└── README.md
```

## Cài đặt và chạy

Môi trường triển khai đề xuất: Ubuntu, Python 3.11/3.12, Ollama và GPU NVIDIA có CUDA. Gói mã nguồn không chứa corpus, vector, mô hình Ollama hoặc dữ liệu người dùng. Cần cung cấp ba tệp dữ liệu nền đúng phiên bản và cài đặt môi trường trước khi chạy thật.

1. Chuẩn bị Python, các thư viện RAG và Ollama theo [hướng dẫn triển khai](docs/DEPLOYMENT.md).
2. Tải [dữ liệu ChatBDU từ Google Drive](https://drive.google.com/drive/u/0/folders/1AhcwLazbk7o_YdL0gMRzs7-4bxb1FP2x), đặt dữ liệu vào `data/`, tạo cấu hình `backend/.env` và thiết lập mật khẩu quản trị lần đầu.
3. Tại thư mục gốc dự án, sau khi kích hoạt môi trường Python và cấu hình:

```bash
bash scripts/check_env.sh
bash scripts/start.sh
```

Ứng dụng phục vụ giao diện và API trên cổng `8000`. Dùng SSH port forwarding để mở giao diện tại `http://127.0.0.1:8000` trên máy cá nhân. Nếu tải từ GitHub, build giao diện theo hướng dẫn trước khi khởi chạy.

## Tài liệu

- [Hướng dẫn triển khai và vận hành](docs/DEPLOYMENT.md) ([PDF](docs/DEPLOYMENT.pdf)).
- [Kiến trúc, thuật toán và cấu trúc dữ liệu](docs/ARCHITECTURE.md).

## Kiểm thử

Cài các phụ thuộc kiểm thử trong môi trường Python của dự án rồi chạy:

```bash
python -m pip install -r backend/requirements-dev.txt
python -m pytest -q backend/tests
```

Bộ kiểm thử tự động sử dụng môi trường cô lập. Kết quả kiểm thử mô phỏng không thay thế kiểm tra suy luận thật với Ollama và GPU. Câu trả lời của ChatBDU mang tính tham khảo; người dùng nên đối chiếu văn bản chính thức khi cần xác nhận thông tin học vụ.
