"""
Kiểm thử toàn diện cho ChatBDU v1.0-stable:
- Các bản vá Hybrid Retrieval 7.5.2.2 (comparison_rules, multi-year, không đoán số tiền đầu tiên).
- Các bản vá chọn lọc từ v2.0 (SourceContextIndex, dialogue_planner không kẹt 'còn',
  present_answer, kiểm tra ngày/giờ, phép tính, thang điểm GPA, đơn giá tín chỉ,
  tài liệu lịch sử, bảng điểm).
- Xác nhận TUYỆT ĐỐI KHÔNG có quality_review / LLM gọi lượt rà soát thứ hai.
"""
from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any, Dict, List

import pytest

from rag_engine import ENGINE_VERSION, HybridRetriever, Retriever7521
from rag_engine import rag_pipeline as core
from rag_engine.comparison_rules import comparison_years, fee_table_rows
from rag_engine.dialogue_planner import Decision, decide, recent_context
from rag_engine.quality_guard import (
    arithmetic_checks,
    inspect_reply,
    present_answer,
    quality_context,
    question_time,
    safe_refusal,
    window_state,
)
from rag_engine.source_context import query_time_facets

MAIN = "co_so_chinh"
CAMAU = "ca_mau"
Q_FIVE_YEARS = "So sánh học phí ngành CNTT năm 2022, 2023, 2024, 2025 và 2026 tại cơ sở chính BDU."


class _FakeHttpResp(io.BytesIO):
    def __init__(self, payload: Dict[str, Any]):
        super().__init__(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        self.status = 200

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


def _table_chunk(year="2023", major="Công nghệ thông tin", gross="9,636,000"):
    return {
        "n": 1,
        "title": f"Học phí Đại học chính quy khóa tuyển sinh năm {year} tại Bình Dương",
        "year": year,
        "file": f"{year}.txt",
        "chunk_id": f"{year}.txt#0",
        "source_url": f"https://example.org/{year}",
        "text": (
            "Bảng tại Bình Dương\n"
            "| Ngành | Học bổng | Học phí HK1 năm nhất | Tổng phải đóng |\n"
            "| --- | --- | --- | --- |\n"
            f"| {major} | 5.000.000 | {gross} | 11.486.500 |"
        ),
    }


def _turn(q: str, scope: str = MAIN, answer: str = "Kết quả có nguồn.", new_topic: bool = True):
    return {
        "question": q,
        "answer": answer,
        "status": "answer",
        "query": q,
        "campus_scope": scope,
        "new_topic": new_topic,
        "sources": [1],
    }


@pytest.fixture(scope="module")
def excerpt_retriever(tmp_path_factory):
    rows = json.loads((Path(__file__).parent / "fixtures" / "source_context_excerpt.json").read_text(encoding="utf-8"))["rows"]
    folder = tmp_path_factory.mktemp("sc_excerpt")
    cpath = folder / "chunks.jsonl"
    lpath = folder / "links.jsonl"
    cpath.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    lpath.write_text("", encoding="utf-8")
    return HybridRetriever("bm25", corpus_spec={"chunks_path": cpath, "link_only_path": lpath})


def _pack_context(retriever: HybridRetriever, question: str, scope: str = MAIN, ranked=None, budget: int = 10000):
    if ranked is None:
        ranked, _ = retriever.retrieve(question, scope=scope)
    retriever.set_context_plan(question, scope)
    return retriever.prepare_context(ranked, max_chars=budget, scope=scope)


# ---------- 1. Hybrid Retrieval 7.5.2.2 (v1.3) ----------

def test_engine_version_and_alias():
    assert ENGINE_VERSION == "1.0-stable"
    assert Retriever7521 is HybridRetriever


@pytest.mark.parametrize(
    "question,expected",
    [
        (Q_FIVE_YEARS, ["2022", "2023", "2024", "2025", "2026"]),
        ("So sánh học phí từ năm 2023 đến năm 2026", ["2023", "2024", "2025", "2026"]),
        ("Đăng ký học phần học kỳ 2 năm học 2026–2027 khi nào?", []),
    ],
)
def test_comparison_years(question, expected):
    assert comparison_years(question) == expected


def test_decomposition_covers_five_years_and_fee_table_not_first_amount():
    years = comparison_years(Q_FIVE_YEARS)
    subs = HybridRetriever._decompose_years(Q_FIVE_YEARS, years, years)
    assert len(subs) == 5 and all(y in sub for y, sub in zip(years, subs))

    chunk = _table_chunk()
    records = fee_table_rows(chunk, ["cong nghe thong tin", "cntt"], MAIN)
    assert records[0]["gross"] == 9636000
    assert records[0]["fields"][0] == ("Học phí HK1 năm nhất", "9,636,000")
    assert ("Học bổng", "5.000.000") in records[0]["fields"]
    assert not fee_table_rows(chunk, ["ngon ngu anh"], MAIN)


def test_annual_comparison_partial_preserves_missing_year_and_evidence():
    chunks = [dict(_table_chunk(str(y)), n=i) for i, y in enumerate([2023, 2024, 2025, 2026], 1)]
    reply = core.annual_comparison_partial(Q_FIVE_YEARS, chunks, MAIN)
    answer, sources = core.validate_reply(reply, chunks)
    assert all(f"Năm {y}" in answer for y in range(2022, 2027))
    assert "Năm 2022: chưa đủ căn cứ" in answer
    assert len(sources) == 4
    assert core._verified_partial_fallback(Q_FIVE_YEARS, chunks) is None


# ---------- 2. Dialogue Planner (v1.3 + v2.0) ----------

def test_dialogue_planner_intents_and_no_standalone_con():
    def no_planner(*args):
        pytest.fail("Không cần gọi LLM planner cho câu tự đủ nghĩa")

    for q in (
        "Em muốn nghỉ một thời gian rồi học tiếp chứ không muốn nghỉ hẳn, giờ phải làm giấy tờ gì?",
        "Em sắp ra trường mà còn nợ môn với chưa có bằng tiếng Anh thì giờ phải làm sao?",
        "Tính đến hôm nay, tôi còn có thể đăng ký bổ sung học phần học kỳ 2 năm học 2026–2027 không?",
        "Học phí còn lại của ngành CNTT sau khi trừ học bổng được tính thế nào?",
    ):
        res = decide(q, [], "test", planner=no_planner)
        assert res.action == "direct" and res.text == q

    assert decide("Học phí bao nhiêu?", [], "test").action == "clarify"

    d_comp = decide("So với năm 2026 có gì khác?", [_turn("BDU tuyển sinh CNTT năm 2025 theo phương thức nào?")], "test")
    assert d_comp.action == "rewrite" and comparison_years(d_comp.text) == ["2025", "2026"]

    d_follow = decide("Còn năm 2022?", [_turn("Học phí ngành CNTT năm 2025 tại cơ sở chính BDU là bao nhiêu?")], "test", planner=no_planner)
    assert d_follow.action == "rewrite" and "2022" in d_follow.text and "2025" not in d_follow.text

    # Kế thừa khóa cá nhân của người hỏi, không kế thừa khóa của người khác hoặc câu đổi chủ đề
    prev_self = _turn("Em là sinh viên ngành CNTT khóa tuyển sinh 2025 tại cơ sở chính, em muốn bảo lưu.", scope=MAIN)
    d_grad = decide("Em sắp ra trường mà còn nợ môn và chưa đạt ngoại ngữ thì giải quyết sao?", [prev_self], "test", planner=no_planner)
    assert d_grad.action == "rewrite" and "2025" in d_grad.text and d_grad.scope == MAIN

    prev_other = _turn("Em trai tôi học CNTT khóa 2025 tại Cà Mau và muốn xin nghỉ học.", scope=CAMAU)
    d_other = decide("Tôi còn nợ môn và chưa có chứng chỉ ngoại ngữ thì điều kiện tốt nghiệp là gì?", [prev_other], "test", planner=no_planner)
    assert d_other.action == "direct" and "2025" not in d_other.text

    earlier = _turn("Em học CNTT khóa 2024 tại Cà Mau, muốn xin nghỉ học.", scope=CAMAU)
    latest = _turn("Trường Đại học Bình Dương được thành lập năm nào?", new_topic=True)
    ctx = recent_context([earlier, latest])
    assert len(ctx) == 1 and ctx[0]["user"] == latest["question"]


# ---------- 3. Selective v2.0 Retrieval & SourceContext ----------

@pytest.mark.parametrize(
    "cohort,expected,forbidden",
    [
        ("khóa 2024", ["772.000", "859.000", "1.289.000"], ["1.797.000", "1.440.000"]),
        ("K28", ["864.000", "960.000", "1.440.000"], ["1.797.000", "1.289.000"]),
    ],
)
def test_cohort_table_protected_and_provenance(excerpt_retriever, cohort, expected, forbidden):
    plan = excerpt_retriever.analyze_query("Sinh viên CNTT khóa 2024, học kỳ 1 năm học 2026–2027 tại Cà Mau, học phí bao nhiêu?")
    assert plan["intake_years"] == ["2024"]
    assert plan["academic_years"] == [["2026", "2027"]]
    assert plan["semester"] == "1"
    assert not plan["cohorts"]

    chunks = _pack_context(
        excerpt_retriever,
        f"Học phí CNTT {cohort} tại Phân hiệu Cà Mau, học kỳ 1 năm học 2026–2027, tính theo tín chỉ thế nào?",
        scope=CAMAU,
    )
    assert chunks and chunks[0]["source_context"]["kind"] == "scoped_credit_fee_table"
    assert all(v in chunks[0]["text"] for v in expected)
    assert all(v not in chunks[0]["text"] for v in forbidden)
    assert not excerpt_retriever.last_context_trace["missing_protected_anchor_ids"]


def test_selective_v20_retrieval_anchors(excerpt_retriever):
    chunks_adm = _pack_context(excerpt_retriever, "So sánh các phương thức tuyển sinh ngành CNTT năm 2025 và năm 2026 tại cơ sở chính.")
    cov = excerpt_retriever.last_context_trace["intent_field_coverage"]["admission_methods"]
    assert cov.get("2025") and cov.get("2026")

    chunks_tr = _pack_context(excerpt_retriever, "Tôi muốn xin bảng điểm chính thức thì làm thủ tục như thế nào?")
    assert chunks_tr and "Bước 1" in chunks_tr[0]["text"] and "Bước 3" in chunks_tr[0]["text"]

    chunks_fake = _pack_context(excerpt_retriever, "Theo Quyết định 9999/QĐ-ĐHBD, sinh viên khóa 2024 áp dụng quy chế năm 2026 thế nào?")
    assert not chunks_fake

    assert query_time_facets("Em nhập học BDU năm 2023. Quy chế năm 2026 có lợi hơn thì sao?")["intake_years"] == ["2023"]


# ---------- 4. Deterministic Quality Guards & Presentation Hygiene ----------

def test_presentation_hygiene_and_deterministic_guards():
    ev_map = {
        "1.1": {"source": 1, "quote": "Học phí HK1 năm nhất là 13.134.000 đồng."},
        "1.2": {"source": 1, "quote": "GPA từ 3,5 trở lên đạt xuất sắc."},
    }
    raw = (
        "Chào bạn! **Học phí [1.1]** là **13.134.000** đồng và GPA `3,5` đạt xuất sắc [Đoạn 1], theo dòng 1.2.\n"
        "[Xem chi tiết](https://bdu.edu.vn/hoc-phi?x=[1.1])\n"
        "| Năm | Mức |\n| --- | --- |\n| 2024 | 13.134.000 |"
    )
    cleaned, changes = present_answer(raw, "Học phí năm 2024?", ev_map, ["1.1", "1.2"])
    assert not cleaned.startswith("Chào bạn")
    assert "[1.1]" not in cleaned.splitlines()[0]
    assert "[Đoạn 1]" not in cleaned
    assert "dòng 1.2" not in cleaned
    assert "13.134.000" in cleaned and "`3,5`" in cleaned
    assert "https://bdu.edu.vn/hoc-phi?x=[1.1]" in cleaned
    assert "| 2024 | 13.134.000 |" in cleaned
    assert changes

    # Người dùng chào thì vẫn giữ lời chào
    greet_out, _ = present_answer("Chào bạn! Mình hỗ trợ bạn ngay nhé.", "Xin chào BDU!", ev_map, [])
    assert greet_out.startswith("Chào bạn!")

    # Biên ngày giờ & phép tính
    assert window_state("2026-12-21T07:30:00+07:00", "2026-12-25T15:00:00+07:00", "2026-12-15T10:00:00+07:00") == "not_started"
    assert window_state("2026-12-21T07:30:00+07:00", "2026-12-25T15:00:00+07:00", "2026-12-25T15:00:00+07:00") == "open"
    assert window_state("2026-12-21T07:30:00+07:00", "2026-12-25T15:00:00+07:00", "2026-12-25T15:01:00+07:00") == "ended"
    assert question_time("Ngày 21/12/2026 lúc 15h có mở cổng không?")["precision"] == "minute"

    arith = arithmetic_checks("Tỷ lệ thay đổi: (110 - 100) / 100 × 100 = 10% và tổng = 6 × 772.000 + 3 × 859.000 = 7.209.000")
    assert len(arith) == 2 and all(c["valid"] for c in arith)

    # Guard chặn GPA thang 10 sai trên câu khẳng định, không chặn khi đối chiếu cùng điểm học phần
    chunks = [{"n": 1, "chunk_id": "c1", "title": "Quy chế", "file": "qc.txt", "source_url": "https://bdu.edu.vn/qc", "text": "GPA tích lũy xét tốt nghiệp theo thang điểm 4 đạt từ 2,00."}]
    ev = {"1.1": {"source": 1, "quote": "GPA tích lũy xét tốt nghiệp theo thang điểm 4 đạt từ 2,00."}}
    bad_chk = inspect_reply("GPA tốt nghiệp?", {"status": "answer", "answer": "GPA tích lũy theo thang 10 đạt 5,0.", "sources": [1], "evidence": [{"source": 1, "quote": ev["1.1"]["quote"]}]}, chunks, ev)
    assert any(i["code"] == "gpa_scale_mismatch" for i in bad_chk["issues"])

    assert "mức tiền" in safe_refusal({"status": "refuse", "missing_fields": ["amount"]})


# ---------- 5. Khẳng định KHÔNG TÍCH HỢP quality_review ----------

def test_no_quality_review_single_pass_and_max_one_retry(monkeypatch):
    """Bắt buộc: không có QUALITY_REVIEW_PROMPT, lượt bình thường gọi LLM đúng 1 lần, retry tối đa 1 lần."""
    assert not hasattr(core, "QUALITY_REVIEW_PROMPT")

    calls: List[str] = []
    responses: List[Dict[str, Any]] = []

    def fake_urlopen(req, timeout=300):
        payload = json.loads(req.data.decode("utf-8"))
        calls.append(payload["messages"][0]["content"])
        return _FakeHttpResp(responses.pop(0))

    monkeypatch.setattr(core.urllib.request, "urlopen", fake_urlopen)
    chunks = [
        {
            "n": 1,
            "chunk_id": "hp#0",
            "title": "Học phí 2026",
            "year": "2026",
            "campus": "Cơ sở chính Bình Dương",
            "source_url": "https://bdu.edu.vn/hp2026",
            "text": "Học phí CNTT năm 2026 là 11.272.000 đồng.",
        }
    ]

    # Trường hợp 1: câu trả lời hợp lệ -> đúng 1 lần gọi LLM, quality_review_calls == 0
    calls.clear()
    responses[:] = [
        {
            "done_reason": "stop",
            "eval_count": 30,
            "prompt_eval_count": 300,
            "message": {
                "content": json.dumps(
                    {
                        "status": "answer",
                        "evidence_ids": ["1.1"],
                        "answer": "Học phí ngành CNTT năm 2026 là 11.272.000 đồng.",
                    }
                )
            },
        }
    ]
    reply1, m1 = core.call_ollama("Học phí CNTT năm 2026 là bao nhiêu?", chunks, model="qwen3.8:27b")
    assert reply1["status"] == "answer"
    assert len(calls) == 1
    assert m1["rag_generation_calls"] == 1
    assert m1["total_llm_calls"] == 1
    assert m1["generation_retries"] == 0
    assert m1["quality_review_calls"] == 0
    assert m1["quality_review_applied"] is False

    # Trường hợp 2: lần 1 vi phạm (dùng mã [9.9] giả) -> sửa tối đa 1 lần (tổng 2 calls), vẫn KHÔNG review
    calls.clear()
    responses[:] = [
        {
            "done_reason": "stop",
            "prompt_eval_count": 300,
            "message": {
                "content": json.dumps(
                    {
                        "status": "answer",
                        "evidence_ids": ["1.1"],
                        "answer": "Học phí là 11.272.000 đồng [9.9].",
                    }
                )
            },
        },
        {
            "done_reason": "stop",
            "prompt_eval_count": 350,
            "message": {
                "content": json.dumps(
                    {
                        "status": "answer",
                        "evidence_ids": ["1.1"],
                        "answer": "Học phí ngành CNTT năm 2026 là 11.272.000 đồng.",
                    }
                )
            },
        },
    ]
    reply2, m2 = core.call_ollama("Học phí CNTT năm 2026 là bao nhiêu?", chunks, model="qwen3.8:27b")
    assert reply2["status"] == "answer"
    assert len(calls) == 2
    assert m2["rag_generation_calls"] == 2
    assert m2["total_llm_calls"] == 2
    assert m2["generation_retries"] == 1
    assert m2["quality_review_calls"] == 0
    assert m2["quality_review_applied"] is False
