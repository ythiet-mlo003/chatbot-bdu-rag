"""
Tệp: rag_engine/retriever.py
Phân hệ: Hybrid Retrieval v1.0 (`v1.0-stable`) — Bộ truy xuất lai ghép (BM25 + Vector + RRF + Reranker)
Mục đích:
    Bộ truy xuất nâng cao phiên bản 7.5.2.1 kế thừa Retriever gốc.
    Bổ sung phân tích ý định (12 chủ đề, 10 ngành học, năm học, khóa, loại văn bản),
    mở rộng từ đồng nghĩa có trọng số, lọc theo ngày ban hành và RRF + Reranker + Metadata Boost.
"""
from __future__ import annotations

import os
import re
import time
import json
import hashlib
from collections import defaultdict
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from .comparison_rules import comparison_years, MAX_YEARS, fee_table_rows, intake_notice, support_lines, is_intake_comparison
from .reference_rules import BOTH, CAMAU, MAIN, first_rector_question
from .source_context import SourceContextIndex, query_time_facets, evaluation_today
from .rag_pipeline import BASE, CHUNKS, LINK_ONLY, Retriever as Retriever750, interleave, normalize


# Controlled lexical expansions. These are search hints, not answer text.
# Expansion tokens are assigned a lower query weight than original terms.
SYNONYM_EXPANSIONS = (
    ("lich dang ky hoc phan", "thoi gian dang ky hoc phan"),
    ("thoi gian dang ky hoc phan", "lich dang ky hoc phan"),
    ("lich dang ky", "thoi gian dang ky"),
    ("dang ky mon hoc", "dang ky hoc phan"),
    ("cntt", "cong nghe thong tin"),
    ("cong nghe thong tin", "cntt"),
    ("hoc phi", "muc thu hoc phi khoan thu hoc phi"),
    ("muc hoc phi", "hoc phi muc thu"),
    ("diem dau vao", "diem chuan diem trung tuyen"),
    ("diem chuan", "diem trung tuyen"),
    ("mon hoc", "hoc phan"),
    ("hoc phan", "mon hoc"),
    ("bao luu", "nghi hoc tam thoi bao luu ket qua hoc tap"),
    ("nghi hoc tam thoi", "bao luu ket qua hoc tap"),
    ("xet tot nghiep", "cong nhan tot nghiep dieu kien tot nghiep"),
    ("tot nghiep", "xet tot nghiep cong nhan tot nghiep"),
    ("hoc bong", "muc hoc bong chinh sach hoc bong"),
    ("bieu mau", "mau don don de nghi"),
    ("mau don", "bieu mau don de nghi"),
    ("le phi", "khoan thu muc thu"),
    ("lich hoc", "thoi khoa bieu"),
    ("thoi khoa bieu", "lich hoc"),
    ("phuong thuc tuyen sinh", "xet tuyen tot nghiep thpt danh gia nang luc hoc ba 3 nam"),
    ("ho so xet tuyen", "ho so tuyen sinh phieu dang ky xet tuyen"),
    ("ho so tuyen sinh", "phieu dang ky xet tuyen hoc ba bang tot nghiep thpt"),
    ("xin bang diem", "in bang diem ca nhan cap bang diem nguoi hoc"),
    ("bang diem chinh thuc", "in bang diem ca nhan quan ly viec in an bang diem ca nhan"),
)

TOPIC_PATTERNS = {
    "tuition": ("hoc phi", "muc thu hoc phi", "dong hoc phi"),
    "course_registration": (
        "dang ky hoc phan", "thoi gian dang ky hoc phan",
        "lich dang ky hoc phan", "dang ky mon hoc", "dang ky bo sung hoc phan", "dang ky them hoc phan",
    ),
    "admission_score": ("diem chuan", "diem trung tuyen"),
    # A narrow intent for ongoing/merit scholarship criteria. It must not be
    # conflated with recruitment scholarships for incoming cohorts.
    "scholarship_criteria": (
        "hoc bong khuyen khich hoc tap", "tieu chi hoc bong",
        "dieu kien xet hoc bong", "dieu kien duy tri hoc bong",
        "xet duy tri hoc bong",
    ),
    "scholarship": ("hoc bong",),
    "graduation": ("xet tot nghiep", "cong nhan tot nghiep", "tot nghiep"),
    "leave_of_absence": ("bao luu", "nghi hoc tam thoi"),
    "forms": ("bieu mau", "mau don", "van ban bieu mau"),
    "regulation": ("quy che", "quy dinh", "quy trinh"),
    "admission_methods": ("phuong thuc tuyen sinh", "phuong thuc xet tuyen", "tuyen sinh dai hoc chinh quy"),
    "admission_dossier": ("ho so tuyen sinh", "ho so xet tuyen", "ho so nhap hoc"),
    "transcript_service": ("in bang diem ca nhan", "quan ly viec in an bang diem ca nhan", "cap bang diem ca nhan"),
}

MAJOR_PATTERNS = {
    "information_technology": ("cong nghe thong tin", "cntt"),
    "pharmacy": ("duoc hoc",),
    "accounting": ("ke toan",),
    "business_administration": ("quan tri kinh doanh", "qtkd"),
    "english_language": ("ngon ngu anh",),
    "automotive_engineering": ("cong nghe ky thuat o to", "ky thuat o to"),
    "architecture": ("kien truc",),
    "law": ("luat kinh te", "luat"),
    "japanese_studies": ("nhat ban hoc",),
    "korean_studies": ("han quoc hoc",),
}

NEWEST_TERMS = (
    "moi nhat", "gan nhat", "hien nay", "hien tai", "sap toi",
    "moi cong bo", "cap nhat moi", "lich moi", "hom nay",
)
COMPARISON_TERMS = ("so sanh", "doi chieu", "chenh lech", "khac nhau", "so voi")
YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
COHORT_RE = re.compile(r"\b(?:khoa|k)\s*(\d{1,2})\b", re.I)
GROUP_HEADING_RE = re.compile(r"\bcac nganh\b")
MAJOR_HEADING_PATTERNS = {
    major: re.compile(
        r"(?:^|[•])\s*nganh\s+(?:" + "|".join(re.escape(term) for term in terms) + r")\s*:",
        flags=re.I,
    )
    for major, terms in MAJOR_PATTERNS.items()
}


def _env_float(name: str, default: float, low: float, high: float) -> float:
    try:
        value = float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default
    return min(high, max(low, value))


def _env_int(name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default
    return min(high, max(low, value))


def _parse_iso_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        raw = str(value).strip()
        if re.fullmatch(r"(?:19|20)\d{2}", raw):
            return date(int(raw), 1, 1)
        return date.fromisoformat(raw[:10])
    except (TypeError, ValueError):
        return None


def _local_today() -> date:
    """Current date in the university's local timezone, not the VM's UTC date."""
    return evaluation_today()


_DATE_DMY_RE = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-]((?:19|20)\d{2})\b")


def _dates_in_text(text: str) -> list[date]:
    found = set()
    for day, month, year in _DATE_DMY_RE.findall(text or ""):
        try:
            found.add(date(int(year), int(month), int(day)))
        except ValueError:
            continue
    return sorted(found)


@lru_cache(maxsize=512)
def _compiled_phrase_patterns(terms: tuple[str, ...]):
    return tuple(re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)") for term in terms)


def _contains_any(text: str, terms: tuple[str, ...] | list[str]) -> bool:
    """Match complete normalized phrases, not substrings inside other words.

    Regexes are cached because metadata indexing evaluates the same small
    vocabulary across 19,994 chunks during application startup.
    """
    return any(pattern.search(text) for pattern in _compiled_phrase_patterns(tuple(terms)))


def _is_academic_year_range(text: str) -> bool:
    """Avoid treating 'năm học 2025-2026' as a comparison of two years."""
    return bool(re.search(
        r"nam\s+hoc\s+(?:19|20)\d{2}\s*[-–—/]\s*(?:19|20)\d{2}", text
    ))


class HybridRetriever(Retriever750):
    """Bộ truy xuất Hybrid Retrieval v1.0 kế thừa Retriever nền, tích hợp metadata, ngữ cảnh bảo toàn nguồn và RRF."""

    VERSION = "1.0-stable"

    def __init__(self, mode: str = "hybrid", corpus_spec: dict | None = None):
        started = time.perf_counter()
        super().__init__(mode=mode, corpus_spec=corpus_spec)
        self.candidate_cap = _env_int("BDU_R7521_CANDIDATE_CAP", 60, 30, 240)
        self.meta_candidate_cap = _env_int("BDU_R7521_META_CANDIDATE_CAP", 50, 10, 160)
        self.expansion_weight = _env_float("BDU_R7521_EXPANSION_WEIGHT", 0.38, 0.05, 0.8)
        self.decomposition_weight = _env_float("BDU_R7521_DECOMPOSITION_WEIGHT", 0.82, 0.1, 1.0)
        self.metadata_list_weight = _env_float("BDU_R7521_METADATA_LIST_WEIGHT", 0.85, 0.1, 1.5)
        self.rrf_k = _env_int("BDU_R7521_RRF_K", 60, 1, 200)
        self.reranker_weight = _env_float("BDU_R7521_RERANKER_WEIGHT", 0.72, 0.1, 1.0)
        self.rrf_weight = _env_float("BDU_R7521_RRF_WEIGHT", 0.18, 0.0, 0.8)
        self.metadata_weight = _env_float("BDU_R7521_METADATA_WEIGHT", 0.10, 0.0, 0.5)
        self.last_trace: dict = {}
        self.last_trace_history: list[dict] = []
        self.last_context_trace: dict = {}
        self._query_plans: dict[str, dict] = {}
        self._metadata = []
        self._topic_index: dict[str, set[int]] = {key: set() for key in TOPIC_PATTERNS}
        self._major_index: dict[str, set[int]] = {key: set() for key in MAJOR_PATTERNS}
        self._year_index: dict[str, set[int]] = defaultdict(set)
        self._build_metadata_indexes()
        self.source_context_index = SourceContextIndex(self.rows, MAJOR_PATTERNS)
        self._quality_views = {}
        self._quality_anchor_reasons = {}
        self.initialization_seconds = time.perf_counter() - started

    # ------------------------------------------------------------------
    # Query analysis and controlled expansion
    # ------------------------------------------------------------------
    def analyze_query(self, question: str) -> dict:
        q = normalize(question)
        years = list(dict.fromkeys(YEAR_RE.findall(q)))
        academic_range = _is_academic_year_range(q)
        has_comparison = _contains_any(q, COMPARISON_TERMS)
        has_year_connector = bool(re.search(r"\b(?:va|voi)\b", q))
        compare_years = comparison_years(question)
        if compare_years:
            years = compare_years

        # Specific student-service and admissions intents take precedence over
        # generic "form" or "notice" matches. Indexing these facets inspects
        # document text as well as titles so functional duties in the handbook
        # are discoverable even when the title does not mention the service.
        newest = _contains_any(q, NEWEST_TERMS)
        asks_transcript = (
            _contains_any(q, ("bang diem", "in bang diem", "xin bang diem"))
            and _contains_any(q, ("xin", "in", "cap", "chinh thuc", "lay", "lam the nao", "thu tuc"))
        )
        # Accept natural formulations such as “tuyển sinh đại học ... bằng
        # những phương thức nào?”, not only the exact phrase “phương thức tuyển sinh”.
        asks_admission_methods = (
            _contains_any(q, ("phuong thuc tuyen sinh", "phuong thuc xet tuyen"))
            or (_contains_any(q, ("tuyen sinh", "xet tuyen", "hoc ba"))
                and _contains_any(q, ("phuong thuc", "cach tinh hoc ba", "cach xet hoc ba")))
            or (
                _contains_any(q, ("tuyen sinh", "xet tuyen"))
                and _contains_any(q, ("phuong thuc nao", "nhung phuong thuc nao", "bang nhung phuong thuc nao", "co nhung phuong thuc nao"))
            )
        )
        # A short “latest update?” follow-up inherits the admissions topic and
        # searches the newest official undergraduate admissions notice.
        asks_admission_overview = (
            _contains_any(q, ("tuyen sinh",))
            and (newest or _contains_any(q, ("thong tin tuyen sinh", "gioi thieu tuyen sinh")))
            and not _contains_any(q, ("hoc phi", "hoc bong", "diem chuan", "ho so"))
        )
        asks_scholarship_criteria = (
            _contains_any(q, ("hoc bong khuyen khich hoc tap", "tieu chi hoc bong", "dieu kien xet hoc bong", "dieu kien duy tri hoc bong"))
        )
        asks_admission_dossier = (
            _contains_any(q, ("ho so", "giay to can chuan bi", "chuan bi giay to"))
            and _contains_any(q, ("tot nghiep thpt", "thi sinh", "dang ky hoc", "xet tuyen", "tuyen sinh"))
        )
        if asks_transcript:
            topic = "transcript_service"
        elif asks_admission_methods:
            topic = "admission_methods"
        elif asks_admission_overview:
            topic = "admission_methods"
        elif asks_admission_dossier:
            topic = "admission_dossier"
        elif asks_scholarship_criteria:
            topic = "scholarship_criteria"
        elif _contains_any(q, ("nghi mot thoi gian", "tam nghi hoc", "nghi hoc mot thoi gian", "roi hoc tiep")):
            topic = "leave_of_absence"
        elif _contains_any(q, ("sap ra truong", "chuan bi ra truong")) or (
            _contains_any(q, ("no mon", "no hoc phan"))
            and _contains_any(q, ("tieng anh", "ngoai ngu", "bang", "chung chi"))
        ):
            topic = "graduation"
        else:
            topic = next((key for key, terms in TOPIC_PATTERNS.items() if key not in {"transcript_service", "admission_methods", "admission_dossier"} and _contains_any(q, terms)), None)
        major = next((key for key, terms in MAJOR_PATTERNS.items() if _contains_any(q, terms)), None)
        admission_overview = bool(asks_admission_overview and not asks_admission_methods)
        new_high_school_applicant = _contains_any(q, ("tot nghiep thpt", "tot nghiep trung hoc pho thong", "bang tot nghiep thpt"))

        level = None
        if _contains_any(q, ("thac si", "cao hoc", "trinh do thac si")):
            level = "master"
        elif _contains_any(q, ("tien si", "trinh do tien si")):
            level = "doctoral"
        elif _contains_any(q, (
            "trinh do dai hoc", "he dai hoc chinh quy", "dai hoc chinh quy",
            "bac dai hoc", "trinh do dao tao dai hoc",
        )) or (topic == "admission_methods" and _contains_any(q, ("dai hoc",))):
            level = "undergraduate"

        scope_inferred = False
        if level is None and topic == "admission_methods" and (major or admission_overview):
            # The general THPT/undergraduate notice is the explicit, bounded
            # default for a BDU admissions overview; never inherit postgraduate
            # documents merely because they mention the same major.
            level = "undergraduate"
            scope_inferred = True

        training_mode = None
        if _contains_any(q, ("vua lam vua hoc", "vlvh")):
            training_mode = "work_study"
        elif _contains_any(q, ("lien thong",)):
            training_mode = "bridge"
        elif _contains_any(q, ("dao tao tu xa", "tu xa")):
            training_mode = "distance"
        elif _contains_any(q, ("chinh quy",)):
            training_mode = "regular"

        time_facets = query_time_facets(question)
        cohorts = time_facets["cohorts"]

        doc_type = None
        if _contains_any(q, ("quyet dinh",)):
            doc_type = "decision"
        elif _contains_any(q, ("quy che", "quy dinh")):
            doc_type = "regulation"
        elif _contains_any(q, ("bieu mau", "mau don")):
            doc_type = "form"
        elif topic == "course_registration" or _contains_any(q, ("lich", "thoi gian")):
            doc_type = "schedule_or_notice"
        elif _contains_any(q, ("thong bao",)):
            doc_type = "notice"

        decomposed = self._decompose_years(question, years, compare_years)
        return {
            "original": question,
            "normalized": q,
            "years": years,
            "compare_years": compare_years,
            "academic_year_range": academic_range,
            "topic": topic,
            "major": major,
            "newest": newest,
            "admission_overview": admission_overview,
            "new_high_school_applicant": new_high_school_applicant,
            "level": level,
            "level_inferred_from_admissions_context": scope_inferred,
            "training_mode": training_mode,
            "cohorts": cohorts,
            "intake_years": time_facets["intake_years"],
            "academic_years": [list(x) for x in time_facets["academic_years"]],
            "semester": time_facets["semester"],
            "doc_type": doc_type,
            "decomposed_queries": decomposed,
        }

    @staticmethod
    def _decompose_years(question: str, years: list[str], compare_years: list[str]) -> list[str]:
        if len(compare_years) < 2:
            return []
        # Remove all year/date connectors, preserve the substantive query, then
        # issue one clearly scoped query for each year. This avoids strings such
        # as "năm 2025 và 2025" and does not split academic-year ranges.
        base = YEAR_RE.sub(" ", question)
        base = re.sub(r"\b(?:năm học|năm)\b", " ", base, flags=re.I)
        base = re.sub(r"\b(?:và|với|đến|so với)\b", " ", base, flags=re.I)
        base = re.sub(r"\b(?:so sánh|đối chiếu|chênh lệch|khác nhau)\b", " ", base, flags=re.I)
        base = re.sub(r"\s+", " ", base).strip(" ,.;:!?-–—")
        if not base:
            return []
        return [f"{base} năm {year}" for year in compare_years[:MAX_YEARS]]

    def _expanded_token_weights(self, question: str) -> dict[str, float]:
        original = self._tok(question)
        weights: dict[str, float] = defaultdict(float)
        for token in original:
            weights[token] = max(weights[token], 1.0)
        q = normalize(question)
        for phrase, expansion in SYNONYM_EXPANSIONS:
            # Use token-boundary matching: "học phí" must not match
            # "đại học phía Nam" after accent normalization.
            if _contains_any(q, (phrase,)):
                for token in self._tok(expansion):
                    if weights[token] < 1.0:
                        weights[token] = max(weights[token], self.expansion_weight)
        return dict(weights)

    def _bm25_expanded(self, question: str, topk: int = 30, allowed=None) -> list[int]:
        """BM25 with low-weight synonym terms; keeps original tokens dominant."""
        token_weights = self._expanded_token_weights(question)
        scores = defaultdict(float)
        for token, query_weight in token_weights.items():
            postings = self.inv.get(token)
            if not postings:
                continue
            idf = self.idf[token]
            for chunk_index, tf in postings:
                if allowed is not None and chunk_index not in allowed:
                    continue
                dl = self.lengths[chunk_index]
                denominator = tf + 1.5 * (0.25 + 0.75 * dl / self.avgdl)
                scores[chunk_index] += query_weight * idf * (tf * 2.5) / denominator
        return [ci for ci, _ in sorted(scores.items(), key=lambda item: item[1], reverse=True)[:topk]]

    # ------------------------------------------------------------------
    # Metadata index and candidate injection
    # ------------------------------------------------------------------
    def _metadata_cache_location(self):
        setting = os.getenv("BDU_R7521_METADATA_CACHE", "auto").strip()
        if setting.lower() in {"0", "off", "false", "no", "disabled"}:
            return None, None
        signature_items = [self.VERSION, getattr(self, "corpus_generation", "base_v750"), str(len(self.rows))]
        paths = getattr(self, "corpus_paths", None) or [CHUNKS, LINK_ONLY]
        for path in paths:
            try:
                stat = Path(path).stat()
            except OSError:
                return None, None
            signature_items.append(f"{Path(path).resolve()}:{stat.st_size}:{stat.st_mtime_ns}")
        signature = hashlib.sha256("|".join(signature_items).encode("utf-8")).hexdigest()[:20]
        if setting and setting.lower() != "auto":
            cache_path = Path(setting).expanduser()
        else:
            cache_path = Path.home() / ".cache" / "chatbot_bdu" / f"retrieval_7521_metadata_{signature}.json"
        return cache_path, signature

    def _load_metadata_cache(self, cache_path: Path, signature: str) -> bool:
        try:
            payload = json.loads(cache_path.read_text(encoding="utf-8"))
            if payload.get("schema") != "bdu-retrieval-metadata-v2":
                return False
            if payload.get("signature") != signature or len(payload.get("metadata", [])) != len(self.rows):
                return False

            metadata = []
            set_fields = ("topics", "majors", "major_contexts", "cohorts")
            for index, item in enumerate(payload["metadata"]):
                meta = dict(item)
                meta["text"] = self.search_texts[index]
                meta["date"] = _parse_iso_date(meta.get("date") or meta.get("year"))
                for field in set_fields:
                    meta[field] = set(meta.get(field) or [])
                metadata.append(meta)

            topic_index = payload.get("topic_index", {})
            major_index = payload.get("major_index", {})
            year_index = payload.get("year_index", {})
            if not isinstance(topic_index, dict) or not isinstance(major_index, dict) or not isinstance(year_index, dict):
                return False

            self._metadata = metadata
            self._topic_index = {key: set(topic_index.get(key, [])) for key in TOPIC_PATTERNS}
            self._major_index = {key: set(major_index.get(key, [])) for key in MAJOR_PATTERNS}
            self._year_index = defaultdict(set, {key: set(values) for key, values in year_index.items()})
            return True
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
            return False

    def _save_metadata_cache(self, cache_path: Path, signature: str) -> None:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            metadata = []
            set_fields = ("topics", "majors", "major_contexts", "cohorts")
            for meta in self._metadata:
                item = dict(meta)
                item.pop("text", None)  # Reattached from the current corpus on load.
                item["date"] = item["date"].isoformat() if item.get("date") else None
                for field in set_fields:
                    item[field] = sorted(item.get(field) or [])
                metadata.append(item)
            payload = {
                "schema": "bdu-retrieval-metadata-v2",
                "signature": signature,
                "metadata": metadata,
                "topic_index": {key: sorted(values) for key, values in self._topic_index.items()},
                "major_index": {key: sorted(values) for key, values in self._major_index.items()},
                "year_index": {key: sorted(values) for key, values in self._year_index.items()},
            }
            temp_path = cache_path.with_name(cache_path.name + f".tmp-{os.getpid()}")
            temp_path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            os.replace(temp_path, cache_path)
        except OSError:
            # A read-only home directory or quota limit must not block Retrieval.
            return

    def _build_metadata_indexes(self) -> None:
        cache_path, signature = self._metadata_cache_location()
        if cache_path is not None and signature and self._load_metadata_cache(cache_path, signature):
            return
        self._build_metadata_indexes_uncached()
        if cache_path is not None and signature:
            self._save_metadata_cache(cache_path, signature)

    def _build_metadata_indexes_uncached(self) -> None:
        """Build query-time facets and carry split-table labels across chunks.

        Only numeric/table content after a specific ``Ngành X:`` heading is
        tagged as evidence for that major. A following chunk inherits the
        active heading. Group headings (``Các ngành...``) clear that context.
        """
        active_major_by_file: dict[str, tuple[int, str | None]] = {}
        active_cohort_by_file: dict[str, tuple[int, str | None]] = {}
        amount_re = re.compile(r"\d[\d.,]{2,}")
        fee_table_re = re.compile(
            r"\[bang\]|\bstt\b|muc hoc phi|hoc phi goc|dong/tin chi|hoc phi hoc ky",
            re.I,
        )

        for index, row in enumerate(self.rows):
            title = normalize(row.get("title", ""))
            file_name = normalize(row.get("file", ""))
            section = normalize(row.get("section", ""))
            raw_text = normalize(row.get("text", ""))
            text = self.search_texts[index]
            header_blob = " ".join((title, file_name, section))
            year = str(row.get("year") or "")
            date_value = _parse_iso_date(row.get("date") or year)
            doc_level = self._document_level(header_blob + " " + raw_text[:500])
            training_mode = self._document_training_mode(header_blob + " " + raw_text[:500])
            document_type = self._document_type(header_blob)
            topics = set()
            broad_majors = set()

            for topic, terms in TOPIC_PATTERNS.items():
                matched = _contains_any(header_blob, terms)
                if not matched and topic == "admission_methods":
                    matched = _contains_any(raw_text, ("phuong thuc tuyen sinh", "phuong thuc xet tuyen", "phuong thuc 1:"))
                elif not matched and topic == "admission_dossier":
                    matched = _contains_any(raw_text, ("ho so tuyen sinh", "ho so xet tuyen", "ho so nhap hoc"))
                elif not matched and topic == "transcript_service":
                    matched = _contains_any(raw_text, ("in bang diem ca nhan", "quan ly viec in an bang diem ca nhan", "cap bang diem ca nhan"))
                if matched:
                    topics.add(topic)
                    self._topic_index[topic].add(index)

            admission_method_evidence = _contains_any(
                raw_text,
                ("phuong thuc tuyen sinh", "phuong thuc xet tuyen", "phuong thuc 1:", "xet tuyen dua vao ket qua ky thi tot nghiep thpt"),
            )
            admission_dossier_evidence = _contains_any(
                raw_text,
                ("ho so tuyen sinh", "ho so xet tuyen", "ho so nhap hoc"),
            )
            transcript_service_evidence = _contains_any(
                raw_text,
                ("in bang diem ca nhan", "quan ly viec in an bang diem ca nhan", "cap bang diem ca nhan"),
            )
            source_file_hint = str(row.get("file", ""))
            scholarship_criteria_evidence = (
                _contains_any(raw_text, (
                    "diem trung binh xep loai hoc tap tu 2.5",
                    "diem trung binh xep loai hoc tap tu 3.2",
                    "diem danh gia ren luyen trong hoc ky tu 80",
                    "dieu kien xet duy tri",
                    "xet duy tri hoc bong",
                ))
                or (
                    "xet-duy-tri-hoc-bong-hoc-ky" in source_file_hint
                    and int(row.get("chunk_idx", 0) or 0) in {2, 3, 4, 5}
                )
            )
            new_high_school_admission_doc = (
                doc_level == "undergraduate"
                and training_mode in {"regular", None}
                and _contains_any(raw_text[:1400], ("doi tuong tuyen sinh", "thi sinh da tot nghiep thpt", "da tot nghiep thpt hoac tuong duong"))
            )

            for major, terms in MAJOR_PATTERNS.items():
                if _contains_any(text, terms):
                    broad_majors.add(major)

            source_file = row.get("file", "")
            chunk_idx = int(row.get("chunk_idx", 0) or 0)
            previous_major = active_major_by_file.get(source_file)
            inherited_major = None
            if previous_major and previous_major[0] + 1 == chunk_idx:
                inherited_major = previous_major[1]

            heading_matches = []
            for major, pattern in MAJOR_HEADING_PATTERNS.items():
                match = pattern.search(raw_text)
                if match:
                    heading_matches.append((match.start(), match.end(), major))
            heading_matches.sort()
            group_positions = [m.start() for m in GROUP_HEADING_RE.finditer(raw_text)]

            # Build major labels for this chunk's actual data segments.
            major_contexts = set()
            if inherited_major:
                inherited_end = min(group_positions) if group_positions else len(raw_text)
                if amount_re.search(raw_text[:inherited_end]):
                    major_contexts.add(inherited_major)

            for position, end_position, major in heading_matches:
                boundaries = [pos for pos in group_positions if pos > end_position]
                boundaries += [pos for pos, _, _ in heading_matches if pos > position]
                segment_end = min(boundaries) if boundaries else len(raw_text)
                if amount_re.search(raw_text[end_position:segment_end]):
                    major_contexts.add(major)

            # Determine the heading carried into the next chunk. A grouped
            # heading after the last single-major heading ends the specific
            # major context for subsequent chunks.
            last_heading = heading_matches[-1] if heading_matches else None
            last_group = max(group_positions, default=-1)
            if last_heading and last_heading[0] > last_group:
                next_major = last_heading[2]
            elif last_group >= 0:
                next_major = None
            else:
                next_major = inherited_major
            active_major_by_file[source_file] = (chunk_idx, next_major)

            previous_cohort = active_cohort_by_file.get(source_file)
            inherited_cohort = None
            if previous_cohort and previous_cohort[0] + 1 == chunk_idx:
                inherited_cohort = previous_cohort[1]
            explicit_cohorts = [f"K{number.zfill(2)}" for number in COHORT_RE.findall(raw_text)]
            cohort_contexts = set(explicit_cohorts)
            if inherited_cohort:
                cohort_contexts.add(inherited_cohort)
            next_cohort = explicit_cohorts[-1] if explicit_cohorts else inherited_cohort
            # A new administrative subsection no longer belongs to an earlier cohort.
            section_end = re.search(r"\b3\.\d+\s+(?:quy dinh|luu y)", raw_text)
            if section_end:
                next_cohort = None
            active_cohort_by_file[source_file] = (chunk_idx, next_cohort)

            structured_major = bool(inherited_major or heading_matches)
            indexed_majors = major_contexts if structured_major else broad_majors
            for major in indexed_majors:
                self._major_index[major].add(index)

            if re.fullmatch(r"(?:19|20)\d{2}", year):
                self._year_index[year].add(index)

            self._metadata.append({
                "title": title,
                "header": header_blob,
                "text": text,
                "date": date_value,
                "year": year,
                "doc_level": doc_level,
                "training_mode": training_mode,
                "document_type": document_type,
                "fee_table_evidence": bool(fee_table_re.search(raw_text) and amount_re.search(raw_text)),
                "admission_method_evidence": admission_method_evidence,
                "admission_dossier_evidence": admission_dossier_evidence,
                "transcript_service_evidence": transcript_service_evidence,
                "scholarship_criteria_evidence": scholarship_criteria_evidence,
                "new_high_school_admission_doc": new_high_school_admission_doc,
                "topics": topics,
                "majors": broad_majors | major_contexts,
                "major_contexts": major_contexts,
                "major_structure_detected": structured_major,
                "major_inherited": inherited_major is not None,
                "major_heading": bool(heading_matches),
                "major_heading_at_end": last_heading[2] if last_heading else None,
                "cohorts": cohort_contexts,
                "site": row.get("site", ""),
                "section": row.get("section", ""),
            })

    @staticmethod
    def _document_level(header_blob: str) -> str | None:
        if _contains_any(header_blob, ("trinh do tien si", "tuyen sinh tien si", "dao tao tien si")):
            return "doctoral"
        if _contains_any(header_blob, ("trinh do thac si", "tuyen sinh thac si", "dao tao thac si", "cao hoc")):
            return "master"
        if _contains_any(header_blob, (
            "dai hoc chinh quy", "he dai hoc", "trinh do dai hoc", "dao tao trinh do dai hoc",
        )):
            return "undergraduate"
        return None

    @staticmethod
    def _document_training_mode(header_blob: str) -> str | None:
        if _contains_any(header_blob, ("vua lam vua hoc", "vlvh")):
            return "work_study"
        if "lien thong" in header_blob:
            return "bridge"
        if _contains_any(header_blob, ("dao tao tu xa", "tu xa")):
            return "distance"
        if "chinh quy" in header_blob:
            return "regular"
        return None

    @staticmethod
    def _document_type(header_blob: str) -> str | None:
        """Coarse document type for a soft query/document compatibility signal."""
        if _contains_any(header_blob, ("bieu mau", "mau don", "don de nghi")):
            return "form"
        if _contains_any(header_blob, ("quy che", "quy dinh", "quy trinh")):
            return "regulation"
        if _contains_any(header_blob, ("dang ky hoc phan", "dang ky mon hoc", "lich dang ky")):
            return "schedule_or_notice"
        if "quyet dinh" in header_blob:
            return "decision"
        if _contains_any(header_blob, ("thong bao", "huong dan")):
            return "notice"
        return None

    @staticmethod
    def _major_labels(meta: dict, topic: str | None) -> set[str]:
        """Return structure-aware major labels for tuition; broad terms otherwise."""
        if topic == "tuition" and meta.get("major_structure_detected"):
            return set(meta.get("major_contexts") or ())
        return set(meta.get("majors") or ())

    def _metadata_weight_for_plan(self, plan: dict) -> float:
        # Strongly boost a narrow, exact topic+major+year intersection. For
        # open-ended newest queries, keep recency as a softer signal.
        has_year = bool(plan.get("compare_years") or plan.get("years"))
        if plan.get("topic") and plan.get("major") and has_year:
            return 2.20
        if plan.get("topic") and plan.get("major"):
            return 1.55
        if plan.get("topic") and has_year:
            return 1.45
        if plan.get("topic") in {"admission_methods", "admission_dossier", "transcript_service", "scholarship_criteria"}:
            return 1.45 if plan.get("topic") == "scholarship_criteria" else 1.35
        if plan.get("topic") and plan.get("newest"):
            return 0.75
        return self.metadata_list_weight

    def _metadata_candidates(self, plan: dict, allowed: set[int]) -> list[int]:
        topic = plan.get("topic")
        major = plan.get("major")
        years = plan.get("compare_years") or plan.get("years") or []
        newest = bool(plan.get("newest"))
        if not topic:
            return []

        pool = set(self._topic_index.get(topic, set())) & allowed
        if plan.get("new_high_school_applicant"):
            admission_docs = {
                i for i, meta in enumerate(self._metadata)
                if i in allowed and meta.get("new_high_school_admission_doc")
            }
            pool |= admission_docs
        if topic == "admission_methods" and (plan.get("level") == "undergraduate" or plan.get("admission_overview")):
            # Prefer official regular-undergraduate notices when they exist.
            # Some second-degree/VLVH pages have missing level/mode metadata, so
            # their explicit path/title markers must also exclude them.
            excluded_tracks = (
                "van bang 2", "lien thong", "vua lam vua hoc", "tu xa",
                "thac si", "tien si", "dao tao tu xa",
            )
            regular_pool = {
                i for i in pool
                if self._metadata[i].get("doc_level") in {None, "undergraduate"}
                and self._metadata[i].get("training_mode") in {None, "regular"}
                and not _contains_any(self._metadata[i].get("header", ""), excluded_tracks)
            }
            if any(self._metadata[i].get("new_high_school_admission_doc") for i in regular_pool):
                pool = regular_pool
        if topic == "scholarship_criteria":
            criteria_pool = {i for i in pool if self._metadata[i].get("scholarship_criteria_evidence")}
            if criteria_pool:
                pool = criteria_pool
        if major and topic == "tuition":
            major_pool = {
                i for i in pool
                if major in self._major_labels(self._metadata[i], topic)
            }
            exact_major = major_pool
            # Do not discard all topic candidates if the corpus lacks a precise
            # mention in a particular chunk; retain the broader topic pool.
            if exact_major:
                pool = exact_major
        if years:
            year_pool = set().union(*(self._year_index.get(y, set()) for y in years)) & allowed
            exact_year = pool & year_pool
            if exact_year:
                pool = exact_year
        requested_cohorts = set(plan.get("cohorts") or [])
        if requested_cohorts:
            cohort_pool = {i for i in pool if self._metadata[i].get("cohorts", set()) & requested_cohorts}
            if cohort_pool:
                pool = cohort_pool

        if not pool:
            return []

        def priority(ci: int):
            meta = self._metadata[ci]
            score = 0.0
            if topic in meta["topics"]:
                score += 4.0
            if major and major in self._major_labels(meta, topic):
                score += 3.0
            if topic == "tuition" and meta.get("fee_table_evidence"):
                score += 1.8
            if topic == "admission_methods":
                if meta.get("admission_method_evidence"):
                    score += 4.0
                if meta.get("new_high_school_admission_doc"):
                    score += 4.5
            if topic == "admission_dossier":
                if meta.get("new_high_school_admission_doc"):
                    # For a THPT graduate, the current regular-undergraduate
                    # admissions notice is the safest anchor. Keep it above
                    # old-cohort, supplementary, or second-degree documents.
                    score += 12.0
                if meta.get("admission_dossier_evidence"):
                    score += 2.5
            if topic == "transcript_service" and meta.get("transcript_service_evidence"):
                score += 4.0
            if topic == "scholarship_criteria":
                if meta.get("scholarship_criteria_evidence"):
                    score += 12.0
                if "daotao/thong-bao/" in str(self.rows[ci].get("file", "")):
                    score += 2.0
            if topic == "admission_methods" and plan.get("admission_overview"):
                if meta.get("new_high_school_admission_doc"):
                    score += 8.0
            if years:
                if meta["year"] in years:
                    score += 2.0
                if any(y in meta["title"] for y in years):
                    score += 1.5
                if any(y in meta["text"][:1200] for y in years):
                    score += 0.4
            if plan.get("level") and meta["doc_level"] == plan["level"]:
                score += 1.0
            if plan.get("training_mode") and meta["training_mode"] == plan["training_mode"]:
                score += 0.5
            if plan.get("doc_type") and meta.get("document_type") == plan["doc_type"]:
                score += 0.7
            if plan.get("cohorts") and meta.get("cohorts", set()) & set(plan["cohorts"]):
                score += 1.5
            d = meta["date"]
            # A recency preference is a soft ordering only; no validity is inferred.
            recency = d.toordinal() if d else 0
            return (recency if newest else score, score, recency, -ci)

        ranked = sorted(pool, key=priority, reverse=True)
        return ranked[: self.meta_candidate_cap]

    # ------------------------------------------------------------------
    # Metadata-aware re-ranking, RRF, and facet coverage
    # ------------------------------------------------------------------
    def _metadata_score(self, ci: int, plan: dict, recency_rank: dict[int, float]) -> tuple[float, dict]:
        meta = self._metadata[ci]
        value = 0.50
        features = {}

        years = plan.get("compare_years") or plan.get("years") or []
        year_strength = 0.0
        if years:
            if meta["year"] in years:
                year_strength = max(year_strength, 1.0)
            if any(year in meta["title"] for year in years):
                year_strength = max(year_strength, 1.0)
            elif any(year in meta["text"][:1600] for year in years):
                year_strength = max(year_strength, 0.55)
            value += 0.14 * year_strength
            features["year_match"] = year_strength

        if plan.get("topic"):
            topic_match = plan["topic"] in meta["topics"]
            if topic_match:
                value += 0.10
            features["topic_match"] = topic_match

        if plan.get("major"):
            major_match = plan["major"] in self._major_labels(meta, plan.get("topic"))
            if major_match:
                value += 0.12
            elif plan.get("topic") == "tuition":
                value -= 0.12
            features["major_match"] = major_match

        if plan.get("topic") == "tuition":
            fee_table = bool(meta.get("fee_table_evidence"))
            value += 0.16 if fee_table else -0.04
            features["fee_table_evidence"] = fee_table
        if plan.get("topic") == "admission_methods":
            feature = bool(meta.get("admission_method_evidence"))
            eligibility = bool(meta.get("new_high_school_admission_doc"))
            value += 0.18 if feature else -0.03
            value += 0.10 if eligibility else 0.0
            features["admission_method_evidence"] = feature
            features["new_high_school_admission_doc"] = eligibility
        if plan.get("topic") == "admission_dossier":
            feature = bool(meta.get("admission_dossier_evidence") or meta.get("new_high_school_admission_doc"))
            value += 0.18 if feature else -0.03
            features["admission_dossier_or_eligibility_evidence"] = feature
        if plan.get("topic") == "transcript_service":
            feature = bool(meta.get("transcript_service_evidence"))
            value += 0.20 if feature else -0.04
            features["transcript_service_evidence"] = feature
        if plan.get("topic") == "scholarship_criteria":
            feature = bool(meta.get("scholarship_criteria_evidence"))
            value += 0.22 if feature else -0.12
            features["scholarship_criteria_evidence"] = feature
        if plan.get("topic") == "admission_methods" and plan.get("admission_overview"):
            feature = bool(meta.get("new_high_school_admission_doc"))
            value += 0.20 if feature else -0.08
            features["new_high_school_admission_doc"] = feature

        requested_level = plan.get("level")
        if requested_level and meta["doc_level"]:
            if requested_level == meta["doc_level"]:
                value += 0.10
                features["level_match"] = "match"
            else:
                value -= 0.38
                features["level_match"] = "mismatch"

        requested_mode = plan.get("training_mode")
        if requested_mode and meta["training_mode"]:
            if requested_mode == meta["training_mode"]:
                value += 0.06
                features["training_mode_match"] = "match"
            else:
                value -= 0.30
                features["training_mode_match"] = "mismatch"

        if plan.get("doc_type") and meta.get("document_type"):
            doc_type_match = meta["document_type"] == plan["doc_type"]
            value += 0.08 if doc_type_match else -0.08
            features["document_type_match"] = doc_type_match

        if plan.get("cohorts"):
            cohort_match = bool(meta.get("cohorts", set()) & set(plan["cohorts"]))
            value += 0.10 if cohort_match else -0.12
            features["cohort_match"] = cohort_match

        if plan.get("newest"):
            recency = recency_rank.get(ci, 0.0)
            value += 0.10 * recency
            features["recency_rank"] = round(recency, 4)

        return max(0.0, min(1.0, value)), features

    def _facet_candidate_strength(self, ci: int, year: str, plan: dict) -> int:
        meta = self._metadata[ci]
        if plan.get("topic") and plan["topic"] not in meta["topics"]:
            return 0
        if plan.get("major") and plan["major"] not in self._major_labels(meta, plan.get("topic")):
            return 0
        strength = self._year_match_strength(ci, year)
        if not strength:
            return 0
        # A candidate that matches topic and major is preferable to a chunk
        # that merely mentions the requested year somewhere in its body.
        if plan.get("topic"):
            strength += 3
        if plan.get("major"):
            strength += 3
        if plan.get("level") and meta.get("doc_level") == plan["level"]:
            strength += 1
        return strength

    def _promote_topic_major_facets(self, ranked: list[int], all_candidates: list[int], plan: dict,
                                    final_scores: dict[int, float], topk: int) -> list[int]:
        """Preserve topic+major evidence, including separate cohort fee tables."""
        topic = plan.get("topic")
        major = plan.get("major")
        if not topic or not major:
            return ranked[:topk]
        matches = [
            ci for ci in all_candidates
            if topic in self._metadata[ci]["topics"]
            and major in self._major_labels(self._metadata[ci], topic)
        ]
        if not matches:
            return ranked[:topk]
        years = plan.get("compare_years") or plan.get("years") or []

        def priority(ci: int):
            meta = self._metadata[ci]
            year_match = int(meta["year"] in years or any(y in meta["title"] for y in years)) if years else 0
            table_value_chunk = int(bool(meta.get("major_contexts")) and bool(re.search(r"\d[.,]?\d{2,}", meta["text"])))
            fee_table = int(bool(meta.get("fee_table_evidence")))
            inherited_value_chunk = int(bool(meta.get("major_inherited")) and table_value_chunk)
            heading_only = int(bool(meta.get("major_heading")) and not table_value_chunk)
            specificity = -len(meta.get("cohorts", set())) if meta.get("cohorts") else -99
            return (year_match, fee_table, inherited_value_chunk, table_value_chunk, specificity, -heading_only, final_scores.get(ci, 0.0))

        requested_cohorts = set(plan.get("cohorts") or [])
        cohort_groups: dict[str, list[int]] = defaultdict(list)
        for ci in matches:
            meta_cohorts = self._metadata[ci].get("cohorts", set())
            if meta_cohorts:
                for cohort in meta_cohorts:
                    if not requested_cohorts or cohort in requested_cohorts:
                        cohort_groups[cohort].append(ci)
        promoted = []
        if cohort_groups:
            # Keep evidence for more than one cohort when the query omits a
            # cohort; fee amounts can differ by admission cohort.
            desired = sorted(requested_cohorts) if requested_cohorts else sorted(cohort_groups, reverse=True)
            for cohort in desired:
                group = cohort_groups.get(cohort, [])
                if group:
                    best = max(group, key=priority)
                    if best not in promoted:
                        promoted.append(best)
                if len(promoted) >= min(2, topk):
                    break
        if not promoted:
            promoted = [max(matches, key=priority)]
        merged = promoted + [ci for ci in ranked if ci not in promoted]
        return merged[:topk]

    def _promote_year_facets(self, ranked: list[int], all_candidates: list[int], plan: dict,
                             final_scores: dict[int, float], topk: int) -> list[int]:
        years = plan.get("compare_years") or []
        if len(years) < 2:
            return ranked[:topk]
        promoted = []
        missing = []
        for year in years:
            matches = [ci for ci in all_candidates if self._facet_candidate_strength(ci, year, plan) > 0]
            if not matches:
                # Fallback only to a topic match; never promote an unrelated
                # chunk solely because the year occurs in its body text.
                matches = [ci for ci in all_candidates
                           if (not plan.get("topic") or plan["topic"] in self._metadata[ci]["topics"])
                           and self._year_match_strength(ci, year) > 0]
            if not matches:
                missing.append(year)
                continue
            best = max(matches, key=lambda ci: (
                self._facet_candidate_strength(ci, year, plan),
                final_scores.get(ci, 0.0),
            ))
            if best not in promoted:
                promoted.append(best)
        merged = promoted + [ci for ci in ranked if ci not in promoted]
        plan["missing_year_facets"] = missing
        return merged[:topk]

    def _year_match_strength(self, ci: int, year: str) -> int:
        meta = self._metadata[ci]
        if meta["year"] == year:
            return 3
        # Do not treat the trailing year of an academic-year range such as
        # 2024-2025 as a publication/admission year 2025.
        standalone = re.compile(r"(?<![\d-])" + re.escape(year) + r"(?![\d-])")
        if standalone.search(meta["title"]):
            return 3
        if standalone.search(meta["text"][:2000]):
            return 1
        return 0

    @staticmethod
    def _rrf(rankings: list[tuple[str, list[int], float]], k: int) -> tuple[dict[int, float], dict[int, dict[str, int]]]:
        scores: dict[int, float] = defaultdict(float)
        ranks: dict[int, dict[str, int]] = defaultdict(dict)
        for name, indices, weight in rankings:
            for rank, ci in enumerate(indices, 1):
                scores[ci] += weight / (k + rank)
                ranks[ci][name] = rank
        return dict(scores), dict(ranks)

    def _rerank_candidates(self, question: str, candidates: list[int], rrf_scores: dict[int, float],
                           plan: dict, timings: dict | None) -> tuple[list[int], dict[int, float], dict]:
        if not candidates:
            return [], {}, {}
        started = time.perf_counter()
        rerank_scores: dict[int, float] = {}
        if self.mode == "hybrid":
            pairs = [[question, self.rows[ci]["title"] + "\n" + self.rows[ci]["text"]] for ci in candidates]
            raw_scores = self._get_reranker().compute_score(pairs, normalize=True)
            if isinstance(raw_scores, (float, int)):
                raw_scores = [float(raw_scores)]
            if len(raw_scores) != len(candidates):
                raise RuntimeError("Reranker trả về số điểm không khớp số ứng viên")
            rerank_scores = {ci: float(score) for ci, score in zip(candidates, raw_scores)}
        if timings is not None and self.mode == "hybrid":
            timings["Reranker"] = time.perf_counter() - started

        max_rrf = max(rrf_scores.values(), default=1.0) or 1.0
        weight_total = self.reranker_weight + self.rrf_weight + self.metadata_weight
        if weight_total <= 0:
            weight_total = 1.0
        ordered_dates = sorted(
            (self._metadata[ci]["date"].toordinal(), ci)
            for ci in candidates if self._metadata[ci]["date"] is not None
        )
        if ordered_dates:
            low, high = ordered_dates[0][0], ordered_dates[-1][0]
            recency_rank = {
                ci: ((ordinal - low) / (high - low) if high > low else 0.5)
                for ordinal, ci in ordered_dates
            }
        else:
            recency_rank = {}

        final_scores: dict[int, float] = {}
        details = {}
        for ci in candidates:
            rrf_norm = rrf_scores.get(ci, 0.0) / max_rrf
            meta_score, features = self._metadata_score(ci, plan, recency_rank)
            if self.mode == "hybrid":
                rr = max(0.0, min(1.0, rerank_scores.get(ci, 0.0)))
                final = ((self.reranker_weight / weight_total) * rr
                         + (self.rrf_weight / weight_total) * rrf_norm
                         + (self.metadata_weight / weight_total) * meta_score)
            else:
                rank_weight = max(0.0, 1.0 - self.metadata_weight)
                final = rank_weight * rrf_norm + self.metadata_weight * meta_score
            final_scores[ci] = final
            details[ci] = {
                "rrf_score": rrf_scores.get(ci, 0.0),
                "rrf_normalized": rrf_norm,
                "reranker_score": rerank_scores.get(ci),
                "metadata_score": meta_score,
                "metadata_features": features,
                "final_score": final,
            }
        ranked = sorted(candidates, key=lambda ci: final_scores[ci], reverse=True)
        return ranked, final_scores, details

    # ------------------------------------------------------------------
    # Public API: same signature/return type as Retriever 7.5.0
    # ------------------------------------------------------------------
    def _is_current_policy_query(self, plan):
        return (plan.get("topic") in {"graduation", "leave_of_absence", "regulation", "scholarship_criteria", "course_registration"}
                and not _contains_any(plan.get("normalized", ""), ("lich su", "gioi thieu sach", "trong sach", "truoc day")))

    def _source_compatible(self, ci, plan):
        info = self.source_context_index.documents[self.rows[ci]["file"]]
        if self._is_current_policy_query(plan) and info["documentary_role"] == "historical_reference":
            return False
        return True

    def _quality_anchors(self, plan, allowed, scope):
        """Protect evidence for the requested field, not a mere year/major word.

        These units are selected from the existing corpus.  They do not bypass
        source scope, the context budget or exact-document-number validation.
        Recomputed for the original question before packing, so a supplemental
        query cannot displace a method/table already needed by the user.
        """
        anchors = []
        views = {}
        reasons = {}
        topic = plan.get("topic")

        def add(ci, reason, view=None):
            if ci not in allowed or not self._source_compatible(ci, plan):
                return
            if ci not in anchors:
                anchors.append(ci)
            reasons.setdefault(ci, []).append(reason)
            if view:
                views[ci] = {k: v for k, v in view.items() if k != "primary_index"}

        if topic == "tuition" and plan.get("major"):
            terms = MAJOR_PATTERNS.get(plan["major"], ())
            include_costs = _contains_any(plan.get("normalized", ""), ("tong", "chi phi", "le phi", "bhyt", "bao hiem y te"))
            for ci in self._annual_fee_anchors(plan, allowed, scope):
                records = fee_table_rows(self.rows[ci], terms, scope)
                view = self.source_context_index.annual_fee_view(ci, records, terms, include_costs=include_costs) if records else None
                add(ci, "intake_fee_or_policy_for_year:" + str(self.rows[ci].get("year", "")), view)
            tables = self.source_context_index.select_credit_tables(plan, allowed)
            chosen = []
            seen = set()
            for table in tables:
                # A standalone intake-price question should not prioritize a
                # different year's continuing-student credit schedule.
                info = self.source_context_index.documents[table["file"]]
                requested = plan.get("compare_years") or plan.get("years") or []
                if requested and not plan.get("academic_years") and info["publication_year"] not in requested:
                    continue
                key = (tuple(table["intake_years"]), tuple(table["cohorts"]), tuple(map(tuple, info["academic_years"])))
                if key in seen:
                    continue
                seen.add(key)
                chosen.append(table)
                if len(chosen) >= (len(plan.get("intake_years") or []) or 2):
                    break
            for table in chosen:
                add(table["primary_index"], "exact_cohort_major_credit_table", self.source_context_index.credit_view(table))

        if topic == "admission_methods":
            pool = [ci for ci in allowed if self._metadata[ci].get("admission_method_evidence")]
            requested_level = plan.get("level")
            requested_mode = plan.get("training_mode")
            if requested_level == "undergraduate" or plan.get("admission_overview"):
                pool = [ci for ci in pool if not _contains_any(self._metadata[ci]["header"],
                        ("thac si", "tien si", "van bang 2", "vua lam vua hoc", "lien thong", "tu xa"))
                        and self._metadata[ci].get("doc_level") in {None, "undergraduate"}]
            elif requested_level:
                pool = [ci for ci in pool if self._metadata[ci].get("doc_level") in {None, requested_level}]
            if requested_mode:
                pool = [ci for ci in pool if self._metadata[ci].get("training_mode") in {None, requested_mode}]
            years = plan.get("compare_years") or plan.get("years") or []
            if not years and pool:
                years = [max(self._metadata[ci].get("year", "") for ci in pool if self._metadata[ci].get("year"))]
            for year in years[:MAX_YEARS]:
                exact = [ci for ci in pool if self._metadata[ci].get("year") == year]
                if not exact:
                    continue
                def priority(ci):
                    meta = self._metadata[ci]
                    raw = normalize(self.rows[ci].get("text", ""))
                    return (bool(meta.get("new_high_school_admission_doc")),
                            "thong bao tuyen sinh dai hoc chinh quy" in meta["title"],
                            len(re.findall(r"phuong thuc\s*\d", raw)),
                            meta.get("date") or date.min, -int(self.rows[ci].get("chunk_idx", 0)))
                best = max(exact, key=priority)
                add(best, "admission_methods_for_year:" + year)

        if topic == "course_registration":
            support, _ = self._schedule_support_candidates(plan, allowed)
            for ci in support:
                add(ci, "registration_scope_and_complete_window")

        if topic in {"graduation", "leave_of_absence", "regulation"}:
            q = plan.get("normalized", "")
            transition = topic == "regulation" and (
                _contains_any(q, ("ap dung", "chuyen tiep", "khoa", "ban nao", "co loi hon")) or plan.get("intake_years"))
            pattern = (r"Điều\s+\d+\.\s*Điều khoản chuyển tiếp" if transition else
                       r"Điều\s+\d+\.\s*Công nhận tốt nghiệp" if topic == "graduation" else
                       r"Điều\s+\d+\.\s*Nghỉ học tạm thời" if topic == "leave_of_absence" else None)
            if pattern:
                docs = []
                for file, info in self.source_context_index.documents.items():
                    if info["documentary_role"] != "institution_training_regulation":
                        continue
                    cis = self.source_context_index.files[file]
                    if cis[0] not in allowed or _contains_any(normalize(self.rows[cis[0]].get("title", "")), ("thac si", "tien si")):
                        continue
                    view = self.source_context_index.article_view(file, pattern, max_body_chars=6000 if transition else 3300)
                    if view is None:
                        continue
                    start_year = info.get("intake_start_year")
                    intake = plan.get("intake_years") or []
                    # Preserve a newer transition document below even if its
                    # main rules apply only to later cohorts.
                    if intake and start_year and not transition and min(intake) < start_year:
                        continue
                    year = info.get("issued_year") or info.get("publication_year") or ""
                    docs.append((year, info.get("documentary_role"), file, view))
                docs.sort(key=lambda entry: (
                    bool(self.source_context_index.documents[entry[2]].get("issued_year")),
                    entry[0], self.rows[entry[3]["primary_index"]].get("site") == "daotao"), reverse=True)
                seen_versions = set()
                for year, _, file, view in docs:
                    if year in seen_versions:
                        continue
                    seen_versions.add(year)
                    add(view["primary_index"], "policy_article_with_applicability", view)
                    if transition or plan.get("intake_years") or len(seen_versions) >= 2:
                        break
                if not transition and plan.get("intake_years"):
                    # Version applicability is a separate required fact. A
                    # historical full text is not proof it governs this cohort.
                    candidates = []
                    for file, info in self.source_context_index.documents.items():
                        if info["documentary_role"] != "institution_training_regulation":
                            continue
                        for ci in info["header_indices"]:
                            raw = normalize(self.rows[ci].get("text", ""))
                            if ci in allowed and "dieu khoan chuyen tiep" in raw and "khoa tuyen sinh" in raw:
                                candidates.append((info.get("issued_year") or info.get("publication_year") or "", ci))
                    if candidates:
                        add(max(candidates)[1], "cohort_transition_scope")

        if topic in {"scholarship", "scholarship_criteria"}:
            q = plan.get("normalized", "")
            requested_types = [term for term in ("khuyen khich hoc tap", "toan phan", "gia dinh") if term in q]
            # Initial eligibility and continuation are different facts; give
            # each requested policy a source-bearing anchor when one exists.
            years = plan.get("years") or []
            for scholarship_type in requested_types:
                matches = []
                for ci in allowed:
                    meta = self._metadata[ci]
                    raw = normalize(self.rows[ci].get("text", ""))
                    if scholarship_type not in raw or not _contains_any(meta["header"], ("hoc bong", "chinh sach")):
                        continue
                    if not _contains_any(meta["title"], ("chinh sach hoc bong", "xet duy tri hoc bong", "xet hoc bong", "quy dinh hoc bong")):
                        continue
                    if not _contains_any(raw, ("dieu kien", "doi tuong", "sinh vien", "diem trung binh")):
                        continue
                    if years and meta.get("year") not in years:
                        continue
                    matches.append(ci)
                if not matches:
                    continue
                for maintenance in (False, True):
                    if maintenance:
                        pool = [ci for ci in matches if "duy tri" in self._metadata[ci]["title"] or
                                "dieu kien duy tri" in normalize(self.rows[ci].get("text", ""))]
                    else:
                        # A table of contents can mention every scholarship;
                        # its generic eligibility paragraph is not proof of
                        # the eligibility for a particular named type.
                        pool = [ci for ci in matches if re.search(
                            re.escape(scholarship_type) + r"(?:(?!hoc bong).){0,150}\bdoi tuong ap dung\b",
                            normalize(self.rows[ci].get("text", "")))]
                    if not pool:
                        continue
                    best = max(pool, key=lambda ci: (
                        "xet duy tri hoc bong" in self._metadata[ci]["title"] if maintenance else "chinh sach hoc bong" in self._metadata[ci]["title"],
                        "doi tuong" in normalize(self.rows[ci].get("text", "")) if not maintenance else "diem trung binh" in normalize(self.rows[ci].get("text", "")),
                        self._metadata[ci].get("date") or date.min,
                        -int(self.rows[ci].get("chunk_idx", 0))))
                    add(best, "scholarship_" + ("maintenance:" if maintenance else "eligibility:") + scholarship_type)

        if topic == "transcript_service":
            candidates = [ci for ci in allowed if self._metadata[ci].get("transcript_service_evidence")]
            candidates += [ci for ci in allowed if "in bảng điểm" in self.rows[ci].get("text", "").lower()
                           and "bước" in self.rows[ci].get("text", "").lower()]
            candidates = list(dict.fromkeys(candidates))
            if candidates:
                latest = max(self._metadata[ci].get("year", "") for ci in candidates)
                candidates = [ci for ci in candidates if self._metadata[ci].get("year") == latest]
                candidates.sort(key=lambda ci: (_contains_any(normalize(self.rows[ci].get("text", "")), ("buoc 1", "buoc 2", "nop le phi", "nhan bang diem")),
                                                -int(self.rows[ci].get("chunk_idx", 0))), reverse=True)
                for ci in candidates[:2]:
                    file = self.rows[ci]["file"]
                    view = self.source_context_index.article_view(
                        file, r"\b\d+\.\s*Quy trình in bảng điểm", max_body_chars=2500, include_scope=False,
                        following_pattern=r"\b\d+\.\s*Quy trình")
                    if view:
                        view["source_context"]["kind"] = "sourced_procedure_section"
                        add(view["primary_index"], "transcript_procedure", view)
                    else:
                        add(ci, "transcript_service_reference")

        self._quality_views[scope] = views
        self._quality_anchor_reasons[scope] = reasons
        if re.search(r"(?:quyet dinh|thong tu|nghi dinh)\s+(?:so\s+)?\d+", plan.get("normalized", "")):
            anchors = self._prioritize_scope(plan.get("original", ""), anchors, allowed)
            self._quality_views[scope] = {ci: view for ci, view in views.items() if ci in anchors}
            self._quality_anchor_reasons[scope] = {ci: reason for ci, reason in reasons.items() if ci in anchors}
        return anchors

    def _schedule_support_candidates(self, plan: dict, allowed: set[int]) -> tuple[list[int], dict]:
        """For the latest registration notice, retain the closest upcoming date evidence.

        This is not a validity claim: it selects the latest published notice and
        then carries its nearest future date rows into retrieval/context. The LLM
        is instructed to report expired and upcoming dates separately.
        """
        if plan.get("topic") != "course_registration" or not (plan.get("newest") or plan.get("academic_years") or plan.get("years")):
            return [], {}
        topical = [i for i in allowed if "course_registration" in self._metadata[i].get("topics", set())]
        if plan.get("academic_years"):
            requested = {tuple(x) for x in plan["academic_years"]}
            topical = [i for i in topical if requested.intersection(tuple(x) for x in self.source_context_index.documents[self.rows[i]["file"]]["academic_years"])]
        if plan.get("semester"):
            topical = [i for i in topical if self.source_context_index.documents[self.rows[i]["file"]].get("semester") == plan["semester"]]
        dated = [(self._metadata[i].get("date"), i) for i in topical if self._metadata[i].get("date")]
        if not dated:
            return [], {}
        latest = max(d for d, _ in dated)
        latest_files = {self.rows[i]["file"] for d, i in dated if d == latest}
        file_indices = [i for i, row in enumerate(self.rows) if i in allowed and row.get("file") in latest_files]
        today = _local_today()
        date_map = {i: _dates_in_text(self.rows[i].get("text", "")) for i in file_indices}
        future = [(d, i) for i, dates in date_map.items() for d in dates if d >= today]
        closest = min((d for d, _ in future), default=None)
        future_chunks = sorted({i for d, i in future if d == closest}, key=lambda i: int(self.rows[i].get("chunk_idx", 0))) if closest else []
        # The first chunk holds the official scope and original registration table.
        opening_chunks = [i for i in file_indices if int(self.rows[i].get("chunk_idx", 0)) == 0]
        window_chunks = [i for i in file_indices if len(date_map[i]) >= 2 and _contains_any(normalize(self.rows[i].get("text", "")),
                         ("nop don", "dang ky bo sung", "dang ky hoc phan bo sung", "dang ky huy hoc phan"))]
        ordered = list(dict.fromkeys(opening_chunks + window_chunks + future_chunks))
        return ordered, {
            "latest_publication_date": latest.isoformat(),
            "latest_files": sorted(latest_files),
            "as_of_date": today.isoformat(),
            "nearest_upcoming_date": closest.isoformat() if closest else None,
            "support_chunk_ids": [self.rows[i]["chunk_id"] for i in ordered],
        }

    def _annual_fee_anchors(self, plan, allowed, scope):
        """Select one labeled intake table per year, else one exact intake policy.
        Ranking never treats a scholarship amount as the base fee.
        """
        if plan.get("topic") != "tuition" or not plan.get("major") or plan.get("academic_years"):
            return []
        terms = MAJOR_PATTERNS.get(plan["major"], ())
        anchors = []
        for year in (plan.get("compare_years") or plan.get("years") or [])[:MAX_YEARS]:
            tables, policies = [], []
            for ci in sorted(set(self._year_index.get(year, set())) & allowed):
                row = self.rows[ci]
                if str(row.get("year") or "") != year:
                    continue
                if intake_notice(row, year) and fee_table_rows(row, terms, scope):
                    tables.append(ci)
                elif support_lines(row, year):
                    policies.append(ci)
            if tables:
                anchors.append(tables[0])
            elif policies:
                anchors.append(policies[0])
        return list(dict.fromkeys(anchors))

    def retrieve(self, question, topk=10, qvec=None, timings=None, scope=None):
        if topk < 1:
            raise ValueError("topk phải lớn hơn 0")
        scope = scope or self._resolve_scope(question)

        # Preserve the existing special route for private student lists. This
        # path deliberately does not broaden retrieval over protected records.
        qnorm = normalize(question)
        if re.search(r"danh sach.*(?:sinh vien|hoc vien)", qnorm):
            return super().retrieve(question, topk=topk, qvec=qvec, timings=timings, scope=scope)

        if scope == BOTH:
            if self.store is not None and qvec is None:
                started = time.perf_counter()
                qvec = self._embed_query(question)
                if timings is not None:
                    timings["Embedding câu hỏi"] = timings.get("Embedding câu hỏi", 0.0) + time.perf_counter() - started
            main_timing, camau_timing = {}, {}
            first, _ = self.retrieve(question, (topk + 1) // 2, qvec, main_timing, MAIN)
            main_trace = dict(self.last_trace)
            second, _ = self.retrieve(question, max(1, topk // 2), qvec, camau_timing, CAMAU)
            camau_trace = dict(self.last_trace)
            if timings is not None:
                for key in set(main_timing) | set(camau_timing):
                    timings[key] = timings.get(key, 0.0) + main_timing.get(key, 0.0) + camau_timing.get(key, 0.0)
            combined = {
                "version": self.VERSION, "scope": BOTH,
                "main": main_trace, "camau": camau_trace,
                "final_chunk_ids": [self.rows[ci]["chunk_id"] for ci in interleave(first, second)[:topk]],
            }
            self.last_trace = combined
            self.last_trace_history.append(combined)
            self.last_trace_history = self.last_trace_history[-8:]
            return interleave(first, second)[:topk], None

        allowed = self.campuses.get(scope)
        if allowed is None or not allowed:
            return [], None

        plan_started = time.perf_counter()
        plan = self.analyze_query(question)
        self._query_plans[scope] = plan
        if timings is not None:
            timings["Phân tích truy vấn Retrieval"] = timings.get("Phân tích truy vấn Retrieval", 0.0) + time.perf_counter() - plan_started

        rankings: list[tuple[str, list[int], float]] = []
        bm25_elapsed = 0.0
        vector_elapsed = 0.0
        embedding_elapsed = 0.0

        search_queries = [("original", question, 1.0)]
        for index, subquery in enumerate(plan.get("decomposed_queries", []), 1):
            search_queries.append((f"year_{index}", subquery, self.decomposition_weight))

        query_vectors = {"original": qvec} if qvec is not None else {}
        query_records = []
        for label, search_query, weight in search_queries:
            record = {"label": label, "query": search_query, "weight": weight}
            if self.mode in {"bm25", "hybrid"}:
                started = time.perf_counter()
                limit = 30 if label == "original" else 20
                bm = self._bm25_expanded(search_query, topk=limit, allowed=allowed)
                bm25_elapsed += time.perf_counter() - started
                rankings.append((f"bm25_{label}", bm, weight))
                record["bm25_count"] = len(bm)
                record["bm25_top_ids"] = [self.rows[ci]["chunk_id"] for ci in bm[:10]]
            if self.mode in {"vector", "hybrid"} and label == "original":
                # Semantic search runs once on the original query. Year-specific
                # subqueries are sent to BM25 only: this preserves exact year
                # signals without paying for extra BGE-M3 inference calls.
                if label not in query_vectors or query_vectors[label] is None:
                    started = time.perf_counter()
                    query_vectors[label] = self._embed_query(search_query)
                    embedding_elapsed += time.perf_counter() - started
                started = time.perf_counter()
                vec_pairs = self.store.search(query_vectors[label], topk=30, allowed=allowed)
                vec = [ci for ci, _ in vec_pairs]
                vector_elapsed += time.perf_counter() - started
                rankings.append((f"vector_{label}", vec, weight))
                record["vector_count"] = len(vec)
                record["vector_top_ids"] = [self.rows[ci]["chunk_id"] for ci in vec[:10]]
            elif self.mode in {"vector", "hybrid"}:
                record["vector_count"] = 0
                record["vector_skipped"] = "Year decomposition uses BM25 only to avoid extra embedding calls"
            query_records.append(record)

        meta_started = time.perf_counter()
        meta_candidates = self._metadata_candidates(plan, allowed)
        metadata_list_weight = self._metadata_weight_for_plan(plan)
        if meta_candidates:
            rankings.append(("metadata_candidates", meta_candidates, metadata_list_weight))
        meta_elapsed = time.perf_counter() - meta_started

        fusion_started = time.perf_counter()
        rrf_scores, candidate_ranks = self._rrf(rankings, self.rrf_k)
        candidate_order = sorted(rrf_scores, key=lambda ci: rrf_scores[ci], reverse=True)
        # Keep high-signal metadata candidates and year facets even when the
        # raw retrieval lists are crowded. The cap is a safety bound for CUDA.
        annual_anchors = self._annual_fee_anchors(plan, allowed, scope)
        quality_anchors = self._quality_anchors(plan, allowed, scope)
        candidate_order = list(dict.fromkeys(quality_anchors + annual_anchors + candidate_order))[: self.candidate_cap]
        candidate_order = [ci for ci in candidate_order if self._source_compatible(ci, plan)]

        # Do not mix explicitly requested training modes/levels when matching
        # records exist. Unknown metadata remains eligible as a fallback.
        if plan.get("training_mode"):
            matching = [ci for ci in candidate_order if self._metadata[ci].get("training_mode") in {None, plan["training_mode"]}]
            if any(self._metadata[ci].get("training_mode") == plan["training_mode"] for ci in candidate_order):
                candidate_order = matching
        if plan.get("level"):
            matching = [ci for ci in candidate_order if self._metadata[ci].get("doc_level") in {None, plan["level"]}]
            if any(self._metadata[ci].get("doc_level") == plan["level"] for ci in candidate_order):
                candidate_order = matching
        if plan.get("topic") == "admission_methods" and (plan.get("level") == "undergraduate" or plan.get("admission_overview")):
            # The newest publication is not necessarily the newest general
            # undergraduate intake notice: a newer VB2 page may otherwise
            # suppress the current regular-admission notice.
            excluded_tracks = (
                "van bang 2", "lien thong", "vua lam vua hoc", "tu xa",
                "thac si", "tien si", "dao tao tu xa",
            )
            compatible = [
                ci for ci in candidate_order
                if self._metadata[ci].get("doc_level") in {None, "undergraduate"}
                and self._metadata[ci].get("training_mode") in {None, "regular"}
                and not _contains_any(self._metadata[ci].get("header", ""), excluded_tracks)
            ]
            if any(self._metadata[ci].get("new_high_school_admission_doc") for ci in compatible):
                candidate_order = compatible
        if plan.get("new_high_school_applicant"):
            # New THPT applicants should not receive VLVH/bridge/distance or
            # second-degree documents as if they were standard new-student
            # requirements. Some source pages omit training_mode metadata,
            # so inspect the normalized title/path as a second guard.
            excluded_tracks = (
                "vua lam vua hoc", "lien thong", "tu xa", "van bang 2",
                "da co bang tot nghiep dai hoc", "dao tao thuong xuyen",
            )
            compatible = [
                ci for ci in candidate_order
                if self._metadata[ci].get("training_mode") in {None, "regular"}
                and not _contains_any(self._metadata[ci].get("header", ""), excluded_tracks)
            ]
            if compatible:
                candidate_order = compatible

        # For the newest registration notice, inject the opening scope/table
        # and the nearest upcoming date row even if the latter was not in BM25's
        # first candidate window (e.g. a supplemental period at the end of a file).
        schedule_support, schedule_selection = self._schedule_support_candidates(plan, allowed)
        if schedule_support:
            candidate_order = list(dict.fromkeys(schedule_support + candidate_order))[: max(self.candidate_cap, len(schedule_support))]

        # For tuition-by-major questions, fee tables carrying the requested
        # major are stronger evidence than generic notices which merely mention
        # tuition (for example, a postgraduate tuition paragraph). When such
        # rows exist, keep them as retrieval candidates; their adjacent chunks
        # are restored by prepare_context() for headers and table continuity.
        if plan.get("topic") == "tuition" and plan.get("major"):
            fee_major_matches = [
                ci for ci in candidate_order
                if self._metadata[ci].get("fee_table_evidence")
                and plan["major"] in self._major_labels(self._metadata[ci], "tuition")
            ]
            if fee_major_matches:
                candidate_order = fee_major_matches
            else:
                structured_matches = [
                    ci for ci in candidate_order
                    if self._metadata[ci].get("major_structure_detected")
                    and plan["major"] in self._major_labels(self._metadata[ci], "tuition")
                ]
                if structured_matches:
                    candidate_order = [
                        ci for ci in candidate_order
                        if not self._metadata[ci].get("major_structure_detected")
                        or plan["major"] in self._major_labels(self._metadata[ci], "tuition")
                    ]

        # When a specific year is requested and the corpus has candidates for
        # that year, suppress clearly out-of-year fee notices. Keep chunks whose
        # body itself contains the requested year (including academic-year
        # labels), and retain unknown-year fallbacks rather than hard-filtering.
        requested_years = plan.get("compare_years") or plan.get("years") or []
        if plan.get("topic") == "tuition" and requested_years:
            exact_year_candidates = [
                ci for ci in candidate_order
                if any(self._year_match_strength(ci, year) >= 2 for year in requested_years)
            ]
            if exact_year_candidates:
                candidate_order = [
                    ci for ci in candidate_order
                    if any(self._year_match_strength(ci, year) > 0 for year in requested_years)
                    or not self._metadata[ci].get("year")
                ]

        # Restore only scope/year-checked intake anchors, including a policy when no numeric table exists.
        candidate_order = list(dict.fromkeys(quality_anchors + annual_anchors + candidate_order))[: self.candidate_cap]
        newest_selection = {}
        if plan.get("newest") and plan.get("topic"):
            topical = [ci for ci in candidate_order if plan["topic"] in self._metadata[ci]["topics"]]
            if plan.get("topic") == "admission_methods" and plan.get("admission_overview"):
                official_regular = [
                    ci for ci in topical
                    if self._metadata[ci].get("new_high_school_admission_doc")
                ]
                if official_regular:
                    topical = official_regular
            if plan.get("doc_type"):
                typed = [ci for ci in topical
                         if self._metadata[ci].get("document_type") == plan["doc_type"]]
                if typed:
                    topical = typed
            if plan.get("topic") == "admission_methods" and plan.get("admission_overview"):
                # For an unqualified “latest admissions” question, publication
                # recency across all documents would let a scholarship intake
                # notice or second-degree page hide the official regular-degree
                # admissions notice. Prefer the latest official THPT admission
                # notice, then apply recency within that document family.
                official_regular = [
                    ci for ci in topical
                    if self._metadata[ci].get("new_high_school_admission_doc")
                ]
                if official_regular:
                    topical = official_regular
            dated = [(self._metadata[ci]["date"], ci) for ci in topical if self._metadata[ci]["date"]]
            if dated:
                latest_date = max(d for d, _ in dated)
                latest_files = {self.rows[ci]["file"] for d, ci in dated if d == latest_date}
                if latest_files:
                    candidate_order = [ci for ci in candidate_order if self.rows[ci]["file"] in latest_files]
                    newest_selection = {
                        "latest_publication_date": latest_date.isoformat(),
                        "latest_files": sorted(latest_files),
                        "validity_inferred": False,
                    }
        fusion_elapsed = time.perf_counter() - fusion_started

        reranked, final_scores, score_details = self._rerank_candidates(
            question, candidate_order, rrf_scores, plan, timings
        )

        # Exact legal document numbers retain the strict behavior from 7.5.0.
        has_reference = bool(re.search(r"(?:quyet dinh|thong tu|nghi dinh)\s+(?:so\s+)?\d+", qnorm))
        if has_reference:
            reranked = self._prioritize_scope(question, reranked, allowed)
            if not reranked:
                return [], None

        if scope == MAIN and first_rector_question(question):
            leadership = [i for i in self.leadership if i in allowed]
            reranked = list(dict.fromkeys(leadership + reranked))

        ranked = self._promote_year_facets(
            reranked, candidate_order, plan, final_scores, topk
        )
        ranked = self._promote_topic_major_facets(
            ranked, candidate_order, plan, final_scores, topk
        )
        if schedule_support:
            ranked = list(dict.fromkeys(schedule_support + ranked))[:topk]
        if annual_anchors:
            ranked = list(dict.fromkeys(annual_anchors + ranked))[:topk]
        if quality_anchors:
            ranked = list(dict.fromkeys(quality_anchors + ranked))[:topk]
        plan["annual_fee_anchor_ids"] = [self.rows[ci]["chunk_id"] for ci in annual_anchors]
        plan["quality_anchor_ids"] = [self.rows[ci]["chunk_id"] for ci in quality_anchors]
        plan["quality_anchor_reasons"] = {self.rows[ci]["chunk_id"]: reasons for ci, reasons in self._quality_anchor_reasons.get(scope, {}).items()}
        qvec_for_score = qvec if qvec is not None else query_vectors.get("original")
        score = self.store.best_score(qvec_for_score, ranked) if self.store and qvec_for_score is not None and ranked else None

        if timings is not None:
            if bm25_elapsed:
                timings["BM25 mở rộng"] = timings.get("BM25 mở rộng", 0.0) + bm25_elapsed
            if embedding_elapsed:
                timings["Embedding truy vấn"] = timings.get("Embedding truy vấn", 0.0) + embedding_elapsed
            if vector_elapsed:
                timings["Vector Search"] = timings.get("Vector Search", 0.0) + vector_elapsed
            if meta_elapsed:
                timings["Metadata Retrieval"] = timings.get("Metadata Retrieval", 0.0) + meta_elapsed
            timings["RRF Fusion + xếp hạng"] = timings.get("RRF Fusion + xếp hạng", 0.0) + fusion_elapsed

        rank_debug = []
        for ci in ranked:
            meta = self._metadata[ci]
            detail = score_details.get(ci, {})
            rank_debug.append({
                "chunk_id": self.rows[ci]["chunk_id"],
                "title": self.rows[ci]["title"],
                "year": self.rows[ci].get("year"),
                "date": self.rows[ci].get("date"),
                "file": self.rows[ci]["file"],
                "rrf_score": detail.get("rrf_score"),
                "retrieval_ranks": candidate_ranks.get(ci, {}),
                "reranker_score": detail.get("reranker_score"),
                "metadata_score": detail.get("metadata_score"),
                "metadata_features": detail.get("metadata_features", {}),
                "final_score": detail.get("final_score"),
                "document_level": meta.get("doc_level"),
                "cohorts": sorted(meta.get("cohorts", set())),
                "major_contexts": sorted(meta.get("major_contexts", set())),
            })

        self.last_trace = {
            "version": self.VERSION,
            "scope": scope,
            "query_plan": plan,
            "queries": query_records,
            "metadata_candidate_count": len(meta_candidates),
            "metadata_list_weight": metadata_list_weight,
            "candidate_count_before_cap": len(rrf_scores),
            "candidate_count_after_cap": len(candidate_order),
            "candidate_cap": self.candidate_cap,
            "newest_selection": newest_selection,
            "schedule_selection": schedule_selection,
            "fusion": "weighted_reciprocal_rank_fusion",
            "rrf_k": self.rrf_k,
            "rankings": {name: [self.rows[ci]["chunk_id"] for ci in indices[:20]] for name, indices, _ in rankings},
            "top_ranked": rank_debug,
            "final_chunk_ids": [self.rows[ci]["chunk_id"] for ci in ranked],
        }
        self.last_trace_history.append(self.last_trace)
        self.last_trace_history = self.last_trace_history[-8:]
        return ranked, score

    @staticmethod
    def _resolve_scope(question):
        from .reference_rules import campus_scope
        return campus_scope(question) or MAIN

    def set_context_plan(self, question: str, scope: str) -> None:
        """Restore the primary question plan after optional supplemental retrieval.

        ``answer_bdu`` may run a second retrieval query and merge the candidates.
        Context selection must still honor the user's original intent, not the
        last supplementary phrasing.
        """
        plan = self.analyze_query(question)
        if scope == BOTH:
            self._query_plans[MAIN] = plan
            self._query_plans[CAMAU] = plan
        else:
            self._query_plans[scope] = plan

    # ------------------------------------------------------------------
    # Context assembly: preserve comparison facets and nearby table context
    # ------------------------------------------------------------------
    def _context_order(self, ranked: list[int], scope: str) -> list[int]:
        allowed = self.campuses.get(scope)
        # In BOTH mode the two campus lists are interleaved before context
        # selection. Filter first so a MAIN chunk cannot consume a CAMAU anchor
        # slot (and vice versa).
        ranked = [ci for ci in ranked if allowed is None or ci in allowed]
        plan = self._query_plans.get(scope, {})
        years = plan.get("compare_years") or []
        ranked = [ci for ci in ranked if self._source_compatible(ci, plan)]
        ordered = self._quality_anchors(plan, allowed if allowed is not None else set(ranked), scope)
        # Validated annual anchors are chosen before generic year/body matches.
        if is_intake_comparison(plan.get("original", "")):
            anchors = self._annual_fee_anchors(plan, allowed if allowed is not None else set(ranked), scope)
            ordered.extend(ci for ci in anchors if ci not in ordered)
        for year in years:
            matches = [ci for ci in ranked if self._facet_candidate_strength(ci, year, plan) > 0]
            if not matches:
                matches = [ci for ci in ranked if self._year_match_strength(ci, year) > 0]
            if matches:
                best = max(matches, key=lambda ci: self._facet_candidate_strength(ci, year, plan))
                if best not in ordered:
                    ordered.append(best)

        # Keep exact admission-method, high-school eligibility, and transcript
        # service evidence near the front of the context, not merely in BM25's
        # long tail.
        topic = plan.get("topic")
        special_flags = {
            "admission_methods": ("new_high_school_admission_doc", "admission_method_evidence"),
            "admission_dossier": ("new_high_school_admission_doc", "admission_dossier_evidence"),
            "transcript_service": ("transcript_service_evidence",),
            "scholarship_criteria": ("scholarship_criteria_evidence",),
        }.get(topic, ())
        if special_flags:
            special = [ci for ci in ranked if any(self._metadata[ci].get(flag) for flag in special_flags)]
            special.sort(key=lambda ci: (
                bool(self._metadata[ci].get("new_high_school_admission_doc")),
                bool(self._metadata[ci].get("admission_method_evidence")),
                bool(self._metadata[ci].get("transcript_service_evidence")),
                bool(self._metadata[ci].get("scholarship_criteria_evidence")),
                self._metadata[ci].get("date") or date.min,
            ), reverse=True)
            ordered.extend(ci for ci in special if ci not in ordered)

        if topic == "course_registration":
            support, _ = self._schedule_support_candidates(plan, self.campuses.get(scope) or set(range(len(self.rows))))
            ordered = support + [ci for ci in ordered if ci not in support]

        # First pass: spread across documents; second pass below can restore
        # multiple adjacent chunks from a table/document when budget allows.
        seen_files = set()
        for ci in ranked:
            file_name = self.rows[ci]["file"]
            if file_name not in seen_files:
                ordered.append(ci) if ci not in ordered else None
                seen_files.add(file_name)
        ordered.extend(ci for ci in ranked if ci not in ordered)
        return ordered

    def prepare_context(self, ranked, max_chars=None, scope=None):
        if max_chars is None:
            max_chars = int(os.getenv("BDU_MAX_CONTEXT_CHARS", "10000"))
        scope = scope or MAIN
        if scope == BOTH:
            main = self.prepare_context(ranked, max_chars // 2, MAIN)
            main_trace = dict(self.last_context_trace)
            camau = self.prepare_context(ranked, max_chars // 2, CAMAU)
            camau_trace = dict(self.last_context_trace)
            merged = [dict(chunk, n=i) for i, chunk in enumerate(main + camau, 1)]
            self.last_context_trace = {
                "budget_chars": max_chars,
                "used_chars_estimate": sum(len(c["text"]) + len(c["title"]) + len(c["source_url"]) + len(c["file"]) + 100 for c in merged),
                "selected_chunk_ids": [c["chunk_id"] for c in merged],
                "campus_split": {"main": len(main), "camau": len(camau)},
                "main": main_trace,
                "camau": camau_trace,
            }
            return merged

        allowed = self.campuses.get(scope)
        ordered = self._context_order(list(ranked), scope)
        selected: list[int] = []
        used: set[int] = set()
        size = 0
        per_file: dict[str, int] = defaultdict(int)
        plan = self._query_plans.get(scope, {})
        views = self._quality_views.get(scope, {})
        protected = self._quality_anchor_reasons.get(scope, {})
        rejected = {}
        policy_files = {self.rows[ci]["file"] for ci, view in views.items()
                        if view.get("source_context", {}).get("kind") == "sourced_policy_section"}
        intake_files = {self.rows[ci]["file"] for ci, view in views.items()
                        if view.get("source_context", {}).get("kind") == "scoped_intake_fee_table"}
        protected_files = {self.rows[ci]["file"] for ci in protected}
        focused_financial = bool(views) and plan.get("topic") == "tuition"

        def add(ci: int, enforce_file_cap: bool = False) -> bool:
            nonlocal size
            if ci is None or ci in used or (allowed is not None and ci not in allowed):
                return False
            row = self.rows[ci]
            view = views.get(ci)
            if not self._source_compatible(ci, plan):
                rejected[ci] = "historical_reference_not_current_policy"
                return False
            if protected_files and plan.get("topic") in {"admission_methods", "scholarship", "scholarship_criteria", "course_registration", "transcript_service"} and row["file"] not in protected_files:
                rejected[ci] = "outside_intent_anchor_documents"
                return False
            if protected and plan.get("topic") in {"course_registration", "transcript_service"} and ci not in protected:
                rejected[ci] = "outside_required_procedure_or_schedule_scope"
                return False
            if focused_financial and row["file"] not in protected_files:
                rejected[ci] = "outside_scoped_fee_documents"
                return False
            if plan.get("topic") == "admission_methods" and plan.get("years") and str(row.get("year") or "") not in plan["years"]:
                rejected[ci] = "admissions_year_mismatch"
                return False
            if plan.get("topic") == "tuition" and plan.get("major") and row["file"] in self.source_context_index.credit_files and not view:
                # Raw chunks in this family may straddle a different cohort or
                # major. Only a verified scoped table can supply its rates.
                raw = normalize(row.get("text", ""))
                condition_requested = _contains_any(plan.get("normalized", ""), ("hoc lai", "cai thien", "phu thu", "cham nop", "thoi han"))
                is_condition = not re.search(r"stt|\bmuc\s+[1-6]\b", raw)
                if not (condition_requested and is_condition):
                    rejected[ci] = "unscoped_or_different_credit_table"
                    return False
            if row["file"] in intake_files and not view:
                rejected[ci] = "unscoped_duplicate_of_selected_intake_table"
                return False
            if policy_files and ci not in protected:
                rejected[ci] = "outside_selected_policy_section"
                return False
            if enforce_file_cap and per_file[row["file"]] >= 2:
                return False
            cost = len(view["text"] if view else row["text"]) + len(row["title"]) + len(row.get("source_url", "")) + len(row["file"]) + 100
            if size + cost > max_chars:
                rejected[ci] = "context_budget"
                return False
            selected.append(ci)
            used.add(ci)
            size += cost
            per_file[row["file"]] += 1
            return True

        is_major_tuition = plan.get("topic") == "tuition" and bool(plan.get("major"))
        if is_major_tuition:
            if plan.get("compare_years"):
                anchor_count = max(2, len(plan["compare_years"]))
            elif plan.get("cohorts"):
                anchor_count = 1
            else:
                cohort_facets = {
                    cohort for ci in ordered for cohort in self._metadata[ci].get("cohorts", set())
                }
                anchor_count = min(2, len(cohort_facets)) if cohort_facets else 1
        elif plan.get("topic") == "course_registration":
            anchor_count = min(4, max(3, len(ordered)))
        elif plan.get("topic") in {"admission_methods", "admission_dossier", "transcript_service"}:
            anchor_count = max(4 if plan.get("topic") == "admission_methods" else 3, len(plan.get("compare_years", [])))
        elif plan.get("topic") == "scholarship_criteria":
            anchor_count = max(4, len(plan.get("compare_years", [])))
        else:
            anchor_count = max(3, len(plan.get("compare_years", [])))
        # Major-specific fee tables may legitimately use more than two chunks
        # from one notice; the character budget remains the hard limit.
        # Intent anchors come first even when a secondary query changes ranks.
        for ci in ordered:
            if ci in protected:
                add(ci, enforce_file_cap=False)
        for ci in ordered[:anchor_count]:
            add(ci, enforce_file_cap=False)

        anchors = list(selected[:anchor_count])
        neighbor_added = []

        # First include the immediately preceding chunk when it ends with the
        # exact major heading that labels a split numeric table.
        if is_major_tuition:
            preferred_neighbors = []
            for ci in anchors:
                if ci in views:
                    continue
                row = self.rows[ci]
                previous = self.neighbors.get((row["file"], row["chunk_idx"] - 1))
                if previous is not None and self._metadata[previous].get("major_heading_at_end") == plan.get("major"):
                    preferred_neighbors.append(previous)
            for neighbor in dict.fromkeys(preferred_neighbors):
                if add(neighbor, enforce_file_cap=False):
                    neighbor_added.append(self.rows[neighbor]["chunk_id"])

        # Expand other anchors conservatively. For tuition+major requests, do
        # not add a generic previous chunk that belongs to another section.
        for ci in anchors:
            if ci in views:
                # Scoped views already carry their header/condition provenance.
                continue
            row = self.rows[ci]
            text = row.get("text", "").rstrip()
            candidates = []
            if int(row.get("chunk_idx", 0)) > 0 and row.get("quality") != "link-only":
                if is_major_tuition:
                    previous = self.neighbors.get((row["file"], row["chunk_idx"] - 1))
                    if previous is not None and self._metadata[previous].get("major_heading_at_end") == plan.get("major"):
                        candidates.append(previous)
                elif "|" in text or plan.get("topic") in {"tuition", "course_registration", "admission_score"}:
                    candidates.append(self.neighbors.get((row["file"], row["chunk_idx"] - 1)))
            if text and (not re.search(r"[.!?;。]$", text) or "|" in text):
                candidates.append(self.neighbors.get((row["file"], row["chunk_idx"] + 1)))
            if plan.get("topic") in {"scholarship", "scholarship_criteria"}:
                # The next paragraph often contains common requirements shared
                # by types listed in this one. Keep it before unrelated hits.
                candidates.append(self.neighbors.get((row["file"], row["chunk_idx"] + 1)))
            for neighbor in candidates:
                if add(neighbor, enforce_file_cap=False):
                    neighbor_added.append(self.rows[neighbor]["chunk_id"])

        # Fill remaining budget with ranked candidates, preserving the top
        # relevance order and allowing multiple chunks from one source.
        for ci in ordered:
            add(ci, enforce_file_cap=False)

        chunks = self.format_chunks(selected)
        for chunk, ci in zip(chunks, selected):
            if ci in views:
                chunk.update(views[ci])
            else:
                chunk["source_context"] = self.source_context_index.document_context(ci)
                chunk["source_fragments"] = [{"chunk_id": chunk["chunk_id"], "text": chunk["text"],
                                             "start": 0, "end": len(chunk["text"]), "role": "body"}]
        plan = self._query_plans.get(scope, {})
        coverage = {
            year: any(self._year_match_strength(ci, year) > 0 for ci in selected)
            for year in (plan.get("compare_years") or [])
        }
        major_coverage = (
            any(plan["major"] in self._major_labels(self._metadata[ci], plan.get("topic")) for ci in selected)
            if plan.get("major") else None
        )
        topic_coverage = (
            any(plan["topic"] in self._metadata[ci]["topics"] for ci in selected)
            if plan.get("topic") else None
        )
        self.last_context_trace = {
            "scope": scope,
            "query_plan": dict(plan),
            "budget_chars": max_chars,
            "used_chars_estimate": size,
            "selected_chunk_ids": [self.rows[ci]["chunk_id"] for ci in selected],
            "document_count": len({self.rows[ci]["file"] for ci in selected}),
            "neighbor_chunk_ids_added": neighbor_added,
            "year_facet_coverage": coverage,
            "major_facet_coverage": major_coverage,
            "topic_facet_coverage": topic_coverage,
            "intent_field_coverage": {
                "admission_methods": {year: any(self._metadata[ci].get("admission_method_evidence") and self._metadata[ci].get("year") == year for ci in selected)
                                      for year in (plan.get("compare_years") or plan.get("years") or [])} if plan.get("topic") == "admission_methods" else {},
                "credit_table_scope": [c["source_context"] for c in chunks if c.get("source_context", {}).get("kind") == "scoped_credit_fee_table"],
                "policy_sections": [c["source_context"] for c in chunks if c.get("source_context", {}).get("kind") == "sourced_policy_section"],
            },
            "protected_anchor_ids": [self.rows[ci]["chunk_id"] for ci in protected],
            "missing_protected_anchor_ids": [self.rows[ci]["chunk_id"] for ci in protected if ci not in used],
            "source_fragment_chunk_ids": list(dict.fromkeys(f["chunk_id"] for c in chunks for f in c.get("source_fragments", []))),
            "source_context_views": [{"chunk_id": c["chunk_id"], "source_context": c["source_context"], "source_fragments": c["source_fragments"]} for c in chunks],
            "rejected_candidates": [{"chunk_id": self.rows[ci]["chunk_id"], "reason": reason} for ci, reason in rejected.items()],
        }
        return chunks


Retriever7521 = HybridRetriever

__all__ = [
    "HybridRetriever",
    "Retriever7521",
    "SYNONYM_EXPANSIONS",
    "TOPIC_PATTERNS",
    "MAJOR_PATTERNS",
    "_local_today",
    "_dates_in_text",
]
