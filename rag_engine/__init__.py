"""
Tệp: rag_engine/__init__.py
Phân hệ: Lõi truy xuất & hội thoại (Hybrid Retrieval v1.0 / `v1.0-stable`)
Mục đích:
    Cung cấp điểm xuất khẩu chính của lõi RAG ChatBDU:
    - `ENGINE_VERSION` (`"1.0-stable"`) và `ALGORITHM_NAME` (`"Hybrid Retrieval v1.0"`)
    - `HybridRetriever` (cùng alias tương thích `Retriever7521`)
    - `run_turn` (điều phối trọn vẹn một lượt hỏi đáp)
"""
from .retriever import HybridRetriever, Retriever7521
from .turn_orchestrator import run_turn

ENGINE_VERSION = "1.0-stable"
ALGORITHM_NAME = "Hybrid Retrieval v1.0"

__all__ = [
    "ENGINE_VERSION",
    "ALGORITHM_NAME",
    "HybridRetriever",
    "Retriever7521",
    "run_turn",
]
