/**
 * Tệp: frontend/src/constants/campusAndLabels.js
 * Phân hệ: Hằng số nghiệp vụ BDU
 * Mục đích:
 *   Lưu trữ nhãn tiếng Việt cho cơ sở đào tạo, 12 chủ đề & 10 ngành học của Hybrid Retrieval v1.0,
 *   mã lý do đánh giá Dislike, trạng thái phản hồi và bộ màu avatar mặc định.
 */

export const CAMPUS_OPTIONS = [
  { value: '', label: 'Tự động', desc: 'Tự nhận diện theo câu hỏi' },
  { value: 'co_so_chinh', label: 'Cơ sở chính (Bình Dương)', desc: 'Trụ sở chính Bình Dương' },
  { value: 'ca_mau', label: 'Phân hiệu Cà Mau', desc: 'Phân hiệu tại Cà Mau' },
];

export const CAMPUS_LABELS = {
  co_so_chinh: 'Cơ sở chính Bình Dương',
  ca_mau: 'Phân hiệu Cà Mau',
  ca_hai: 'Cả hai cơ sở',
  unspecified: 'Chưa chỉ định cơ sở',
};

export const STATUS_LABELS = {
  answer: { label: 'Trả lời đủ', color: 'bg-emerald-500' },
  partial: { label: 'Trả lời một phần', color: 'bg-amber-500' },
  refuse: { label: 'Chưa đủ căn cứ', color: 'bg-red-500' },
  clarify: { label: 'Hỏi làm rõ', color: 'bg-sky-500' },
  form_link: { label: 'Link biểu mẫu', color: 'bg-indigo-500' },
  link_only: { label: 'Link danh sách', color: 'bg-cyan-500' },
  identity: { label: 'Giới thiệu', color: 'bg-slate-400' },
  social: { label: 'Chào hỏi', color: 'bg-slate-400' },
  general: { label: 'Hội thoại chung', color: 'bg-teal-500' },
  history: { label: 'Đối chiếu lịch sử', color: 'bg-violet-500' },
  error: { label: 'Lỗi xử lý', color: 'bg-rose-700' },
};

// Nhãn tiếng Việt cho 12 chủ đề phát hiện bởi HybridRetriever
export const TOPIC_LABELS = {
  tuition: 'Học phí & Khoản thu',
  course_registration: 'Đăng ký học phần',
  admission_score: 'Điểm chuẩn trúng tuyển',
  scholarship_criteria: 'Điều kiện duy trì học bổng',
  scholarship: 'Học bổng',
  graduation: 'Xét tốt nghiệp',
  leave_of_absence: 'Bảo lưu / Nghỉ học tạm thời',
  forms: 'Biểu mẫu / Đơn từ',
  regulation: 'Quy chế & Quy định',
  admission_methods: 'Phương thức tuyển sinh',
  admission_dossier: 'Hồ sơ tuyển sinh / Nhập học',
  transcript_service: 'Cấp & In bảng điểm',
  other: 'Chủ đề khác',
};

// Nhãn tiếng Việt cho 10 ngành học phát hiện bởi HybridRetriever
export const MAJOR_LABELS = {
  information_technology: 'Công nghệ thông tin',
  pharmacy: 'Dược học',
  accounting: 'Kế toán',
  business_administration: 'Quản trị kinh doanh',
  english_language: 'Ngôn ngữ Anh',
  automotive_engineering: 'Công nghệ kỹ thuật ô tô',
  architecture: 'Kiến trúc',
  law: 'Luật / Luật kinh tế',
  japanese_studies: 'Nhật Bản học',
  korean_studies: 'Hàn Quốc học',
};

export const DISLIKE_REASONS = [
  { code: 'inaccurate', label: 'Thông tin chưa chính xác' },
  { code: 'missing_source', label: 'Thiếu nguồn / trích dẫn' },
  { code: 'wrong_campus', label: 'Nhầm cơ sở (Bình Dương / Cà Mau)' },
  { code: 'misunderstood', label: 'Chưa hiểu đúng câu hỏi' },
  { code: 'outdated', label: 'Thông tin đã cũ' },
];

export const DISLIKE_REASON_MAP = Object.fromEntries(
  DISLIKE_REASONS.map((r) => [r.code, r.label])
);

export const AVATAR_PRESETS = [
  { id: 'preset:blue', label: 'Xanh BDU', bg: 'from-sky-500 to-blue-700' },
  { id: 'preset:emerald', label: 'Xanh ngọc', bg: 'from-emerald-500 to-teal-700' },
  { id: 'preset:violet', label: 'Tím hiện đại', bg: 'from-violet-500 to-purple-700' },
  { id: 'preset:amber', label: 'Vàng năng động', bg: 'from-amber-500 to-orange-600' },
  { id: 'preset:rose', label: 'Hồng san hô', bg: 'from-rose-500 to-pink-600' },
  { id: 'preset:shield', label: 'Quản trị', bg: 'from-slate-700 to-sky-800' },
];

export const DOC_TYPE_OPTIONS = [
  { value: 'notice', label: 'Thông báo chung' },
  { value: 'decision', label: 'Quyết định' },
  { value: 'regulation', label: 'Quy chế / Quy định' },
  { value: 'form', label: 'Biểu mẫu / Mẫu đơn' },
  { value: 'schedule_or_notice', label: 'Lịch học / Lịch đăng ký' },
  { value: 'handbook', label: 'Sổ tay sinh viên' },
];
