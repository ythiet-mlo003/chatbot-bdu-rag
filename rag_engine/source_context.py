"""
Tệp: rag_engine/source_context.py
Phân hệ: Hybrid Retrieval v1.0 (kế thừa có chọn lọc từ v2.0)
Mục đích:
    Xây dựng chỉ mục ngữ cảnh bảo toàn nguồn (`SourceContextIndex`) ngay trên tập `rows`
    đang nạp của snapshot: tách bảng học phí tín chỉ theo đúng khóa/ngành/kỳ, ghép
    điều khoản quy chế liên tục qua ranh giới chunk, phân biệt vai trò tài liệu
    (quy chế hiện hành vs sách lịch sử) và giữ nguyên provenance đến từng `chunk_id`.
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo


try:
    _VN_TZ = _VN_TZ
except Exception:
    _VN_TZ = timezone(timedelta(hours=7))
import os


def norm(value):
    value = unicodedata.normalize("NFD", str(value).lower().replace("đ", "d"))
    return " ".join("".join(c for c in value if unicodedata.category(c) != "Mn").split())


def evaluation_today():
    """One frozen benchmark clock, also usable outside the benchmark."""
    raw = os.getenv("BDU_EVALUATION_AT", "").strip()
    if raw:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=_VN_TZ)
        return parsed.astimezone(_VN_TZ).date()
    return datetime.now(_VN_TZ).date()


def query_time_facets(question):
    q = norm(question)
    academic = []
    for match in re.finditer(r"(?:nam\s+hoc\s+)?((?:19|20)\d{2})\s*[-–—/]\s*((?:19|20)\d{2})", q):
        before = q[max(0, match.start() - 40):match.start()]
        if "nam hoc" in match.group() or re.search(r"hoc\s+k[yi]\s*\d+\s*$", before):
            academic.append([match[1], match[2]])
    intake = []
    for match in re.finditer(r"\bkhoa\s*(?:tuyen sinh\s*)?(?:nam\s*)?((?:19|20)\d{2})\b", q):
        intake.append(match[1])
    for match in re.finditer(r"\b(?:nhap hoc|trung tuyen)(?:\s+[a-z]+){0,4}\s+nam\s+((?:19|20)\d{2})\b", q):
        intake.append(match[1])
    # "Tân sinh viên ... năm 2026" is an intake, unlike "năm học 2026–2027".
    if not intake and re.search(r"\btan sinh vien\b", q) and not academic:
        intake = re.findall(r"\bnam\s+((?:19|20)\d{2})\b", q)
    semester = re.search(r"\b(?:hoc\s*k[yi]|hk)\s*([123])\b", q)
    cohorts = ["K" + n.zfill(2) for n in re.findall(r"\b(?:khoa\s*|k\s*)(\d{1,2})\b", q)]
    return {
        "intake_years": list(dict.fromkeys(intake)),
        "academic_years": list(dict.fromkeys(tuple(x) for x in academic)),
        "semester": semester[1] if semester else None,
        "cohorts": list(dict.fromkeys(cohorts)),
    }


def _fragment(rows, ci, start=0, end=None, role="body"):
    text = rows[ci].get("text", "")
    end = len(text) if end is None else end
    return {"chunk_id": rows[ci]["chunk_id"], "text": text[start:end],
            "start": start, "end": end, "role": role, "row_index": ci}


def _coalesce(fragments):
    """Join adjacent source slices, never reconstruct words or remove cells."""
    out = []
    for fragment in fragments:
        if not fragment["text"].strip():
            continue
        if out and all(out[-1].get(k) == fragment.get(k) for k in ("chunk_id", "role")) and out[-1]["end"] == fragment["start"]:
            out[-1]["end"] = fragment["end"]
            out[-1]["text"] += fragment["text"]
        elif not any(x["chunk_id"] == fragment["chunk_id"] and x["start"] == fragment["start"] and x["end"] == fragment["end"] for x in out):
            out.append(dict(fragment))
    return out


class SourceContextIndex:
    """Derived index only; its construction does not change corpus/vector rows."""

    def __init__(self, rows, major_patterns):
        self.rows = rows
        self.major_patterns = major_patterns
        self.files = defaultdict(list)
        for ci, row in enumerate(rows):
            self.files[str(row.get("file") or "")].append(ci)
        for cis in self.files.values():
            cis.sort(key=lambda i: int(rows[i].get("chunk_idx", 0)))
        self.documents = {}
        self.credit_tables = []
        self.credit_files = set()
        for file, cis in self.files.items():
            self.documents[file] = self._document_info(cis)
            title = norm(rows[cis[0]].get("title", ""))
            if "hoc phi" in title:
                self._index_credit_tables(file, cis)

    def _document_info(self, cis):
        first = self.rows[cis[0]]
        title = norm(first.get("title", ""))
        header_rows = [ci for ci in cis if int(self.rows[ci].get("chunk_idx", 0)) <= 3]
        header_text = "\n".join(self.rows[ci].get("text", "") for ci in header_rows)
        header_norm = norm(header_text)
        role = "publication"
        if "gioi thieu sach" in title or "xay-dung-nen-giao-duc-mo" in first.get("file", ""):
            role = "historical_reference"
        elif "so tay sinh vien" in title:
            role = "student_handbook"
        elif ("quy che" in title or "qui che" in title) and "dao tao" in title:
            role = "ministry_regulation" if "thong tu" in title else "institution_training_regulation"
        elif "thong bao" in title:
            role = "institution_notice"
        publication_year = str(first.get("year") or "")
        issued_year = None
        first_text = first.get("text", "")
        # Only the document's own first header, not dates of cited laws later.
        header_match = re.search(r"(?:Số:|Ban hành kèm theo Quyết định)[\s\S]{0,300}?ngày\s+\d{1,2}\s+tháng\s+\d{1,2}\s+năm\s+((?:19|20)\d{2})", first_text, re.I)
        if header_match:
            issued_year = header_match[1]
        start_match = re.search(r"khoa tuyen sinh (?:sau ngay [\d/.-]+.*?|nam )((?:19|20)\d{2}) (?:va cac khoa tuyen sinh sau|tro ve sau|tro di)", title)
        start_year = start_match[1] if start_match else None
        if not start_year:
            start_match = re.search(r"ap dung doi voi khoa tuyen sinh nam ((?:19|20)\d{2}) va cac khoa tuyen sinh sau", header_norm)
            start_year = start_match[1] if start_match else None
        # The date in a heading such as "khóa ... sau ngày 03/5/2021" is an
        # applicability marker, not a publication/issuance date.
        if not start_year:
            start_match = re.search(r"khoa tuyen sinh sau ngay \d{1,2}[/-]\d{1,2}[/-]((?:19|20)\d{2})", title)
            start_year = start_match[1] if start_match else None
        academic = query_time_facets(first.get("title", "") + " " + header_text[:800])
        return {"documentary_role": role, "publication_year": publication_year,
                "issued_year": issued_year, "intake_start_year": start_year,
                "academic_years": [list(x) for x in academic["academic_years"]],
                "semester": academic["semester"], "header_indices": header_rows,
                "first_index": cis[0]}

    def document_context(self, ci):
        info = self.documents[self.rows[ci].get("file", "")]
        return {"kind": "document_excerpt", **{k: v for k, v in info.items() if k not in {"header_indices", "first_index"}}}

    def _major_names(self, heading):
        text = norm(heading)
        return [major for major, aliases in self.major_patterns.items()
                if any(re.search(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", text) for alias in aliases)]

    def _index_credit_tables(self, file, cis):
        active_cohort = []
        active_major = []
        current = None
        previous_idx = None
        scope_header_index = cis[0]

        def finish():
            nonlocal current
            if current is None:
                return
            body = _coalesce(current.pop("body"))
            normalized = norm("\n".join(x["text"] for x in body))
            # A heading without any rate is not a table, and a table without
            # a named major is unsafe for a specific-major query.
            if body and current["majors"] and re.search(r"\d{1,3}(?:[.,]\d{3})+", normalized):
                current["table_fragments"] = body
                self.credit_tables.append(current)
                self.credit_files.add(file)
            current = None

        for ci in cis:
            row = self.rows[ci]
            idx = int(row.get("chunk_idx", 0))
            if previous_idx is not None and idx != previous_idx + 1:
                finish()
                active_cohort = []
                active_major = []
            previous_idx = idx
            text = row.get("text", "")
            lines = list(re.finditer(r"[^\n]*(?:\n|$)", text))
            line_number = 0
            while line_number < len(lines):
                match = lines[line_number]
                raw = match.group()
                normalized = norm(raw)
                if not normalized:
                    if current is not None and raw:
                        current["body"].append(_fragment(self.rows, ci, match.start(), match.end(), "table"))
                    line_number += 1
                    continue
                if normalized == "thong bao":
                    finish()
                    active_cohort = []
                    active_major = []
                    scope_header_index = ci
                cohort_heading = bool(re.match(r"^(?:\d+(?:\.\d+)*\.?\s*)?khoa tuyen sinh (?:nam )?(?:19|20)\d{2}", normalized))
                major_heading = bool(re.match(r"^(?:[•\-*]\s*)?(?:nganh|cac nganh)\s+", normalized))
                new_section = bool(re.match(r"^\d+(?:\.\d+)+\.?\s+\D", normalized))
                if cohort_heading or major_heading or new_section:
                    finish()
                if cohort_heading:
                    active_cohort = [_fragment(self.rows, ci, match.start(), match.end(), "cohort_heading")]
                    active_major = []
                elif major_heading:
                    start, end = match.start(), match.end()
                    # A multi-line group heading ends at its colon; never carry
                    # table values back into that heading.
                    for _ in range(3):
                        if ":" in text[start:end] or line_number + 1 >= len(lines):
                            break
                        next_match = lines[line_number + 1]
                        if re.match(r"^(?:stt|muc\s+\d|\d+\s+muc)", norm(next_match.group())):
                            break
                        end = next_match.end()
                        line_number += 1
                    active_major = [_fragment(self.rows, ci, start, end, "major_heading")]
                elif new_section:
                    active_cohort = []
                    active_major = []
                elif re.search(r"\bstt\b.*(?:muc hoc phi|hoc phi).*?(?:dong\s*/\s*tin chi|tin chi)", normalized):
                    finish()
                    cohort_text = "\n".join(f["text"] for f in active_cohort)
                    major_text = "\n".join(f["text"] for f in active_major)
                    current = {
                        "file": file, "primary_index": ci, "body": [],
                        "scope_header_index": scope_header_index,
                        "headings": [dict(f) for f in active_cohort + active_major],
                        "intake_years": list(dict.fromkeys(re.findall(r"\b(?:19|20)\d{2}\b", cohort_text))),
                        "cohorts": list(dict.fromkeys("K" + n.zfill(2) for n in re.findall(r"\bK\s*(\d{1,2})\b", cohort_text, re.I))),
                        "majors": self._major_names(major_text),
                    }
                    current["body"].append(_fragment(self.rows, ci, match.start(), match.end(), "table"))
                elif current is not None:
                    current["body"].append(_fragment(self.rows, ci, match.start(), match.end(), "table"))
                line_number += 1
        finish()

    def select_credit_tables(self, plan, allowed):
        if plan.get("topic") != "tuition" or not plan.get("major"):
            return []
        academic = {tuple(x) for x in plan.get("academic_years", [])}
        intakes = set(plan.get("intake_years") or [])
        cohorts = set(plan.get("cohorts") or [])
        tables = []
        for table in self.credit_tables:
            if table["primary_index"] not in allowed or plan["major"] not in table["majors"]:
                continue
            # A web page may concatenate several attachments (regular, second
            # degree, bridge). Without an explicit cohort label the first
            # attachment's header cannot safely scope a later class-only table.
            if not table["intake_years"] and not table["cohorts"]:
                continue
            info = self.documents[table["file"]]
            if academic and not academic.intersection(tuple(x) for x in info["academic_years"]):
                continue
            if plan.get("semester") and info.get("semester") != plan["semester"]:
                continue
            if intakes and not intakes.intersection(table["intake_years"]):
                continue
            if cohorts and not cohorts.intersection(table["cohorts"]):
                continue
            tables.append(table)
        tables.sort(key=lambda t: (self.documents[t["file"]].get("publication_year") or "", max(t["intake_years"], default="")), reverse=True)
        return tables

    def credit_view(self, table):
        info = self.documents[table["file"]]
        header_ci = table.get("scope_header_index", info["first_index"])
        header = self.rows[header_ci].get("text", "")
        # The opening scope is useful, but copying another table from chunk 0
        # would reintroduce the very ambiguity this view removes.
        cutoff = re.search(r"(?:^|\n)\s*(?:\d+(?:\.\d+)*\.?\s*)?(?:Khóa tuyển sinh|[•]\s*Ngành|STT\s+Mức học phí)", header, re.I)
        end = cutoff.start() if cutoff else len(header)
        header_fragments = []
        if end and end <= 1100:
            header_fragments = [_fragment(self.rows, header_ci, 0, end, "document_scope")]
        fragments = _coalesce(header_fragments + table["headings"] + table["table_fragments"])
        public_fragments = [{k: v for k, v in f.items() if k != "row_index"} for f in fragments]
        return {
            "text": "\n".join(f["text"].strip() for f in fragments),
            "source_fragments": public_fragments,
            "source_context": {
                "kind": "scoped_credit_fee_table", "majors": table["majors"],
                "intake_years": table["intake_years"], "cohorts": table["cohorts"],
                "academic_years": info["academic_years"], "semester": info["semester"],
                "unit": "đồng/tín chỉ", "source_chunk_ids": list(dict.fromkeys(f["chunk_id"] for f in fragments)),
                "heading_texts": [f["text"].strip() for f in table["headings"]],
                "publication_year": info["publication_year"], "issued_year": info["issued_year"],
            },
        }

    def article_view(self, file, heading_pattern, max_body_chars=5000, include_scope=True,
                     following_pattern=r"\bĐiều\s+\d+\.\s+"):
        """Copy an article across chunk boundaries and label any excerpt.

        Large articles can be excerpted only at a numbered clause boundary;
        the trace explicitly records that this is not the complete article.
        Unknown/missing chunks are not reconstructed.
        """
        cis = self.files[file]
        ranges = []
        parts = []
        pos = 0
        for ci in cis:
            raw = self.rows[ci].get("text", "")
            parts.append(raw)
            ranges.append((pos, pos + len(raw), ci))
            pos += len(raw) + 1
        full = "\n".join(parts)
        heading = re.search(heading_pattern, full, re.I)
        if not heading:
            return None
        start = heading.start()
        following = re.search(following_pattern, full[heading.end():], re.I)
        end = heading.end() + following.start() if following else len(full)
        body = full[start:end]
        complete = True
        if len(body) > max_body_chars:
            # Prefer a closed clause before the budget; never cut mid-condition.
            boundaries = [m.start() for m in re.finditer(r"(?<!\d)\b(?:[2-9]|1\d)\.\s+(?=[A-ZÀ-ỸĐ])", body)
                          if 500 < m.start() <= max_body_chars]
            if not boundaries:
                return None
            end = start + max(boundaries)
            complete = False
        fragments = []
        touched = []
        for offset, finish, ci in ranges:
            if finish <= start or offset >= end:
                continue
            touched.append(ci)
            fragments.append(_fragment(self.rows, ci, max(0, start - offset), min(finish, end) - offset, "article"))
        if not touched:
            return None
        if any(int(self.rows[b].get("chunk_idx", 0)) != int(self.rows[a].get("chunk_idx", 0)) + 1 for a, b in zip(touched, touched[1:])):
            complete = False
        info = self.documents[file]
        headers = []
        first_ci = info["first_index"]
        first_text = self.rows[first_ci].get("text", "")
        if len(first_text) <= 800:
            headers.append(_fragment(self.rows, first_ci, role="document_header"))
        if include_scope:
            for ci in info["header_indices"]:
                raw = self.rows[ci].get("text", "")
                normalized = norm(raw)
                if ci != first_ci and "ap dung doi voi khoa tuyen sinh" in normalized:
                    headers.append(_fragment(self.rows, ci, role="applicability"))
        fragments = _coalesce(headers + fragments)
        return {
            "primary_index": touched[0],
            "text": "\n".join(f["text"].strip() for f in fragments),
            "source_fragments": [{k: v for k, v in f.items() if k != "row_index"} for f in fragments],
            "source_context": {**self.document_context(touched[0]), "kind": "sourced_policy_section",
                               "article_heading": heading.group(), "complete_article": complete,
                               "source_chunk_ids": list(dict.fromkeys(f["chunk_id"] for f in fragments))},
        }

    def annual_fee_view(self, ci, records, major_terms, include_costs=False):
        """Keep table headers + requested-major rows and their policy conditions.

        The corpus often repeats tables as a 'DẠNG TRA CỨU' paragraph. Removing
        that duplicate lets the actual fee conditions fit in the same budget.
        """
        raw = self.rows[ci].get("text", "")
        file = self.rows[ci]["file"]
        fragments = []
        first_pipe = raw.find("|")
        if first_pipe > 0:
            fragments.append(_fragment(self.rows, ci, 0, first_pipe, "table_scope"))
        for record in records:
            header_start = raw.find(record["header"])
            row_start = raw.find(record["row"], max(header_start, 0))
            if header_start < 0 or row_start < 0:
                continue
            header_end = raw.find("\n", header_start)
            separator_end = raw.find("\n", header_end + 1)
            if header_end >= 0 and separator_end >= 0:
                fragments.append(_fragment(self.rows, ci, header_start, separator_end + 1, "table_header"))
            fragments.append(_fragment(self.rows, ci, row_start, row_start + len(record["row"]), "table"))
        if not fragments:
            return None
        # Cost/support snippets are copied only from the very same intake
        # notice, preventing a different year/campus from filling missing cells.
        for other_ci in self.files[file]:
            text = self.rows[other_ci].get("text", "")
            normalized = norm(text)
            if include_costs and "|" not in text:
                for match in re.finditer(r"[^\n]+(?:\n|$)", text):
                    line = norm(match.group())
                    if any(x in line for x in ("le phi nhap hoc", "bao hiem y te", "bhyt")) and re.search(r"\d{1,3}(?:[.,]\d{3}){1,}", line):
                        fragments.append(_fragment(self.rows, other_ci, match.start(), match.end(), "additional_fee"))
            if "dieu kien" in normalized and "hoc bong" in normalized:
                # Named-major scholarship sections remain attached to their
                # own conditions. Never copy a neighboring major's section.
                boundaries = list(re.finditer(r"(?m)^\s*\d+(?:\.\d+)*[.)]?\s+Đối với các ngành", text, re.I))
                for j, match in enumerate(boundaries):
                    end = boundaries[j + 1].start() if j + 1 < len(boundaries) else len(text)
                    section = text[match.start():end]
                    first_heading = section.split("•", 1)[0]
                    if any(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", norm(first_heading)) for term in major_terms):
                        fragments.append(_fragment(self.rows, other_ci, match.start(), end, "scholarship_conditions"))
        fragments = _coalesce(fragments)
        return {"text": "\n".join(f["text"].strip() for f in fragments),
                "source_fragments": [{k: v for k, v in f.items() if k != "row_index"} for f in fragments],
                "source_context": {**self.document_context(ci), "kind": "scoped_intake_fee_table",
                                   "source_chunk_ids": list(dict.fromkeys(f["chunk_id"] for f in fragments))}}


__all__ = ["SourceContextIndex", "query_time_facets", "evaluation_today"]
