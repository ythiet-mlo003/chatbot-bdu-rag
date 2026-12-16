/**
 * Tệp: frontend/src/main.jsx
 * Phân hệ: Điểm khởi chạy ứng dụng React
 * Mục đích:
 *   Gắn kết thành phần gốc `<App />` vào phần tử DOM `#root` và nạp tệp CSS toàn cục (`styles/global.css`).
 */
import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App.jsx';
import './styles/global.css';

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
