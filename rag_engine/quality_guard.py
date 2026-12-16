"""
Tệp: rag_engine/quality_guard.py
Phân hệ: Hybrid Retrieval v1.0 (kiểm tra xác định bằng code nhẹ — KHÔNG gọi LLM thứ hai)
Mục đích:
    Cung cấp các kiểm tra quy tắc xác định bằng code:
    - Đối chiếu ngày giờ tiếp nhận (múi giờ Asia/Ho_Chi_Minh; đồng hồ thật ở production,
      chỉ dùng đồng hồ cố định BDU_EVALUATION_AT khi chạy test).
    - Làm sạch hiển thị (`present_answer`): gỡ mã nội bộ [3.6]/[Đoạn 3] và lời chào lặp
      mà vẫn giữ nguyên bảng Markdown, liên kết, GPA 3,5 và số tiền 13.134.000.
    - Kiểm tra phép tính số học/phần trăm, đơn giá tín chỉ đúng bảng, thang điểm GPA 4 vs 10,
      loại học bổng KKHT vs duy trì, ngoại lệ tốt nghiệp và tài liệu lịch sử.
"""
from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, localcontext
import os
import re
import unicodedata
from zoneinfo import ZoneInfo


try:
    VN = ZoneInfo("Asia/Ho_Chi_Minh")
except Exception:
    VN = timezone(timedelta(hours=7))
_MISSING_FIELDS = {
    "amount": "mức tiền cần áp dụng",
    "unit": "đơn vị tính của mức tiền",
    "cohort": "khóa tuyển sinh áp dụng",
    "campus": "cơ sở áp dụng",
    "applicable_document": "văn bản áp dụng cho trường hợp của bạn",
    "policy": "đúng chính sách bạn hỏi",
    "procedure": "thủ tục cụ thể",
    "deadline": "thời gian tiếp nhận phù hợp",
    "evidence": "căn cứ trực tiếp cho nội dung bạn hỏi",
}
MISSING_FIELDS = tuple(_MISSING_FIELDS)
_DATE_RE = re.compile(r"(?<!\d)(\d{1,2})[./-](\d{1,2})[./-]((?:19|20)\d{2})(?!\d)")
_NUMBER = r"(?:\d{1,3}(?:[.,]\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?)"
_PROTECTED_RE = re.compile(
    r"```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\n]+`|!?\[[^\]\n]*\]\([^\n]*?\)|https?://[^\s<>]+"
)


def fold(value):
    text = unicodedata.normalize("NFD", str(value).lower().replace("đ", "d"))
    return " ".join("".join(c for c in text if unicodedata.category(c) != "Mn").split())


def evaluation_at(value=None):
    """A batch can freeze its clock without changing the OS clock or source dates."""
    value = value if value is not None else os.getenv("BDU_EVALUATION_AT", "")
    if not value:
        return datetime.now(VN)
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("BDU_EVALUATION_AT phải là ngày/giờ ISO hợp lệ") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=VN)
    return parsed.astimezone(VN)


def question_time(question, now=None):
    """Use an explicitly requested instant, otherwise the benchmark's VN clock.

    A date without a time retains day precision. Several explicit dates are not
    silently collapsed to one instant: they remain a comparison for the model.
    """
    now = evaluation_at(now)
    q = fold(question)
    date_mentions = list(_DATE_RE.finditer(q))
    target_mentions, document_dates = [], []
    for match in date_mentions:
        before = q[max(0, match.start() - 110):match.start()]
        document_date = re.search(
            r"(?:ban hanh|duoc ban hanh|dang|cong bo|ky)(?:\s+vao)?\s*ngay\s*$|"
            r"(?:thong bao|quyet dinh|van ban|tai lieu|nguon)\s*(?:so\s*[^,;]{1,30})?\s*ngay\s*$",
            before,
        )
        if document_date:
            document_dates.append(match.group(0))
        else:
            target_mentions.append(match)
    dates = list(dict.fromkeys(m.group(0) for m in target_mentions))
    result = {"at": now.isoformat(), "origin": "evaluation", "precision": "minute"}
    if document_dates:
        result["document_dates_ignored_as_reference"] = document_dates
    if len(dates) != 1:
        if len(dates) > 1:
            result["multiple_question_dates"] = True
        return result
    d, m, y = map(int, re.split(r"[./-]", dates[0]))
    clocks = list(re.finditer(r"(?<!\d)([0-2]?\d)\s*(?:gio|h)(?:\s*([0-5]?\d)\s*(?:phut)?)?(?!\d)", q))
    try:
        if len(clocks) == 1:
            hour, minute = int(clocks[0].group(1)), int(clocks[0].group(2) or 0)
            at = datetime(y, m, d, hour, minute, tzinfo=VN)
            precision = "minute"
        else:
            at = datetime(y, m, d, tzinfo=VN)
            precision = "day"
    except ValueError:
        result["invalid_question_date"] = dates[0]
        return result
    result.update({"at": at.isoformat(), "origin": "question", "precision": precision})
    return result


def window_state(start, end, at, daily_hours=None):
    start, end, at = evaluation_at(start), evaluation_at(end), evaluation_at(at)
    if at < start:
        return "not_started"
    if at > end:
        return "ended"
    if daily_hours:
        low, high = daily_hours
        clock = at.hour * 60 + at.minute
        if not low <= clock <= high:
            return "outside_daily_hours"
    return "open"


def source_windows(chunks, time_context):
    """Extract explicit two-ended date ranges, retaining source and precision.

    OCR/table interleaving between 'đến' and the second date is tolerated within a
    short bounded span. Isolated deadlines never become invented opening dates.
    """
    at = evaluation_at(time_context["at"])
    windows, seen = [], set()
    for chunk in chunks:
        raw = str(chunk.get("text", ""))
        text = fold(raw)
        if not any(t in text + " " + fold(chunk.get("title", "")) for t in
                   ("dang ky", "nop don", "nop ho so", "tiep nhan", "nhan ho so")):
            continue
        matches = list(_DATE_RE.finditer(text))
        daily = re.search(
            r"thoi gian mo cong.{0,90}?tu\s*(\d{1,2})\s*gio\s*(\d{1,2})\s*phut\s*den\s*(\d{1,2})\s*gio\s*(\d{1,2})\s*phut",
            text,
        )
        daily_hours = None
        if daily:
            sh, sm, eh, em = map(int, daily.groups())
            if sh <= 23 and eh <= 23 and sm <= 59 and em <= 59 and (sh, sm) <= (eh, em):
                daily_hours = [sh * 60 + sm, eh * 60 + em]
        for first, last in zip(matches, matches[1:]):
            between = text[first.end():last.start()]
            if len(between) > 150 or not re.search(r"\bden(?=\s|\d)", between):
                continue
            if re.search(r"[.;]\s", between):
                continue
            end_clock = re.search(r"\bden\s*(\d{1,2})\s*(?:gio|h)\s*(?:(\d{1,2})\s*phut)?", between)
            before_start = text[max(0, first.start() - 100):first.start()]
            start_clock = re.search(
                r"\btu\s*(\d{1,2})\s*(?:gio|h)\s*(?:(\d{1,2})\s*phut)?\s*(?:ngay)?\s*$",
                before_start,
            )
            try:
                d1, m1, y1 = map(int, first.groups())
                d2, m2, y2 = map(int, last.groups())
                start = datetime(y1, m1, d1, tzinfo=VN)
                end = datetime(y2, m2, d2, 23, 59, 59, tzinfo=VN)
                if start_clock:
                    start = start.replace(hour=int(start_clock.group(1)), minute=int(start_clock.group(2) or 0))
                if end_clock:
                    end = end.replace(hour=int(end_clock.group(1)), minute=int(end_clock.group(2) or 0), second=0)
                nearby = text[max(0, first.start() - 180):last.end() + 60]
                kind = "petition" if any(t in nearby for t in ("nop don", "thoi gian nop don", "dang ky/huy")) else "registration"
                use_daily = daily_hours if kind == "registration" else None
                if use_daily:
                    if not start_clock:
                        start = start.replace(hour=use_daily[0] // 60, minute=use_daily[0] % 60)
                    if not end_clock:
                        end = end.replace(hour=use_daily[1] // 60, minute=use_daily[1] % 60, second=0)
                if end < start:
                    continue
            except ValueError:
                continue
            key = (chunk.get("source_url"), kind, start.isoformat(), end.isoformat())
            if key in seen:
                continue
            seen.add(key)
            state = window_state(start, end, at, use_daily)
            if time_context.get("precision") == "day":
                if at.date() < start.date():
                    state = "not_started"
                elif at.date() > end.date():
                    state = "ended"
                else:
                    state = "within_dates_check_hours"
            windows.append({
                "source": chunk.get("n"), "chunk_id": chunk.get("chunk_id"),
                "kind": kind, "start": start.isoformat(), "end": end.isoformat(),
                "state": state, "end_time_explicit": bool(end_clock or use_daily),
                "start_time_explicit": bool(start_clock or use_daily),
                "daily_hours": use_daily, "date_text": [first.group(0), last.group(0)],
            })
    return windows


def risk_reasons(question):
    q = fold(question)
    groups = {
        "money_and_units": ("hoc phi", "le phi", "bhyt", "bao hiem", "tin chi", "tinh tong", "chi phi"),
        "policy_scope": ("hoc bong", "tot nghiep", "no mon", "no hoc phan", "quy che", "bao luu", "thoi hoc", "tam dung"),
        "dates": ("dang ky", "han nop", "nop don", "hom nay", "hien nay", "hien tai", "con kip", "thoi han"),
        "comparison": ("so sanh", "doi chieu", "chenh lech", "khac nhau", "so voi", "phan biet"),
        "admissions": ("tuyen sinh", "xet tuyen", "hoc ba"),
        "procedure": ("bang diem", "thu tuc", "ho so"),
        "absolute_claim": ("dau tien", "duy nhat", "tat ca", "toan bo", "sang lap"),
    }
    return [name for name, terms in groups.items() if any(term in q for term in terms)]


def quality_context(question, chunks, now=None):
    time_context = question_time(question, now)
    return {"time_context": time_context, "windows": source_windows(chunks, time_context),
            "risk_reasons": risk_reasons(question)}


def quality_notes(context):
    labels = {"not_started": "chưa bắt đầu", "ended": "đã kết thúc", "open": "trong khoảng tiếp nhận",
              "outside_daily_hours": "ngoài giờ mở cổng trong ngày",
              "within_dates_check_hours": "nằm trong khoảng ngày; phải giữ giờ mở/hạn cuối nếu có"}
    tc = context["time_context"]
    is_frozen = bool(os.getenv("BDU_EVALUATION_AT", "").strip())
    origin_label = "thời điểm người hỏi nêu" if tc["origin"] == "question" else ("đồng hồ kiểm thử" if is_frozen else "thời gian hiện tại Asia/Ho_Chi_Minh")
    lines = [f"Mốc đối chiếu thời gian: {tc['at']} ({origin_label}; độ chính xác {tc['precision']})."]
    for window in context["windows"][:8]:
        lines.append(f"Đoạn {window['source']}: khoảng {window['start']} → {window['end']}: {labels[window['state']]}. "
                     "Đây là phép đối chiếu ngày từ nguồn, cần giữ đúng loại đợt/thủ tục.")
    return lines


def _plain_parts(text):
    """Transform prose only; preserve code, real Markdown links and raw URLs."""
    last = 0
    for match in _PROTECTED_RE.finditer(text):
        yield False, text[last:match.start()]
        yield True, match.group(0)
        last = match.end()
    yield False, text[last:]


def _unprotected(text):
    return " ".join(part for protected, part in _plain_parts(str(text)) if not protected)


def user_greeted(question):
    return bool(re.match(r"^(?:xin chao|chao(?: ban|bot)?|hello|hi)\b", fold(question)))


def present_answer(answer, question, evidence_map, evidence_ids=()):
    """Remove known internal markers without changing factual prose/Markdown."""
    raw = str(answer or "").strip()
    changes = []
    known = set(map(str, evidence_map or {}))
    cited = set(map(str, evidence_ids or []))
    known_sources = {str(item.get("source")) for item in (evidence_map or {}).values()}

    def clean(prose):
        def marker(match):
            body = match.group(1).strip()
            ids = re.split(r"\s*[,;]\s*", body)
            if ids and all(item in known for item in ids):
                changes.append({"code": "internal_line_marker_removed", "ids": ids,
                                "not_in_evidence_ids": [item for item in ids if item not in cited]})
                return ""
            source_match = re.fullmatch(r"(?:đoạn|doan|nguồn|nguon)\s*(\d+)", body, re.I)
            if source_match and source_match.group(1) in known_sources:
                changes.append({"code": "internal_source_marker_removed", "source": source_match.group(1)})
                return ""
            return match.group(0)
        result = re.sub(r"\[([^\]\n]{1,60})\](?!\s*[(:])", marker, prose)
        for line_id in sorted(known, key=len, reverse=True):
            pattern = r"\b(?:theo\s+)?(?:mã\s+)?dòng\s+" + re.escape(line_id) + r"(?!(?:\.\d|\d))"
            result, count = re.subn(pattern, "nguồn được dẫn bên dưới", result, flags=re.I)
            if count:
                changes.append({"code": "internal_line_reference_reworded", "id": line_id})
        # Remove spaces left by removed citations, preserving all newlines/table rows.
        result = re.sub(r"[ \t]+([,.;:!?])", r"\1", result)
        result = re.sub(r"(?<=\S)[ \t]{2,}(?=\S)", " ", result)
        return result

    answer = "".join(part if protected else clean(part) for protected, part in _plain_parts(raw))
    if not user_greeted(question):
        intro = r"(?:Xin chào(?: bạn)?|Chào bạn)"
        answer, count = re.subn(
            r"^\s*(?:\*\*" + intro + r"\s*[!.,:]+\*\*|\*\*" + intro + r"\*\*\s*[!.,:]+|" + intro + r"\s*[!.,:]+)\s*",
            "", answer, count=1, flags=re.I,
        )
        if count:
            changes.append({"code": "unrequested_greeting_removed"})
    answer = re.sub(r"\n[ \t]+\n", "\n\n", answer).strip()
    answer = re.sub(r"\n{4,}", "\n\n\n", answer)
    return answer, changes


def safe_refusal(reply):
    """Publish a bounded reason, never arbitrary source-free factual statements."""
    fields = reply.get("missing_fields", [])
    if not isinstance(fields, list) or any(field not in _MISSING_FIELDS for field in fields):
        fields = []
    labels = [_MISSING_FIELDS[field] for field in dict.fromkeys(fields)][:2]
    if labels:
        return "Mình chưa xác nhận được " + " và ".join(labels) + " từ các đoạn tài liệu được tìm thấy. Bạn gửi thêm tên thông báo hoặc văn bản liên quan để mình đối chiếu cụ thể nhé."
    return "Mình chưa có căn cứ trực tiếp trong các đoạn tài liệu được tìm thấy để trả lời chắc chắn câu này. Bạn gửi thêm tên thông báo hoặc văn bản liên quan để mình đối chiếu nhé."


def decimal_number(token):
    token = token.strip().replace(" ", "")
    # Vietnamese money grouping, while 2,00 / 3.5 remain decimal scores.
    if re.fullmatch(r"[1-9]\d{0,2}(?:[.,]\d{3})+", token):
        token = token.replace(".", "").replace(",", "")
    elif "," in token and "." in token:
        if token.rfind(",") > token.rfind("."):
            token = token.replace(".", "").replace(",", ".")
        else:
            token = token.replace(",", "")
    else:
        token = token.replace(",", ".")
    return Decimal(token)


def money_values(text):
    values = set()
    raw = _unprotected(str(text))
    for match in re.finditer(r"(?<![\d.,])\d{1,3}(?:[.,]\d{3})+(?![\d.,])", raw):
        try:
            value = decimal_number(match.group(0))
            if value >= 1000:
                values.add(value)
        except InvalidOperation:
            pass
    for match in re.finditer(r"(" + _NUMBER + r")\s*(triệu|nghìn|ngàn|tỷ)\b", raw, re.I):
        scales = {"triệu": 1_000_000, "nghìn": 1000, "ngàn": 1000, "tỷ": 1_000_000_000}
        try:
            values.add(decimal_number(match.group(1)) * scales[match.group(2).lower()])
        except InvalidOperation:
            pass
    for match in re.finditer(r"(?<!\d)(\d{4,12})\s*(?:đồng|đ|vnđ|vnd)\b", raw, re.I):
        values.add(Decimal(match.group(1)))
    return values


def _arithmetic_tree(expression):
    """Normalize local number notation before parsing a bounded expression."""
    if len(expression) > 250:
        raise ValueError("expression too long")
    expression = expression.strip().replace("×", "*").replace("÷", "/").replace("−", "-")
    expression = re.sub(r"(?<=\d)\s*[xX]\s*(?=\d)", "*", expression)
    expression = re.sub(_NUMBER, lambda m: str(decimal_number(m.group(0))), expression)
    expression = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", expression)
    if not re.fullmatch(r"[\d.()+*/\-\s]+", expression):
        raise ValueError("not a simple numeric expression")
    tree = ast.parse(expression, mode="eval")
    nodes = list(ast.walk(tree))
    if len(nodes) > 75:
        raise ValueError("too many operations")
    return tree


def _eval_arithmetic(expression):
    """Decimal arithmetic on a tiny AST whitelist; no eval, names or powers."""
    tree = _arithmetic_tree(expression)

    def visit(node):
        if isinstance(node, ast.Expression):
            return visit(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in {int, float}:
            return Decimal(str(node.value))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            value = visit(node.operand)
            return -value if isinstance(node.op, ast.USub) else value
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            left, right = visit(node.left), visit(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if right == 0:
                raise ValueError("division by zero")
            return left / right
        raise ValueError("unsupported expression")

    with localcontext() as context:
        context.prec = 24
        result = visit(tree)
        if not result.is_finite() or abs(result) > Decimal("1e16"):
            raise ValueError("result out of range")
        return result


def arithmetic_checks(answer):
    plain = _unprotected(answer).replace("**", "")
    plain = re.sub(r"\b(?:tín chỉ|đồng|VNĐ|VND)\b", "", plain, flags=re.I)
    checks = []
    pattern = re.compile(r"(?P<lhs>[\d.,%()+*/×xX÷−\-\s]{3,200})\s*=\s*(?P<rhs>-?" + _NUMBER + r"\s*%?)")
    for match in pattern.finditer(plain):
        lhs, rhs = match.group("lhs").strip(), match.group("rhs").strip()
        if not re.search(r"[+*/×xX÷−\-]", lhs):
            continue
        try:
            expected = _eval_arithmetic(lhs)
            # In the conventional '(new-old)/old × 100 = 10%' notation, the
            # left side already represents percentage points. Without ×100,
            # '0.1 = 10%' is a fraction equality. Distinguish these two units.
            lhs_tree = _arithmetic_tree(lhs)
            percentage_points = bool(rhs.endswith("%") and any(
                isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult)
                and any(isinstance(side, ast.Constant) and type(side.value) in {int, float}
                        and side.value == 100 for side in (node.left, node.right))
                for node in ast.walk(lhs_tree)
            ))
            actual = decimal_number(rhs[:-1].strip()) if percentage_points else _eval_arithmetic(rhs)
        except (ValueError, SyntaxError, InvalidOperation, ZeroDivisionError):
            continue
        # Permit customary rounding, while money is still checked to half a đồng.
        decimals = re.search(r"[.,](\d{1,2})\s*(%)?$", rhs)
        tolerance = Decimal("0.5") / (10 ** len(decimals.group(1))) if decimals else Decimal("0.5")
        if rhs.endswith("%") and not percentage_points:
            tolerance /= 100
        checks.append({"expression": lhs + " = " + rhs, "expected": str(expected),
                       "actual": str(actual), "valid": abs(expected - actual) <= tolerance,
                       "unit": "percentage_points" if percentage_points else "fraction" if rhs.endswith("%") else "number",
                       "inputs": [str(decimal_number(m.group(0))) for m in re.finditer(_NUMBER, lhs)]})
    return checks


def _affirmative_clause(clause):
    q = fold(clause)
    return not bool(re.search(r"\b(khong|chua|tranh|khong phai|khong the|khong nen|chua du)\b", q))


def _clauses(text):
    return re.split(r"\n+|(?<=[!?;])\s+|(?<=\.)\s+(?=[A-ZÀ-Ỹ])", text)


def inspect_reply(question, reply, chunks, evidence_map, context=None):
    """Return transparent guard findings, not an accuracy score.

    'error' findings are narrow contradictions/unsupported format facts and block
    publication until a bounded repair. 'warning' findings go to the reviewer/log.
    """
    answer = str(reply.get("answer", ""))
    context = context or quality_context(question, chunks)
    q, a = fold(question), fold(answer)
    issues = []

    def flag(code, detail, severity="error"):
        if not any(item["code"] == code and item["detail"] == detail for item in issues):
            issues.append({"code": code, "severity": severity, "detail": detail})

    if reply.get("status") == "refuse":
        return {"issues": issues, "arithmetic": [], **context}

    # Unknown line-looking markers cannot be silently removed as if they were citations.
    for marker in re.findall(r"\[((?:\d+\.\d+)(?:\s*[,;]\s*\d+\.\d+)*)\]", _unprotected(answer)):
        for identifier in re.split(r"\s*[,;]\s*", marker):
            if identifier not in evidence_map:
                flag("unknown_inline_evidence", f"Mã dòng {identifier} không có trong tài liệu đã gửi.")
    allowed_sources = {str(item.get("source")) for item in evidence_map.values()}
    for identifier in re.findall(r"\[(?:đoạn|doan|nguồn|nguon)\s*(\d+)\]", _unprotected(answer), re.I):
        if identifier not in allowed_sources:
            flag("unknown_inline_source", f"Mã đoạn {identifier} không có trong tài liệu đã gửi.")

    checks = arithmetic_checks(answer)
    for check in checks:
        if not check["valid"]:
            flag("arithmetic_mismatch", f"Phép tính {check['expression']} không khớp; kết quả tính lại là {check['expected']}.")

    cited_quotes = "\n".join(str(item.get("quote", "")) for item in reply.get("evidence", []))
    all_source = "\n".join(str(c.get("text", "")) for c in chunks)
    norm_source = fold(all_source)
    cited_money, source_money = money_values(cited_quotes), money_values(all_source)
    derived = {Decimal(check["actual"]) for check in checks if check["valid"]}
    # This is a coverage warning, not an automatic numerical truth test. A total may
    # be expressed in prose; the source-grounded reviewer checks its derivation.
    for value in sorted(money_values(answer) - cited_money - derived):
        if value in source_money:
            flag("amount_line_not_cited", f"Số tiền {value} có trong context nhưng chưa nằm trong dòng được chọn ở evidence_ids.", "warning")
        else:
            flag("amount_needs_derivation", f"Số tiền {value} không thấy nguyên văn trong context hoặc phép tính đã kiểm tra; cần xác minh cách suy ra.", "warning")

    # Explicitly scoped per-credit tables: multiplication must use the selected
    # cohort/major's unit prices, even if another table happens to have other prices.
    scoped = [c for c in chunks if c.get("source_context", {}).get("kind") == "scoped_credit_fee_table"]
    requested_years = set(re.findall(r"\bkhoa(?: tuyen sinh)?(?: nam)?\s*((?:19|20)\d{2})\b", q))
    # Reuse the retriever's canonical aliases instead of maintaining a second,
    # subtly different list of majors. Import only at call time (avoids cycles).
    from .retriever import MAJOR_PATTERNS
    requested_majors = {major for major, terms in MAJOR_PATTERNS.items()
                        if any(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", q) for term in terms)}
    if "hoc phi" in q and requested_majors:
        from .comparison_rules import fee_table_rows
        major_terms = [term for major in requested_majors for term in MAJOR_PATTERNS[major]]
        stated_period = any(term in a for term in ("hoc ky", "hk1", "hk 1", "tin chi", "toan khoa"))
        if stated_period:
            for chunk in chunks:
                text_scope = fold(chunk.get("text", ""))
                if any(term in text_scope for term in ("hoc ky", "hk1", "hk 1", "dong/tin chi", "dong / tin chi")):
                    continue
                for record in fee_table_rows(chunk, major_terms, "ca_mau" if "ca mau" in q else "co_so_chinh"):
                    if record.get("fields") and fold(record["fields"][0][0]) == "hoc phi":
                        flag("tuition_period_unstated", f"Đoạn {chunk.get('n')} chỉ có cột 'Học phí', chưa xác nhận kỳ thu/đơn vị. Không tự gán học kỳ 1/tín chỉ/toàn khóa cho mức đó.", "warning")
    applicable = [c for c in scoped
                  if (not requested_years or requested_years.intersection(map(str, c["source_context"].get("intake_years", []))))
                  and (not requested_majors or requested_majors.intersection(c["source_context"].get("majors", [])))]
    scopes = {(tuple(c["source_context"].get("intake_years", [])), tuple(c["source_context"].get("majors", []))) for c in applicable}
    if applicable and len(scopes) == 1 and "tin chi" in q and any(t in q for t in ("tinh", "bao nhieu", "tong")):
        rates = set().union(*(money_values(c.get("text", "")) for c in applicable))
        for clause in _clauses(answer):
            if not _affirmative_clause(clause):
                continue
            for match in re.finditer(r"(" + _NUMBER + r")\s*(?:tín chỉ\s*)?[×xX*]\s*(" + _NUMBER + r")", clause):
                left, right = decimal_number(match.group(1)), decimal_number(match.group(2))
                price = right if left <= 200 and right >= 1000 else left if right <= 200 and left >= 1000 else None
                if price is not None and price not in rates:
                    flag("credit_rate_wrong_scope", f"Đơn giá {price} trong phép nhân không thuộc bảng đúng ngành/khóa đã chọn.")

    # GPA is a different quantity from a single-course/defence-education grade.
    gpa_four = bool(re.search(r"(?:trung binh.{0,45}(?:tich luy|toan khoa)|gpa).{0,100}thang(?: diem)?\s*4", norm_source))
    grade_conversion = "a tuong ung voi 4" in norm_source and "f tuong ung voi 0" in norm_source
    if gpa_four or grade_conversion:
        for clause in _clauses(answer):
            norm = fold(clause)
            if not _affirmative_clause(clause):
                continue
            for subject in re.finditer(r"\bgpa\b|trung binh(?: chung)?(?:\s+cua)?\s+(?:tich luy|toan khoa)", norm):
                tail = norm[subject.end():subject.end() + 150]
                scale = re.search(r"(?:/\s*|thang(?: diem)?\s*)(4|10)\b", tail)
                if not scale or scale.group(1) != "10":
                    continue
                before_scale = tail[:scale.start()]
                changed_subject = re.search(
                    r",\s+(?:con|rieng|trong khi|diem|doi voi)|\b(?:diem gdqp|diem gdtc|diem hoc phan|diem giao duc|diem khoa luan)\b",
                    before_scale,
                )
                if not changed_subject:
                    flag("gpa_scale_mismatch", "Điểm trung bình tích lũy/toàn khóa được nguồn xác định theo thang 4; không gắn thang 10 của điểm học phần sang GPA.")

    # A maintenance scholarship notice is not a full KKHT-award regulation.
    if "hoc bong khuyen khich hoc tap" in q and not any(t in q for t in ("so sanh", "phan biet")):
        cited = [c for c in chunks if c.get("n") in reply.get("sources", [])]
        only_maintenance = cited and all("duy tri hoc bong" in fold(c.get("title", "")) for c in cited)
        if only_maintenance and reply.get("status") == "answer" and not any(t in a for t in ("chua xac nhan", "chua du", "khong phai", "khong dong nhat")):
            flag("scholarship_type_conflation", "Nguồn được chọn là duy trì học bổng tuyển sinh; chưa đủ để khẳng định đó là tiêu chí chung của học bổng khuyến khích học tập.")

    # Narrow graduation exceptions cannot be expanded to all failed courses.
    exception = re.search(r"chua hoan thanh nhung hoc phan giao duc quoc phong.{0,240}trong thoi han\s*(\d+)\s*nam", norm_source)
    if exception:
        years = str(int(exception.group(1)))
        words = {"1": "mot", "2": "hai", "3": "ba", "4": "bon", "5": "nam"}
        duration = r"(?:0?" + years + "|" + words.get(years, years) + r")\s*nam"
        for clause in _clauses(answer):
            norm = fold(clause)
            if re.search(duration, norm) and re.search(r"(?:hoc lai|tra no|hoan thanh)\s*(?:cac|nhung|moi|tat ca)?\s*(?:mon|hoc phan)(?:\s+con)?\s*no", norm) and _affirmative_clause(clause):
                flag("graduation_exception_broadened", "Ngoại lệ hoàn thiện điều kiện sau thời gian học tối đa trong nguồn chỉ liệt kê GDQP/GDTC/ngoại ngữ/CNTT; không mở rộng thành thời hạn học lại mọi môn nợ.")

    cited = [c for c in chunks if c.get("n") in reply.get("sources", [])]
    historical = cited and all(any(t in fold(c.get("title", "") + " " + c.get("file", "")) for t in
                                  ("gioi thieu sach", "gioi-thieu-sach", "xay dung nen giao duc mo", "xay-dung-nen-giao-duc-mo")) for c in cited)
    current_student = any(t in q for t in ("tot nghiep", "sap ra truong", "no mon", "chung chi", "bang tieng anh", "hien nay"))
    if historical and current_student and reply.get("status") == "answer" and not any(t in q for t in ("lich su", "cuon sach", "trong sach")):
        flag("historical_source_as_current_policy", "Các căn cứ đang chọn là tài liệu lịch sử/sách, chưa chứng minh quy định áp dụng hiện tại cho sinh viên BDU.")

    # Check a claim that 'today is open' only when the selected windows all show
    # otherwise. Do not confuse a future petition with a past portal round.
    windows = context["windows"]
    if windows and not context["time_context"].get("multiple_question_dates"):
        states = {w["state"] for w in windows}
        if not states.intersection({"open", "within_dates_check_hours"}):
            for clause in _clauses(answer):
                norm = fold(clause)
                present_open = re.search(r"(?:hom nay|hien nay|hien tai|luc nay).{0,55}(?:van|dang|con co the|co the|duoc).{0,45}(?:dang ky|nop don|nop ho so|mo)", norm)
                short_yes = re.match(r"\s*(?:co,|co\.|van co the|ban van co the|van con kip)", norm)
                if (present_open or short_yes) and _affirmative_clause(clause):
                    flag("window_not_open_at_reference_time", "Các khoảng ngày/giờ được tìm thấy chưa mở hoặc đã đóng tại mốc được hỏi; không khẳng định đang tiếp nhận chỉ từ ngày hạn cuối.")

    # A class code alone never proves a study mode; repair the sentence rather
    # than deleting arbitrary pieces of Markdown after generation.
    codes = re.findall(r"\b\d{6,}[A-Z]{2,}\d{2,}\b", answer, re.I)
    for code in dict.fromkeys(codes):
        same_code_lines = [line for c in chunks for line in c.get("text", "").splitlines() if code.lower() in line.lower()]
        modes = ("chinh quy", "vua lam vua hoc", "vlvh", "lien thong", "dao tao tu xa", "lop dac thu")
        mode_supported = any(any(mode in fold(line) for mode in modes) for line in same_code_lines)
        if not mode_supported:
            for clause in _clauses(answer):
                norm = fold(clause)
                if code.lower() in clause.lower() and re.search(r"(?:co the la|co kha nang la|nhieu kha nang la|co le la)", norm) and any(mode in norm for mode in modes) and _affirmative_clause(clause):
                    flag("class_mode_speculation", f"Nguồn không ghi hình thức đào tạo cùng mã lớp {code}; bỏ suy đoán về chính quy/VLVH/liên thông.")
    return {"issues": issues, "arithmetic": checks, **context}


def blocking_issues(checks):
    return [issue for issue in checks.get("issues", []) if issue.get("severity") == "error"]
