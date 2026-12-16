# Hướng dẫn triển khai ChatBDU

**Phiên bản 1.0-stable · Ubuntu / máy ảo GPU NVIDIA**

Hướng dẫn cài đặt và vận hành ứng dụng hỏi đáp ChatBDU. Giao diện web và API được phục vụ cùng cổng 8000; không cần chạy Vite riêng khi đã có `frontend/dist/`.

## 1. Chuẩn bị môi trường

Cấu hình tham khảo của đồ án: VM Ubuntu, 8 vCPU, RAM 32 GB, NVIDIA L4 24 GB và ổ đĩa 150 GB. Cần Python (khuyến nghị 3.11/3.12), NVIDIA driver tương thích, Ollama và dung lượng trống cho model. Node.js và npm chỉ cần khi build lại giao diện.

Trên VM, kiểm tra:

```bash
nvidia-smi
python3 --version
ollama list
```

Tải `chatbot-bdu-rag.zip` lên thư mục home của VM (ví dụ qua VS Code Remote SSH), rồi giải nén:

```bash
cd "$HOME"
unzip -n chatbot-bdu-rag.zip
cd chatbot-bdu-rag
```

Nếu lấy mã nguồn từ GitHub, vào thư mục repository đã clone thay cho bước giải nén. Tất cả lệnh tiếp theo đều chạy từ thư mục gốc chứa `backend/`, `frontend/`, `rag_engine/` và `scripts/`.

Tạo môi trường trong thư mục dự án, cài PyTorch tương thích CUDA từ [hướng dẫn PyTorch](https://pytorch.org/get-started/locally/), sau đó cài các phụ thuộc:

```bash
python3 -m venv .venv
export VENV_DIR="$PWD/.venv"
source "$VENV_DIR/bin/activate"
python -m pip install -r backend/requirements.txt
python -m pip install numpy faiss-cpu sentence-transformers FlagEmbedding
```

Các phiên bản thư viện GPU cần tương thích với driver/PyTorch; kiểm tra tính tương thích trước khi chạy. Embedding/reranker có thể tải trọng số Hugging Face trong lần sử dụng đầu tiên.

## 2. Đặt dữ liệu nền

Tải dữ liệu nền tại [Google Drive – Dữ liệu ChatBDU](https://drive.google.com/drive/u/0/folders/1AhcwLazbk7o_YdL0gMRzs7-4bxb1FP2x). Gói mã nguồn không chứa dữ liệu nền. Cần cung cấp đủ ba tệp từ cùng bộ corpus đã được nhúng vector:

```text
data/
  bdu-knowledge-v1/
    chunks.jsonl
    chunks_link_only.jsonl
  bdu-vector-v1/
    vectors_bge_m3.npz
```

Tạo thư mục đích:

```bash
mkdir -p data/bdu-knowledge-v1 data/bdu-vector-v1
```

Đặt ba tệp dữ liệu vào đúng vị trí như trên. Không thay đổi nội dung hoặc thứ tự các vector. Kiểm tra dữ liệu:

```bash
BDU_DATA_LAYOUT=v1 python scripts/migrate_data_layout.py --verify
```

Kết quả mong đợi: `INTEGRITY OK`, 19.411 + 583 = 19.994 đoạn, ma trận vector 19.994 × 1.024. Nếu lỗi SHA-256, thiếu tệp hoặc khác ID, dừng lại và kiểm tra đúng bộ dữ liệu; không bỏ qua kiểm tra toàn vẹn.

## 3. Cấu hình và model

Kiểm tra Ollama đang chạy tại `127.0.0.1:11434`. Nếu cài Ollama bằng dịch vụ systemd và dịch vụ chưa chạy, dùng `sudo systemctl start ollama`. Chỉ tải model nào còn thiếu trong `ollama list`:

```bash
ollama pull qwen3.8:27b
ollama pull gemma4:26b-a4b-it-qat
```

Qwen là model mặc định. Gemma là model thay thế có thể chọn trong trang quản trị (Chỉ cần pull qwen3.8 thôi cũng được không cần phải pull cả Gemma) . Không cần nạp hai model đồng thời vào GPU L4.

Tạo tệp cấu hình riêng (không ghi đè `.env` hiện có):

```bash
cp -n backend/.env.example backend/.env
chmod 600 backend/.env
nano backend/.env
```

Kiểm tra hoặc cập nhật các biến sau trong `backend/.env` (giữ các tham số khác theo mẫu):

```dotenv
BDU_DATA_LAYOUT=v1
BDU_MOCK_MODE=0
BDU_MODEL=qwen3.8:27b
BDU_DIALOGUE_OLLAMA_URL=http://127.0.0.1:11434
BDU_RETRIEVAL_MODE=hybrid
BDU_MAX_CONCURRENCY=1
BDU_API_HOST=127.0.0.1
BDU_API_PORT=8000
WEB_CONCURRENCY=1
```

Mặc định `BDU_DATA_ROOT` là thư mục gốc dự án. Không cần đặt đường dẫn tuyệt đối nếu dữ liệu ở đúng cấu trúc.

Nếu đây là lần khởi động với cơ sở dữ liệu mới, tài khoản quản trị `admin` cần mật khẩu do người triển khai đặt, dài 12–128 ký tự. Nhập bằng lệnh dưới đây (không hiện mật khẩu, không ghi vào Git):

```bash
read -rsp 'Mat khau admin: ' BDU_INITIAL_ADMIN_PASSWORD
printf '\n'
export BDU_INITIAL_ADMIN_PASSWORD
```

Cơ sở dữ liệu mặc định được tạo tại `backend/data/chatbot_bdu_v2.sqlite3`.

## 4. Khởi chạy và truy cập

Nếu gói ZIP đã có `frontend/dist/index.html`, bỏ qua bước build. Nếu clone từ GitHub hoặc thay đổi giao diện, cài Node.js/npm phù hợp rồi chạy:

```bash
(cd frontend && npm ci && npm run build)
```

Kiểm tra dữ liệu, thư viện, Ollama và model. Chế độ Hybrid yêu cầu `Core deps: OK`, `Hybrid/CUDA: OK`, `hybrid_ready=True`, model đang dùng đã cài và GPU có CUDA hoạt động. Khi kết quả phù hợp, khởi chạy ứng dụng:

```bash
export BDU_DATA_ROOT="$PWD"
python -c "import torch; print(torch.cuda.is_available())"
bash scripts/check_env.sh
bash scripts/start.sh
```

Kiểm tra API trên VM (nếu ứng dụng còn khởi tạo, kiểm tra log và thử lại):

```bash
curl -fsS http://127.0.0.1:8000/health/live
curl -fsS http://127.0.0.1:8000/health/ready
```

Lệnh kiểm tra CUDA phải in `True` khi dùng reranker trên GPU. Trong `/health/ready`, cần `status=ready`, `readiness_mode=real`, `data_layout=v1` và `model_installed=true`. Kiểm tra `GET /api/v1/config` hoặc trang quản trị để xác nhận `retrieval_mode=hybrid`, model và cấu hình đang sử dụng. Readiness không thay thế một câu hỏi thử thực tế.

Trên VS Code Remote SSH, mở tab **Ports**, forward cổng **8000** rồi mở `http://127.0.0.1:8000` trên trình duyệt máy cá nhân. Có thể dùng SSH tunnel thay thế, không cần công khai cổng Ollama hoặc API ra Internet. Đăng nhập `admin` bằng mật khẩu đã thiết lập; tài khoản sinh viên có thể đăng ký theo cấu hình ứng dụng.

Gửi thử một câu hỏi về học phí, một câu hỏi nối tiếp và kiểm tra nguồn tham khảo. Sau khi ứng dụng khởi động thành công với DB mới, có thể `unset BDU_INITIAL_ADMIN_PASSWORD` trong shell. Mật khẩu không phải cấu hình mặc định của repository.

## 5. Vận hành và xử lý lỗi

Các lệnh chạy tại thư mục gốc dự án. Giữ một Uvicorn worker và giới hạn tác vụ mặc định để tránh tranh chấp GPU và bộ nhớ đệm.

```bash
# Theo dõi log
tail -f backend/logs/server.log
# Dừng ứng dụng chạy nền
bash scripts/stop.sh
# Sao lưu dữ liệu vận hành sau khi dừng
bash scripts/backup.sh
```

Có thể chạy `bash scripts/start.sh --foreground` để xem log trực tiếp; dừng chế độ này bằng Ctrl+C. Khi cập nhật cấu hình khởi động, dừng và chạy lại ứng dụng. Nếu dùng đường dẫn DB hoặc runtime tùy chỉnh, cần sao lưu thêm đúng các vị trí đó; giữ cả thư mục snapshot và tệp cấu hình riêng.

| Hiện tượng | Cách kiểm tra |
| --- | --- |
| Không tìm thấy giao diện | Kiểm tra `frontend/dist/index.html`; build lại nếu thiếu. |
| `not_ready` / không có dữ liệu | Xem `/health/ready`, kiểm tra ba tệp và lệnh `--verify`. |
| Ollama offline hoặc thiếu model | Kiểm tra dịch vụ, `ollama list` và tag đúng. |
| Lỗi bộ nhớ GPU | Xem `nvidia-smi`, `ollama ps`; dừng model/benchmark không dùng. |
| Không tạo được admin | Kiểm tra mật khẩu khởi tạo và đúng thư mục DB. |
| Không kết nối được từ máy cá nhân | Kiểm tra port forwarding, cổng 8000 và log máy chủ. |

Nếu quên mật khẩu quản trị hiện có, dừng ứng dụng, kích hoạt đúng môi trường và cấu hình DB, rồi chạy `python -m backend.account_admin`. Công cụ yêu cầu xác nhận, sao lưu SQLite và thu hồi phiên đăng nhập cũ.

Không commit `.env`, SQLite, tài liệu tải lên, vector, model hoặc log. Chỉ công khai dữ liệu/tài liệu khi có quyền chia sẻ.
