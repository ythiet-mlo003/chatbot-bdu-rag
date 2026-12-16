"""
Tệp: rag_engine/comparison_rules.py
Phân hệ: Hybrid Retrieval v1.0 (kế thừa từ Retrieval 7.5.2.2)
Mục đích:
    Nhận diện khoảng/danh sách năm cần so sánh trong câu hỏi (tách biệt với năm học YYYY-YYYY),
    đọc đúng bảng học phí theo tiêu đề cột đi cùng dòng ngành/cơ sở, và kiểm tra các
    thông báo chính sách hỗ trợ học phí theo khóa tuyển sinh mà không suy đoán số tiền gốc.
"""
import re
import unicodedata

YEAR_RE = re.compile(r'\b(?:19|20)\d{2}\b')
MAX_YEARS = 8


def fold(text):
    return ' '.join(''.join(c for c in unicodedata.normalize('NFD', str(text).lower().replace('đ','d')) if unicodedata.category(c) != 'Mn').split())


def comparison_years(question):
    q = fold(question)
    # Academic-year pair describes a single period, not two intake cohorts.
    q = re.sub(r'nam hoc\s+(?:19|20)\d{2}\s*[-–—/]\s*(?:19|20)\d{2}', ' ', q)
    years = list(dict.fromkeys(YEAR_RE.findall(q)))
    if len(years) < 2:
        return []
    interval = re.search(r'\btu\s+(?:nam\s+)?((?:19|20)\d{2})\s+(?:den|toi)\s+(?:nam\s+)?((?:19|20)\d{2})\b', q)
    if interval:
        a,b = map(int,interval.groups())
        if a <= b:
            years = list(dict.fromkeys([str(y) for y in range(a,b+1)] + years))
    if interval or re.search(r'\b(so sanh|doi chieu|chenh lech|khac nhau|so voi|tang giam|qua tung nam|qua cac nam|va|voi)\b',q):
        return years
    return []


def fee_table_rows(chunk, major_terms, scope):
    """Parse only explicit aligned Markdown rows. Reject ambiguous headers and units.
    Does not infer cohort, prices after support, or missing totals.
    """
    if not major_terms:
        return []
    text = str(chunk.get('text',''))
    # A main-site page may contain a distinct Cà Mau table. Trust row section label.
    first = fold(text.split('\n',1)[0])
    if scope == 'co_so_chinh' and ('ca mau' in first or 'phan hieu' in first):
        return []
    if scope == 'ca_mau' and ('tai binh duong' in first or 'co so chinh' in first):
        return []
    if 'dong/tin chi' in fold(text[:300]) or 'dong / tin chi' in fold(text[:300]):
        return []
    lines = text.splitlines()
    records=[]
    def cells(line):
        return [v.strip() for v in line.strip().strip('|').split('|')]
    for i in range(len(lines)-2):
        header = lines[i].strip(); sep=lines[i+1].strip()
        if not (header.startswith('|') and sep.startswith('|')): continue
        heads=cells(header); divider=cells(sep)
        if len(heads)!=len(divider) or not all(re.fullmatch(r':?-{3,}:?',x) for x in divider): continue
        nh=[fold(h) for h in heads]
        major_i=next((j for j,h in enumerate(nh) if ('nganh' in h) and not re.search(r'\d',h)),None)
        # Do not accept malformed headers that already contain another row's values.
        gross=[j for j,h in enumerate(nh) if h.startswith('hoc phi') and not any(x in h for x in ('sau','ho tro','hoc bong','tin chi','tong'))]
        if major_i is None or len(gross)!=1: continue
        for raw in lines[i+2:]:
            row=raw.strip()
            if not row.startswith('|'): break
            vals=cells(row)
            if len(vals)!=len(heads): continue
            major=fold(vals[major_i]);
            if not any(re.search(r'(?<!\w)'+re.escape(t)+r'(?!\w)',major) for t in major_terms): continue
            if not re.fullmatch(r'\d{1,3}(?:[.,]\d{3})+|\d+',vals[gross[0]]): continue
            fields=[(heads[gross[0]],vals[gross[0]])]
            for j,h in enumerate(nh):
                if j==gross[0] or j==major_i or vals[j] in ('','-','—'): continue
                if any(x in h for x in ('hoc bong','hoc phi sau','le phi','bhyt','bao hiem y te','tong phai dong','tong hoc phi')):
                    fields.append((heads[j],vals[j]))
            records.append({'header':header,'row':row,'fields':fields,'gross':int(re.sub(r'[.,]','',vals[gross[0]]))})
    return records


def intake_notice(chunk, year):
    title=fold(chunk.get('title',''))
    return ('hoc phi' in title and year in YEAR_RE.findall(title) and
            any(t in title for t in ('khoa tuyen sinh','tan sinh vien')) and
            not any(t in title for t in ('thac si','tien si','vua lam vua hoc','lien thong','van bang 2','tu xa')))


def support_lines(chunk, year):
    # Only clearly scoped intake policies, not an unrelated merit-scholarship notice.
    title=fold(chunk.get('title','')); text=str(chunk.get('text',''))
    if str(chunk.get('year') or '')!=year or not ('hoc phi' in title and ('tan sinh vien' in title or 'nhap hoc' in title)):
        return []
    if not re.search(r'\btuyen sinh nam '+re.escape(year)+r'\b',fold(text)):
        return []
    return [line.strip() for line in text.splitlines() if len(line.strip())>=12 and
            ('ho tro' in fold(line) or 'le phi nhap hoc' in fold(line)) and
            'http' not in line.lower() and re.search(r'\d',line)][:3]


def is_intake_comparison(question):
    q=fold(question)
    return ('hoc phi' in q and len(comparison_years(question))>=2 and
            not re.search(r'\b(?:nam hoc|hoc ky [23]|khoa\s*\d{1,2}\b|k\d{1,2}\b|tin chi|thac si|tien si|lien thong|vua lam vua hoc|van bang 2|tu xa)\b',q))
