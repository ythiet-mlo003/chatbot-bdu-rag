/** ChatBDU local authentication. Google and email OTP are not yet configured. */
import React, { useEffect, useRef, useState } from 'react';
import { X, LogIn, UserPlus, AlertCircle, Eye, EyeOff } from 'lucide-react';
import { authApi } from '../../services/authApi';
import BotLogoAvatar from '../../components/common/BotLogoAvatar';

const inputClass = 'w-full rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:border-bdu-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-bdu-500/20 dark:border-slate-700 dark:bg-slate-800 dark:text-white';

function PasswordInput({ id, label, value, onChange, autoComplete, minLength, disabled }) {
  const [shown, setShown] = useState(false);
  return <div>
    <label htmlFor={id} className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">{label}</label>
    <div className="relative">
      <input id={id} type={shown ? 'text' : 'password'} value={value} onChange={e => onChange(e.target.value)}
        required maxLength={128} minLength={minLength} autoComplete={autoComplete} disabled={disabled} className={`${inputClass} pr-11`} />
      <button type="button" onClick={() => setShown(v => !v)} aria-label={shown ? 'Ẩn mật khẩu' : 'Hiện mật khẩu'} aria-pressed={shown}
        className="absolute right-2 top-1/2 -translate-y-1/2 rounded-lg p-2 text-slate-500 hover:bg-slate-200 dark:hover:bg-slate-700">
        {shown ? <EyeOff className="h-4 w-4"/> : <Eye className="h-4 w-4"/>}
      </button>
    </div>
  </div>;
}

export default function AccountAuthModal({ open, onClose, onAuthSuccess, allowRegistration = true }) {
  const [tab, setTab] = useState('login');
  const [username, setUsername] = useState('');
  const [email, setEmail] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [rememberMe, setRememberMe] = useState(false);
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [showHelp, setShowHelp] = useState(false);
  const busy = useRef(false);
  const firstField = useRef(null);
  const dialogRef = useRef(null);
  const registering = tab === 'register' && allowRegistration;

  function clearSecrets() { setPassword(''); setConfirmPassword(''); }
  useEffect(() => {
    if (!open) return;
    setTab('login'); setUsername(''); setEmail(''); setDisplayName(''); clearSecrets();
    setRememberMe(false); setError(''); setShowHelp(false);
    const previous = document.activeElement;
    const timer = setTimeout(() => firstField.current?.focus(), 30);
    return () => { clearTimeout(timer); previous?.focus?.(); };
  }, [open]);
  useEffect(() => {
    if (!allowRegistration) { setTab('login'); clearSecrets(); }
  }, [allowRegistration]);
  const close = () => { if (!busy.current) { clearSecrets(); onClose(); } };
  function keyDown(e) {
    if (e.key === 'Escape') { e.preventDefault(); close(); }
    if (e.key === 'Tab') {
      const nodes = [...(dialogRef.current?.querySelectorAll('button:not(:disabled),input:not(:disabled),[tabindex="0"]') || [])];
      if (nodes.length && e.shiftKey && document.activeElement === nodes[0]) { e.preventDefault(); nodes.at(-1).focus(); }
      else if (nodes.length && !e.shiftKey && document.activeElement === nodes.at(-1)) { e.preventDefault(); nodes[0].focus(); }
    }
  }
  function switchTab(next) {
    if (busy.current) return;
    setTab(next); setError(''); setShowHelp(false); clearSecrets();
  }
  async function submit(e) {
    e.preventDefault();
    if (busy.current) return;
    setError('');
    const identifier = username.trim();
    if (!identifier || !password) { setError('Vui lòng nhập tên đăng nhập/email và mật khẩu.'); return; }
    if (registering) {
      if (!/^[A-Za-z0-9_.-]{6,32}$/.test(identifier)) { setError('Tên đăng nhập gồm 6–32 ký tự chữ không dấu, số, dấu chấm, gạch dưới hoặc gạch ngang.'); return; }
      if (!displayName.trim() || !email.trim()) { setError('Vui lòng nhập đầy đủ họ tên và email.'); return; }
      if (password.length < 12 || !password.trim()) { setError('Mật khẩu cần ít nhất 12 ký tự.'); return; }
      if (password !== confirmPassword) { setError('Mật khẩu xác nhận không khớp.'); return; }
    }
    busy.current = true; setSubmitting(true);
    try {
      const data = registering
        ? await authApi.register({username:identifier, email:email.trim(), display_name:displayName.trim(), password, remember_me:rememberMe})
        : await authApi.login({username:identifier,password,remember_me:rememberMe});
      onAuthSuccess(data.token, data.user, rememberMe);
      clearSecrets(); onClose();
    } catch (err) { setError(err.message); }
    finally { busy.current = false; setSubmitting(false); }
  }
  if (!open) return null;
  return <div className="fixed inset-0 z-50 flex items-center justify-center p-4 animate-fade-in">
    <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-[2px]" onClick={close}/>
    <section ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby="auth-title" onKeyDown={keyDown}
      className="relative z-10 w-full max-w-md max-h-[92dvh] overflow-y-auto custom-scrollbar rounded-3xl border border-slate-200 bg-white p-6 shadow-2xl dark:border-slate-800 dark:bg-slate-900 animate-scale-pop">
      <button type="button" onClick={close} disabled={submitting} aria-label="Đóng" className="absolute right-4 top-4 rounded-full p-2 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"><X className="h-5 w-5"/></button>
      <div className="mb-5 flex items-center gap-3">
        <BotLogoAvatar size="lg"/>
        <div><h2 id="auth-title" className="text-lg font-bold text-slate-900 dark:text-white">{registering ? 'Tạo tài khoản ChatBDU' : 'Đăng nhập ChatBDU'}</h2>
          <p className="text-xs text-slate-500 dark:text-slate-400">Lưu lịch sử hỏi đáp và cá nhân hóa trải nghiệm.</p></div>
      </div>
      {allowRegistration && <div className="mb-5 grid grid-cols-2 rounded-xl bg-slate-100 p-1 dark:bg-slate-800">
        {[['login','Đăng nhập',LogIn],['register','Đăng ký',UserPlus]].map(([key,label,Icon]) => <button type="button" key={key} disabled={submitting} onClick={() => switchTab(key)} aria-pressed={tab===key}
          className={`flex items-center justify-center gap-1.5 rounded-lg py-2 text-xs font-semibold ${tab===key?'bg-white text-bdu-700 shadow-sm dark:bg-slate-900 dark:text-bdu-300':'text-slate-600 dark:text-slate-400'}`}><Icon className="h-4 w-4"/>{label}</button>)}
      </div>}
      {error && <div role="alert" className="mb-4 flex items-start gap-2 rounded-xl bg-red-50 p-3 text-xs text-red-700 dark:bg-red-950/50 dark:text-red-300"><AlertCircle className="h-4 w-4 shrink-0"/>{error}</div>}
      <form onSubmit={submit} className="space-y-3.5" aria-busy={submitting}>
        {registering && <div><label htmlFor="auth-name" className="mb-1 block text-xs font-medium">Họ và tên</label><input id="auth-name" required value={displayName} onChange={e=>setDisplayName(e.target.value)} autoComplete="name" maxLength={80} disabled={submitting} className={inputClass}/></div>}
        <div><label htmlFor="auth-identifier" className="mb-1 block text-xs font-medium">{registering?'Tên đăng nhập':'Tên đăng nhập hoặc email'}</label>
          <input id="auth-identifier" ref={firstField} required value={username} onChange={e=>setUsername(e.target.value)} autoComplete="username" autoCapitalize="none" spellCheck={false} minLength={registering?6:undefined} maxLength={registering?32:120} disabled={submitting} className={inputClass}/>
          {registering && <p className="mt-1 text-[11px] text-slate-500">6–32 ký tự, không dấu, không khoảng trắng.</p>}
        </div>
        {registering && <div><label htmlFor="auth-email" className="mb-1 block text-xs font-medium">Email</label><input id="auth-email" type="email" required value={email} onChange={e=>setEmail(e.target.value)} autoComplete="email" maxLength={120} disabled={submitting} className={inputClass}/></div>}
        <PasswordInput key={tab} id="auth-password" label="Mật khẩu" value={password} onChange={setPassword} autoComplete={registering?'new-password':'current-password'} minLength={registering?12:1} disabled={submitting}/>
        {registering && <><p className="text-[11px] text-slate-500">Ít nhất 12 ký tự. Nên dùng cụm từ dài, khó đoán.</p><PasswordInput id="auth-confirm" label="Nhập lại mật khẩu" value={confirmPassword} onChange={setConfirmPassword} autoComplete="new-password" minLength={12} disabled={submitting}/></>}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <label className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-400"><input type="checkbox" checked={rememberMe} onChange={e=>setRememberMe(e.target.checked)} disabled={submitting} className="h-4 w-4 accent-bdu-600"/>Ghi nhớ đăng nhập</label>
          {!registering && <button type="button" onClick={()=>setShowHelp(v=>!v)} className="text-xs font-semibold text-bdu-700 dark:text-bdu-300" aria-expanded={showHelp}>Quên mật khẩu?</button>}
        </div>
        {showHelp && <div className="rounded-xl bg-slate-100 p-3 text-xs text-slate-600 dark:bg-slate-800 dark:text-slate-300">Tính năng khôi phục qua email chưa được kích hoạt. Hãy liên hệ quản trị viên ChatBDU để xác minh tài khoản và đặt lại mật khẩu.</div>}
        <button type="submit" disabled={submitting} className="w-full rounded-xl bdu-gradient bdu-gradient-hover py-2.5 text-sm font-semibold text-white shadow-sm disabled:opacity-60">{submitting?'Đang xử lý…':registering?'Đăng ký tài khoản':'Đăng nhập'}</button>
      </form>
      <p className="mt-4 text-center text-[11px] text-slate-500 dark:text-slate-400">Chỉ ghi nhớ đăng nhập trên thiết bị cá nhân. Không chia sẻ mật khẩu.</p>
    </section>
  </div>;
}
