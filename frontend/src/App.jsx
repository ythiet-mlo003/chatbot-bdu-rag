/**
 * Tệp: frontend/src/App.jsx
 * Phân hệ: Bộ điều phối trung tâm Giao diện Web BDU
 * Mục đích:
 *   Quản lý trạng thái toàn cục của ứng dụng:
 *     - Xác thực tài khoản (JWT Session Storage / Local Storage "Lưu đăng nhập")
 *     - Cấu hình công khai từ Backend (`/api/v1/config`)
 *     - Chủ đề màu sắc & cảnh nền động (xem trước 1-click và hoàn nguyên nếu Hủy)
 *     - Luồng hỏi đáp SSE kèm hủy ngang (`AbortController`) & `request_id` chống trùng lặp
 *     - Quản lý lịch sử phiên trò chuyện (tìm kiếm, ghim, đổi tên, xuất Markdown, xóa)
 *     - Hộp thoại xác nhận chung (`ConfirmActionModal`) & thông báo nổi (`StatusToastBanner`)
 *     - Chuyển đổi qua lại giữa Giao diện Chat sinh viên và Trang Quản trị Admin.
 */
import React, { useState, useEffect, useRef, useCallback } from 'react';
import { authApi } from './services/authApi';
import { chatApi } from './services/chatApi';
import { applyThemePreset } from './constants/themePresets';
import {
  generateRequestId,
  downloadTextFile,
  buildConversationMarkdown,
} from './utils/formatHelpers';
import ConfirmActionModal from './components/common/ConfirmActionModal';
import StatusToastBanner from './components/common/StatusToastBanner';
import { BotAvatarContext, DEFAULT_BOT_AVATAR } from './components/common/BotLogoAvatar';
import AccountAuthModal from './features/auth/AccountAuthModal';
import UserSettingsModal from './features/settings/UserSettingsModal';
import ChatWorkspace from './features/chat/ChatWorkspace';
import AdminShellLayout from './features/admin/AdminShellLayout';

const TOKEN_STORAGE_KEY = 'bdu_auth_token';
const DARK_STORAGE_KEY = 'bdu_dark_mode';
const ACTIVE_CONV_STORAGE_KEY = 'bdu_active_conv_id';
const GUEST_STORE_KEY = 'bdu_guest_chat_sessions';
const LEGACY_GUEST_KEY = 'bdu_guest_chat_session';
// Khách được tạo tối đa 2 cuộc trò chuyện tạm thời và lưu giữ trong 2 giờ khi tải lại trang
const MAX_GUEST_SESSIONS = 2;
const GUEST_CHAT_TTL_MS = 2 * 60 * 60 * 1000;

function readStoredToken() {
  return localStorage.getItem(TOKEN_STORAGE_KEY) || sessionStorage.getItem(TOKEN_STORAGE_KEY) || '';
}

function saveStoredToken(token, rememberMe) {
  localStorage.removeItem(TOKEN_STORAGE_KEY);
  sessionStorage.removeItem(TOKEN_STORAGE_KEY);
  if (!token) return;
  if (rememberMe) {
    localStorage.setItem(TOKEN_STORAGE_KEY, token);
  } else {
    sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
  }
}

/** Đọc tối đa 2 cuộc trò chuyện tạm thời của khách nếu còn trong thời hạn 2 giờ. */
function readGuestStore() {
  try {
    localStorage.removeItem(LEGACY_GUEST_KEY);
    const raw = localStorage.getItem(GUEST_STORE_KEY);
    if (!raw) return { sessions: [], activeId: null };
    const parsed = JSON.parse(raw);
    if (!parsed || !Array.isArray(parsed.sessions) || parsed.sessions.length === 0) {
      localStorage.removeItem(GUEST_STORE_KEY);
      return { sessions: [], activeId: null };
    }
    if (!parsed.updatedAt || Date.now() - parsed.updatedAt > GUEST_CHAT_TTL_MS) {
      localStorage.removeItem(GUEST_STORE_KEY);
      return { sessions: [], activeId: null };
    }
    const cleanSessions = parsed.sessions
      .filter((s) => s && s.session_id && Array.isArray(s.turns) && s.turns.length > 0)
      .slice(0, MAX_GUEST_SESSIONS)
      .map((s) => ({
        ...s,
        is_pinned: Boolean(s.is_pinned),
        turns: s.turns.map((t) => ({ ...t, _animate: false })),
      }));
    if (cleanSessions.length === 0) {
      localStorage.removeItem(GUEST_STORE_KEY);
      return { sessions: [], activeId: null };
    }
    const activeExists = cleanSessions.some((s) => s.session_id === parsed.activeId);
    return {
      sessions: cleanSessions,
      activeId: activeExists ? parsed.activeId : null,
    };
  } catch {
    localStorage.removeItem(GUEST_STORE_KEY);
    return { sessions: [], activeId: null };
  }
}

/** Lưu danh sách cuộc trò chuyện tạm thời của khách vào localStorage. */
function saveGuestStore(sessions, activeId) {
  try {
    if (!Array.isArray(sessions) || sessions.length === 0) {
      localStorage.removeItem(GUEST_STORE_KEY);
      return;
    }
    const sanitized = sessions.slice(0, MAX_GUEST_SESSIONS).map((s) => ({
      session_id: s.session_id,
      title: s.title || 'Cuộc trò chuyện',
      is_pinned: Boolean(s.is_pinned),
      updated_at: s.updated_at || new Date().toISOString(),
      turns: (s.turns || []).map((t) => ({ ...t, _animate: false })),
    }));
    localStorage.setItem(
      GUEST_STORE_KEY,
      JSON.stringify({
        sessions: sanitized,
        activeId: activeId || null,
        updatedAt: Date.now(),
      })
    );
  } catch {
    // Bỏ qua nếu trình duyệt chặn lưu localStorage hoặc vượt dung lượng
  }
}

function clearGuestStore() {
  try {
    localStorage.removeItem(GUEST_STORE_KEY);
    localStorage.removeItem(LEGACY_GUEST_KEY);
  } catch {
    // Không cần xử lý thêm
  }
}

export default function App() {
  // --- 1. Trạng thái Xác thực & Giao diện tổng ---
  const [token, setToken] = useState(() => readStoredToken());
  const [user, setUser] = useState(null);
  const [view, setView] = useState('chat'); // 'chat' | 'admin'
  const [publicConfig, setPublicConfig] = useState(null);

  const [darkMode, setDarkMode] = useState(() => {
    const saved = localStorage.getItem(DARK_STORAGE_KEY);
    if (saved !== null) return saved === '1';
    return window.matchMedia?.('(prefers-color-scheme: dark)')?.matches || false;
  });

  // Chủ đề chính thức và giá trị xem trước khi mở modal Cài đặt (hỗ trợ chọn 1 lần ăn ngay)
  const [savedTheme, setSavedTheme] = useState(() => localStorage.getItem('bdu_theme_preset') || 'bdu');
  const [savedOpacity, setSavedOpacity] = useState(() => {
    const val = Number(localStorage.getItem('bdu_theme_opacity') || 75);
    return Number.isFinite(val) ? val : 75;
  });
  const [previewTheme, setPreviewTheme] = useState(null);
  const [previewOpacity, setPreviewOpacity] = useState(null);

  const activeThemeId = previewTheme ?? user?.theme_preset ?? savedTheme;
  const activeOpacity = previewOpacity ?? user?.theme_opacity ?? savedOpacity;

  // --- 2. Trạng thái Modals, Xác nhận & Thông báo ---
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [settingsModalOpen, setSettingsModalOpen] = useState(false);
  const [confirmDialog, setConfirmDialog] = useState(null);
  const [notice, setNotice] = useState(null);
  const noticeTimerRef = useRef(null);

  // Khôi phục tối đa 2 cuộc trò chuyện tạm thời cho khách (nếu chưa đăng nhập và còn trong hạn 2 giờ)
  const [initialGuestStore] = useState(() =>
    !readStoredToken() ? readGuestStore() : { sessions: [], activeId: null }
  );
  const [initialAuthConvId] = useState(() =>
    readStoredToken() ? localStorage.getItem(ACTIVE_CONV_STORAGE_KEY) : null
  );

  // --- 3. Trạng thái Không gian Chat ---
  const [desktopSidebarOpen, setDesktopSidebarOpen] = useState(true);
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [conversations, setConversations] = useState([]);
  const [guestSessions, setGuestSessions] = useState(() => initialGuestStore.sessions);
  const [activeConvId, setActiveConvId] = useState(
    () => initialAuthConvId || initialGuestStore.activeId || null
  );
  const [restoringConv, setRestoringConv] = useState(() => Boolean(initialAuthConvId));
  const restoredConvRef = useRef(false);
  const [historySearch, setHistorySearch] = useState('');
  const [defaultScope, setDefaultScope] = useState('');
  const [turns, setTurns] = useState(() => {
    const found = initialGuestStore.sessions.find(
      (s) => s.session_id === initialGuestStore.activeId
    );
    return found ? found.turns : [];
  });
  const [chatKey, setChatKey] = useState(1);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [pendingQuestion, setPendingQuestion] = useState('');
  const [stage, setStage] = useState(null);
  const [panelState, setPanelState] = useState({ open: false, turn: null, tab: 'evidence' });
  const abortControllerRef = useRef(null);
  const activeRequestRef = useRef(null);
  const lastFailedRequestRef = useRef(null);
  const sendEpochRef = useRef(0);
  const turnsRef = useRef(turns);
  turnsRef.current = turns;
  const guestSessionsRef = useRef(guestSessions);
  guestSessionsRef.current = guestSessions;

  // Áp dụng Dark Mode lên thẻ gốc <html>
  useEffect(() => {
    document.documentElement.classList.toggle('dark', darkMode);
    localStorage.setItem(DARK_STORAGE_KEY, darkMode ? '1' : '0');
  }, [darkMode]);

  // Áp dụng bộ biến màu CSS của chủ đề hiện hành
  useEffect(() => {
    applyThemePreset(activeThemeId);
  }, [activeThemeId]);

  // Hiển thị thông báo góc dưới phải và tự tắt sau 3.5 giây
  const showNotice = useCallback((type, message) => {
    if (noticeTimerRef.current) clearTimeout(noticeTimerRef.current);
    setNotice({ type, message });
    noticeTimerRef.current = setTimeout(() => setNotice(null), 3600);
  }, []);

  // Chuẩn hóa cấu hình hộp thoại xác nhận cho cả Settings & 8 Admin Tabs
  const askConfirm = useCallback((cfg) => {
    setConfirmDialog({
      title: cfg.title || 'Xác nhận thao tác',
      message: cfg.message || 'Bạn có chắc chắn muốn thực hiện thay đổi này không?',
      confirmText: cfg.confirmText || cfg.confirmLabel || 'Xác nhận',
      cancelText: cfg.cancelText || 'Hủy',
      variant: cfg.variant || (cfg.tone === 'danger' ? 'danger' : 'primary'),
      silentCancel: Boolean(cfg.silentCancel),
      onConfirm: cfg.onConfirm,
    });
  }, []);

  const handleDialogConfirm = async () => {
    const fn = confirmDialog?.onConfirm;
    setConfirmDialog(null);
    if (typeof fn === 'function') {
      await fn();
    }
  };

  const handleDialogCancel = () => {
    const silent = Boolean(confirmDialog?.silentCancel);
    setConfirmDialog(null);
    if (!silent) {
      showNotice('cancelled', 'Đã hủy thao tác.');
    }
  };

  // Tải cấu hình công khai từ Backend (`/api/v1/config`)
  const refreshPublicConfig = useCallback(async () => {
    try {
      const cfg = await chatApi.getPublicConfig();
      setPublicConfig(cfg);
    } catch {
      setPublicConfig((prev) => prev || { status: 'offline', mock_mode: false });
    }
  }, []);

  useEffect(() => {
    refreshPublicConfig();
  }, [refreshPublicConfig]);

  // Đồng bộ nhẹ cuộc trò chuyện tạm thời đang mở của khách từ Backend khi reload
  useEffect(() => {
    const activeId = initialGuestStore?.activeId;
    if (token || !activeId) return;
    let cancelled = false;
    chatApi
      .getSessionHistory('', activeId)
      .then((res) => {
        if (cancelled) return;
        if (Array.isArray(res?.turns) && res.turns.length > 0) {
          const synced = res.turns.map((t) => ({ ...t, _animate: false }));
          setTurns(synced);
          setGuestSessions((prev) => {
            const next = prev.map((s) =>
              s.session_id === activeId ? { ...s, turns: synced } : s
            );
            saveGuestStore(next, activeId);
            return next;
          });
        }
      })
      .catch(() => {
        // Giữ nguyên dữ liệu tạm trong localStorage nếu không đối chiếu được
      });
    return () => {
      cancelled = true;
    };
  }, [token, initialGuestStore]);

  // Kiểm tra phiên đăng nhập sẵn có khi mới mở trang & khôi phục cuộc trò chuyện đang mở trước khi F5
  useEffect(() => {
    if (!token) {
      setUser(null);
      setRestoringConv(false);
      return;
    }
    let cancelled = false;
    authApi
      .getMe(token)
      .then(async (res) => {
        if (cancelled) return;
        const me = res.user;
        setUser(me);
        if (me?.theme_preset) setSavedTheme(me.theme_preset);
        if (me?.theme_opacity != null) setSavedOpacity(me.theme_opacity);

        const savedConvId = localStorage.getItem(ACTIVE_CONV_STORAGE_KEY);
        if (savedConvId && !restoredConvRef.current) {
          restoredConvRef.current = true;
          try {
            const hist = await chatApi.getSessionHistory(token, savedConvId);
            if (cancelled) return;
            const loadedTurns = (hist?.turns || []).map((t) => ({ ...t, _animate: false }));
            setActiveConvId(savedConvId);
            setTurns(loadedTurns);
          } catch {
            if (cancelled) return;
            localStorage.removeItem(ACTIVE_CONV_STORAGE_KEY);
            setActiveConvId(null);
            setTurns([]);
          }
        }
        if (!cancelled) setRestoringConv(false);
      })
      .catch(() => {
        if (cancelled) return;
        saveStoredToken('', false);
        localStorage.removeItem(ACTIVE_CONV_STORAGE_KEY);
        localStorage.removeItem('bdu_theme_preset');
        localStorage.removeItem('bdu_theme_opacity');
        setSavedTheme('bdu');
        setSavedOpacity(75);
        setPreviewTheme(null);
        setPreviewOpacity(null);
        setActiveConvId(null);
        setTurns([]);
        setRestoringConv(false);
        setToken('');
        setUser(null);
      });
    return () => {
      cancelled = true;
    };
  }, [token]);

  // Tải danh sách phiên trò chuyện khi đã đăng nhập hoặc khi từ khóa tìm kiếm thay đổi
  const refreshSessions = useCallback(async () => {
    if (!token || !user) {
      setConversations([]);
      return;
    }
    try {
      const res = await chatApi.listSessions(token, historySearch);
      setConversations(res.sessions || []);
    } catch {
      // Giữ nguyên danh sách hiện tại nếu mất mạng tạm thời
    }
  }, [token, user, historySearch]);

  useEffect(() => {
    const timer = setTimeout(() => {
      refreshSessions();
    }, 150);
    return () => clearTimeout(timer);
  }, [refreshSessions]);

  // Khi đăng nhập hoặc đăng ký thành công
  const handleAuthSuccess = (newToken, loggedUser, rememberMe) => {
    saveStoredToken(newToken, rememberMe);
    setToken(newToken);
    setUser(loggedUser);
    if (loggedUser?.theme_preset) {
      setSavedTheme(loggedUser.theme_preset);
      localStorage.setItem('bdu_theme_preset', loggedUser.theme_preset);
    }
    if (loggedUser?.theme_opacity != null) {
      setSavedOpacity(loggedUser.theme_opacity);
      localStorage.setItem('bdu_theme_opacity', String(loggedUser.theme_opacity));
    }
    setPreviewTheme(null);
    setPreviewOpacity(null);
    clearGuestStore();
    localStorage.removeItem(ACTIVE_CONV_STORAGE_KEY);
    restoredConvRef.current = true;
    setRestoringConv(false);
    setGuestSessions([]);
    setActiveConvId(null);
    setTurns([]);
    setChatKey((k) => k + 1);
    setPanelState({ open: false, turn: null, tab: 'evidence' });
    showNotice('success', `Chào mừng ${loggedUser.display_name}!`);

    // Chỉ Admin được vào trang quản trị; quyền Biên tập viên chưa có API riêng.
    if (loggedUser.role === 'admin') {
      setView('admin');
    }
  };

  // Đăng xuất an toàn (có thu hồi session token trên Backend)
  const performLogout = async () => {
    try {
      if (token) await authApi.logout(token);
    } catch {
      // Bỏ qua lỗi mạng khi đăng xuất
    }
    saveStoredToken('', false);
    clearGuestStore();
    localStorage.removeItem(ACTIVE_CONV_STORAGE_KEY);
    localStorage.removeItem('bdu_theme_preset');
    localStorage.removeItem('bdu_theme_opacity');
    setSavedTheme('bdu');
    setSavedOpacity(75);
    setPreviewTheme(null);
    setPreviewOpacity(null);
    setRestoringConv(false);
    setPendingQuestion('');
    setToken('');
    setUser(null);
    setConversations([]);
    setGuestSessions([]);
    setActiveConvId(null);
    setTurns([]);
    setChatKey((k) => k + 1);
    setSettingsModalOpen(false);
    setView('chat');
    showNotice('success', 'Đã đăng xuất tài khoản.');
  };

  // Đưa khung chat trở về màn hình chào mừng & danh sách chủ đề ban đầu
  const resetToWelcomeHome = useCallback((persistGuestActiveNull = false) => {
    sendEpochRef.current += 1;
    const inflight = activeRequestRef.current;
    activeRequestRef.current = null;
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    if (inflight?.sessionId && inflight?.requestId) {
      chatApi.cancelChat(token, inflight).catch(() => {});
    }
    localStorage.removeItem(ACTIVE_CONV_STORAGE_KEY);
    setRestoringConv(false);
    setPendingQuestion('');
    setLoading(false);
    setStage(null);
    setActiveConvId(null);
    setTurns([]);
    setChatKey((k) => k + 1);
    setPanelState({ open: false, turn: null, tab: 'evidence' });
    setMobileSidebarOpen(false);
    if (persistGuestActiveNull) {
      saveGuestStore(guestSessionsRef.current, null);
    }
  }, []);

  // Nhắc đăng nhập khi khách đã tạo đủ tối đa 2 cuộc trò chuyện
  const promptGuestLoginLimit = useCallback(() => {
    setMobileSidebarOpen(false);
    askConfirm({
      title: 'Đăng nhập để tạo thêm cuộc trò chuyện',
      message:
        'Ở chế độ khách, bạn chỉ được tạo tối đa 2 cuộc trò chuyện tạm thời. Vui lòng đăng nhập để tạo thêm không giới hạn và lưu lịch sử lâu dài.',
      confirmText: 'Đăng nhập ngay',
      cancelText: 'Ở lại',
      silentCancel: true,
      onConfirm: () => setAuthModalOpen(true),
    });
  }, [askConfirm]);

  // Bắt đầu cuộc trò chuyện mới (chế độ khách tối đa 2 cuộc trò chuyện)
  const handleNewChat = () => {
    if (!user && guestSessions.length >= MAX_GUEST_SESSIONS) {
      promptGuestLoginLimit();
      return;
    }
    resetToWelcomeHome(!user);
  };

  // Chọn một cuộc trò chuyện cũ từ Sidebar (hỗ trợ cả Khách và Đã đăng nhập)
  const handleSelectConversation = async (sid) => {
    sendEpochRef.current += 1;
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    activeRequestRef.current = null;
    lastFailedRequestRef.current = null;
    setLoading(false);
    setPendingQuestion('');
    setStage(null);
    setMobileSidebarOpen(false);
    setPanelState({ open: false, turn: null, tab: 'evidence' });
    setActiveConvId(sid);

    if (!user) {
      const target = guestSessions.find((s) => s.session_id === sid);
      const cachedTurns = target ? target.turns.map((t) => ({ ...t, _animate: false })) : [];
      setTurns(cachedTurns);
      setChatKey((k) => k + 1);
      saveGuestStore(guestSessions, sid);
      try {
        const res = await chatApi.getSessionHistory('', sid);
        if (Array.isArray(res?.turns) && res.turns.length > 0) {
          const synced = res.turns.map((t) => ({ ...t, _animate: false }));
          setTurns(synced);
          const nextList = guestSessionsRef.current.map((s) =>
            s.session_id === sid ? { ...s, turns: synced } : s
          );
          setGuestSessions(nextList);
          saveGuestStore(nextList, sid);
        }
      } catch {
        // Dùng dữ liệu tạm có sẵn
      }
      return;
    }

    try {
      localStorage.setItem(ACTIVE_CONV_STORAGE_KEY, sid);
      const res = await chatApi.getSessionHistory(token, sid);
      const loadedTurns = (res.turns || []).map((t) => ({ ...t, _animate: false }));
      setTurns(loadedTurns);
      setChatKey((k) => k + 1);
    } catch (err) {
      showNotice('error', err.message || 'Không tải được nội dung cuộc trò chuyện.');
    }
  };

  // Đổi tên cuộc trò chuyện
  const handleRenameConversation = async (sid, newTitle) => {
    if (!user) {
      const next = guestSessions.map((s) =>
        s.session_id === sid ? { ...s, title: newTitle } : s
      );
      setGuestSessions(next);
      saveGuestStore(next, activeConvId);
      chatApi.patchSession('', sid, { title: newTitle }).catch(() => {});
      showNotice('success', 'Đã đổi tên cuộc trò chuyện.');
      return;
    }
    try {
      await chatApi.patchSession(token, sid, { title: newTitle });
      setConversations((prev) =>
        prev.map((c) => (c.session_id === sid ? { ...c, title: newTitle } : c))
      );
      showNotice('success', 'Đã đổi tên cuộc trò chuyện.');
    } catch (err) {
      showNotice('error', err.message || 'Không thể đổi tên.');
    }
  };

  // Ghim hoặc bỏ ghim cuộc trò chuyện lên đầu danh sách
  const handleTogglePinConversation = async (sid, nextPinned) => {
    if (!user) {
      const next = guestSessions.map((s) =>
        s.session_id === sid ? { ...s, is_pinned: nextPinned } : s
      );
      setGuestSessions(next);
      saveGuestStore(next, activeConvId);
      chatApi.patchSession('', sid, { is_pinned: nextPinned }).catch(() => {});
      return;
    }
    try {
      await chatApi.patchSession(token, sid, { is_pinned: nextPinned });
      await refreshSessions();
    } catch (err) {
      showNotice('error', err.message || 'Không thể cập nhật trạng thái ghim.');
    }
  };

  // Xóa một cuộc trò chuyện (khi xóa hết hoặc xóa cuộc trò chuyện đang mở sẽ tự quay về trang chủ)
  const handleDeleteConversation = (sid, title) => {
    askConfirm({
      title: 'Xóa cuộc trò chuyện',
      message: `Xóa cuộc trò chuyện "${title || 'Không tiêu đề'}" khỏi lịch sử?`,
      confirmLabel: 'Xóa ngay',
      tone: 'danger',
      onConfirm: async () => {
        if (!user) {
          chatApi.deleteSession('', sid).catch(() => {});
          const remaining = guestSessionsRef.current.filter((s) => s.session_id !== sid);
          setGuestSessions(remaining);
          if (remaining.length === 0 || activeConvId === sid) {
            saveGuestStore(remaining, null);
            resetToWelcomeHome(false);
          } else {
            saveGuestStore(remaining, activeConvId);
          }
          showNotice('success', 'Đã xóa cuộc trò chuyện.');
          return;
        }
        try {
          await chatApi.deleteSession(token, sid);
          const remaining = conversations.filter((c) => c.session_id !== sid);
          setConversations(remaining);
          if (remaining.length === 0 || activeConvId === sid) {
            resetToWelcomeHome(false);
          }
          await refreshSessions();
          showNotice('success', 'Đã xóa cuộc trò chuyện.');
        } catch (err) {
          showNotice('error', err.message || 'Xóa cuộc trò chuyện thất bại.');
        }
      },
    });
  };

  // Xuất lịch sử cuộc trò chuyện sang tệp Markdown (.md)
  const handleExportConversation = async (sid, title) => {
    try {
      let exportTurns = turns;
      if (sid !== activeConvId) {
        if (!user) {
          exportTurns = guestSessions.find((s) => s.session_id === sid)?.turns || [];
        } else {
          const res = await chatApi.getSessionHistory(token, sid);
          exportTurns = res.turns || [];
        }
      }
      const md = buildConversationMarkdown(title || 'Cuộc trò chuyện với ChatBDU', exportTurns);
      downloadTextFile(`bdu_chat_${String(sid).slice(0, 8)}.md`, md, 'text/markdown;charset=utf-8');
      showNotice('success', 'Đã tải xuống lịch sử trò chuyện (.md).');
    } catch (err) {
      showNotice('error', err.message || 'Không xuất được lịch sử.');
    }
  };

  // Hủy luồng SSE đang chạy và báo scheduler (phân biệt hủy hàng đợi vs ngừng nhận khi đang chạy)
  const handleCancelStream = () => {
    sendEpochRef.current += 1;
    const inflight = activeRequestRef.current;
    activeRequestRef.current = null;
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    setLoading(false);
    setPendingQuestion('');
    setStage(null);
    if (inflight?.sessionId && inflight?.requestId) {
      chatApi
        .cancelChat(token, { sessionId: inflight.sessionId, requestId: inflight.requestId })
        .then((res) => {
          if (res?.status === 'cancelled_queued') {
            showNotice('cancelled', 'Đã hủy yêu cầu khỏi hàng đợi.');
          } else if (res?.status === 'stop_requested_running') {
            showNotice('cancelled', 'Đã ngừng nhận phản hồi; máy chủ đang hoàn tất giải phóng GPU.');
          }
        })
        .catch(() => {});
    }
  };

  // Gửi câu hỏi tới Backend (`/api/v1/chat/stream`)
  const handleSendMessage = async (rawText) => {
    const message = String(rawText || '').trim();
    if (!message || loading) return;

    // Nếu admin tắt chế độ khách -> bật modal đăng nhập
    if (!user && publicConfig?.allow_guest_chat === false) {
      setAuthModalOpen(true);
      return;
    }

    // Chặn khách tạo cuộc trò chuyện thứ 3 khi chưa đăng nhập
    if (!user && !activeConvId && guestSessions.length >= MAX_GUEST_SESSIONS) {
      promptGuestLoginLimit();
      return;
    }

    const requestEpoch = ++sendEpochRef.current;
    let targetSessionId = activeConvId;
    if (!targetSessionId) {
      try {
        const createdSess = await chatApi.createSession(
          token,
          message.slice(0, 60),
          defaultScope || ''
        );
        if (sendEpochRef.current !== requestEpoch) return;
        targetSessionId = createdSess.session_id;
        setActiveConvId(targetSessionId);
        if (user) {
          localStorage.setItem(ACTIVE_CONV_STORAGE_KEY, targetSessionId);
        }
      } catch (err) {
        showNotice('error', err.message || 'Không thể khởi tạo cuộc trò chuyện mới.');
        return;
      }
    }

    // Tái sử dụng request_id nếu người dùng thử lại đúng câu vừa lỗi mạng trên cùng phiên
    const prevFailed = lastFailedRequestRef.current;
    const reuseReqId =
      prevFailed &&
      prevFailed.sessionId === targetSessionId &&
      prevFailed.message === message
        ? prevFailed.requestId
        : null;
    const requestId = reuseReqId || generateRequestId();
    lastFailedRequestRef.current = null;

    setInput('');
    setPendingQuestion(message);
    setLoading(true);
    setStage({ stage: 'planner', message: 'Đang phân tích câu hỏi & ngữ cảnh...' });

    const controller = new AbortController();
    abortControllerRef.current = controller;
    activeRequestRef.current = { sessionId: targetSessionId, requestId, epoch: requestEpoch };

    try {
      const result = await chatApi.streamChat({
        token,
        message,
        sessionId: targetSessionId,
        requestId,
        defaultScope,
        signal: controller.signal,
        onStage: (evt) => {
          if (sendEpochRef.current === requestEpoch) setStage(evt);
        },
      });

      if (sendEpochRef.current !== requestEpoch) return;

      const completedTurn = { ...result, _animate: true };
      const nextSessionId = result.session_id || targetSessionId;
      const nextTurns = [...turnsRef.current, completedTurn];
      setTurns(nextTurns);

      if (nextSessionId) {
        setActiveConvId(nextSessionId);
        if (user) {
          localStorage.setItem(ACTIVE_CONV_STORAGE_KEY, nextSessionId);
        }
      }
      if (user) {
        refreshSessions();
      } else if (nextSessionId) {
        const prevList = guestSessionsRef.current;
        const existing = prevList.find((s) => s.session_id === nextSessionId);
        const nowIso = new Date().toISOString();
        const updatedSession = {
          session_id: nextSessionId,
          title: existing?.title || message.slice(0, 60),
          is_pinned: Boolean(existing?.is_pinned),
          updated_at: nowIso,
          turns: nextTurns.map((t) => ({ ...t, _animate: false })),
        };
        const nextGuestList = existing
          ? prevList.map((s) => (s.session_id === nextSessionId ? updatedSession : s))
          : [updatedSession, ...prevList].slice(0, MAX_GUEST_SESSIONS);
        setGuestSessions(nextGuestList);
        saveGuestStore(nextGuestList, nextSessionId);
      }
    } catch (err) {
      if (sendEpochRef.current !== requestEpoch) return;
      if (err.name === 'AbortError') {
        showNotice('cancelled', 'Đã dừng tạo câu trả lời.');
      } else {
        lastFailedRequestRef.current = { sessionId: targetSessionId, message, requestId };
        setTurns((prev) => [
          ...prev,
          {
            turn_id: `err_${Date.now()}`,
            question: message,
            answer: err.message || 'Xin lỗi, đã xảy ra lỗi khi kết nối máy chủ.',
            status: 'error',
            sources: [],
            evidence: [],
            metrics: { duration_seconds: 0 },
            _animate: false,
          },
        ]);
      }
    } finally {
      if (activeRequestRef.current?.epoch === requestEpoch) {
        activeRequestRef.current = null;
      }
      if (sendEpochRef.current === requestEpoch) {
        abortControllerRef.current = null;
        setLoading(false);
        setPendingQuestion('');
        setStage(null);
      }
    }
  };

  // Gửi phản hồi Like / Dislike cho một lượt trả lời (hỗ trợ cả dạng 1 tham số hoặc 2 tham số)
  const handleFeedbackTurn = async (turnOrPayload, maybePayload) => {
    const turnItem = maybePayload ? turnOrPayload || {} : turnOrPayload || {};
    const payload = maybePayload || turnOrPayload || {};
    try {
      const safeTurnId =
        turnItem.turn_id && !String(turnItem.turn_id).startsWith('err_')
          ? turnItem.turn_id
          : null;
      await chatApi.submitFeedback(token, {
        turn_id: safeTurnId,
        question: turnItem.question || payload.question || '',
        answer: turnItem.answer || payload.answer || '',
        rating: payload.rating,
        reason_code: payload.reason_code || '',
        comment: payload.comment || '',
      });
    } catch (err) {
      showNotice('error', err.message || 'Không gửi được đánh giá.');
    }
  };

  // Mở ngăn kéo Trích dẫn gốc hoặc Chi tiết truy xuất
  const handleOpenPanel = (turn, tab = 'evidence') => {
    setPanelState({ open: true, turn, tab });
  };

  const isAdminUser = user?.role === 'admin';
  const botAvatarUrl = publicConfig?.bot_avatar_url || DEFAULT_BOT_AVATAR;

  // Sắp xếp và lọc danh sách cuộc trò chuyện hiển thị ở thanh bên trái (cho cả Khách và Sinh viên)
  const displayedConversations = user
    ? conversations
    : [...guestSessions]
        .sort((a, b) => {
          if (Boolean(a.is_pinned) !== Boolean(b.is_pinned)) {
            return a.is_pinned ? -1 : 1;
          }
          return String(b.updated_at || '').localeCompare(String(a.updated_at || ''));
        })
        .filter((s) => {
          const q = historySearch.trim().toLowerCase();
          if (!q) return true;
          return (
            String(s.title || '').toLowerCase().includes(q) ||
            (s.turns || []).some((t) => String(t.question || '').toLowerCase().includes(q))
          );
        });

  // Cập nhật biểu tượng tab trình duyệt (favicon) & tiêu đề theo cấu hình ChatBDU
  useEffect(() => {
    const iconEl = document.querySelector("link[rel*='icon']");
    if (iconEl) {
      iconEl.href = botAvatarUrl;
    }
  }, [botAvatarUrl]);

  useEffect(() => {
    const titleBrand = publicConfig?.chatbot_title || 'ChatBDU';
    document.title = `${titleBrand} · Trợ lý sinh viên Trường Đại học Bình Dương`;
  }, [publicConfig?.chatbot_title]);

  return (
    <BotAvatarContext.Provider value={botAvatarUrl}>
      {view === 'admin' && isAdminUser ? (
        <AdminShellLayout
          user={user}
          token={token}
          darkMode={darkMode}
          onToggleDark={() => setDarkMode((d) => !d)}
          onBackToChat={() => setView('chat')}
          onLogout={() =>
            askConfirm({
              title: 'Đăng xuất tài khoản',
              message: 'Bạn muốn đăng xuất khỏi trang Quản trị và quay về màn hình sinh viên?',
              confirmLabel: 'Đăng xuất',
              tone: 'danger',
              onConfirm: performLogout,
            })
          }
          onPublicConfigChanged={refreshPublicConfig}
          askConfirm={askConfirm}
          showNotice={showNotice}
        />
      ) : (
        <ChatWorkspace
          user={user}
          health={publicConfig}
          publicConfig={publicConfig}
          darkMode={darkMode}
          onToggleDark={() => setDarkMode((d) => !d)}
          activeThemeId={activeThemeId}
          themeOpacity={activeOpacity}
          desktopSidebarOpen={desktopSidebarOpen}
          onToggleDesktopSidebar={setDesktopSidebarOpen}
          mobileSidebarOpen={mobileSidebarOpen}
          onSetMobileSidebarOpen={setMobileSidebarOpen}
          conversations={displayedConversations}
          activeConvId={activeConvId}
          historySearch={historySearch}
          onChangeHistorySearch={setHistorySearch}
          defaultScope={defaultScope}
          onChangeScope={setDefaultScope}
          onNewChat={handleNewChat}
          onSelectConversation={handleSelectConversation}
          onRenameConversation={handleRenameConversation}
          onTogglePinConversation={handleTogglePinConversation}
          onDeleteConversation={handleDeleteConversation}
          onExportConversation={handleExportConversation}
          turns={turns}
          chatKey={chatKey}
          loading={loading}
          pendingQuestion={pendingQuestion}
          restoringConv={restoringConv}
          stage={stage}
          input={input}
          onChangeInput={setInput}
          onSendMessage={handleSendMessage}
          onCancelStream={handleCancelStream}
          onRetryTurn={(q) => handleSendMessage(q)}
          onFeedbackTurn={handleFeedbackTurn}
          panelState={panelState}
          onOpenPanel={handleOpenPanel}
          onClosePanel={() => setPanelState((prev) => ({ ...prev, open: false }))}
          onOpenAuth={() => setAuthModalOpen(true)}
          onOpenSettings={() => setSettingsModalOpen(true)}
          onOpenAdmin={() => setView('admin')}
        />
      )}

      {/* Cửa sổ Đăng nhập / Đăng ký / Google Login */}
      <AccountAuthModal
        open={authModalOpen}
        onClose={() => setAuthModalOpen(false)}
        onAuthSuccess={handleAuthSuccess}
        allowRegistration={publicConfig?.allow_registration !== false}
      />

      {/* Cửa sổ Cài đặt cá nhân hóa (xem trước 1-click và hoàn nguyên nếu đóng không lưu) */}
      <UserSettingsModal
        open={settingsModalOpen}
        user={user}
        token={token}
        currentTheme={activeThemeId}
        currentOpacity={activeOpacity}
        onPreviewTheme={(id) => setPreviewTheme(id)}
        onPreviewOpacity={(val) => setPreviewOpacity(val)}
        onClose={() => {
          setPreviewTheme(null);
          setPreviewOpacity(null);
          setSettingsModalOpen(false);
        }}
        onUpdated={(updatedUser) => {
          setUser(updatedUser);
          if (updatedUser?.theme_preset) {
            setSavedTheme(updatedUser.theme_preset);
            localStorage.setItem('bdu_theme_preset', updatedUser.theme_preset);
          }
          if (updatedUser?.theme_opacity != null) {
            setSavedOpacity(updatedUser.theme_opacity);
            localStorage.setItem('bdu_theme_opacity', String(updatedUser.theme_opacity));
          }
          setPreviewTheme(null);
          setPreviewOpacity(null);
        }}
        onLogout={performLogout}
        askConfirm={askConfirm}
        showNotice={showNotice}
      />

      {/* Hộp thoại Xác nhận (Xác nhận / Hủy) & Toast thông báo nổi */}
      <ConfirmActionModal
        dialog={confirmDialog}
        onConfirm={handleDialogConfirm}
        onCancel={handleDialogCancel}
      />
      <StatusToastBanner notice={notice} onClose={() => setNotice(null)} />
    </BotAvatarContext.Provider>
  );
}
