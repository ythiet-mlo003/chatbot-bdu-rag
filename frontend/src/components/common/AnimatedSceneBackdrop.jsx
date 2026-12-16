/**
 * Tệp: frontend/src/components/common/AnimatedSceneBackdrop.jsx
 * Phân hệ: Thành phần dùng chung
 * Mục đích:
 *   Vẽ cảnh nền minh họa động trong khung chat chính (Mưa trên cửa kính, Hoa anh đào,
 *   Mùa thu lá rơi, Tuyết rơi núi đông, Đêm đom đóm, Cực quang) với độ rõ tùy chỉnh (15%–100%).
 */
import React, { useMemo } from 'react';
import { getThemePreset } from '../../constants/themePresets';

const AUTUMN_COLORS = ['#f97316', '#ea580c', '#eab308', '#dc2626', '#d97706'];
const SAKURA_COLORS = ['#fb7185', '#f472b6', '#fda4af', '#ec4899'];

export default function AnimatedSceneBackdrop({ themeId, opacity = 75 }) {
  const theme = getThemePreset(themeId);
  const level = Math.min(100, Math.max(10, Number(opacity) || 75)) / 100;

  // Khởi tạo cố định vị trí và chu kỳ rơi để không giật khi component re-render
  const particles = useMemo(() => {
    return Array.from({ length: 28 }, (_, i) => ({
      id: i,
      left: `${(i * 3.7 + (i % 4) * 1.6) % 97}%`,
      top: `${(i * 9.3) % 88}%`,
      size: 10 + (i % 5) * 4,
      duration: `${7 + (i % 6) * 2.1}s`,
      rainDuration: `${0.95 + (i % 6) * 0.22}s`,
      dropDuration: `${6.5 + (i % 5) * 2.4}s`,
      twinkleDuration: `${2.2 + (i % 5) * 0.8}s`,
      delay: `${-(i * 0.85)}s`,
      colorIdx: i,
    }));
  }, []);

  if (theme.effect === 'none') return null;

  /* 1. MƯA DỊU NHẸ: Khung kính chiều mưa + bokeh đèn mờ + giọt nước trượt kính */
  if (theme.effect === 'rain') {
    return (
      <div
        aria-hidden="true"
        style={{ opacity: level }}
        className="pointer-events-none absolute inset-0 z-0 overflow-hidden"
      >
        <div
          className="absolute inset-0"
          style={{
            background:
              'linear-gradient(180deg, rgba(14,116,144,0.22) 0%, rgba(30,58,138,0.16) 55%, rgba(15,23,42,0.28) 100%)',
          }}
        />
        <div className="animate-bokeh absolute left-[12%] top-[18%] h-36 w-36 rounded-full bg-sky-300/35 blur-3xl dark:bg-sky-400/25" />
        <div
          className="animate-bokeh absolute right-[16%] top-[24%] h-44 w-44 rounded-full bg-amber-300/30 blur-3xl dark:bg-amber-400/20"
          style={{ animationDelay: '-2.5s' }}
        />
        <div
          className="animate-bokeh absolute left-[45%] bottom-[22%] h-40 w-40 rounded-full bg-cyan-300/30 blur-3xl dark:bg-cyan-400/20"
          style={{ animationDelay: '-4.2s' }}
        />

        {particles.slice(0, 14).map((p) => (
          <div
            key={`drop-${p.id}`}
            className="animate-glass-drop absolute top-0 flex flex-col items-center"
            style={{
              left: p.left,
              animationDuration: p.dropDuration,
              animationDelay: p.delay,
            }}
          >
            <span className="h-10 w-[2px] rounded-full bg-gradient-to-b from-transparent via-sky-300/30 to-sky-400/55 dark:via-sky-200/25 dark:to-sky-200/60" />
            <span
              className="rounded-full border border-white/60 bg-gradient-to-br from-white/75 via-sky-200/50 to-sky-500/40 shadow-[0_2px_6px_rgba(14,165,233,0.4)]"
              style={{
                width: `${7 + (p.colorIdx % 3) * 3}px`,
                height: `${10 + (p.colorIdx % 3) * 4}px`,
              }}
            />
          </div>
        ))}

        {particles.map((p) => (
          <span
            key={`rain-${p.id}`}
            className="animate-rain absolute top-0 w-[1.5px] rounded-full bg-gradient-to-b from-transparent via-sky-400/70 to-sky-600/80 dark:via-sky-300/60 dark:to-sky-100/85"
            style={{
              left: p.left,
              height: `${22 + (p.colorIdx % 4) * 10}px`,
              animationDuration: p.rainDuration,
              animationDelay: p.delay,
            }}
          />
        ))}
      </div>
    );
  }

  /* 2. HOA ANH ĐÀO: Bầu trời xuân + cành hoa anh đào đung đưa + đồi xuân + cánh hoa rơi */
  if (theme.effect === 'sakura') {
    return (
      <div
        aria-hidden="true"
        style={{ opacity: level }}
        className="pointer-events-none absolute inset-0 z-0 overflow-hidden"
      >
        <div
          className="absolute inset-0"
          style={{
            background:
              'radial-gradient(circle at 85% 12%, rgba(251,113,133,0.22), transparent 50%), radial-gradient(circle at 12% 85%, rgba(244,114,182,0.18), transparent 52%), linear-gradient(180deg, rgba(255,241,242,0.55) 0%, rgba(253,242,248,0.2) 100%)',
          }}
        />
        <svg
          viewBox="0 0 360 220"
          className="animate-branch-sway absolute -right-4 -top-2 w-72 sm:w-96 opacity-75 dark:opacity-55"
        >
          <path d="M360,10 C290,38 235,62 175,92 C135,112 95,120 45,135" fill="none" stroke="#7c3f49" strokeWidth="5" strokeLinecap="round" />
          <path d="M250,55 C225,85 210,115 190,152" fill="none" stroke="#7c3f49" strokeWidth="3.5" strokeLinecap="round" />
          <path d="M175,92 C155,70 135,54 108,42" fill="none" stroke="#7c3f49" strokeWidth="3" strokeLinecap="round" />
          {[
            [295, 36, 15, '#fb7185'], [260, 52, 18, '#f472b6'], [225, 78, 16, '#fda4af'],
            [205, 118, 14, '#fb7185'], [188, 148, 13, '#f472b6'], [172, 92, 19, '#fda4af'],
            [140, 62, 15, '#f472b6'], [110, 44, 13, '#fb7185'], [125, 114, 17, '#f9a8d4'],
            [72, 128, 15, '#fb7185'], [48, 136, 12, '#fda4af'],
          ].map(([cx, cy, r, fill], idx) => (
            <g key={idx}>
              <circle cx={cx} cy={cy} r={r} fill={fill} opacity="0.85" />
              <circle cx={cx} cy={cy} r={r * 0.35} fill="#fff1f2" opacity="0.9" />
            </g>
          ))}
        </svg>
        <svg viewBox="0 0 1200 180" preserveAspectRatio="none" className="absolute bottom-0 left-0 h-28 sm:h-36 w-full opacity-55 dark:opacity-30">
          <path d="M0,120 Q280,40 580,105 T1200,85 L1200,180 L0,180 Z" fill="#fbcfe8" />
          <path d="M0,145 Q380,85 760,130 T1200,115 L1200,180 L0,180 Z" fill="#f9a8d4" />
        </svg>
        {particles.map((p) => {
          const fill = SAKURA_COLORS[p.colorIdx % SAKURA_COLORS.length];
          return (
            <svg
              key={p.id}
              viewBox="0 0 24 24"
              className="animate-petal absolute top-0 drop-shadow-sm"
              style={{ left: p.left, width: `${p.size + 4}px`, height: `${p.size + 4}px`, animationDuration: p.duration, animationDelay: p.delay }}
            >
              <path fill={fill} d="M12 2C9.2 5.4 6 9 6 13.5C6 17.6 8.7 21 12 21C15.3 21 18 17.6 18 13.5C18 9 14.8 5.4 12 2Z" />
            </svg>
          );
        })}
      </div>
    );
  }

  /* 3. MÙA THU LÁ RƠI: Hoàng hôn cam vàng + nhánh phong + đồi thu + lá phong rơi */
  if (theme.effect === 'autumn') {
    return (
      <div aria-hidden="true" style={{ opacity: level }} className="pointer-events-none absolute inset-0 z-0 overflow-hidden">
        <div
          className="absolute inset-0"
          style={{
            background:
              'radial-gradient(circle at 78% 18%, rgba(251,146,60,0.28), transparent 46%), linear-gradient(180deg, rgba(255,237,213,0.45) 0%, rgba(254,215,170,0.22) 60%, rgba(234,88,12,0.18) 100%)',
          }}
        />
        <div className="absolute right-[14%] top-[10%] h-28 w-28 rounded-full bg-gradient-to-br from-amber-300/70 to-orange-500/45 blur-xl" />
        <svg viewBox="0 0 320 200" className="animate-branch-sway-left absolute -left-4 -top-2 w-64 sm:w-80 opacity-75 dark:opacity-55">
          <path d="M0,18 C70,42 130,68 195,98 C230,115 260,122 290,126" fill="none" stroke="#78350f" strokeWidth="5" strokeLinecap="round" />
          {[
            [62, 42, '#ea580c'], [108, 60, '#f97316'], [148, 76, '#eab308'],
            [188, 96, '#dc2626'], [232, 114, '#f97316'], [125, 98, '#d97706'],
          ].map(([cx, cy, fill], idx) => (
            <circle key={idx} cx={cx} cy={cy} r={16 + (idx % 3) * 4} fill={fill} opacity="0.82" />
          ))}
        </svg>
        <svg viewBox="0 0 1200 180" preserveAspectRatio="none" className="absolute bottom-0 left-0 h-28 sm:h-36 w-full opacity-55 dark:opacity-35">
          <path d="M0,115 Q260,35 560,105 T1200,75 L1200,180 L0,180 Z" fill="#fdba74" />
          <path d="M0,140 Q380,85 780,132 T1200,110 L1200,180 L0,180 Z" fill="#fb923c" />
        </svg>
        {particles.map((p) => {
          const fill = AUTUMN_COLORS[p.colorIdx % AUTUMN_COLORS.length];
          return (
            <svg
              key={p.id}
              viewBox="0 0 24 24"
              className="animate-autumn absolute top-0 drop-shadow-sm"
              style={{ left: p.left, width: `${p.size + 7}px`, height: `${p.size + 7}px`, animationDuration: p.duration, animationDelay: p.delay }}
            >
              <path fill={fill} d="M12 2L14.2 7.5L19.5 6.2L16.5 11.2L21 14L15.4 15.4L16.2 19L12.7 17.2V22H11.3V17.2L7.8 19L8.6 15.4L3 14L7.5 11.2L4.5 6.2L9.8 7.5L12 2Z" />
            </svg>
          );
        })}
      </div>
    );
  }

  /* 4. TUYẾT RƠI: Đêm đông xanh băng + ánh trăng + núi tuyết + bông tuyết */
  if (theme.effect === 'snow') {
    return (
      <div aria-hidden="true" style={{ opacity: level }} className="pointer-events-none absolute inset-0 z-0 overflow-hidden">
        <div
          className="absolute inset-0"
          style={{
            background:
              'radial-gradient(circle at 80% 14%, rgba(186,230,253,0.45), transparent 44%), linear-gradient(180deg, rgba(14,165,233,0.18) 0%, rgba(186,230,253,0.22) 65%, rgba(224,242,254,0.38) 100%)',
          }}
        />
        <div className="absolute right-[16%] top-[10%] h-20 w-20 rounded-full bg-sky-100/90 shadow-[0_0_50px_18px_rgba(125,211,252,0.55)] dark:bg-sky-200/80" />
        <svg viewBox="0 0 1200 200" preserveAspectRatio="none" className="absolute bottom-0 left-0 h-32 sm:h-40 w-full opacity-60 dark:opacity-35">
          <polygon points="0,200 180,72 360,200" fill="#bae6fd" />
          <polygon points="240,200 470,48 700,200" fill="#7dd3fc" />
          <polygon points="560,200 820,64 1060,200" fill="#bae6fd" />
          <polygon points="880,200 1070,82 1200,200" fill="#93c5fd" />
          <path d="M0,165 Q300,140 600,165 T1200,155 L1200,200 L0,200 Z" fill="#e0f2fe" />
        </svg>
        {particles.map((p) => (
          <svg
            key={p.id}
            viewBox="0 0 24 24"
            className="animate-snow absolute top-0 text-sky-500 dark:text-sky-100 drop-shadow-[0_0_6px_rgba(56,189,248,0.7)]"
            style={{ left: p.left, width: `${p.size + 3}px`, height: `${p.size + 3}px`, animationDuration: p.duration, animationDelay: p.delay }}
          >
            <path fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" d="M12 2v20M2 12h20M4.93 4.93l14.14 14.14M19.07 4.93L4.93 19.07" />
          </svg>
        ))}
      </div>
    );
  }

  /* 5. ĐÊM ĐOM ĐÓM: Bầu trời sao + trăng lưỡi liềm + đồi đêm + đom đóm phát sáng */
  if (theme.effect === 'firefly') {
    return (
      <div aria-hidden="true" style={{ opacity: level }} className="pointer-events-none absolute inset-0 z-0 overflow-hidden">
        <div
          className="absolute inset-0"
          style={{
            background:
              'radial-gradient(circle at 20% 15%, rgba(99,102,241,0.28), transparent 50%), linear-gradient(180deg, rgba(30,27,75,0.34) 0%, rgba(49,46,129,0.22) 60%, rgba(15,23,42,0.38) 100%)',
          }}
        />
        <svg viewBox="0 0 80 80" className="absolute right-[12%] top-[9%] h-16 w-16 opacity-80">
          <path d="M46 12 A26 26 0 1 0 68 52 A20 20 0 1 1 46 12 Z" fill="#fef08a" style={{ filter: 'drop-shadow(0 0 12px rgba(254,240,138,0.75))' }} />
        </svg>
        {particles.slice(0, 18).map((p) => (
          <span
            key={`star-${p.id}`}
            className="animate-twinkle absolute rounded-full bg-indigo-200 dark:bg-white"
            style={{ left: p.left, top: `${(p.colorIdx * 3.5) % 52}%`, width: '3px', height: '3px', animationDuration: p.twinkleDuration, animationDelay: p.delay }}
          />
        ))}
        <svg viewBox="0 0 1200 180" preserveAspectRatio="none" className="absolute bottom-0 left-0 h-28 sm:h-36 w-full opacity-55 dark:opacity-45">
          <path d="M0,120 Q300,55 620,115 T1200,90 L1200,180 L0,180 Z" fill="#312e81" />
          <path d="M0,148 Q420,100 840,140 T1200,120 L1200,180 L0,180 Z" fill="#1e1b4b" />
        </svg>
        {particles.slice(0, 22).map((p) => (
          <span
            key={`ff-${p.id}`}
            className="animate-firefly absolute rounded-full bg-amber-300 dark:bg-yellow-300 shadow-[0_0_16px_5px_rgba(250,204,21,0.85)]"
            style={{ left: p.left, top: `${25 + (p.colorIdx * 3.1) % 68}%`, width: `${Math.max(5, p.size - 8)}px`, height: `${Math.max(5, p.size - 8)}px`, animationDuration: p.duration, animationDelay: p.delay }}
          />
        ))}
      </div>
    );
  }

  /* 6. CỰC QUANG: Bầu trời sao đêm + dải lụa cực quang chuyển động + núi Bắc Cực */
  if (theme.effect === 'aurora') {
    return (
      <div aria-hidden="true" style={{ opacity: level }} className="pointer-events-none absolute inset-0 z-0 overflow-hidden">
        <div
          className="absolute inset-0"
          style={{
            background: 'linear-gradient(180deg, rgba(15,23,42,0.34) 0%, rgba(30,41,59,0.22) 60%, rgba(15,23,42,0.38) 100%)',
          }}
        />
        <div
          className="animate-aurora-wave absolute -left-20 top-[6%] h-52 w-[125%] rounded-full blur-3xl"
          style={{
            background: 'linear-gradient(90deg, transparent 5%, rgba(20,184,166,0.52) 28%, rgba(56,154,224,0.55) 55%, rgba(168,85,247,0.48) 78%, transparent 95%)',
          }}
        />
        <div
          className="animate-aurora-wave absolute -left-16 top-[22%] h-44 w-[120%] rounded-full blur-3xl"
          style={{
            animationDelay: '-4.5s',
            background: 'linear-gradient(90deg, transparent 10%, rgba(139,92,246,0.45) 35%, rgba(45,212,191,0.48) 65%, rgba(56,189,248,0.4) 85%, transparent 98%)',
          }}
        />
        {particles.slice(0, 20).map((p) => (
          <span
            key={`ast-${p.id}`}
            className="animate-twinkle absolute rounded-full bg-white"
            style={{ left: p.left, top: `${(p.colorIdx * 3.1) % 58}%`, width: '2.5px', height: '2.5px', animationDuration: p.twinkleDuration, animationDelay: p.delay }}
          />
        ))}
        <svg viewBox="0 0 1200 180" preserveAspectRatio="none" className="absolute bottom-0 left-0 h-28 sm:h-36 w-full opacity-55 dark:opacity-45">
          <polygon points="0,180 220,78 440,180" fill="#1e293b" />
          <polygon points="340,180 610,52 880,180" fill="#0f172a" />
          <polygon points="740,180 990,72 1200,180" fill="#1e293b" />
        </svg>
      </div>
    );
  }

  return null;
}
