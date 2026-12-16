"""
Tệp: rag_engine/dialogue_planner.py
Phân hệ: Hybrid Retrieval v1.0 (`v1.0-stable`) — Bộ phân tích & điều phối hội thoại
Mục đích:
    Điều phối luồng hội thoại trước khi gọi bộ tìm kiếm tài liệu BDU:
    nhận diện câu chào, câu hỏi giới thiệu, yêu cầu biểu mẫu, câu hỏi nối tiếp
    và dùng LLM (Ollama) để diễn giải câu nối tiếp thành câu hỏi độc lập.
"""
import json
import os
import re
from .comparison_rules import comparison_years
from .model_compat import ollama_think_option
from .reference_rules import (ASK_FORM, BOTH, CAMAU, FORMS_URL, LEAVE, MAIN,
                              campus_scope, first_rector_question, fold, form_request, rector_recheck)
from dataclasses import dataclass
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class Decision:
    """Lưu quyết định và câu truy xuất của một lượt."""
    action: str  # Luồng được chọn cho lượt hiện tại.
    text: str
    method: str
    new_topic: bool = False
    search_hint: str = ""
    scope: str | None = None


YEAR = r"(?:19|20)\d{2}"
YEAR_REPLY = re.compile(rf"(?:the |vay )?(?:con |the )?(?:nam )?({YEAR})(?: thi sao| thi the nao| thoi)?(?: a)?")
# Nhận diện cụm tham chiếu, không dùng từ “còn” đơn lẻ: “học phí còn lại”
# và “còn nợ môn” vẫn là những câu hỏi độc lập. Câu chỉ đổi năm/cơ sở
# được xử lý ở các nhánh YEAR_REPLY và campus; câu mơ hồ khác qua planner.
REFERENCE = re.compile(
    r"\b(noi tren|vua neu|vua roi|nhu tren|do thi sao|y minh la|y em la|"
    r"dau tien|thu nhat|thu hai|cai nao|chenh nhau|nhu vay|nhu the|"
    r"(?:nganh|nam|khoa|truong hop|muc|khoan|loai|chuong trinh|thu tuc|giay to|"
    r"tai lieu|quy dinh|phuong thuc|dieu kien|dia chi|cai|noi) (?:nay|do|kia|ay))\b")
GREETINGS = {"xin chao", "chao", "chao ban", "chao bot", "hello", "hi"}
NAMED_SCOPE = re.compile(
    r"\b(?:bdu|dai hoc binh duong|cntt|cong nghe thong tin|nganh [a-z]+|"
    r"tot nghiep|tin chi|ky tuc xa|hoc bong|nhap hoc|bao luu|bang diem|"
    r"quy che [a-z]+|quyet dinh [0-9]+)\b")
VAGUE = re.compile(
    r"(?:(?:cho (?:minh|em|toi) hoi|em muon hoi|cho hoi) )?"
    r"(?:hoc phi|diem chuan)(?: (?:bdu |cua truong )?(?:la )?(?:bao nhieu|the nao))?(?: a)?")
YEAR_TOPIC = re.compile(r"\b(hoc phi|diem chuan|tuyen sinh)\b")
COMPLEX_YEAR = re.compile(r"\b(nam hoc|nien khoa|khoa|quyet dinh|so sanh|de an|van ban)\b")
EXPLICIT_COHORT = re.compile(r"\b(?:khoa(?: tuyen sinh)?\s*(?:k\s*)?|k\s*)(\d{2}|(?:19|20)\d{2})\b")
PERSONAL_QUESTION = re.compile(r"\b(?:em|toi|minh)\b")
PERSONAL_PROFILE = re.compile(
    r"\b(?:em|toi|minh)\s+(?:(?:hien|dang|van)\s+)*(?:la\s+(?:sinh vien|tan sinh vien)|hoc|thuoc|nhap hoc)\b")
OTHER_PERSON_PROFILE = re.compile(
    r"\b(?:(?:anh|chi|em|con)(?: trai| gai)?|ban|bo|ba|me|cha|nguoi quen)\s+(?:cua\s+)?(?:toi|minh|em)\b")
RESET_TOPIC = re.compile(r"\b(?:doi chu de|doi cau hoi|chuyen chu de|bo qua cau|khong lien quan|hoi giup ban|hoi cho ban|nguoi khac)\b")
SELF_CONTAINED_REQUEST = re.compile(
    r"\b(?:nam nao|bao nhieu|nhu the nao|the nao|la gi|o dau|khi nao|thu tuc|quy trinh|"
    r"lam sao|lam the nao|can gi|can lam gi|cho biet|hay tinh|tinh giup|lap bang|"
    r"tieu chi nao|dieu kien nao|phuong thuc nao|phuong thuc gi)\b")


def _student_context(question, history, explicit_scope):
    """Inherit only a user's explicit cohort for a personal service follow-up.

    A tuition year or a number in the assistant's answer is not a student's
    intake year. Keeping this small profile separate from the old question
    also prevents a leave procedure from contaminating graduation retrieval.
    """
    q = fold(question)
    if (not history or not PERSONAL_QUESTION.search(q) or EXPLICIT_COHORT.search(q)
            or RESET_TOPIC.search(q)):
        return None
    # Only the active topic history is supplied by recent_context(). Read the
    # user's words, never answer_hint or a model-generated query as fact.
    prior = next((item for item in reversed(history)
                  if PERSONAL_PROFILE.search(fold(item.get("user", "")))
                  and not OTHER_PERSON_PROFILE.search(fold(item.get("user", "")))
                  and EXPLICIT_COHORT.search(fold(item.get("user", "")))), None)
    if prior is None:
        return None
    profile = fold(prior.get("user", ""))
    if len(set(EXPLICIT_COHORT.findall(profile))) != 1:
        return None
    cohort = EXPLICIT_COHORT.search(profile)[1]
    details = [f"khóa tuyển sinh {cohort}" if len(cohort) == 4 else f"khóa K{cohort}"]
    # These are labels, not inferred eligibility rules. A major in the new
    # question always wins over a previously stated one.
    majors = (
        (r"\b(?:cntt|cong nghe thong tin)\b", "ngành Công nghệ thông tin"),
        (r"\bngon ngu anh\b", "ngành Ngôn ngữ Anh"),
        (r"\bhoa duoc\b", "ngành Hóa dược"),
        (r"\bduoc hoc\b", "ngành Dược học"),
        (r"\bke toan\b", "ngành Kế toán"),
        (r"\bquan tri kinh doanh\b", "ngành Quản trị kinh doanh"),
    )
    has_new_major = bool(re.search(r"\bnganh\b", q) or any(re.search(pattern, q) for pattern, _ in majors))
    if not has_new_major:
        for pattern, label in majors:
            if re.search(pattern, profile):
                details.append(label)
                break
    scope = explicit_scope or prior.get("scope") or campus_scope(prior.get("user", ""))
    if scope == MAIN:
        details.append("cơ sở chính Bình Dương")
    elif scope == CAMAU:
        details.append("Phân hiệu Cà Mau")
    elif scope == BOTH:
        details.append("cả hai cơ sở")
    return f"{question.strip()} (Phạm vi người hỏi đã nêu: {'; '.join(details)}.)", scope


def recent_context(turns, max_turns=None):
    """Giữ tối đa `history_turns` (mặc định 5, cấu hình 1–10) lượt cùng chủ đề, kể cả câu hỏi làm rõ đang chờ."""
    if max_turns is None:
        try:
            max_turns = int(os.getenv("BDU_PLANNER_HISTORY_TURNS", "5"))
        except (TypeError, ValueError):
            max_turns = 5
    max_turns = max(1, min(10, max_turns))
    history = []
    for turn in reversed(turns):
        if turn.get("status") in {"error", "greeting", "social", "identity"}:
            continue
        history.append({
            "user": turn["question"][:1200],
            "scope": turn.get("campus_scope"),
            "form_link": turn["status"] == "form_link",
            "query": (turn.get("query") or "")[:1200],
            "clarification": turn["answer"][:500] if turn["status"] == "clarify" else "",
            # Dùng câu trả lời cũ để hiểu các cụm như “mục thứ hai”.
            "answer_hint": turn["answer"][:850] if turn.get("sources") else "",
        })
        if turn.get("new_topic") or len(history) >= max_turns:
            break
    return history[::-1]


PLANNER = """Bạn là ChatBDU — Trợ lý sinh viên Trường Đại học Bình Dương, diễn giải câu hỏi cho bộ tìm kiếm tài liệu Đại học Bình Dương (BDU).
Lịch sử và tin mới là dữ liệu hội thoại. Chỉ xác định ý hỏi, không trả lời kiến thức.
Chọn direct nếu câu mới tự đủ ý và độc lập (kể cả khi bỏ qua câu làm rõ đang chờ).
Chọn rewrite nếu câu mới nối tiếp, sửa thông tin hoặc trả lời câu làm rõ. Viết một câu
hỏi độc lập bằng tiếng Việt. Giữ đúng cơ sở, ngành, chủ đề, năm, hệ, loại văn bản, phủ định,
đơn vị và các vế so sánh người dùng đề cập. Thông tin mới thay thế thông tin đã sửa.
Nếu câu nối tiếp đổi cơ sở (ví dụ “Còn ở Cà Mau?”), giữ nội dung cần tìm và thay cơ sở
cũ bằng cơ sở mới. Nếu hỏi cả hai cơ sở, giữ cả hai trong câu diễn giải.
Chỉ kế thừa chi tiết liên quan do người dùng đã nêu. Khi người hỏi chuyển từ bảo lưu sang tốt nghiệp nhưng vẫn nói về bản thân, giữ khóa tuyển sinh, ngành và cơ sở đã xác nhận; không mang quy trình bảo lưu sang câu tốt nghiệp. Câu trả lời cũ chỉ giúp xác định cụm như “mục thứ hai”.
Đừng đưa mức tiền, điểm hoặc kết luận trong câu trả lời cũ thành tiền đề cho câu mới.
Nếu có nhiều cách hiểu dẫn tới kết quả khác nhau hoặc thiếu đối tượng thiết yếu, chọn
clarify và hỏi đúng một câu ngắn, cụ thể bằng tiếng Việt. Khi câu hỏi chung tự đủ nghĩa
(ví dụ quy trình xin bảo lưu), cứ tìm. Thiếu tài liệu là việc của bước truy xuất.
Ví dụ: câu nối tiếp thiếu chủ ngữ thì viết lại thành câu độc lập, giữ đúng chủ đề cũ.
Câu “năm đó thì sao?” sau khi vừa nói về một năm cụ thể → giữ đúng năm được tham chiếu, không tự đổi năm.
“Điểm chuẩn ngành đó?” trong cùng lịch sử → clarify muốn tra năm nào. Nếu người dùng
chọn một năm, tìm điểm chuẩn năm đó. Nếu người dùng hỏi sang chủ đề mới (ví dụ trường
thành lập năm nào), chuyển chủ đề.
Câu hỏi về trợ lý hoặc khả năng của trợ lý chọn identity. Khi người dùng muốn nhắc lại,
tóm tắt, nói rõ phần đã tìm được hay còn thiếu ở câu trả lời trước, chọn history.
Khi muốn tra tiếp nội dung còn thiếu, chọn rewrite và nêu rõ nội dung cần tra.
Chọn general khi trò chuyện hoặc giải thích kiến thức chung. Nếu sinh viên yêu cầu soạn
email, chọn clarify và hỏi họ cần tra thủ tục hay tìm biểu mẫu nào. Không tự giới thiệu khi hỏi làm rõ. Chỉ giới thiệu tên trợ lý nếu được hỏi.
Nếu có nhiều ý định có liên quan, giữ tất cả và tra phần đã rõ; không bắt người dùng chọn một ý. Nếu có cơ sở mặc định, bước truy xuất sẽ dùng cơ sở đó; không hỏi lại chỉ vì thiếu cơ sở khi có thể trả lời có điều kiện.
Đính chính hay chất vấn dữ kiện BDU → rewrite thành câu hỏi trung lập để kiểm tra nguồn.
“Đúng rồi” sau câu hỏi có hai lựa chọn chưa xác định lựa chọn nào. Không dùng history để xác nhận dữ kiện.
Chỉ dùng history để kể lại nội dung cuộc trò chuyện.
Muốn biết quy định, dữ kiện cụ thể của BDU luôn dùng direct hoặc rewrite để tra nguồn.
Nếu câu BDU dùng từ đời thường hoặc gồm nhiều ý, có thể thêm search_hint là cụm từ tra cứu đồng nghĩa. Giữ nguyên phạm vi, không đoán đáp án.
Trả JSON action và text (câu hỏi độc lập hoặc câu hỏi làm rõ)."""


def ollama_plan(question, history, model):
    """Nhờ LLM (Ollama) chọn luồng và diễn giải câu nối tiếp."""
    schema = {"type": "object", "required": ["action", "text"], "properties": {
        "action": {"type": "string", "enum": ["direct", "rewrite", "clarify", "history", "general", "identity"]},
        "text": {"type": "string"}, "search_hint": {"type": "string"}}}
    keep_alive = (os.getenv("BDU_RAG_KEEP_ALIVE", "10m") or "10m").strip() or "10m"
    payload = {
        "model": model, "stream": False, "think": ollama_think_option(model), "format": schema,
        "keep_alive": keep_alive,
        "messages": [{"role": "system", "content": PLANNER}, {"role": "user", "content":
                     json.dumps({"history": history, "question": question}, ensure_ascii=False)}],
        "options": {"temperature": 0, "num_predict": 220,
                    "num_ctx": int(os.getenv("BDU_NUM_CTX", "8192"))},
    }
    url = os.getenv("BDU_DIALOGUE_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    for attempt in range(2):
        req = Request(url + "/api/chat", data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json"})
        with urlopen(req, timeout=90) as response:
            data = json.load(response)
        try:
            if data.get("done_reason") == "length":
                raise ValueError("Ollama đã cắt câu diễn giải")
            result = json.loads(data["message"]["content"])
            action, value = result["action"], result["text"]
            if action not in {"direct", "rewrite", "clarify", "history", "general", "identity"} or not isinstance(value, str) or not value.strip():
                raise ValueError("Ollama trả quyết định hội thoại không hợp lệ")
            return Decision(action, question if action == "direct" else value.strip(),
                            "LLM diễn giải", action == "direct" or not history,
                            str(result.get("search_hint") or "").strip()[:300])
        except (ValueError, KeyError, TypeError):
            if attempt == 1:
                raise
            payload["messages"] = [*payload["messages"], {"role":"user", "content":"Trả đúng JSON schema action/text; giữ mọi ý và năm đã nêu, không trả lời kiến thức."}]


def decide(question, turns, model, planner=ollama_plan):
    """Chọn luồng nhanh theo quy tắc, dùng LLM (Ollama) khi ý định chưa rõ."""
    q = fold(question)
    # Trả lời ngay những câu giới thiệu rõ nghĩa, tránh khởi tạo bộ truy xuất.
    # Hai ý định khác nhau ("bạn là ai" và "bạn làm được gì") trả hai nhóm câu khác nhau.
    if re.fullmatch(r"ban la (?:ai|(?:chat ?bot|tro ly)(?: gi| nao)?)", q):
        return Decision("identity", question, "Giới thiệu trợ lý")
    if re.fullmatch(
            r"ban (?:co the )?lam duoc (?:gi|nhung gi)(?: khac ngoai viec tra loi cac cau hoi cua bdu khong)?", q):
        return Decision("identity", question, "Liệt kê khả năng")
    if re.fullmatch(r"(?:ban )?tim duoc thong tin cua nhung khoan nao roi|phan nao chua co thong tin thi noi ro giup minh|liet ke lai cac khoan phi da tim duoc.*", q):
        return Decision("history", question, "Đối chiếu hội thoại")
    if q in GREETINGS:
        return Decision("social", "Chào bạn! Mình có thể giúp bạn tra thông tin BDU hoặc hỗ trợ việc học. Bạn muốn hỏi gì nhỉ?", "Lời chào")
    history = recent_context(turns)
    previous = history[-1] if history else {}
    # Dùng dữ kiện mới hoặc nguồn độc lập khi người dùng đính chính.
    prior = previous.get("query") or previous.get("user", "")
    explicit_scope = campus_scope(q)
    previous_scope = previous.get("scope") or campus_scope(prior)
    # Resolve “compare the first year I asked with the latest year” from the
    # current topic history. Do not send this unambiguous reference to the LLM
    # planner, which previously returned only the last single-year query.
    historic_year_compare = (
        "so sanh" in q
        and "nam dau tien toi hoi" in q
        and ("nam vua hoi" in q or "nam moi hoi" in q)
    )
    if historic_year_compare and history:
        first_record = next((item for item in history
                             if re.search(rf"\b{YEAR}\b", item.get("query", "") or item.get("user", ""))
                             and "hoc phi" in fold(item.get("query") or item.get("user", ""))), None)
        last_record = next((item for item in reversed(history)
                            if re.search(rf"\b{YEAR}\b", item.get("query", "") or item.get("user", ""))), None)
        if first_record and last_record:
            first_text = first_record.get("query") or first_record.get("user", "")
            last_text = last_record.get("query") or last_record.get("user", "")
            first_match = re.search(rf"\b{YEAR}\b", first_text)
            last_match = re.search(rf"\b{YEAR}\b", last_text)
            first_year = first_match.group(0) if first_match else None
            last_year = last_match.group(0) if last_match else None
            if first_year and last_year and first_year != last_year:
                base = re.sub(rf"\b(?:năm|nam)\s*{YEAR}\b", " ", first_text, flags=re.I)
                base = re.sub(r"\b(?:là bao nhiêu|bao nhiêu)\b.*$", " ", base, flags=re.I)
                base = re.sub(r"\s+\blà\s*$", "", base, flags=re.I)
                base = re.sub(r"\s+", " ", base).strip(" ,.;:!?—–-")
                if base:
                    query = f"So sánh {base} năm {first_year} và năm {last_year}."
                    return Decision("rewrite", query,
                                    "Đối chiếu năm đầu và năm vừa hỏi trong lịch sử",
                                    scope=explicit_scope or previous_scope)
    short_compare = re.fullmatch(rf"(?:the |vay )?(?:so voi|so sanh voi) (?:nam )?({YEAR})(?: co gi khac| thi sao| khac nhau the nao| chenh lech bao nhieu)?(?: a)?", q)
    prior_years = list(dict.fromkeys(re.findall(rf"\b{YEAR}\b", prior)))
    if (short_compare and len(prior_years) == 1 and short_compare[1] != prior_years[0]
            and YEAR_TOPIC.search(fold(prior)) and not COMPLEX_YEAR.search(fold(prior))):
        base = re.sub(rf"\b(?:năm|nam)\s*{YEAR}\b", " ", prior, flags=re.I)
        base = re.sub(r"\s+", " ", base).strip(" ,.;:!?—–-")
        return Decision("rewrite", f"So sánh nội dung sau giữa năm {prior_years[0]} và năm {short_compare[1]}: {base}",
                        "Đối chiếu năm trong câu nối tiếp", scope=explicit_scope or previous_scope)
    # “Còn thông tin mới nhất hiện nay?” after a specific admissions query is
    # sufficiently scoped by the prior turn. Remove the old year and search the
    # newest official admissions notice instead of asking the user to restate it.
    latest_followup = (
        len(q.split()) <= 8
        and any(term in q for term in ("moi nhat", "cap nhat moi", "hien nay", "hien tai"))
        and "tuyen sinh" not in q
        and "tuyen sinh" in fold(prior)
    )
    if latest_followup:
        base = re.sub(rf"\b(?:năm|nam)\s*{YEAR}\b", " ", prior, flags=re.I)
        base = re.sub(r"\s+", " ", base).strip(" ,.;:!?—–-")
        if base:
            query = base + " — thông tin tuyển sinh mới nhất hiện nay"
            return Decision("rewrite", query, "Nối tiếp theo thông tin tuyển sinh mới nhất", scope=previous_scope)
    if q in {"dung roi", "dung", "vang"} and " hay " in fold(previous.get("clarification") or ""):
        return Decision("clarify", previous["clarification"], "Cần chọn một phương án")
    # Câu về hiệu trưởng đầu tiên đã đủ chủ đề để gửi thẳng tới bảng nhiệm kỳ.
    if first_rector_question(q):
        named_school = re.search(r"\b(?:bdu|dai hoc binh duong)\b", q)
        scope = explicit_scope or (MAIN if named_school else previous_scope)
        return Decision("direct", question, "Tra bảng nhiệm kỳ", True, scope=scope)
    if rector_recheck(q, prior):
        return Decision("rewrite", "Ai là hiệu trưởng đầu tiên của Trường Đại học Bình Dương?",
                        "Tra lại tài liệu lịch sử")
    # Với câu chỉ đổi cơ sở, giữ ngành, khóa và học kỳ từ câu đã truy xuất.
    if previous.get("query") and explicit_scope in {MAIN, CAMAU} and re.fullmatch(
            r"(?:con |the )?(?:o |tai |ben )?(?:co so chinh|binh duong|(?:phan hieu )?ca mau)(?: thi sao)?(?: a)?", q):
        label = "Phân hiệu Cà Mau" if explicit_scope == CAMAU else "cơ sở chính Bình Dương"
        query = f"{prior} (Tra cùng nội dung cho {label}.)"
        return Decision("rewrite", query, "Đổi cơ sở trong câu nối tiếp", scope=explicit_scope)
    # Self-contained multi-year and ordinary student-service requests. Avoid
    # overwriting short follow-ups or forcing unrelated intents into a single choice.
    if comparison_years(question) and re.search(r"\b(hoc phi|tuyen sinh|diem chuan|quy che|hoc bong)\b", q) and len(q.split()) >= 9:
        return Decision("direct", question, "So sánh rõ nhiều mốc", True, scope=explicit_scope)
    if (re.search(r"\b(nghi|tam dung)\b", q) and re.search(r"\b(hoc tiep|quay lai hoc|bao luu|khong muon nghi han)\b", q)
            and re.search(r"\b(giay to|thu tuc|lam sao|lam gi|lam the nao)\b", q)):
        inherited = _student_context(question, history, explicit_scope)
        if inherited:
            query, scope = inherited
            return Decision("rewrite", query, "Tra bảo lưu theo khóa đã nêu", False,
                            "nghỉ học tạm thời bảo lưu kết quả học tập thủ tục trở lại học", scope)
        return Decision("direct", question, "Tra thủ tục tạm dừng và bảo lưu", True,
                        "nghỉ học tạm thời bảo lưu kết quả học tập thủ tục trở lại học", explicit_scope)
    if (re.search(r"\b(?:ra truong|tot nghiep|het thoi gian (?:hoc(?: tap)?|dao tao)(?: toi da)?)\b", q)
            and re.search(r"\b(no mon|no hoc phan|chua dat|chua co bang|chua co chung chi|ngoai ngu|tieng anh)\b", q)):
        inherited = _student_context(question, history, explicit_scope)
        if inherited:
            query, scope = inherited
            return Decision("rewrite", query, "Tra tốt nghiệp theo khóa đã nêu", False,
                            "điều kiện xét tốt nghiệp hoàn thành học phần chuẩn đầu ra ngoại ngữ", scope)
        return Decision("direct", question, "Tra điều kiện tốt nghiệp và hướng xử lý", True,
                        "điều kiện xét tốt nghiệp hoàn thành học phần chuẩn đầu ra ngoại ngữ", explicit_scope)
    if re.search(r"\b(dang ky bo sung hoc phan|dang ky bo sung mon hoc)\b",q) and re.search(r"\b(hoc ky|nam hoc|het han|hom nay|hien nay)\b",q):
        return Decision("direct", question, "Tra lịch đăng ký bổ sung", True,
                        "thời gian đăng ký học phần gần nhất bổ sung điều chỉnh học phần", explicit_scope)

    # Hỏi tên thủ tục nếu chưa biết người dùng muốn tra mẫu nào.
    if re.search(r"\b(?:soan|viet)\b.{0,35}\b(?:e ?mail|thu dien tu)\b", q):
        if LEAVE.search(q) and (explicit_scope or previous_scope) not in {CAMAU, BOTH}:
            return Decision("form_link", FORMS_URL, "Biểu mẫu nghỉ học tạm thời", True)
        return Decision("clarify", "Bạn cần mình tra thủ tục hoặc tìm biểu mẫu nào của BDU?",
                        "Hướng dẫn thủ tục", True)
    form = form_request(q, history)
    if form:
        if form == ASK_FORM:
            return Decision("clarify", form, "Cần tên thủ tục")
        return Decision("form_link", form, "Danh mục biểu mẫu BDU")
    pending = previous.get("clarification")
    if pending in {"Bạn muốn biết học phí của ngành nào, năm nào?",
                   "Bạn muốn biết điểm chuẩn của ngành nào, năm nào?"}:
        # Ghép ngành và năm nếu người dùng trả lời đủ hai thông tin.
        scope = re.fullmatch(
            rf"(?:ngành\s+)?([\wÀ-ỹ]+(?:[ -]+[\wÀ-ỹ]+){{0,5}}?)[,; ]+"
            rf"(?:năm\s+)?({YEAR})[.?! ]*", question.strip(), re.I)
        if scope and fold(scope[1]) in {"cntt", "cong nghe thong tin", "duoc hoc",
                                        "ke toan", "ngon ngu anh", "quan tri kinh doanh"}:
            major = "Công nghệ thông tin (CNTT)" if fold(scope[1]) == "cntt" else scope[1]
            subject = "Học phí" if "học phí" in pending else "Điểm chuẩn"
            return Decision("rewrite", f"{subject} ngành {major} của BDU năm {scope[2]} là bao nhiêu?",
                            "Bổ sung ngành và năm", scope=previous_scope)
    year = YEAR_REPLY.fullmatch(q)
    if year and not pending:
        prior = previous.get("query", "")
        if not prior:
            return Decision("clarify", f"Bạn muốn hỏi thông tin gì của BDU trong năm {year[1]}?",
                            "Thiếu chủ đề", True)
        # Chỉ thay năm đơn lẻ khi xác định được phạm vi.
        if (YEAR_TOPIC.search(fold(prior)) and not COMPLEX_YEAR.search(fold(prior))
                and len(re.findall(rf"\b{YEAR}\b", prior)) == 1
                and re.search(rf"\b(?:năm|nam)\s+{YEAR}\b", prior, re.I)):
            return Decision("rewrite", re.sub(rf"\b{YEAR}\b", year[1], prior), "Nối tiếp theo năm", scope=previous_scope)
    vague = VAGUE.fullmatch(q)
    if vague and not history:
        subject = "học phí" if "hoc phi" in q else "điểm chuẩn"
        return Decision("clarify", f"Bạn muốn biết {subject} của ngành nào, năm nào?",
                        "Thiếu phạm vi", True)
    contextual = bool(REFERENCE.search(q) or year or vague)
    if not contextual and NAMED_SCOPE.search(q):
        # Câu nối tiếp có thể kế thừa năm từ lượt trước.
        explicit_detail = re.search(rf"\b{YEAR}\b", q) or re.search(
            r"\b(thanh lap|lich su hinh thanh)\b", q)
        # A fully specified new request cancels a pending clarification. The
        # word “còn” inside its predicate is not an instruction to inherit the
        # preceding major, campus, year or fee.
        if ((explicit_detail or (not history and not pending))
                and len(q.split()) >= 5 and SELF_CONTAINED_REQUEST.search(q)):
            return Decision("direct", question, "Câu hỏi độc lập", True, scope=explicit_scope)
    decision = planner(question, history, model)
    if decision.action in {"direct", "rewrite"}:
        # Chỉ kế thừa cơ sở ở câu nối tiếp. Cơ sở ghi trong câu mới luôn thắng.
        inherited = previous_scope if decision.action == "rewrite" else None
        scope = explicit_scope or campus_scope(decision.text) or inherited
        if scope not in {CAMAU, BOTH} and form_request(fold(decision.text), history) == FORMS_URL:
            return Decision("form_link", FORMS_URL, "Danh mục biểu mẫu BDU", scope=scope)
        return Decision(decision.action, decision.text, decision.method, decision.new_topic,
                        decision.search_hint, scope)
    if decision.action == "history" and prior and re.search(
            r"\b(kiem tra lai|xac minh|dinh chinh|tra lai nguon|ban tra loi sai)\b", q):
        return Decision("rewrite", f"{prior} (Yêu cầu đối chiếu: {question})", "Tra lại nguồn",
                        scope=explicit_scope or previous_scope)
    return decision


def chat_answer(action, question, turns, model):
    """Dùng các lượt gần nhất để đối chiếu hội thoại hoặc hỗ trợ viết nội dung."""
    records = [{"question": t["question"], "answer": t["answer"], "status": t["status"]}
               for t in turns[-9:] if t.get("status") != "error"]
    if action == "history" and not records:
        return "Mình chưa có lượt trao đổi trước trong phiên này. Bạn muốn mình xem lại nội dung nào?", {}
    instruction = ("Đối chiếu yêu cầu ban đầu với những gì đã trả lời. Nêu phần đã có và còn thiếu. "
                   "Chỉ nói về cuộc trò chuyện, không khẳng định toàn bộ kho dữ liệu thiếu thông tin."
                   if action == "history" else
                   "Hỗ trợ kiến thức chung và trò chuyện. Với yêu cầu viết email, hướng về thủ tục hoặc biểu mẫu BDU. Dùng chỗ trống cho chi tiết riêng "
                   "của BDU chưa được xác nhận. Không tự đặt quy định hay thông tin liên hệ.")
    try:
        social_temp = max(0.0, min(1.0, float(os.getenv("BDU_SOCIAL_TEMPERATURE", "0.2"))))
    except (TypeError, ValueError):
        social_temp = 0.2
    try:
        presence_penalty = max(0.0, min(2.0, float(os.getenv("BDU_PRESENCE_PENALTY", "0.0"))))
    except (TypeError, ValueError):
        presence_penalty = 0.0
    keep_alive = (os.getenv("BDU_RAG_KEEP_ALIVE", "10m") or "10m").strip() or "10m"
    payload = {"model": model, "stream": False, "think": ollama_think_option(model), "keep_alive": keep_alive,
               "options": {"temperature": social_temp, "presence_penalty": presence_penalty, "num_ctx": int(os.getenv("BDU_NUM_CTX", "8192")), "num_predict": 700},
               "messages": [{"role": "system", "content": "Bạn là ChatBDU — Trợ lý sinh viên Trường Đại học Bình Dương. Xưng mình – bạn. Trả lời trực tiếp, tự nhiên, không chào lại hoặc tự giới thiệu ở mỗi lượt. " + instruction},
                            {"role": "user", "content": json.dumps(
                                {"lich_su": records, "yeu_cau": question}, ensure_ascii=False)}]}
    url = os.getenv("BDU_DIALOGUE_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    req = Request(url + "/api/chat", data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=180) as response:
        data = json.load(response)
    answer = data["message"]["content"].strip()
    if not answer or data.get("done_reason") == "length":
        raise ValueError(f"Model {model} chưa trả lời trọn vẹn")
    return answer, {"output_tokens": data.get("eval_count"), "prompt_tokens": data.get("prompt_eval_count")}
