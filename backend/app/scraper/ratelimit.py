"""全局限速器：抓取并发 ≤5（合规降险），跨请求共享。"""
import asyncio
import threading

from app.config import get_settings

settings = get_settings()

# 用线程锁保护信号量延迟初始化（uvicorn worker 启动时事件循环可能未就绪）
_lock = threading.Lock()
_semaphore: asyncio.Semaphore | None = None


def get_semaphore() -> asyncio.Semaphore:
    global _semaphore
    if _semaphore is None:
        with _lock:
            if _semaphore is None:
                _semaphore = asyncio.Semaphore(settings.fetch_global_concurrency)
    return _semaphore
