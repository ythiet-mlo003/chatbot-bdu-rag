"""
Tệp: rag_engine/turn_orchestrator.py
Phân hệ: Hybrid Retrieval v1.0 (`v1.0-stable`) — Điều phối trọn vẹn lượt hỏi đáp
Mục đích:
    Điều phối trọn vẹn một lượt hỏi đáp của Chatbot BDU:
    1) Phân tích ngữ cảnh hội thoại (dialogue_planner.decide)
    2) Định tuyến tới câu trả lời tĩnh, hội thoại chung hoặc đường ống RAG (rag_pipeline.answer_bdu)
    3) Thu thập thời gian xử lý, căn cứ trích dẫn, chủ đề/ngành phát hiện được và trả về cấu trúc thống nhất.
"""
import logging
from random import choice
from datetime import datetime, timezone
from time import perf_counter
from .dialogue_planner import decide, chat_answer
from .rag_pipeline import answer_bdu


INTRODUCTIONS = (
    "Chào bạn! Mình là ChatBDU — Trợ lý sinh viên Trường Đại học Bình Dương. Bạn đang muốn tìm thông tin gì về trường?",
    "Mình là ChatBDU — Trợ lý sinh viên Trường Đại học Bình Dương. Bạn có thể hỏi mình về học phí, thủ tục học vụ hoặc biểu mẫu nhé.",
    "Bạn đang trò chuyện với ChatBDU, trợ lý sinh viên Trường Đại học Bình Dương. Mình có thể giúp bạn tìm tài liệu và xem nguồn chính thức của trường.",
    "Mình là ChatBDU — Trợ lý sinh viên Trường Đại học Bình Dương đây. Bạn đang cần tra thông báo hay thủ tục nào vậy?",
)

# Nhóm riêng cho câu "bạn làm được gì": liệt kê năng lực, không nhắc tên model,
# không quảng cáo soạn email (không phải tính năng của chatbot).
CAPABILITIES = (
    "Mình giúp bạn tra học phí, điểm chuẩn, quy chế đào tạo, thủ tục bảo lưu, lịch học và biểu mẫu — tất cả từ tài liệu chính thức của trường.",
    "Mình tra cứu tài liệu của Trường Đại học Bình Dương: học phí theo ngành và khóa, điểm chuẩn, quy chế, thủ tục học vụ và các thông báo của trường.",
    "Bạn có thể hỏi mình về học phí, điểm chuẩn, học bổng, quy chế đào tạo hay thủ tục như bảo lưu và xin mẫu đơn. Ngoài thông tin của trường, mình chỉ trò chuyện và giải thích kiến thức chung.",
    "Mình tìm thông tin BDU cho bạn: từ học phí, điểm chuẩn đến quy chế và biểu mẫu. Bạn cứ hỏi cụ thể ngành, khóa hoặc năm để mình tra chính xác.",
)


def _pick(pool, turns):
    """
    Chọn ngẫu nhiên một câu giới thiệu không trùng với câu ngay trước đó trong phiên.

    Tham số:
        pool (tuple[str, ...]): Tập câu mẫu.
        turns (list[dict]): Lịch sử các lượt hội thoại trước đó.

    Trả về:
        str: Câu trả lời được chọn.
    """
    previous = next((t["answer"] for t in reversed(turns) if t.get("status") == "identity"), "")
    return choice([text for text in pool if text != previous])


def introduce(turns):
    """Trả câu giới thiệu cho câu hỏi 'bạn là ai / chatbot gì'."""
    return _pick(INTRODUCTIONS, turns)


def capabilities(turns):
    """Trả câu liệt kê năng lực cho câu hỏi 'bạn làm được gì'."""
    return _pick(CAPABILITIES, turns)


def run_turn(question, turns, model, mode, configuration, get_retriever, default_scope=None, on_stage=None):
    """
    Xử lý trọn vẹn 1 lượt hỏi đáp (dùng chung cho REST API, SSE và kịch bản kiểm thử).

    Tham số:
        question (str): Câu hỏi gốc của người dùng.
        turns (list[dict]): Lịch sử các lượt trước trong cùng phiên.
        model (str): Tên model Ollama đang sử dụng (mặc định: 'qwen3.8:27b').
        mode (str): Chế độ truy xuất ('hybrid', 'bm25', 'vector').
        configuration (str): Chuỗi mô tả cấu hình hiện tại để ghi log.
        get_retriever (Callable): Hàm trả về thực thể HybridRetriever đã cache.
        default_scope (str | None): Cơ sở mặc định người dùng chọn trên giao diện.
        on_stage (Callable | None): Callback báo tiến trình từng bước cho SSE.

    Trả về:
        dict: Kết quả lượt hỏi đáp đầy đủ câu trả lời, nguồn, trích dẫn, trace và metrics.
    """
    def _emit(stage, label):
        if on_stage:
            try:
                on_stage(stage, label)
            except Exception:
                pass

    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    started = perf_counter()
    action, method, query, new_topic = "error", "", "", False
    resolved_at = None
    scope = None

    try:
        _emit("planning", "Đang phân tích ngữ cảnh và ý định câu hỏi…")
        decision = decide(question, turns, model)
        resolved_at = perf_counter()
        action, method, new_topic = decision.action, decision.method, decision.new_topic
        scope = decision.scope or default_scope

        if action == "identity":
            answer = capabilities(turns) if method == "Liệt kê khả năng" else introduce(turns)
            sources, timing, details = [], {}, {"status": action}
        elif action in {"general", "history"}:
            _emit("generating", "Đang tổng hợp câu trả lời…")
            answer, metrics = chat_answer(action, question, turns, model)
            sources = []
            timing = {"Ollama hội thoại": perf_counter() - resolved_at}
            details = {"status": action, "generation_metrics": metrics}
        elif action in {"clarify", "social", "form_link"}:
            answer, sources, timing, details = decision.text, [], {}, {"status": action}
        else:
            query = decision.text
            scope_label = {
                "co_so_chinh": "Cơ sở chính Bình Dương",
                "ca_mau": "Phân hiệu Cà Mau",
                "ca_hai": "cả hai cơ sở BDU",
            }.get(scope, "tài liệu BDU")
            _emit("analyzing", f"Đang phân tích ý định câu hỏi ({scope_label})…")
            answer, sources, timing, details = answer_bdu(
                query,
                get_retriever(mode),
                model,
                decision.search_hint,
                scope=scope,
                on_stage=on_stage,
            )
            if details["status"] == "greeting":
                query = ""
    except Exception as exc:
        logging.exception("Không thể xử lý lượt hội thoại BDU")
        answer = "Chatbot gặp lỗi xử lý. Bạn có thể gửi lại câu vừa hỏi. Chi tiết lỗi nằm ở terminal trên VM."
        sources, timing, details = [], {}, {"status": "error", "technical_error": f"{type(exc).__name__}: {exc}"}

    timing = dict(timing or {})
    timing["Xử lý ngữ cảnh hội thoại"] = (resolved_at or perf_counter()) - started

    retrieval_trace = details.get("retrieval_trace", {}) or {}
    query_plan = retrieval_trace.get("query_plan") or {}

    return {
        "extra_query": details.get("extra_query"),
        "technical_error": details.get("technical_error"),
        "verified_partial_fallback": details.get("verified_partial_fallback", False),
        "requested_comparison_years": details.get("requested_comparison_years", []),
        "prompt_ids": details.get("prompt_ids", []),
        "evidence": details.get("evidence", []),
        "retrieval_trace": retrieval_trace,
        "retrieval_trace_history": details.get("retrieval_trace_history", []),
        "context_trace": details.get("context_trace", {}),
        "detected_topic": query_plan.get("topic"),
        "detected_major": query_plan.get("major"),
        "campus_scope": details.get("campus_scope", scope),
        "action": action,
        "method": method,
        "query": query,
        "new_topic": new_topic,
        "question": question,
        "answer": answer,
        "sources": sources,
        "duration": perf_counter() - started,
        "timing": timing or {},
        "generation": details.get("generation_metrics", {}),
        "status": details["status"],
        "mode": mode,
        "model": model,
        "timestamp": timestamp,
        "configuration": configuration,
        **{key: details.get(key) for key in ("raw_answer", "draft_answer", "presentation_changes",
             "quality_checks", "evaluated_at", "context_snapshot", "evidence_ids", "evidence_map")},
    }
