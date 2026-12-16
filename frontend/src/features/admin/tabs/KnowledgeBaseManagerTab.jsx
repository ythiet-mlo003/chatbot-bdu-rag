/**
 * Tệp: frontend/src/features/admin/tabs/KnowledgeBaseManagerTab.jsx
 * Phân hệ: Quản trị Admin — Tab Kho tri thức, Phiên bản Dữ liệu & Upload PDF/DOCX
 * Mục đích:
 *   Cho phép Quản trị viên:
 *     1) Quản lý các phiên bản bộ dữ liệu (`corpus_versions`), tạo bản mới, chuyển bản đang kích hoạt
 *     2) Kiểm tra tệp dữ liệu thực tế trên đĩa (chunks/vectors/uploaded_chunks) kèm nút kiểm tra SHA-256
 *     3) Tải lên tài liệu mới (PDF, DOCX, TXT, MD) có gắn `campus_scope`, `doc_type`, `published_date`
 *        và `academic_year` để cắt chunk tự động & đồng bộ Vector Store
 *     4) Lọc, xem trước nội dung từng chunk của tài liệu và xóa tài liệu khi cần.
 */
import React, { useState, useEffect, useCallback } from 'react';
import {
  Database,
  Upload,
  FileText,
  Trash2,
  Eye,
  CheckCircle2,
  Plus,
  ShieldCheck,
  Search,
  RefreshCw,
} from 'lucide-react';
import { adminApi } from '../../../services/adminApi';
import { CAMPUS_LABELS, DOC_TYPE_OPTIONS } from '../../../constants/campusAndLabels';

export default function KnowledgeBaseManagerTab({ token, askConfirm, showNotice, onPublicConfigChanged }) {
  const [versions, setVersions] = useState([]);
  const [documents, setDocuments] = useState([]);
  const [sysData, setSysData] = useState(null);
  const [hashChecked, setHashChecked] = useState(false);
  const [loading, setLoading] = useState(true);

  // Biểu mẫu tạo phiên bản mới
  const [newVerTag, setNewVerTag] = useState('');
  const [newVerDesc, setNewVerDesc] = useState('');

  // Biểu mẫu tải lên tài liệu PDF/DOCX
  const [uploadFile, setUploadFile] = useState(null);
  const [uploadTitle, setUploadTitle] = useState('');
  const [uploadVersion, setUploadVersion] = useState('v7.5.0');
  const [uploadCampus, setUploadCampus] = useState('co_so_chinh');
  const [uploadDocType, setUploadDocType] = useState('notice');
  const [uploadYear, setUploadYear] = useState('');
  const [uploadDate, setUploadDate] = useState('');
  const [uploadSourceUrl, setUploadSourceUrl] = useState('');
  const [uploading, setUploading] = useState(false);

  // Bộ lọc danh sách tài liệu & xem trước chunks
  const [docSearch, setDocSearch] = useState('');
  const [filterDocType, setFilterDocType] = useState('all');
  const [previewDoc, setPreviewDoc] = useState(null);
  const [previewChunks, setPreviewChunks] = useState([]);

  const loadKnowledge = useCallback(
    async (withHash = false) => {
      setLoading(true);
      try {
        const [verRes, docRes, sysRes] = await Promise.all([
          adminApi.listVersions(token),
          adminApi.listDocuments(token, { doc_type: filterDocType, q: docSearch }),
          adminApi.getSystemStatus(token, withHash),
        ]);
        const listV = verRes.versions || [];
        setVersions(listV);
        const activeV = listV.find((v) => v.is_active);
        if (activeV) {
          setUploadVersion(activeV.version_tag);
        }
        setDocuments(docRes.documents || []);
        setSysData(sysRes.data || null);
        if (withHash) setHashChecked(true);
      } catch (err) {
        showNotice?.('error', err.message || 'Không tải được dữ liệu Kho tri thức.');
      } finally {
        setLoading(false);
      }
    },
    [token, filterDocType, docSearch, showNotice]
  );

  useEffect(() => {
    loadKnowledge(false);
  }, [loadKnowledge]);

  const handleCreateVersion = (e) => {
    e.preventDefault();
    if (!newVerTag.trim()) return;
    askConfirm({
      title: `Tạo phiên bản dữ liệu ${newVerTag.trim()}`,
      message: 'Tạo một nhánh phiên bản mới để quản lý các tài liệu cập nhật?',
      confirmLabel: 'Tạo phiên bản',
      onConfirm: async () => {
        try {
          await adminApi.createVersion(token, {
            version_tag: newVerTag.trim(),
            description: newVerDesc.trim(),
          });
          setNewVerTag('');
          setNewVerDesc('');
          await loadKnowledge(false);
          showNotice('success', 'Đã tạo phiên bản bộ dữ liệu mới.');
        } catch (err) {
          showNotice('error', err.message || 'Không tạo được phiên bản.');
        }
      },
    });
  };

  const handleActivateVersion = (versionTag) => {
    askConfirm({
      title: `Kích hoạt bộ dữ liệu ${versionTag}`,
      message: `Chuyển hệ thống sang phiên bản "${versionTag}" và làm mới Retriever?`,
      confirmLabel: 'Kích hoạt',
      tone: 'warning',
      onConfirm: async () => {
        try {
          await adminApi.activateVersion(token, versionTag);
          await loadKnowledge(false);
          onPublicConfigChanged?.();
          showNotice('success', `Đã kích hoạt phiên bản ${versionTag}.`);
        } catch (err) {
          showNotice('error', err.message || 'Không thể kích hoạt phiên bản.');
        }
      },
    });
  };

  const handleUploadSubmit = (e) => {
    e.preventDefault();
    if (!uploadFile) {
      showNotice('error', 'Vui lòng chọn tệp PDF, DOCX, TXT hoặc MD.');
      return;
    }
    askConfirm({
      title: 'Tải lên & Cắt chunk tài liệu',
      message: `Tiến hành trích xuất văn bản từ "${uploadFile.name}" (${uploadDocType}, ${CAMPUS_LABELS[uploadCampus]}) vào phiên bản ${uploadVersion}?`,
      confirmLabel: 'Bắt đầu xử lý',
      onConfirm: async () => {
        setUploading(true);
        try {
          const fd = new FormData();
          fd.append('file', uploadFile);
          fd.append('title', uploadTitle.trim());
          fd.append('version_tag', uploadVersion);
          fd.append('campus_scope', uploadCampus);
          fd.append('doc_type', uploadDocType);
          fd.append('academic_year', uploadYear.trim());
          fd.append('published_date', uploadDate.trim());
          fd.append('source_url', uploadSourceUrl.trim());
          const res = await adminApi.uploadDocument(token, fd);
          setUploadFile(null);
          setUploadTitle('');
          setUploadSourceUrl('');
          await loadKnowledge(false);
          const syncStatus = res.sync_detail?.status || res.document?.vector_status;
          const syncReason = res.sync_detail?.reason || '';
          showNotice(
            syncStatus === 'synced' ? 'success' : 'cancelled',
            syncStatus === 'synced'
              ? `Đã cắt ${res.document?.chunk_count || 0} chunk & đồng bộ snapshot.`
              : `Đã cắt ${res.document?.chunk_count || 0} chunk (${syncStatus}): ${syncReason}`
          );
        } catch (err) {
          showNotice('error', err.message || 'Tải lên tài liệu thất bại.');
        } finally {
          setUploading(false);
        }
      },
    });
  };

  const handleViewChunks = async (doc) => {
    setPreviewDoc(doc);
    setPreviewChunks([]);
    try {
      const res = await adminApi.getDocumentChunks(token, doc.id);
      setPreviewChunks(res.chunks || []);
    } catch (err) {
      showNotice('error', err.message || 'Không đọc được danh sách chunk.');
    }
  };

  const handleReindexDoc = async (doc) => {
    try {
      const res = await adminApi.reindexDocument(token, doc.id);
      await loadKnowledge(false);
      const ok = res.sync_detail?.status === 'synced';
      showNotice(
        ok ? 'success' : 'error',
        res.sync_detail?.reason || (ok ? 'Đã đồng bộ lại tài liệu.' : 'Đồng bộ lại chưa thành công.')
      );
    } catch (err) {
      showNotice('error', err.message || 'Không đồng bộ lại được tài liệu.');
    }
  };

  const handleDeleteDoc = (doc) => {
    askConfirm({
      title: 'Xóa tài liệu đã tải lên',
      message: `Xóa tài liệu "${doc.title}" cùng toàn bộ ${doc.chunk_count} đoạn chunk khỏi Kho tri thức?`,
      confirmLabel: 'Xóa tài liệu',
      tone: 'danger',
      onConfirm: async () => {
        try {
          await adminApi.deleteDocument(token, doc.id);
          if (previewDoc?.id === doc.id) setPreviewDoc(null);
          await loadKnowledge(false);
          showNotice('success', `Đã xóa tài liệu "${doc.title}".`);
        } catch (err) {
          showNotice('error', err.message || 'Không xóa được tài liệu.');
        }
      },
    });
  };

  return (
    <div className="space-y-6">
      {/* 1. Kiểm tra tệp dữ liệu lõi trên đĩa + SHA-256 */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-3 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
            <ShieldCheck className="h-4 w-4 text-bdu-600" />
            Trạng thái tệp dữ liệu Hybrid Retrieval ({sysData?.data?.engine_version || sysData?.engine_version || '1.0-stable'})
            {sysData?.data?.data_layout && (
              <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-mono text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                layout: {sysData.data.data_layout}
              </span>
            )}
          </h3>
          <button
            type="button"
            onClick={() => loadKnowledge(true)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 transition"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            {hashChecked ? 'Đã kiểm tra SHA-256' : 'Kiểm tra SHA-256 tệp gốc'}
          </button>
        </div>

        {sysData && (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-3 text-xs">
            {[
              { label: 'Chunks chính (JSONL)', info: sysData.data?.chunks_file || sysData.chunks_file },
              { label: 'Vector nhúng (NPY)', info: sysData.data?.vector_file || sysData.vector_file },
              { label: 'Biểu mẫu Link-only', info: sysData.data?.link_only_file || sysData.link_only_file },
              { label: 'Chunks tải từ Admin', info: sysData.data?.uploaded_chunks_file || sysData.uploaded_chunks_file },
            ].map((item) => (
              <div
                key={item.label}
                className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-800/40"
              >
                <div className="flex items-center justify-between font-semibold text-slate-800 dark:text-slate-200">
                  <span>{item.label}</span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] ${
                      item.info?.exists
                        ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300'
                        : 'bg-slate-200 text-slate-500 dark:bg-slate-700 dark:text-slate-400'
                    }`}
                  >
                    {item.info?.exists ? 'Sẵn sàng' : 'Chưa có'}
                  </span>
                </div>
                <div className="mt-1 font-mono text-[11px] text-slate-500 truncate" title={item.info?.path}>
                  {item.info?.size_mb != null ? `${item.info.size_mb} MB` : '0 MB'} · {item.info?.path}
                </div>
                {(item.info?.sha256_prefix || item.info?.sha256) && (
                  <div
                    className="mt-1 font-mono text-[10px] text-bdu-700 dark:text-bdu-300 truncate"
                    title={item.info?.sha256_prefix || item.info?.sha256}
                  >
                    SHA-256: {String(item.info?.sha256_prefix || item.info?.sha256).slice(0, 16)}...
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      {/* 2. Quản lý Phiên bản dữ liệu & Tải lên tài liệu mới */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        {/* Cột Phiên bản */}
        <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4 dark:border-slate-800 dark:bg-slate-900">
          <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
            <Database className="h-4 w-4 text-bdu-600" />
            Phiên bản dữ liệu ({versions.length})
          </h3>

          <div className="space-y-2 max-h-60 overflow-y-auto custom-scrollbar pr-1">
            {versions.map((v) => (
              <div
                key={v.version_tag}
                className={`rounded-xl border p-3 text-xs ${
                  v.is_active
                    ? 'border-bdu-400 bg-bdu-50/70 dark:border-bdu-700 dark:bg-bdu-950/40'
                    : 'border-slate-200 dark:border-slate-800'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono font-bold text-slate-900 dark:text-white">
                    {v.version_tag}
                  </span>
                  {v.is_active ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-semibold text-emerald-700 dark:bg-emerald-900/60 dark:text-emerald-300">
                      <CheckCircle2 className="h-3 w-3" />
                      Đang dùng
                    </span>
                  ) : (
                    <button
                      type="button"
                      onClick={() => handleActivateVersion(v.version_tag)}
                      className="rounded-lg border border-slate-300 px-2 py-0.5 text-[11px] font-semibold hover:border-bdu-400 hover:text-bdu-700 dark:border-slate-700"
                    >
                      Kích hoạt
                    </button>
                  )}
                </div>
                <p className="mt-1 text-slate-500">{v.description || 'Không mô tả'}</p>
                <div className="mt-1 text-[11px] text-slate-400">
                  {v.total_chunks ? `${v.total_chunks.toLocaleString('vi-VN')} chunks gốc · ` : ''}
                  {v.doc_count || 0} tài liệu bổ sung
                </div>
              </div>
            ))}
          </div>

          <form onSubmit={handleCreateVersion} className="space-y-2 border-t border-slate-100 pt-3 dark:border-slate-800 text-xs">
            <div className="font-semibold text-slate-700 dark:text-slate-300">Tạo phiên bản mới</div>
            <input
              type="text"
              value={newVerTag}
              onChange={(e) => setNewVerTag(e.target.value)}
              placeholder="Mã phiên bản (vd: v7.6.0)"
              className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-1.5 font-mono dark:border-slate-700 dark:bg-slate-800"
            />
            <input
              type="text"
              value={newVerDesc}
              onChange={(e) => setNewVerDesc(e.target.value)}
              placeholder="Mô tả đợt cập nhật..."
              className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-1.5 dark:border-slate-700 dark:bg-slate-800"
            />
            <button
              type="submit"
              disabled={!newVerTag.trim()}
              className="w-full inline-flex items-center justify-center gap-1 rounded-xl border border-bdu-300 bg-bdu-50 py-1.5 font-semibold text-bdu-700 hover:bg-bdu-100 disabled:opacity-50 dark:border-bdu-800 dark:bg-bdu-950/40 dark:text-bdu-300"
            >
              <Plus className="h-3.5 w-3.5" />
              Thêm phiên bản
            </button>
          </form>
        </section>

        {/* Biểu mẫu Tải lên PDF / DOCX / TXT / MD */}
        <section className="lg:col-span-2 rounded-2xl border border-slate-200 bg-white p-5 space-y-4 dark:border-slate-800 dark:bg-slate-900">
          <div>
            <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
              <Upload className="h-4 w-4 text-bdu-600" />
              Tải lên thông báo / quy định mới (PDF, DOCX, TXT, MD)
            </h3>
            <p className="text-xs text-slate-500 mt-0.5">
              Hệ thống tự động bóc tách văn bản, cắt chunk thông minh và gắn siêu dữ liệu phục vụ bộ lọc Hybrid Retrieval v1.0.
            </p>
          </div>

          <form onSubmit={handleUploadSubmit} className="space-y-3 text-xs">
            <div className="rounded-xl border-2 border-dashed border-slate-300 bg-slate-50/70 p-4 text-center dark:border-slate-700 dark:bg-slate-800/40">
              <input
                type="file"
                accept=".pdf,.docx,.txt,.md"
                onChange={(e) => setUploadFile(e.target.files?.[0] || null)}
                className="block w-full text-xs text-slate-500 file:mr-3 file:rounded-xl file:border-0 file:bg-bdu-50 file:px-3 file:py-1.5 file:font-semibold file:text-bdu-700 hover:file:bg-bdu-100 cursor-pointer"
              />
              {uploadFile && (
                <div className="mt-2 font-medium text-bdu-700 dark:text-bdu-300">
                  Đã chọn: {uploadFile.name} ({Math.round(uploadFile.size / 1024)} KB)
                </div>
              )}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
              <div className="sm:col-span-2">
                <label className="block font-semibold text-slate-700 dark:text-slate-300 mb-1">
                  Tên văn bản / Tiêu đề hiển thị
                </label>
                <input
                  type="text"
                  value={uploadTitle}
                  onChange={(e) => setUploadTitle(e.target.value)}
                  placeholder="Để trống sẽ tự lấy theo tên tệp"
                  className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 dark:border-slate-700 dark:bg-slate-800"
                />
              </div>
              <div>
                <label className="block font-semibold text-slate-700 dark:text-slate-300 mb-1">
                  Phiên bản đích
                </label>
                <select
                  value={uploadVersion}
                  onChange={(e) => setUploadVersion(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 font-mono dark:border-slate-700 dark:bg-slate-800"
                >
                  {versions.map((v) => (
                    <option key={v.version_tag} value={v.version_tag}>
                      {v.version_tag}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block font-semibold text-slate-700 dark:text-slate-300 mb-1">
                  Loại văn bản (doc_type)
                </label>
                <select
                  value={uploadDocType}
                  onChange={(e) => setUploadDocType(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 dark:border-slate-700 dark:bg-slate-800"
                >
                  {DOC_TYPE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block font-semibold text-slate-700 dark:text-slate-300 mb-1">
                  Phạm vi cơ sở
                </label>
                <select
                  value={uploadCampus}
                  onChange={(e) => setUploadCampus(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 dark:border-slate-700 dark:bg-slate-800"
                >
                  <option value="co_so_chinh">Cơ sở chính (Bình Dương)</option>
                  <option value="ca_mau">Phân hiệu Cà Mau</option>
                  <option value="ca_hai">Áp dụng cả 2 cơ sở</option>
                </select>
              </div>

              <div>
                <label className="block font-semibold text-slate-700 dark:text-slate-300 mb-1">
                  Ngày ban hành (YYYY-MM-DD)
                </label>
                <input
                  type="date"
                  value={uploadDate}
                  onChange={(e) => setUploadDate(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 dark:border-slate-700 dark:bg-slate-800"
                />
              </div>

              <div>
                <label className="block font-semibold text-slate-700 dark:text-slate-300 mb-1">
                  Năm học áp dụng
                </label>
                <input
                  type="text"
                  value={uploadYear}
                  onChange={(e) => setUploadYear(e.target.value)}
                  placeholder="2026"
                  className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 dark:border-slate-700 dark:bg-slate-800"
                />
              </div>

              <div className="sm:col-span-2">
                <label className="block font-semibold text-slate-700 dark:text-slate-300 mb-1">
                  URL nguồn chính thức (nếu có)
                </label>
                <input
                  type="url"
                  value={uploadSourceUrl}
                  onChange={(e) => setUploadSourceUrl(e.target.value)}
                  placeholder="https://bdu.edu.vn/..."
                  className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 font-mono dark:border-slate-700 dark:bg-slate-800"
                />
              </div>
            </div>

            <div className="flex justify-end pt-1">
              <button
                type="submit"
                disabled={uploading}
                className="inline-flex items-center gap-1.5 rounded-xl bdu-gradient px-5 py-2.5 text-xs font-semibold text-white shadow-sm hover:opacity-95 disabled:opacity-60 transition"
              >
                <Upload className="h-3.5 w-3.5" />
                {uploading ? 'Đang bóc tách & đồng bộ...' : 'Tải lên & Cập nhật kho tri thức'}
              </button>
            </div>
          </form>
        </section>
      </div>

      {/* 3. Danh sách tài liệu đã tải lên & Xem chunks */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
            <FileText className="h-4 w-4 text-bdu-600" />
            Tài liệu bổ sung đã quản lý ({documents.length})
          </h3>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <div className="relative">
              <Search className="h-3.5 w-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={docSearch}
                onChange={(e) => setDocSearch(e.target.value)}
                placeholder="Tìm tên văn bản..."
                className="rounded-xl border border-slate-200 bg-slate-50 pl-8 pr-3 py-1.5 dark:border-slate-700 dark:bg-slate-800"
              />
            </div>
            <select
              value={filterDocType}
              onChange={(e) => setFilterDocType(e.target.value)}
              className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 dark:border-slate-700 dark:bg-slate-800"
            >
              <option value="all">Mọi loại văn bản</option>
              {DOC_TYPE_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        {documents.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-200 py-8 text-center text-xs text-slate-400 dark:border-slate-800">
            Chưa có tài liệu bổ sung nào được tải lên qua giao diện Admin.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500 dark:border-slate-800">
                  <th className="py-2 pr-3">Tiêu đề / Tệp</th>
                  <th className="py-2 px-3">Phiên bản</th>
                  <th className="py-2 px-3">Loại & Cơ sở</th>
                  <th className="py-2 px-3">Chunks</th>
                  <th className="py-2 px-3">Vector</th>
                  <th className="py-2 pl-3 text-right">Thao tác</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {documents.map((d) => (
                  <tr key={d.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                    <td className="py-2.5 pr-3">
                      <div className="font-semibold text-slate-800 dark:text-slate-100">{d.title}</div>
                      <div className="text-[11px] text-slate-400">
                        {d.filename} {d.published_date ? `· Ban hành ${d.published_date}` : ''}
                      </div>
                    </td>
                    <td className="py-2.5 px-3 font-mono">{d.version_tag}</td>
                    <td className="py-2.5 px-3">
                      <div>{DOC_TYPE_OPTIONS.find((x) => x.value === d.doc_type)?.label || d.doc_type}</div>
                      <div className="text-[11px] text-slate-400">
                        {CAMPUS_LABELS[d.campus_scope] || d.campus_scope}
                      </div>
                    </td>
                    <td className="py-2.5 px-3 font-mono font-bold">{d.chunk_count}</td>
                    <td className="py-2.5 px-3">
                      <span
                        title={d.error_detail || ''}
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                          d.vector_status === 'synced'
                            ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300'
                            : d.vector_status === 'failed'
                              ? 'bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300'
                              : 'bg-amber-100 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300'
                        }`}
                      >
                        {d.vector_status === 'chunked_only' ? 'chunked_only (chưa vào Hybrid)' : d.vector_status}
                      </span>
                    </td>
                    <td className="py-2.5 pl-3 text-right space-x-1 whitespace-nowrap">
                      {d.vector_status !== 'synced' && (
                        <button
                          type="button"
                          onClick={() => handleReindexDoc(d)}
                          className="inline-flex items-center gap-1 rounded-lg border border-bdu-200 px-2 py-1 text-[11px] font-medium text-bdu-700 hover:bg-bdu-50 dark:border-bdu-800 dark:text-bdu-300"
                        >
                          <RefreshCw className="h-3 w-3" />
                          Đồng bộ lại
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => handleViewChunks(d)}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2 py-1 text-[11px] font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                      >
                        <Eye className="h-3 w-3" />
                        Xem chunks
                      </button>
                      <button
                        type="button"
                        onClick={() => handleDeleteDoc(d)}
                        className="inline-flex items-center gap-1 rounded-lg border border-rose-200 px-2 py-1 text-[11px] font-medium text-rose-600 hover:bg-rose-50 dark:border-rose-900 dark:hover:bg-rose-950/40"
                      >
                        <Trash2 className="h-3 w-3" />
                        Xóa
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Khung xem nội dung các đoạn Chunk vừa cắt */}
        {previewDoc && (
          <div className="mt-4 rounded-xl border border-bdu-200 bg-bdu-50/40 p-4 space-y-2.5 dark:border-bdu-900 dark:bg-bdu-950/20">
            <div className="flex items-center justify-between text-xs">
              <span className="font-bold text-slate-900 dark:text-white">
                Nội dung {previewChunks.length} đoạn chunk — {previewDoc.title}
              </span>
              <button
                type="button"
                onClick={() => setPreviewDoc(null)}
                className="text-slate-500 hover:text-slate-900 dark:hover:text-white font-semibold"
              >
                Đóng
              </button>
            </div>
            <div className="max-h-64 overflow-y-auto space-y-2 custom-scrollbar pr-1">
              {previewChunks.map((ck) => (
                <div
                  key={ck.id}
                  className="rounded-lg border border-slate-200 bg-white p-2.5 text-xs dark:border-slate-800 dark:bg-slate-900"
                >
                  <div className="font-mono text-[10px] text-bdu-700 dark:text-bdu-300 mb-1">
                    {ck.chunk_id} · Phần #{(ck.chunk_idx ?? ck.chunk_index ?? 0) + 1} · {ck.char_count ?? ck.token_estimate ?? 0} ký tự
                  </div>
                  <div className="whitespace-pre-wrap text-slate-700 dark:text-slate-300">
                    {ck.content}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
