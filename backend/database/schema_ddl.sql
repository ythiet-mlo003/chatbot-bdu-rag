-- =============================================================================
-- Tệp: backend/database/schema_ddl.sql
-- Mục đích: Lược đồ Cơ sở Dữ liệu Quan hệ chuẩn hóa (3NF) cho Chatbot BDU
--           tích hợp Retrieval 7.5.2.1 và Hệ thống Quản trị Admin toàn diện.
-- =============================================================================

-- -----------------------------------------------------------------------------
-- PHÂN HỆ 1: NGƯỜI DÙNG, XÁC THỰC & CÁ NHÂN HÓA
-- -----------------------------------------------------------------------------

-- 1. Bảng tài khoản người dùng (Sinh viên, Biên tập viên, Quản trị viên)
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,          -- Tên đăng nhập cố định, không cho sửa sau khi tạo
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,             -- Email sinh viên/quản trị (vd: 210500XX@student.bdu.edu.vn)
    password_hash TEXT NOT NULL DEFAULT '',                -- Mật khẩu băm PBKDF2-SHA256; rỗng nếu đăng nhập Google chưa đặt MK
    role TEXT NOT NULL DEFAULT 'student',                  -- Vai trò: 'student' | 'content_editor' | 'admin'
    display_name TEXT NOT NULL,                            -- Tên hiển thị trên giao diện
    student_id TEXT NOT NULL DEFAULT '',                   -- Mã số sinh viên (tùy chọn)
    auth_provider TEXT NOT NULL DEFAULT 'local',           -- Nguồn xác thực: 'local' | 'google'
    has_password INTEGER NOT NULL DEFAULT 1,               -- 1: yêu cầu MK cũ khi đổi MK; 0: cho phép tạo MK mới trực tiếp
    avatar_url TEXT NOT NULL DEFAULT 'preset:blue',        -- Mã avatar màu preset hoặc ảnh đã cắt dạng data URL/đường dẫn
    theme_preset TEXT NOT NULL DEFAULT 'bdu',              -- Chủ đề màu/nền động cá nhân hóa
    theme_opacity INTEGER NOT NULL DEFAULT 75,             -- Độ rõ hiệu ứng động (15 - 100)
    is_active INTEGER NOT NULL DEFAULT 1,                  -- 1: hoạt động; 0: bị Admin khóa
    last_login_at TEXT DEFAULT NULL,                       -- Thời điểm đăng nhập gần nhất (UTC ISO-8601)
    created_at TEXT NOT NULL                               -- Thời điểm tạo tài khoản (UTC)
);

-- 2. Bảng phiên đăng nhập (lưu SHA-256 của token để thu hồi phiên an toàn)
CREATE TABLE IF NOT EXISTS user_sessions (
    token_hash TEXT PRIMARY KEY,                           -- Băm SHA-256 của Bearer token
    user_id INTEGER NOT NULL,                              -- Chủ sở hữu phiên đăng nhập
    remember_me INTEGER NOT NULL DEFAULT 1,                -- 1: ghi nhớ dài ngày; 0: phiên ngắn
    user_agent TEXT NOT NULL DEFAULT '',                   -- Thông tin trình duyệt/thiết bị
    ip_address TEXT NOT NULL DEFAULT '',                   -- Địa chỉ IP đăng nhập
    expires_at TEXT NOT NULL,                              -- Thời điểm hết hạn token
    revoked_at TEXT DEFAULT NULL,                          -- Mốc thời gian thu hồi (đăng xuất / Admin khóa)
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

-- 3. Bảng dự phòng xác thực OTP qua email (chưa kích hoạt mặc định trên UI)
CREATE TABLE IF NOT EXISTS otp_verifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER DEFAULT NULL,
    email TEXT NOT NULL,
    purpose TEXT NOT NULL,                                 -- 'register' | 'reset_password' | 'verify_email'
    code_hash TEXT NOT NULL,                               -- Mã OTP 6 số đã băm
    attempts INTEGER NOT NULL DEFAULT 0,                   -- Số lần nhập sai
    is_used INTEGER NOT NULL DEFAULT 0,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

-- 3b. Bảng định danh khách vãng lai do máy chủ cấp (lưu hash SHA-256 của cookie/token)
CREATE TABLE IF NOT EXISTS guest_identities (
    guest_id TEXT PRIMARY KEY,                             -- UUID định danh chủ thể khách
    token_hash TEXT NOT NULL UNIQUE,                       -- Băm SHA-256 của bdu_guest_token (không lưu token thô)
    user_agent TEXT NOT NULL DEFAULT '',
    ip_address TEXT NOT NULL DEFAULT '',
    expires_at TEXT NOT NULL,                              -- Thời điểm hết hạn credential khách
    revoked_at TEXT DEFAULT NULL,                          -- Thu hồi sau khi claim sang tài khoản hoặc đăng xuất
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

-- -----------------------------------------------------------------------------
-- PHÂN HỆ 2: HỘI THOẠI & LỊCH SỬ TRUY XUẤT RAG 7.5.2.1
-- -----------------------------------------------------------------------------

-- 4. Bảng phiên hội thoại chat
CREATE TABLE IF NOT EXISTS chat_sessions (
    session_id TEXT PRIMARY KEY,                           -- UUID phiên hội thoại
    user_id INTEGER DEFAULT NULL,                          -- NULL cho khách vãng lai; ID user nếu đã đăng nhập
    guest_id TEXT DEFAULT NULL,                            -- ID định danh khách do server cấp nếu user_id IS NULL
    title TEXT NOT NULL,                                   -- Tiêu đề cuộc trò chuyện (cho phép đổi tên)
    is_pinned INTEGER NOT NULL DEFAULT 0,                  -- 1: ghim lên đầu danh sách Sidebar
    default_campus_scope TEXT NOT NULL DEFAULT '',         -- '' (Tự động) | 'co_so_chinh' | 'ca_mau'
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT DEFAULT NULL,                          -- Hỗ trợ xóa mềm chống tái tạo phiên
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL
);

-- 5. Bảng từng lượt hỏi đáp (giữ UNIQUE(session_id, request_id) chống gửi trùng của 7.5.2.1)
CREATE TABLE IF NOT EXISTS chat_turns (
    turn_id TEXT PRIMARY KEY,                              -- UUID lượt hỏi đáp
    session_id TEXT NOT NULL,                              -- Thuộc phiên hội thoại nào
    request_id TEXT NOT NULL,                              -- ID duy nhất từ Frontend chống retry trùng
    turn_index INTEGER NOT NULL DEFAULT 1,                 -- Thứ tự lượt trong phiên
    question TEXT NOT NULL,                                -- Câu hỏi gốc của người dùng
    answer TEXT NOT NULL,                                  -- Câu trả lời Markdown của chatbot
    status TEXT NOT NULL,                                  -- answer | partial | refuse | clarify | form_link | link_only | identity | social | general | history | greeting | error
    action TEXT NOT NULL DEFAULT '',                       -- direct | rewrite | clarify | history | general | identity | social | form_link | error
    method TEXT NOT NULL DEFAULT '',                       -- Phương pháp định tuyến hội thoại
    new_topic INTEGER NOT NULL DEFAULT 0,                  -- 1 nếu lượt này mở chủ đề mới
    campus_scope TEXT DEFAULT NULL,                        -- co_so_chinh | ca_mau | ca_hai | NULL
    detected_topic TEXT DEFAULT NULL,                      -- 12 chủ đề nhận diện bởi Retriever7521
    detected_major TEXT DEFAULT NULL,                      -- 10 ngành học nhận diện bởi Retriever7521
    retrieval_mode TEXT NOT NULL DEFAULT 'hybrid',         -- hybrid | bm25 | vector
    model_name TEXT NOT NULL DEFAULT '',                   -- Model Ollama sử dụng (vd: gemma4:26b-a4b-it-qat)
    duration_sec REAL NOT NULL DEFAULT 0.0,                -- Tổng thời gian xử lý (giây)
    request_payload_hash TEXT NOT NULL DEFAULT '',         -- SHA-256 chuẩn hóa (message, mode, default_scope)
    raw_turn_json TEXT NOT NULL,                           -- Bản chụp đầy đủ dict run_turn() để truyền lại cho engine 7.5.2.1
    created_at TEXT NOT NULL,
    UNIQUE (session_id, request_id),
    FOREIGN KEY (session_id) REFERENCES chat_sessions(session_id) ON DELETE CASCADE
);

-- 6. Bảng phiên bản kho tri thức (đặt trước documents/turn_sources để đảm bảo thứ tự khóa ngoại)
CREATE TABLE IF NOT EXISTS corpus_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version_tag TEXT NOT NULL UNIQUE,                      -- Vd: v7.5.0, v7.6.0
    engine_version TEXT NOT NULL DEFAULT '7.5.2.1',
    description TEXT NOT NULL DEFAULT '',
    chunks_sha256 TEXT NOT NULL DEFAULT '',                -- Mã SHA-256 kiểm tra toàn vẹn tệp chunks
    vectors_sha256 TEXT NOT NULL DEFAULT '',               -- Mã SHA-256 kiểm tra toàn vẹn tệp vector BGE-M3
    total_documents INTEGER NOT NULL DEFAULT 0,
    total_chunks INTEGER NOT NULL DEFAULT 0,
    active_generation_id TEXT NOT NULL DEFAULT '',         -- Mã snapshot generation đang publish cho phiên bản này
    is_active INTEGER NOT NULL DEFAULT 0,                  -- Chỉ 1 phiên bản hoạt động tại 1 thời điểm
    created_at TEXT NOT NULL
);

-- 7. Bảng danh mục tài liệu gốc & tài liệu PDF/DOCX Admin tải lên
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version_id INTEGER NOT NULL,
    uploaded_by INTEGER DEFAULT NULL,
    origin_type TEXT NOT NULL DEFAULT 'admin_upload',      -- 'base_corpus' | 'admin_upload'
    filename TEXT NOT NULL,
    file_path TEXT NOT NULL,
    file_type TEXT NOT NULL,                               -- pdf | docx | txt | md | html
    title TEXT NOT NULL,
    campus_scope TEXT NOT NULL DEFAULT 'co_so_chinh',      -- co_so_chinh | ca_mau | ca_hai
    doc_type TEXT NOT NULL DEFAULT 'notice',               -- decision | regulation | form | schedule_or_notice | notice | handbook
    academic_year TEXT NOT NULL DEFAULT '',                -- Năm / năm học áp dụng
    published_date TEXT DEFAULT NULL,                      -- Ngày ban hành (YYYY-MM-DD) phục vụ ưu tiên tài liệu mới nhất
    source_url TEXT NOT NULL DEFAULT '',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    vector_status TEXT NOT NULL DEFAULT 'pending',         -- pending | chunked_only | synced | failed
    doc_sha256 TEXT NOT NULL DEFAULT '',                   -- SHA-256 tệp tài liệu đã tải lên
    error_detail TEXT NOT NULL DEFAULT '',                 -- Lý do chi tiết nếu chưa synced/failed
    created_at TEXT NOT NULL,
    FOREIGN KEY (version_id) REFERENCES corpus_versions(id) ON DELETE CASCADE,
    FOREIGN KEY (uploaded_by) REFERENCES users(id) ON DELETE SET NULL
);

-- 8. Bảng chi tiết từng chunk văn bản
CREATE TABLE IF NOT EXISTS document_chunks (
    chunk_id TEXT PRIMARY KEY,                             -- Mã chunk (vd: upload_v7.5.0_abc#c0)
    document_id INTEGER NOT NULL,
    chunk_idx INTEGER NOT NULL,
    quality TEXT NOT NULL DEFAULT 'normal',                -- normal | link-only | admin-upload
    content TEXT NOT NULL,
    char_count INTEGER NOT NULL DEFAULT 0,
    vector_row_idx INTEGER DEFAULT NULL,                   -- Chỉ số dòng trong FAISS index / .npz
    metadata_json TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
);

-- 9. Bảng nguồn trích dẫn của mỗi lượt trả lời
CREATE TABLE IF NOT EXISTS turn_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id TEXT NOT NULL,
    document_id INTEGER DEFAULT NULL,
    rank_order INTEGER NOT NULL DEFAULT 1,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    campus_scope TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (turn_id) REFERENCES chat_turns(turn_id) ON DELETE CASCADE,
    FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE SET NULL
);

-- 10. Bảng căn cứ trích dẫn nguyên văn theo dòng (hiển thị tại Drawer Trích dẫn gốc)
CREATE TABLE IF NOT EXISTS turn_evidences (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id TEXT NOT NULL,
    source_index INTEGER NOT NULL DEFAULT 1,
    chunk_id TEXT NOT NULL DEFAULT '',
    line_id TEXT NOT NULL DEFAULT '',
    quote_text TEXT NOT NULL,
    FOREIGN KEY (turn_id) REFERENCES chat_turns(turn_id) ON DELETE CASCADE
);

-- 11. Bảng nhật ký chi tiết truy xuất 7.5.2.1 (quan hệ 1-1 với chat_turns)
CREATE TABLE IF NOT EXISTS turn_retrieval_traces (
    turn_id TEXT PRIMARY KEY,
    rewritten_query TEXT NOT NULL DEFAULT '',
    extra_query TEXT NOT NULL DEFAULT '',
    prompt_chunk_ids_json TEXT NOT NULL DEFAULT '[]',
    timing_json TEXT NOT NULL DEFAULT '{}',
    retrieval_trace_json TEXT NOT NULL DEFAULT '{}',
    context_trace_json TEXT NOT NULL DEFAULT '{}',
    prompt_tokens INTEGER DEFAULT NULL,
    output_tokens INTEGER DEFAULT NULL,
    tokens_per_sec REAL DEFAULT NULL,
    config_revision INTEGER DEFAULT NULL,                  -- Revision cấu hình áp dụng cho lượt hỏi
    corpus_generation TEXT NOT NULL DEFAULT '',            -- Generation snapshot corpus áp dụng cho lượt hỏi
    prompt_versions_json TEXT NOT NULL DEFAULT '{}',       -- Phiên bản rag_system_prompt / dialogue_planner áp dụng
    FOREIGN KEY (turn_id) REFERENCES chat_turns(turn_id) ON DELETE CASCADE
);

-- -----------------------------------------------------------------------------
-- PHÂN HỆ 3: ĐÁNH GIÁ CHẤT LƯỢNG & QUY TRÌNH XỬ LÝ PHẢN HỒI
-- -----------------------------------------------------------------------------

-- 12. Bảng phản hồi Like / Dislike của người dùng
CREATE TABLE IF NOT EXISTS turn_feedbacks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id TEXT DEFAULT NULL,
    user_id INTEGER DEFAULT NULL,
    question TEXT NOT NULL DEFAULT '',
    answer TEXT NOT NULL DEFAULT '',
    rating TEXT NOT NULL,                                  -- 'up' | 'down'
    reason_code TEXT NOT NULL DEFAULT '',                  -- inaccurate | missing_source | wrong_campus | misunderstood | outdated | other
    comment TEXT NOT NULL DEFAULT '',
    review_status TEXT NOT NULL DEFAULT 'open',            -- 'open' | 'reviewed' | 'resolved'
    reviewed_by INTEGER DEFAULT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (turn_id) REFERENCES chat_turns(turn_id) ON DELETE SET NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL,
    FOREIGN KEY (reviewed_by) REFERENCES users(id) ON DELETE SET NULL
);

-- -----------------------------------------------------------------------------
-- PHÂN HỆ 4: CẤU HÌNH ĐỘNG, PROMPT STUDIO, GỢI Ý & NHẬT KÝ QUẢN TRỊ
-- -----------------------------------------------------------------------------

-- 13. Bảng cấu hình hệ thống (LLM, 10 trọng số Retrieval 7.5.2.1, Tùy biến UI, Runtime)
CREATE TABLE IF NOT EXISTS system_configs (
    config_key TEXT PRIMARY KEY,
    config_value TEXT NOT NULL,                            -- Lưu dạng JSON
    value_type TEXT NOT NULL DEFAULT 'string',             -- string | int | float | bool | json
    config_group TEXT NOT NULL DEFAULT 'runtime',          -- llm | retrieval_7521 | ui | runtime
    updated_by INTEGER DEFAULT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (updated_by) REFERENCES users(id) ON DELETE SET NULL
);

-- 14. Bảng quản lý phiên bản Prompt (hỗ trợ lưu lịch sử & Rollback 1 chạm)
CREATE TABLE IF NOT EXISTS prompt_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    prompt_key TEXT NOT NULL,                              -- 'rag_system_prompt' | 'dialogue_planner'
    version_no INTEGER NOT NULL,
    content TEXT NOT NULL,
    change_note TEXT NOT NULL DEFAULT '',
    is_active INTEGER NOT NULL DEFAULT 0,
    updated_by INTEGER DEFAULT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (prompt_key, version_no),
    FOREIGN KEY (updated_by) REFERENCES users(id) ON DELETE SET NULL
);

-- 15. Bảng câu hỏi chủ đề khởi đầu hiển thị khi mới mở chatbot
CREATE TABLE IF NOT EXISTS starter_prompts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    question TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);

-- 16. Bảng nhật ký tác động quản trị (Audit Logs)
CREATE TABLE IF NOT EXISTS admin_audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_id INTEGER DEFAULT NULL,
    action_type TEXT NOT NULL,                             -- update_config | edit_prompt | activate_prompt | upload_doc | delete_doc | lock_user | create_user ...
    target_table TEXT NOT NULL DEFAULT '',
    target_id TEXT NOT NULL DEFAULT '',
    diff_json TEXT NOT NULL DEFAULT '{}',
    ip_address TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (admin_id) REFERENCES users(id) ON DELETE SET NULL
);

-- -----------------------------------------------------------------------------
-- CHỈ MỤC TỐI ƯU TRUY VẤN (INDEXES)
-- -----------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_user_sessions_user ON user_sessions(user_id, revoked_at);
CREATE INDEX IF NOT EXISTS idx_guest_identities_expires ON guest_identities(expires_at, revoked_at);
CREATE INDEX IF NOT EXISTS idx_chat_sessions_user_pin_upd ON chat_sessions(user_id, deleted_at, is_pinned DESC, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_chat_turns_session_created ON chat_turns(session_id, created_at);
CREATE INDEX IF NOT EXISTS idx_chat_turns_analytics ON chat_turns(status, campus_scope, detected_topic, created_at);
CREATE INDEX IF NOT EXISTS idx_turn_sources_turn ON turn_sources(turn_id);
CREATE INDEX IF NOT EXISTS idx_turn_evidences_turn ON turn_evidences(turn_id);
CREATE INDEX IF NOT EXISTS idx_turn_feedbacks_rating_status ON turn_feedbacks(rating, review_status, created_at);
CREATE INDEX IF NOT EXISTS idx_documents_version_campus ON documents(version_id, campus_scope, vector_status);
CREATE INDEX IF NOT EXISTS idx_document_chunks_doc ON document_chunks(document_id, chunk_idx);
CREATE INDEX IF NOT EXISTS idx_admin_audit_created ON admin_audit_logs(created_at DESC);

-- 17. Bảng ghi nhận các đợt migration một lần có kiểm soát
CREATE TABLE IF NOT EXISTS schema_migrations (
    migration_key TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}'
);

-- Account patch: shared rate limits (no plaintext credentials).
CREATE TABLE IF NOT EXISTS auth_rate_limits (
    bucket_key TEXT PRIMARY KEY, attempts INTEGER NOT NULL, expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_auth_rate_limits_expiry ON auth_rate_limits(expires_at);
