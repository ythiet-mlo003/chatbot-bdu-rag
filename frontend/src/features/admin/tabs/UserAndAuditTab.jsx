/**
 * Tệp: frontend/src/features/admin/tabs/UserAndAuditTab.jsx
 * Phân hệ: Quản trị Admin — Tab Quản lý Người dùng, Phiên đăng nhập & Nhật ký Kiểm toán
 * Mục đích:
 *   1) Tìm kiếm & lọc người dùng theo vai trò (`student`, `content_editor`, `admin`)
 *   2) Tạo tài khoản mới, đổi vai trò, khóa/mở khóa tài khoản, đặt lại mật khẩu
 *   3) Xem và thu hồi tất cả phiên đăng nhập (`user_sessions`) của một người dùng
 *   4) Tra cứu Nhật ký tác động quản trị (`admin_audit_logs`) để kiểm soát minh bạch mọi thay đổi.
 */
import React, { useState, useEffect, useCallback } from 'react';
import {
  Users,
  UserPlus,
  Lock,
  Unlock,
  KeyRound,
  LogOut,
  Search,
  History,
  RefreshCw,
} from 'lucide-react';
import { adminApi } from '../../../services/adminApi';
import UserAvatarBadge from '../../../components/common/UserAvatarBadge';

const ROLE_LABELS = {
  student: 'Sinh viên',
  content_editor: 'Biên tập nội dung',
  admin: 'Quản trị viên (Admin)',
};

export default function UserAndAuditTab({ token, currentUser, askConfirm, showNotice }) {
  const [users, setUsers] = useState([]);
  const [auditLogs, setAuditLogs] = useState([]);
  const [searchQ, setSearchQ] = useState('');
  const [roleFilter, setRoleFilter] = useState('all');
  const [loading, setLoading] = useState(true);

  // Biểu mẫu tạo user nhanh
  const [showCreate, setShowCreate] = useState(false);
  const [newUser, setNewUser] = useState({
    username: '',
    email: '',
    display_name: '',
    password: '',
    role: 'student',
    student_id: '',
  });

  // Xem danh sách phiên đăng nhập đang hoạt động của một user
  const [sessionModalUser, setSessionModalUser] = useState(null);
  const [activeSessions, setActiveSessions] = useState([]);

  // Trạng thái hộp thoại đặt lại mật khẩu mạnh do Admin nhập trực tiếp
  const [resetTarget, setResetTarget] = useState(null);
  const [resetValue, setResetValue] = useState('');
  const [resetBusy, setResetBusy] = useState(false);
  const [resetError, setResetError] = useState('');

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [uRes, aRes] = await Promise.all([
        adminApi.listUsers(token, { q: searchQ, role: roleFilter }),
        adminApi.getAuditLogs(token, 80),
      ]);
      setUsers(uRes.users || []);
      setAuditLogs(aRes.audit_logs || []);
    } catch (err) {
      showNotice?.('error', err.message || 'Không tải được dữ liệu người dùng.');
    } finally {
      setLoading(false);
    }
  }, [token, searchQ, roleFilter, showNotice]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handleCreateUser = (e) => {
    e.preventDefault();
    askConfirm({
      title: 'Tạo tài khoản mới',
      message: `Tạo tài khoản "${newUser.username}" (${newUser.email}) với vai trò ${ROLE_LABELS[newUser.role]}?`,
      confirmLabel: 'Tạo tài khoản',
      onConfirm: async () => {
        try {
          await adminApi.createUser(token, newUser);
          setNewUser({
            username: '',
            email: '',
            display_name: '',
            password: '',
            role: 'student',
            student_id: '',
          });
          setShowCreate(false);
          await loadData();
          showNotice('success', 'Đã tạo tài khoản người dùng mới.');
        } catch (err) {
          showNotice('error', err.message || 'Tạo tài khoản thất bại.');
        }
      },
    });
  };

  const handleChangeRole = (u, role) => {
    if (u.role === role) return;
    askConfirm({
      title: 'Thay đổi vai trò tài khoản',
      message: `Chuyển vai trò của "${u.display_name}" (${u.username}) sang "${ROLE_LABELS[role]}"?`,
      confirmLabel: 'Đổi vai trò',
      tone: 'warning',
      onConfirm: async () => {
        try {
          await adminApi.changeUserRole(token, u.id, role);
          await loadData();
          showNotice('success', `Đã đổi vai trò tài khoản ${u.username}.`);
        } catch (err) {
          showNotice('error', err.message || 'Đổi vai trò thất bại.');
        }
      },
    });
  };

  const handleToggleLock = (u) => {
    const actionLabel = u.is_active ? 'Khóa tài khoản' : 'Mở khóa tài khoản';
    askConfirm({
      title: actionLabel,
      message: `${actionLabel} "${u.display_name}" (${u.username})?`,
      confirmLabel: actionLabel,
      tone: u.is_active ? 'danger' : 'primary',
      onConfirm: async () => {
        try {
          await adminApi.toggleUserActive(token, u.id);
          await loadData();
          showNotice('success', `Đã ${u.is_active ? 'khóa' : 'mở khóa'} tài khoản ${u.username}.`);
        } catch (err) {
          showNotice('error', err.message || 'Thao tác thất bại.');
        }
      },
    });
  };

  const handleResetPassword = (u) => { setResetTarget(u); setResetValue(''); setResetError(''); };
  const submitReset = async (e) => {
    e.preventDefault();
    if (resetBusy || resetValue.length < 12) return;
    setResetBusy(true); setResetError('');
    try {
      await adminApi.resetUserPassword(token, resetTarget.id, resetValue);
      setResetTarget(null); setResetValue(''); await loadData();
      showNotice('success','Đã đổi mật khẩu và thu hồi mọi phiên. Hãy chuyển mật khẩu mới riêng cho người dùng.');
    } catch (err) { setResetError(err.message); }
    finally { setResetBusy(false); }
  };

  const handleViewSessions = async (u) => {
    setSessionModalUser(u);
    try {
      const res = await adminApi.getUserSessions(token, u.id);
      setActiveSessions(res.sessions || []);
    } catch (err) {
      showNotice('error', err.message || 'Không lấy được phiên đăng nhập.');
    }
  };

  const handleRevokeAllSessions = (u) => {
    askConfirm({
      title: 'Thu hồi mọi phiên đăng nhập',
      message: `Đăng xuất bắt buộc tài khoản "${u.display_name}" khỏi tất cả thiết bị?`,
      confirmLabel: 'Thu hồi tất cả',
      tone: 'danger',
      onConfirm: async () => {
        try {
          const res = await adminApi.revokeUserSessions(token, u.id);
          setActiveSessions([]);
          await loadData();
          showNotice('success', `Đã thu hồi ${res.revoked_count || 0} phiên đăng nhập.`);
        } catch (err) {
          showNotice('error', err.message || 'Thu hồi phiên thất bại.');
        }
      },
    });
  };

  return (
    <div className="space-y-6">
      {/* 1. Danh sách Tài khoản Người dùng */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
            <Users className="h-4 w-4 text-bdu-600" />
            Quản lý tài khoản ({users.length})
          </h3>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            <div className="relative">
              <Search className="h-3.5 w-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={searchQ}
                onChange={(e) => setSearchQ(e.target.value)}
                placeholder="Tìm tên, email, MSSV..."
                className="rounded-xl border border-slate-200 bg-slate-50 pl-8 pr-3 py-1.5 dark:border-slate-700 dark:bg-slate-800"
              />
            </div>

            <select
              value={roleFilter}
              onChange={(e) => setRoleFilter(e.target.value)}
              className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 dark:border-slate-700 dark:bg-slate-800"
            >
              <option value="all">Mọi vai trò</option>
              <option value="student">Sinh viên</option>
              <option value="content_editor">Biên tập nội dung</option>
              <option value="admin">Admin</option>
            </select>

            <button
              type="button"
              onClick={() => setShowCreate((v) => !v)}
              className="inline-flex items-center gap-1 rounded-xl bdu-gradient px-3.5 py-1.5 font-semibold text-white shadow-sm hover:opacity-95"
            >
              <UserPlus className="h-3.5 w-3.5" />
              Tạo tài khoản
            </button>

            <button
              type="button"
              onClick={loadData}
              className="inline-flex items-center gap-1 rounded-xl border border-slate-200 px-3 py-1.5 font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            </button>
          </div>
        </div>

        {/* Biểu mẫu tạo user mới */}
        {showCreate && (
          <form
            onSubmit={handleCreateUser}
            className="rounded-xl border border-bdu-200 bg-bdu-50/40 p-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 text-xs dark:border-bdu-900 dark:bg-bdu-950/20"
          >
            <input
              required
              type="text"
              minLength={6}
              maxLength={32}
              value={newUser.username}
              onChange={(e) => setNewUser({ ...newUser, username: e.target.value })}
              placeholder="Tên đăng nhập (6–32 ký tự, vd: sv21050099)"
              className="rounded-xl border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-900"
            />
            <input
              required
              type="email"
              value={newUser.email}
              onChange={(e) => setNewUser({ ...newUser, email: e.target.value })}
              placeholder="Email (vd: 21050099@student.bdu.edu.vn)"
              className="rounded-xl border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-900"
            />
            <input
              required
              type="text"
              value={newUser.display_name}
              onChange={(e) => setNewUser({ ...newUser, display_name: e.target.value })}
              placeholder="Họ và tên hiển thị"
              className="rounded-xl border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-900"
            />
            <input
              required
              type="password"
              value={newUser.password}
              onChange={(e) => setNewUser({ ...newUser, password: e.target.value })}
              placeholder="Mật khẩu (ít nhất 12 ký tự)"
              minLength={12}
              maxLength={128}
              autoComplete="new-password"
              className="rounded-xl border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-900"
            />
            <select
              value={newUser.role}
              onChange={(e) => setNewUser({ ...newUser, role: e.target.value })}
              className="rounded-xl border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-900"
            >
              <option value="student">Sinh viên</option>
              <option value="content_editor">Biên tập nội dung</option>
              <option value="admin">Quản trị viên (Admin)</option>
            </select>
            <div className="flex gap-2">
              <button
                type="submit"
                className="flex-1 rounded-xl bdu-gradient py-2 font-semibold text-white"
              >
                Lưu tài khoản
              </button>
              <button
                type="button"
                onClick={() => setShowCreate(false)}
                className="rounded-xl border border-slate-300 px-3 py-2 font-semibold dark:border-slate-700"
              >
                Hủy
              </button>
            </div>
          </form>
        )}

        {/* Bảng người dùng */}
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 text-slate-500 dark:border-slate-800">
                <th className="py-2 pr-3">Tài khoản</th>
                <th className="py-2 px-3">Vai trò</th>
                <th className="py-2 px-3">Hoạt động</th>
                <th className="py-2 px-3">Trạng thái</th>
                <th className="py-2 pl-3 text-right">Hành động</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {users.map((u) => {
                const isSelf = currentUser?.id === u.id;
                return (
                  <tr key={u.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                    <td className="py-2.5 pr-3">
                      <div className="flex items-center gap-2.5">
                        <UserAvatarBadge user={u} size="sm" />
                        <div className="min-w-0">
                          <div className="font-semibold text-slate-900 dark:text-white truncate">
                            {u.display_name}
                          </div>
                          <div className="text-[11px] text-slate-400 truncate">
                            @{u.username} · {u.email || u.student_id || 'Chưa gắn email'}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td className="py-2.5 px-3">
                      <select
                        value={u.role}
                        disabled={isSelf}
                        onChange={(e) => handleChangeRole(u, e.target.value)}
                        className="rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-xs disabled:opacity-60 dark:border-slate-700 dark:bg-slate-800"
                      >
                        <option value="student">Sinh viên</option>
                        <option value="content_editor">Biên tập nội dung</option>
                        <option value="admin">Admin</option>
                      </select>
                    </td>
                    <td className="py-2.5 px-3 text-slate-600 dark:text-slate-300">
                      <div>
                        {u.session_count || 0} chat · {u.turn_count || 0} lượt hỏi
                      </div>
                      <button
                        type="button"
                        onClick={() => handleViewSessions(u)}
                        className="text-[11px] font-semibold text-bdu-600 hover:underline dark:text-bdu-400"
                      >
                        {u.active_login_sessions || 0} thiết bị đang đăng nhập
                      </button>
                    </td>
                    <td className="py-2.5 px-3">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                          u.is_active
                            ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300'
                            : 'bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300'
                        }`}
                      >
                        {u.is_active ? 'Hoạt động' : 'Đã khóa'}
                      </span>
                    </td>
                    <td className="py-2.5 pl-3 text-right space-x-1 whitespace-nowrap">
                      <button
                        type="button"
                        disabled={isSelf}
                        onClick={() => handleResetPassword(u)}
                        title="Đặt lại mật khẩu và thu hồi phiên"
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2 py-1 text-[11px] hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                      >
                        <KeyRound className="h-3 w-3" />
                        Reset MK
                      </button>
                      <button
                        type="button"
                        disabled={isSelf}
                        onClick={() => handleRevokeAllSessions(u)}
                        title="Đăng xuất khỏi mọi thiết bị"
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2 py-1 text-[11px] hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:hover:bg-slate-800"
                      >
                        <LogOut className="h-3 w-3" />
                        Thu hồi phiên
                      </button>
                      <button
                        type="button"
                        disabled={isSelf}
                        onClick={() => handleToggleLock(u)}
                        className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] disabled:opacity-40 ${
                          u.is_active
                            ? 'border-rose-200 text-rose-600 hover:bg-rose-50 dark:border-rose-900'
                            : 'border-emerald-200 text-emerald-600 hover:bg-emerald-50 dark:border-emerald-900'
                        }`}
                      >
                        {u.is_active ? <Lock className="h-3 w-3" /> : <Unlock className="h-3 w-3" />}
                        {u.is_active ? 'Khóa' : 'Mở'}
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        {/* Chi tiết phiên đăng nhập của user đang chọn */}
        {sessionModalUser && (
          <div className="rounded-xl border border-bdu-200 bg-bdu-50/40 p-4 space-y-2 dark:border-bdu-900 dark:bg-bdu-950/20 text-xs">
            <div className="flex items-center justify-between">
              <span className="font-bold text-slate-900 dark:text-white">
                Phiên đăng nhập còn hạn — {sessionModalUser.display_name} ({activeSessions.length})
              </span>
              <button
                type="button"
                onClick={() => setSessionModalUser(null)}
                className="font-semibold text-slate-500 hover:text-slate-900 dark:hover:text-white"
              >
                Đóng
              </button>
            </div>
            {activeSessions.length === 0 ? (
              <div className="text-slate-500">Không có phiên đăng nhập nào đang hoạt động.</div>
            ) : (
              <div className="space-y-1.5">
                {activeSessions.map((s) => (
                  <div
                    key={s.id}
                    className="flex flex-wrap justify-between gap-2 rounded-lg bg-white px-3 py-2 dark:bg-slate-900"
                  >
                    <span className="font-mono text-[11px] text-slate-600 dark:text-slate-300 truncate max-w-md">
                      IP: {s.ip_address || 'local'} · {s.user_agent || 'Trình duyệt'}
                    </span>
                    <span className="text-[11px] text-slate-400">
                      Hết hạn: {s.expires_at?.slice(0, 16).replace('T', ' ')}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </section>

      {/* 2. Nhật ký tác động Quản trị (Audit Logs) */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-3 dark:border-slate-800 dark:bg-slate-900">
        <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
          <History className="h-4 w-4 text-bdu-600" />
          Nhật ký tác động Quản trị (`admin_audit_logs`)
        </h3>

        {auditLogs.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-200 py-6 text-center text-xs text-slate-400 dark:border-slate-800">
            Chưa ghi nhận thao tác quản trị nào.
          </div>
        ) : (
          <div className="max-h-72 overflow-y-auto custom-scrollbar divide-y divide-slate-100 dark:divide-slate-800 text-xs">
            {auditLogs.map((a) => (
              <div key={a.id} className="py-2 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="font-semibold text-slate-800 dark:text-slate-200">
                    {a.admin_name || `Admin #${a.admin_id}`}
                  </span>{' '}
                  thực hiện{' '}
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-bdu-700 dark:bg-slate-800 dark:text-bdu-300">
                    {a.action}
                  </span>{' '}
                  trên <span className="font-mono">{a.target_table}</span>
                  {a.target_id ? ` (${a.target_id})` : ''}
                </div>
                <span className="text-[11px] text-slate-400">
                  {a.ip_address ? `${a.ip_address} · ` : ''}
                  {a.created_at?.slice(0, 19).replace('T', ' ')}
                </span>
              </div>
            ))}
          </div>
        )}
      </section>
      {resetTarget && <div className="fixed inset-0 z-[65] flex items-center justify-center bg-slate-900/60 p-4">
        <form onSubmit={submitReset} role="dialog" aria-modal="true" className="w-full max-w-sm space-y-3 rounded-2xl bg-white p-5 shadow-2xl dark:bg-slate-900">
          <h3 className="font-bold">Đặt lại mật khẩu: {resetTarget.username}</h3>
          <p className="text-xs text-slate-500">Chỉ thực hiện sau khi xác minh chủ tài khoản. Tất cả phiên của người dùng sẽ bị thu hồi.</p>
          <label htmlFor="admin-reset-password" className="block text-xs font-semibold">Mật khẩu mới</label>
          <input id="admin-reset-password" type="password" autoComplete="new-password" minLength={12} maxLength={128} required value={resetValue} onChange={e=>setResetValue(e.target.value)} className="w-full rounded-xl border border-slate-300 bg-white p-2 dark:border-slate-700 dark:bg-slate-800"/>
          {resetError && <p role="alert" className="text-xs text-red-600">{resetError}</p>}
          <div className="flex justify-end gap-2"><button type="button" disabled={resetBusy} onClick={()=>{setResetTarget(null);setResetValue('');}} className="rounded-lg px-3 py-2 text-xs">Hủy</button><button type="submit" disabled={resetBusy} className="rounded-lg bg-red-600 px-3 py-2 text-xs font-semibold text-white">{resetBusy?'Đang xử lý…':'Đặt lại mật khẩu'}</button></div>
        </form>
      </div>}
    </div>
  );
}
