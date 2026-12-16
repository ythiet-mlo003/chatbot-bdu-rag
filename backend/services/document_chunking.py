"""
Tệp: backend/services/document_chunking.py
Phân hệ: Kho tri thức RAG — Chia chunk tài liệu Admin tải lên
Mục đích:
    Trích xuất văn bản + bảng biểu từ tài liệu Admin tải lên (.pdf, .docx,
    .txt, .md, .csv) và cắt thành các đoạn chunk đúng chuẩn của bộ dữ liệu
    v7.5.0 để tích hợp qua lớp snapshot overlay:
    - Trần 1.200 ký tự/chunk, cắt theo ranh giới câu (chuẩn chia chunk v7.3.2),
      không gối đầu (overlap) để tránh trùng lặp nội dung khi trích dẫn.
    - Bảng biểu giữ nguyên cấu trúc dạng [BẢNG] ... [DẠNG TRA CỨU] ... [/BẢNG]
      giống hệt chunk bảng trong dữ liệu gốc để Retriever 7.5.2.1 nhận diện đúng.
    - Mỗi chunk đủ trường chuẩn mà Retriever đọc (`chunk_id`, `file`, `chunk_idx`,
      `title`, `site`, `section`, `year`, `date`, `campus_scope`, `source_url`,
      `quality`, `method`, `chars`, `text`).
    - Không tự gán năm '2026' hay URL mặc định giả khi Admin để trống thông tin.
    - Quét dữ liệu cá nhân (MSSV/CCCD) trước khi nạp theo quy tắc bảo mật của đồ án.
"""
from __future__ import annotations

import io
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Tuple

# Trần ký tự mỗi chunk — khớp chuẩn chia chunk v7.3.2 của bộ dữ liệu gốc.
MAX_CHUNK_CHARS = 1200

Block = Tuple[str, Any]


def _clean_text(text: str) -> str:
    """Chuẩn hóa xuống dòng và khoảng trắng thừa sau khi trích xuất."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_docx_blocks(raw_bytes: bytes) -> List[Block]:
    """Trích xuất đoạn văn và bảng biểu từ .docx, giữ nguyên cấu trúc bảng."""
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        if "word/document.xml" not in zf.namelist():
            raise ValueError("Tệp DOCX không hợp lệ (thiếu word/document.xml).")
        xml_bytes = zf.read("word/document.xml")

    root = ET.fromstring(xml_bytes)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    body = root.find("w:body", ns)
    if body is None:
        return []

    blocks: List[Block] = []
    pending_caption = ""
    for child in body:
        tag = child.tag.split("}")[-1]
        if tag == "p":
            texts = [t.text for t in child.findall(".//w:t", ns) if t.text]
            line = "".join(texts).strip()
            if line:
                blocks.append(("text", line))
                pending_caption = line if len(line) <= 160 else ""
        elif tag == "tbl":
            rows: List[List[str]] = []
            for tr in child.findall("./w:tr", ns):
                cells = []
                for tc in tr.findall("./w:tc", ns):
                    c_texts = [t.text for t in tc.findall(".//w:t", ns) if t.text]
                    cells.append(" ".join("".join(c_texts).split()))
                if any(cells):
                    rows.append(cells)
            if rows:
                blocks.append(("table", {"caption": pending_caption, "rows": rows}))
                pending_caption = ""
    return blocks


def extract_pdf_blocks(raw_bytes: bytes) -> List[Block]:
    """Trích xuất văn bản từ .pdf bằng pypdf (dự phòng PyPDF2)."""
    reader = None
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(raw_bytes))
    except ImportError:
        try:
            from PyPDF2 import PdfReader  # type: ignore
            reader = PdfReader(io.BytesIO(raw_bytes))
        except ImportError:
            raise ValueError("Máy chủ chưa cài thư viện `pypdf` để đọc tệp PDF.")
    pages = [(p.extract_text() or "").strip() for p in reader.pages]
    text = _clean_text("\n\n".join(p for p in pages if p))
    if not text:
        raise ValueError("Tệp PDF không có lớp văn bản (có thể là PDF scan dạng ảnh).")
    return [("text", para) for para in re.split(r"\n{2,}", text) if para.strip()]


def extract_text_blocks(raw_bytes: bytes) -> List[Block]:
    """Trích xuất từ .txt/.md/.csv; dòng chứa '|' liên tiếp được gom thành bảng."""
    text = _clean_text(raw_bytes.decode("utf-8", errors="replace"))
    blocks: List[Block] = []
    table_rows: List[List[str]] = []

    def flush_table() -> None:
        nonlocal table_rows
        if len(table_rows) >= 2:
            blocks.append(("table", {"caption": "", "rows": table_rows}))
        elif table_rows:
            blocks.append(("text", " | ".join(table_rows[0])))
        table_rows = []

    for para in re.split(r"\n{2,}", text):
        for line in para.split("\n"):
            line = line.strip()
            if not line:
                continue
            if line.count("|") >= 1 and not re.fullmatch(r"[|\s:\-]+", line):
                cells = [c.strip() for c in line.strip("|").split("|")]
                if len(cells) >= 2:
                    table_rows.append(cells)
                    continue
            flush_table()
            blocks.append(("text", line))
        flush_table()
    flush_table()
    return blocks


def extract_blocks_from_file(filename: str, raw_bytes: bytes) -> Tuple[str, List[Block]]:
    """Nhận diện phần mở rộng tệp và gọi bộ trích xuất tương ứng."""
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext == "docx":
        return ext, extract_docx_blocks(raw_bytes)
    if ext == "pdf":
        return ext, extract_pdf_blocks(raw_bytes)
    if ext in {"txt", "md", "csv"}:
        return ext, extract_text_blocks(raw_bytes)
    raise ValueError("Chỉ hỗ trợ định dạng tệp: .pdf, .docx, .txt, .md")


def blocks_to_plain_text(blocks: List[Block]) -> str:
    """Ghép các khối thành văn bản thuần (để quét dữ liệu cá nhân, đo độ dài)."""
    parts: List[str] = []
    for kind, payload in blocks:
        if kind == "text":
            parts.append(str(payload))
        else:
            for row in payload["rows"]:
                parts.append(" | ".join(row))
    return "\n".join(parts)


_ID_RE = re.compile(r"(?<!\d)\d{9,10}(?!\d)")
_ID8_RE = re.compile(r"(?<!\d)\d{8}(?!\d)")
_CCCD_RE = re.compile(r"(?<!\d)\d{12}(?!\d)")
_WORD_RE = re.compile(r"\b[^\W\d_]{2,}\b")


def _count_id8_with_name_lines(text: str) -> int:
    """Đếm dòng kiểu danh sách: có mã 8 chữ số và ít nhất 2 từ họ tên viết hoa đầu."""
    count = 0
    for line in (text or "").splitlines():
        if not _ID8_RE.search(line):
            continue
        name_words = [w for w in _WORD_RE.findall(line) if w[0].isupper()]
        if len(name_words) >= 2:
            count += 1
    return count


def scan_personal_data(text: str) -> Dict[str, Any]:
    """Đánh giá nguy cơ tài liệu chứa danh sách dữ liệu cá nhân (MSSV/CCCD)."""
    ids = set(_ID_RE.findall(text or ""))
    cccds = set(_CCCD_RE.findall(text or ""))
    id8_list_lines = _count_id8_with_name_lines(text or "")
    if len(ids) >= 5 or len(cccds) >= 3 or id8_list_lines >= 5:
        return {
            "level": "block",
            "id_count": len(ids),
            "cccd_count": len(cccds),
            "message": (
                f"Tài liệu chứa {len(ids)} mã số 9-10 chữ số, {len(cccds)} số 12 chữ số "
                f"và {id8_list_lines} dòng mã 8 chữ số kèm họ tên — giống danh sách dữ "
                "liệu cá nhân của sinh viên. Theo quy tắc của đồ án, danh sách cá nhân "
                "chỉ để đường link cho sinh viên tự tra cứu, không nạp nội dung vào kho "
                "tri thức. Hãy gỡ phần danh sách rồi tải lại, hoặc chỉ tải thông báo "
                "kèm đường link nguồn."
            ),
        }
    if ids or cccds:
        return {
            "level": "warn",
            "id_count": len(ids),
            "cccd_count": len(cccds),
            "message": (
                f"Tài liệu có {len(ids)} mã số 9-10 chữ số / {len(cccds)} số 12 chữ số "
                "(có thể là số tài khoản hoặc đường dây nóng của trường) — vẫn nạp vào "
                "index nhưng Admin nên kiểm tra lại nội dung."
            ),
        }
    return {"level": "ok", "id_count": 0, "cccd_count": 0, "message": ""}


_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?;。])\s+|\n+")


def _split_long_text(text: str, max_chars: int) -> List[str]:
    """Tách đoạn dài hơn trần theo ranh giới câu."""
    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(text) if s.strip()]
    pieces: List[str] = []
    current = ""
    for sent in sentences:
        while len(sent) > max_chars:
            if current:
                pieces.append(current)
                current = ""
            cut = sent.rfind(" ", 0, max_chars)
            if cut < max_chars // 2:
                cut = max_chars
            pieces.append(sent[:cut].strip())
            sent = sent[cut:].strip()
        if not sent:
            continue
        if len(current) + len(sent) + 1 <= max_chars:
            current = f"{current} {sent}".strip() if current else sent
        else:
            if current:
                pieces.append(current)
            current = sent
    if current.strip():
        pieces.append(current.strip())
    return pieces


def _render_table_chunk(caption: str, header: List[str], rows: List[List[str]]) -> str:
    """Dựng chunk bảng dạng `[BẢNG — tiêu đề]`, Markdown + `[DẠNG TRA CỨU]` + `[/BẢNG]`."""
    width = max(len(header), max((len(r) for r in rows), default=0))
    header = (header + [""] * width)[:width]

    def md_row(cells: List[str]) -> str:
        cells = (cells + [""] * width)[:width]
        return "| " + " | ".join(cells) + " |"

    title = caption.strip() or "Bảng dữ liệu"
    lines = [f"[BẢNG — {title}]", md_row(header), "| " + " | ".join(["---"] * width) + " |"]
    lines.extend(md_row(r) for r in rows)
    lines.append("[DẠNG TRA CỨU]")
    for row in rows:
        cells = (row + [""] * width)[:width]
        pairs = [f"{header[i]} = {cells[i]}" for i in range(1, width) if cells[i]]
        if pairs:
            lines.append(f"- {cells[0]}: " + "; ".join(pairs))
        elif cells[0]:
            lines.append(f"- {cells[0]}")
    lines.append("[/BẢNG]")
    return "\n".join(lines)


def _chunk_table(caption: str, rows: List[List[str]], max_chars: int) -> List[str]:
    """Cắt bảng theo nhóm dòng (lặp lại tiêu đề cột và dòng tra cứu cho từng phần)."""
    if not rows:
        return []
    header, data_rows = rows[0], rows[1:]
    if not data_rows:
        return [_render_table_chunk(caption, header, [])]
    whole = _render_table_chunk(caption, header, data_rows)
    if len(whole) <= max_chars:
        return [whole]
    chunks: List[str] = []
    window: List[List[str]] = []
    for row in data_rows:
        trial = _render_table_chunk(caption, header, window + [row])
        if len(trial) <= max_chars or not window:
            window.append(row)
        else:
            chunks.append(_render_table_chunk(caption, header, window))
            window = [row]
    if window:
        chunks.append(_render_table_chunk(caption, header, window))
    return chunks


def split_blocks_into_chunk_texts(blocks: List[Block], max_chars: int = MAX_CHUNK_CHARS) -> List[str]:
    """Gom đoạn văn thành chunk <= trần; bảng luôn nằm ở chunk riêng."""
    chunk_texts: List[str] = []
    buffer = ""

    def flush() -> None:
        nonlocal buffer
        if buffer.strip():
            chunk_texts.append(buffer.strip())
        buffer = ""

    for kind, payload in blocks:
        if kind == "table":
            flush()
            chunk_texts.extend(_chunk_table(payload.get("caption", ""), payload["rows"], max_chars))
            continue
        para = str(payload).strip()
        if not para:
            continue
        if len(para) > max_chars:
            flush()
            chunk_texts.extend(_split_long_text(para, max_chars))
        elif len(buffer) + len(para) + 2 <= max_chars:
            buffer = f"{buffer}\n\n{para}".strip() if buffer else para
        else:
            flush()
            buffer = para
    flush()
    return chunk_texts


def build_chunk_rows(
    blocks: List[Block],
    *,
    unique_id: str,
    safe_name: str,
    title: str,
    version_tag: str,
    campus_scope: str,
    doc_type: str,
    academic_year: str,
    published_date: str,
    source_url: str,
    internal_source_url: str = "",
) -> List[Dict[str, Any]]:
    """
    Chia chunk và gắn đầy đủ metadata chuẩn Retriever 7.5.2.1 mà không bịa năm/URL mặc định:
      - `year`: lấy từ `academic_year` nếu Admin nhập, ngược lại chỉ lấy từ `published_date[:4]` nếu có, còn lại `""`.
      - `source_url`: ưu tiên URL Admin nhập; nếu để trống dùng `internal_source_url` (endpoint nội bộ có phân quyền) hoặc `""`.
      - `campus_scope`: lưu rõ `co_so_chinh`, `ca_mau`, hoặc `ca_hai` để `Retriever` gán đúng tập cơ sở.
    """
    is_camau = campus_scope == "ca_mau"
    prefix = "camau/admin-upload/" if is_camau else "bdu/admin-upload/"
    site_val = "camau" if is_camau else ("ca_hai" if campus_scope == "ca_hai" else "bdu")
    final_url = (source_url or "").strip() or (internal_source_url or "").strip()
    clean_title = (title or "").strip() or Path(safe_name).stem
    clean_date = (published_date or "").strip() or None
    derived_year = (academic_year or "").strip()
    if not derived_year and clean_date and re.match(r"^(?:19|20)\d{2}\b", clean_date):
        derived_year = clean_date[:4]
    file_path = f"{prefix}{unique_id}_{safe_name}"

    rows: List[Dict[str, Any]] = []
    for idx, text in enumerate(split_blocks_into_chunk_texts(blocks)):
        rows.append(
            {
                "chunk_id": f"upload_{version_tag}_{unique_id}#c{idx}",
                "file": file_path,
                "chunk_idx": idx,
                "title": clean_title,
                "site": site_val,
                "campus_scope": campus_scope,
                "section": "admin-upload",
                "year": derived_year,
                "date": clean_date,
                "published_date": clean_date,
                "doc_type": doc_type,
                "source_url": final_url,
                "quality": "admin-upload",
                "method": "admin-upload",
                "version": version_tag,
                "chars": len(text),
                "text": text,
            }
        )
    return rows
