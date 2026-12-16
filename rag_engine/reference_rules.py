"""
Tệp: rag_engine/reference_rules.py
Phân hệ: Lõi truy xuất & hội thoại (Retrieval 7.5.2.1)
Mục đích:
    Chứa các quy tắc nhận diện nhanh: phạm vi cơ sở (Bình Dương / Phân hiệu Cà Mau / Cả hai),
    câu hỏi về hiệu trưởng đầu tiên của BDU, và yêu cầu tải biểu mẫu (SV24.007).
"""
import re
import unicodedata


def fold(text):
    """Chuẩn hóa chữ thường và dấu để nhận diện cách gõ khác nhau."""
    text = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return " ".join(re.findall(r"[a-z0-9]+", "".join(
        char for char in text if not unicodedata.combining(char))))


MAIN = "co_so_chinh"
CAMAU = "ca_mau"
BOTH = "ca_hai"
CAMAU_PATTERN = re.compile(r"\b(?:ca mau|phan hieu)\b")
MAIN_PATTERN = re.compile(r"\b(?:co so chinh|tru so chinh|tai binh duong|o binh duong)\b")
FIRST_RECTOR = re.compile(r"\bhieu truong (?:dau tien|thu nhat|tien khoi)\b")


def campus_scope(text):
    """Trả phạm vi được nêu, để trống khi người hỏi chưa chỉ rõ cơ sở."""
    q = fold(text)
    camau, main = CAMAU_PATTERN.search(q), MAIN_PATTERN.search(q)
    if camau and (main or re.search(r"\b(?:ca hai co so|hai co so|ca hai noi|binh duong va ca mau|ca mau va binh duong)\b", q)):
        return BOTH
    if re.search(r"\b(?:ca hai co so|hai co so)\b", q) or q == "ca hai":
        return BOTH
    if camau:
        return CAMAU
    if main:
        return MAIN
    return None


def first_rector_question(text):
    """Nhận câu hỏi về thứ tự giữ chức, tách khỏi câu hỏi về danh hiệu."""
    q = fold(text)
    return bool(FIRST_RECTOR.search(q) and campus_scope(q) not in {CAMAU, BOTH}
                and not re.search(r"\bdai hoc (?!binh duong\b)|\b(phong ham|danh du|nhan giai|dau tien duoc)\b", q))


FORMS_URL = "https://daotao.bdu.edu.vn/sinh-vien/van-ban-bieu-mau-cap-nhat-nam-2024-40.html"

# "sv24 007" là mã mẫu đơn SV24.007 ("Đơn xin thôi học, nghỉ học tạm thời")
# trên trang biểu mẫu; fold() biến "SV24.007" thành "sv24 007" nên khớp ở đây.
LEAVE = re.compile(r"\b(bao luu|nghi hoc tam thoi|tam nghi hoc|thoi hoc|sv24 007)\b")
FORM = re.compile(r"\b(bieu mau|mau don|don mau|mau|don)\b")
ASK_FORM = "Bạn cần tải mẫu đơn cho thủ tục nào vậy?"
OTHER_FORM = re.compile(r"\b(hoc bong|nhap hoc lai|chuyen nganh|hoan thi|hoan tra|vay von)\b")


def rector_recheck(q, previous):
    """Giữ chủ đề hiệu trưởng đầu tiên khi sinh viên yêu cầu đính chính."""
    if not first_rector_question(previous) or campus_scope(q) in {CAMAU, BOTH}:
        return False
    if re.search(r"\b(?:sang lap|tieu su|que|hien nay|nam nao|dai hoc (?!binh duong))\b", q):
        return False
    return bool(re.fullmatch(r"(?:dung roi|dung vay|xac nhan lai|ban chac khong)", q)
                or re.search(r"\b(?:co ma|ma ta|ma chu|ban tra loi sai|dinh chinh)$", q))


def form_request(q, history):
    """Trả URL cho yêu cầu tải mẫu bảo lưu, hoặc hỏi tên mẫu khi thiếu ngữ cảnh."""
    if re.search(r"\bdai hoc (?!binh duong\b)|\btruong (?:khac|bach khoa|cao dang)\b", q):
        return None
    last = history[-1] if history else {}
    if (campus_scope(q) or last.get("scope") or campus_scope(last.get("query") or last.get("user", ""))) in {CAMAU, BOTH}:
        return None
    pending = last.get("clarification") == ASK_FORM
    download = re.search(r"\b(tai|download|duong dan|link|o dau|xin mau|cho (?:minh|em) mau)\b", q)
    refers_back = re.fullmatch(r"(?:cho (?:minh|em) )?(?:xin )?(?:link|duong dan|tai o dau)(?: voi| a| nhe)?", q)
    if not (pending or (download and FORM.search(q)) or refers_back):
        return None
    if OTHER_FORM.search(q) or re.search(r"\b(nop o dau|cach dien|dieu kien|han nop|giay to gi|khi nao|phi bao nhieu|va |hay )", q):
        return None
    if LEAVE.search(q):
        return FORMS_URL
    if not (FORM.search(q) or refers_back):
        return None
    # Một mẫu có tên riêng phải được tìm theo tên đó.
    if re.search(r"\b(?:mau don|don|bieu mau) (?:xin |dang ky |de nghi )\S", q):
        return None
    previous = fold(last.get("query") or last.get("user", ""))
    if LEAVE.search(previous) or (last.get("user") and last.get("form_link")):
        return FORMS_URL
    return ASK_FORM
