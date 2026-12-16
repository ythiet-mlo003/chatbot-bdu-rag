/**
 * Tệp: frontend/src/utils/markdownRenderer.js
 * Phân hệ: Tiện ích hiển thị
 * Mục đích:
 *   Chuyển nội dung Markdown + công thức toán LaTeX (`$$...$$`, `$...$`, `\[...\]`, `\(...\)`)
 *   của chatbot sang HTML an toàn (chống XSS), tự động bọc bảng `<table>` trong khung cuộn ngang
 *   và render công thức toán đẹp qua KaTeX (kèm bộ chuyển Unicode dự phòng nếu chạy offline).
 */
import { marked } from 'marked';

marked.setOptions({
  breaks: true,
  gfm: true,
});

function escapeHtml(raw) {
  return String(raw)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

/** Dự phòng chuyển một số ký hiệu LaTeX thông dụng sang Unicode khi không nạp được KaTeX CDN. */
function fallbackLatexToReadable(expr) {
  let out = String(expr).trim();
  out = out
    .replace(/\\frac\{([^{}]+)\}\{([^{}]+)\}/g, '($1)/($2)')
    .replace(/\\sqrt\{([^{}]+)\}/g, '√($1)')
    .replace(/\\pm/g, '±')
    .replace(/\\mp/g, '∓')
    .replace(/\\times/g, '×')
    .replace(/\\cdot/g, '·')
    .replace(/\\div/g, '÷')
    .replace(/\\leq?/g, '≤')
    .replace(/\\geq?/g, '≥')
    .replace(/\\neq/g, '≠')
    .replace(/\\approx/g, '≈')
    .replace(/\\infty/g, '∞')
    .replace(/\\rightarrow|\\to/g, '→')
    .replace(/\\Rightarrow/g, '⇒')
    .replace(/\\leftrightarrow/g, '↔')
    .replace(/\\Leftrightarrow/g, '⇔')
    .replace(/\\in/g, '∈')
    .replace(/\\notin/g, '∉')
    .replace(/\\subset/g, '⊂')
    .replace(/\\cup/g, '∪')
    .replace(/\\cap/g, '∩')
    .replace(/\\alpha/g, 'α')
    .replace(/\\beta/g, 'β')
    .replace(/\\delta/g, 'δ')
    .replace(/\\Delta/g, 'Δ')
    .replace(/\\pi/g, 'π')
    .replace(/\\sum/g, '∑');
  return escapeHtml(out);
}

/** Render 1 công thức LaTeX sang HTML qua KaTeX (hoặc fallback Unicode nếu chưa có KaTeX). */
function renderMathFormula(expr, displayMode) {
  const clean = String(expr || '').trim();
  if (!clean) return '';

  if (typeof window !== 'undefined' && window.katex && typeof window.katex.renderToString === 'function') {
    try {
      return window.katex.renderToString(clean, {
        displayMode: Boolean(displayMode),
        throwOnError: false,
        strict: false,
      });
    } catch {
      // Rơi về bộ hiển thị dự phòng nếu gặp cú pháp lạ
    }
  }

  const readable = fallbackLatexToReadable(clean);
  return displayMode
    ? `<div class="my-2 overflow-x-auto text-center font-serif italic text-[15px]">${readable}</div>`
    : `<span class="font-serif italic">${readable}</span>`;
}

/**
 * Chuyển văn bản Markdown + LaTeX sang HTML an toàn.
 *
 * @param {string} text - Nội dung câu trả lời thô từ Backend.
 * @returns {string} Chuỗi HTML đã thoát ký tự nguy hiểm, render công thức toán và mở liên kết tab mới.
 */
export function renderSafeMarkdown(text) {
  if (!text) return '';

  const codeSlots = [];
  const mathSlots = [];

  // 1. Tách riêng các khối code (```...``` và `...`) để dấu $ bên trong code không bị hiểu nhầm là toán
  let working = String(text)
    .replace(/```[^\n]*\n([\s\S]*?)```/g, (_, body) => {
      const idx = codeSlots.length;
      codeSlots.push(`<pre><code>${escapeHtml(body)}</code></pre>`);
      return `@@BDU_CODE_${idx}@@`;
    })
    .replace(/`([^`\n]+)`/g, (_, body) => {
      const idx = codeSlots.length;
      codeSlots.push(`<code>${escapeHtml(body)}</code>`);
      return `@@BDU_CODE_${idx}@@`;
    });

  const stashMath = (expr, displayMode) => {
    const idx = mathSlots.length;
    mathSlots.push({ expr, displayMode });
    return `@@BDU_MATH_${idx}@@`;
  };

  // 2. Tách công thức toán khối ($$...$$ và \[...\]) trước khi tới công thức nội dòng
  working = working
    .replace(/\$\$([\s\S]+?)\$\$/g, (_, expr) => stashMath(expr, true))
    .replace(/\\\[([\s\S]+?)\\\]/g, (_, expr) => stashMath(expr, true));

  // 3. Tách công thức toán nội dòng (\(...\) và $...$), bỏ qua ký tự \$ đã escape
  working = working
    .replace(/\\\((.+?)\\\)/g, (_, expr) => stashMath(expr, false))
    .replace(/(^|[^\\$])\$([^\n$]+?)\$/g, (full, prefix, expr) => {
      // Tránh bắt nhầm tiền tệ như "$ 50" hoặc rỗng
      if (!expr.trim() || /^\s|\s$/.test(expr)) return full;
      return `${prefix}${stashMath(expr, false)}`;
    });

  // 4. Thoát HTML văn bản ngoài và chạy Markdown
  let html = marked.parse(escapeHtml(working));

  // 5. Khôi phục khối code an toàn và render công thức toán KaTeX
  html = html
    .replace(/@@BDU_CODE_(\d+)@@/g, (_, idx) => codeSlots[Number(idx)] || '')
    .replace(/@@BDU_MATH_(\d+)@@/g, (_, idx) => {
      const item = mathSlots[Number(idx)];
      return item ? renderMathFormula(item.expr, item.displayMode) : '';
    });

  return html
    .replace(/<table>/g, '<div class="table-wrap"><table>')
    .replace(/<\/table>/g, '</table></div>')
    .replace(/<a /g, '<a target="_blank" rel="noopener noreferrer" ');
}
