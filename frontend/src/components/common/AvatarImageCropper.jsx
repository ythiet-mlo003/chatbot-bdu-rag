/**
 * Tệp: frontend/src/components/common/AvatarImageCropper.jsx
 * Phân hệ: Thành phần dùng chung
 * Mục đích:
 *   Cho phép người dùng kéo di chuyển ảnh và phóng to/thu nhỏ để cắt ảnh đại diện
 *   hình tròn chuẩn 220x220px bằng HTML5 Canvas trước khi lưu lên máy chủ.
 */
import React, { useState, useRef, useEffect } from 'react';
import { ZoomIn, ZoomOut, Move, Check, X } from 'lucide-react';

const FRAME_SIZE = 220;

export default function AvatarImageCropper({ imageSrc, onApply, onCancel, outputFormat = 'auto' }) {
  const [imgMeta, setImgMeta] = useState(null);
  const [zoom, setZoom] = useState(1.1);
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const dragRef = useRef({ active: false, startX: 0, startY: 0, originX: 0, originY: 0 });
  const imgRef = useRef(null);

  useEffect(() => {
    if (!imageSrc) return;
    const img = new Image();
    img.onload = () => {
      // Tính tỷ lệ tối thiểu để ảnh luôn phủ kín khung tròn 220x220
      const baseScale = Math.max(FRAME_SIZE / img.width, FRAME_SIZE / img.height);
      setImgMeta({ width: img.width, height: img.height, baseScale });
      setZoom(1.1);
      setOffset({ x: 0, y: 0 });
    };
    img.src = imageSrc;
  }, [imageSrc]);

  /** Giới hạn tọa độ kéo để ảnh không bị hở nền trắng bên trong khung tròn. */
  const clampOffset = (nx, ny, nextZoom = zoom) => {
    if (!imgMeta) return { x: nx, y: ny };
    const drawW = imgMeta.width * imgMeta.baseScale * nextZoom;
    const drawH = imgMeta.height * imgMeta.baseScale * nextZoom;
    const maxX = Math.max(0, (drawW - FRAME_SIZE) / 2);
    const maxY = Math.max(0, (drawH - FRAME_SIZE) / 2);
    return {
      x: Math.min(maxX, Math.max(-maxX, nx)),
      y: Math.min(maxY, Math.max(-maxY, ny)),
    };
  };

  const startDrag = (clientX, clientY) => {
    dragRef.current = {
      active: true,
      startX: clientX,
      startY: clientY,
      originX: offset.x,
      originY: offset.y,
    };
  };

  const moveDrag = (clientX, clientY) => {
    if (!dragRef.current.active) return;
    const dx = clientX - dragRef.current.startX;
    const dy = clientY - dragRef.current.startY;
    setOffset(clampOffset(dragRef.current.originX + dx, dragRef.current.originY + dy));
  };

  const stopDrag = () => {
    dragRef.current.active = false;
  };

  const handleZoomChange = (val) => {
    const z = Number(val);
    setZoom(z);
    setOffset((prev) => clampOffset(prev.x, prev.y, z));
  };

  /** Vẽ vùng ảnh đã căn chỉnh lên Canvas; bảo toàn nền trong suốt PNG nếu ảnh gốc là PNG/WEBP/SVG hoặc outputFormat='png'. */
  const handleCrop = () => {
    if (!imgMeta || !imgRef.current) return;
    const outSize = 220;
    const canvas = document.createElement('canvas');
    canvas.width = outSize;
    canvas.height = outSize;
    const ctx = canvas.getContext('2d');

    const ratio = outSize / FRAME_SIZE;
    const drawW = imgMeta.width * imgMeta.baseScale * zoom * ratio;
    const drawH = imgMeta.height * imgMeta.baseScale * zoom * ratio;
    const cx = outSize / 2 + offset.x * ratio;
    const cy = outSize / 2 + offset.y * ratio;

    const isAlphaSource = /^data:image\/(png|webp|svg\+xml)/i.test(String(imageSrc || '')) || /\.png(\?|$)/i.test(String(imageSrc || ''));
    const usePng = outputFormat === 'png' || (outputFormat === 'auto' && isAlphaSource);

    if (usePng) {
      ctx.clearRect(0, 0, outSize, outSize);
      ctx.drawImage(imgRef.current, cx - drawW / 2, cy - drawH / 2, drawW, drawH);
      onApply(canvas.toDataURL('image/png'));
    } else {
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(0, 0, outSize, outSize);
      ctx.drawImage(imgRef.current, cx - drawW / 2, cy - drawH / 2, drawW, drawH);
      onApply(canvas.toDataURL('image/jpeg', 0.86));
    }
  };

  if (!imageSrc || !imgMeta) return null;

  const displayW = imgMeta.width * imgMeta.baseScale * zoom;
  const displayH = imgMeta.height * imgMeta.baseScale * zoom;

  return (
    <div className="rounded-2xl border border-bdu-200 bg-bdu-50/50 p-4 dark:border-bdu-800 dark:bg-slate-800/70 space-y-3 animate-fade-in">
      <div className="flex items-center justify-between text-xs font-semibold text-slate-700 dark:text-slate-200">
        <span className="flex items-center gap-1.5">
          <Move className="h-3.5 w-3.5 text-bdu-600" />
          Kéo ảnh để căn chỉnh &amp; phóng to vùng cắt
        </span>
        <button
          type="button"
          onClick={onCancel}
          className="rounded-lg p-1 text-slate-400 hover:bg-slate-200/70 dark:hover:bg-slate-700"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="flex justify-center">
        <div
          style={{
            width: `${FRAME_SIZE}px`,
            height: `${FRAME_SIZE}px`,
            backgroundImage:
              'linear-gradient(45deg, rgba(148,163,184,0.18) 25%, transparent 25%), linear-gradient(-45deg, rgba(148,163,184,0.18) 25%, transparent 25%), linear-gradient(45deg, transparent 75%, rgba(148,163,184,0.18) 75%), linear-gradient(-45deg, transparent 75%, rgba(148,163,184,0.18) 75%)',
            backgroundSize: '16px 16px',
            backgroundPosition: '0 0, 0 8px, 8px -8px, -8px 0',
          }}
          onMouseDown={(e) => {
            e.preventDefault();
            startDrag(e.clientX, e.clientY);
          }}
          onMouseMove={(e) => moveDrag(e.clientX, e.clientY)}
          onMouseUp={stopDrag}
          onMouseLeave={stopDrag}
          onTouchStart={(e) => {
            const t = e.touches[0];
            if (t) startDrag(t.clientX, t.clientY);
          }}
          onTouchMove={(e) => {
            const t = e.touches[0];
            if (t) moveDrag(t.clientX, t.clientY);
          }}
          onTouchEnd={stopDrag}
          className="relative overflow-hidden rounded-full border-4 border-white bg-slate-200 shadow-lg ring-2 ring-bdu-500 cursor-grab active:cursor-grabbing select-none dark:border-slate-900 dark:bg-slate-700"
        >
          <img
            ref={imgRef}
            src={imageSrc}
            alt="Căn chỉnh ảnh đại diện"
            draggable={false}
            style={{
              width: `${displayW}px`,
              height: `${displayH}px`,
              maxWidth: 'none',
              transform: `translate(-50%, -50%) translate(${offset.x}px, ${offset.y}px)`,
            }}
            className="pointer-events-none absolute left-1/2 top-1/2"
          />
        </div>
      </div>

      <div className="flex items-center gap-2.5 px-2">
        <ZoomOut className="h-4 w-4 text-slate-500 shrink-0" />
        <input
          type="range"
          min={1}
          max={3}
          step={0.05}
          value={zoom}
          onChange={(e) => handleZoomChange(e.target.value)}
          className="flex-1 accent-bdu-600 cursor-pointer"
        />
        <ZoomIn className="h-4 w-4 text-slate-500 shrink-0" />
      </div>

      <div className="flex items-center justify-end gap-2">
        <button
          type="button"
          onClick={onCancel}
          className="rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-100 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-300"
        >
          Hủy cắt
        </button>
        <button
          type="button"
          onClick={handleCrop}
          className="inline-flex items-center gap-1 rounded-xl bdu-gradient bdu-gradient-hover px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm"
        >
          <Check className="h-3.5 w-3.5" />
          Áp dụng ảnh đã cắt
        </button>
      </div>
    </div>
  );
}
