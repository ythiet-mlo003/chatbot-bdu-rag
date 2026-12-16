# Kiến trúc hệ thống ChatBDU

ChatBDU sử dụng kiến trúc web gồm giao diện React, API FastAPI và lõi Hybrid Retrieval v1.0. Mô hình ngôn ngữ chạy qua Ollama, không phụ thuộc dịch vụ suy luận đám mây của bên thứ ba trong luồng hỏi đáp chính.

## 1. Thành phần

```text
+-------------------------------------------------------------------+
|                     Trình duyệt Web (Desktop / Mobile)             |
|    React 18 + Vite + Tailwind CSS (Thương hiệu hiển thị: ChatBDU)  |
|  - ChatWorkspace, Markdown/KaTeX, CitationAndTraceDrawer          |
|  - AccountAuthModal, UserSettingsModal (Hồ sơ / Giao diện / Bảo mật)|
|  - AdminShellLayout (9 tab quản trị)                              |
+-------------------------------+-----------------------------------+
                                | HTTP REST + SSE (/api/v1/*, /health/*)
                                v
+-------------------------------------------------------------------+
|                 Backend FastAPI (uvicorn --workers 1)              |
|  - Routers: auth, chat (REST + SSE + cancel), feedback, system,   |
|             admin_config, admin_knowledge, admin_analytics, users |
|  - Core: session_authz (PBKDF2/Bearer/Guest Cookie),              |
|          config_manager (RuntimeConfigSnapshot bất biến theo lượt)|
|  - Services: GpuJobScheduler (Semaphore capacity=1 mặc định),     |
|              CorpusSnapshotService (overlay bất biến theo gen),   |
|              DocumentIngestionService, RagEngineAdapter           |
+-----------+-------------------------------+-----------------------+
            |                               |
            v                               v
+---------------------------+   +-----------------------------------+
| SQLite WAL (19 bảng)      |   | Hybrid Retrieval v1.0 (rag_engine)|
| chatbot_bdu_v2.sqlite3    |   | - data_paths (v1 ưu tiên, cấm trộn)|
| - users, user_sessions    |   | - dialogue_planner                |
| - chat_sessions, turns    |   | - HybridRetriever + SourceContext |
| - documents, chunks       |   | - quality_guard (code nhẹ, 0 LLM) |
| - system_configs, prompts |   | - rag_pipeline (VectorStore FAISS)|
+---------------------------+   +-----------------+-----------------+
                                                  | HTTP /api/chat & /api/tags
                                                  v
                                +-----------------------------------+
                                |       Ollama Local Service        |
                                |  1. qwen3.8:27b (Mặc định)        |
                                |  2. gemma4:26b-a4b-it-qat (Phụ)   |
                                +-----------------------------------+
```

| Thư mục / module | Trách nhiệm |
| --- | --- |
| `frontend/src/` | Giao diện chat, hồ sơ, quản trị và trình bày nguồn. |
| `backend/routers/` | API xác thực, hội thoại, tài liệu, cấu hình và thống kê. |
| `backend/database/` | Schema SQLite, migration và truy cập dữ liệu. |
| `backend/services/` | Điều phối tác vụ GPU, quản lý snapshot corpus, nhập tài liệu. |
| `rag_engine/dialogue_planner.py` | Nhận diện ý định, xử lý hội thoại và câu hỏi cần làm rõ. |
| `rag_engine/retriever.py` | Truy xuất BM25, vector, hợp nhất và xếp hạng. |
| `rag_engine/source_context.py` | Bảo toàn phạm vi bảng và điều khoản tài liệu. |
| `rag_engine/rag_pipeline.py` | Chuẩn bị prompt, gọi Ollama và kiểm tra bằng chứng. |
| `rag_engine/quality_guard.py` | Kiểm tra quy tắc và làm sạch nội dung hiển thị. |
| `rag_engine/turn_orchestrator.py` | Điều phối một lượt xử lý và tiến trình SSE. |

## 2. Luồng hỏi đáp

1. Phân tích câu hỏi và lịch sử hội thoại để xác định chủ đề, cơ sở, ngành, khóa hoặc năm liên quan. Chỉ hỏi lại khi cần làm rõ.
2. Truy xuất theo từ khóa bằng BM25 và theo ngữ nghĩa bằng vector BGE-M3 trong FAISS. Weighted RRF hợp nhất kết quả; BGE Reranker đánh giá mức liên quan, kết hợp điểm metadata.
3. Chọn và ghép đoạn tài liệu trong ngân sách ngữ cảnh. Bảo toàn tiêu đề bảng, phạm vi áp dụng và căn cứ nguồn; hỗ trợ đối chiếu nhiều năm.
4. Model Ollama sinh đáp án có trạng thái và mã bằng chứng. Hệ thống kiểm tra đầu ra bằng quy tắc xác định, cho phép một lượt sửa có giới hạn nếu cần; không có lượt tự rà soát LLM thường trực. Planner có thể gọi LLM riêng khi cần xử lý ngữ cảnh hội thoại.
5. Trả câu trả lời, nguồn tham khảo và trạng thái xử lý. Khi không đủ căn cứ, hệ thống có thể hỏi làm rõ hoặc nêu giới hạn của thông tin tìm thấy.

## 3. Thông số mặc định

| Tham số | Giá trị | Ý nghĩa |
| --- | ---: | --- |
| `num_ctx` | 8192 | Cửa sổ token của model |
| `max_context_chars` | 10000 | Ngân sách ký tự của đoạn nguồn, không phải kích thước chunk |
| `num_predict` / `num_predict_max` | 1500 / 2400 | Giới hạn sinh lần đầu / giới hạn khi cần sửa do độ dài |
| `temperature_rag` / `temperature_social` | 0 / 0.2 | Nhiệt độ sinh RAG / hội thoại thông thường |
| `candidate_cap` / `meta_candidate_cap` | 60 / 50 | Giới hạn ứng viên truy xuất / metadata |
| `rrf_k` | 60 | Hằng số RRF |
| Trọng số mở rộng / tách truy vấn / metadata list | 0.38 / 0.82 / 0.85 | Trọng số hợp nhất danh sách truy xuất |
| Trọng số rerank / RRF / metadata | 0.72 / 0.18 / 0.10 | Điểm xếp hạng cuối |
| `max_concurrency` | 1 | Giới hạn tác vụ đồng thời mặc định |

Embedding truy vấn dùng `BAAI/bge-m3` trên CPU; reranker dùng `BAAI/bge-reranker-v2-m3` trên CUDA theo cấu hình mặc định. Tham số có thể được quản trị trong ứng dụng. Cấu hình được lưu trong SQLite, do đó thay đổi `.env` không nhất thiết ghi đè các giá trị đã lưu.

## 4. Dữ liệu

Corpus nền gồm 19.411 đoạn nội dung, 583 đoạn liên kết và ma trận 19.994 vector 1.024 chiều. Tệp JSONL lưu văn bản, định danh đoạn và metadata như tiêu đề, nguồn, năm; NPZ lưu `embeddings` và `chunk_ids`. Giữ nguyên định danh và nội dung giữa các tệp, không ghép bộ vector khác corpus.

| Vị trí | Nội dung |
| --- | --- |
| `data/bdu-knowledge-v1/chunks.jsonl` | Đoạn nội dung chính |
| `data/bdu-knowledge-v1/chunks_link_only.jsonl` | Đoạn liên kết |
| `data/bdu-vector-v1/vectors_bge_m3.npz` | Vector BGE-M3 |
| `backend/data/chatbot_bdu_v2.sqlite3` | SQLite: người dùng, phiên, hội thoại, nguồn, phản hồi, cấu hình, prompt và metadata tài liệu |
| `backend/data/uploads/` | Tài liệu do quản trị viên tải lên |
| `backend/data/doc_vectors/`, `backend/data/snapshots/` | Vector bổ sung và snapshot corpus đang sử dụng |
| `backend/logs/` | Nhật ký vận hành |

Schema cơ sở dữ liệu có tại [`backend/database/schema_ddl.sql`](../backend/database/schema_ddl.sql). Dữ liệu nền và dữ liệu vận hành được cung cấp/lưu riêng, không commit lên GitHub. Xem [hướng dẫn triển khai](DEPLOYMENT.md) để thiết lập và kiểm tra bộ dữ liệu.
