"""进程内后台任务：长时间计算放到线程里，前端轮询进度。单机自用，不做持久化。"""
from __future__ import annotations

import threading
import traceback
import uuid
from typing import Any, Callable

_jobs: dict[str, dict[str, Any]] = {}
_lock = threading.Lock()


def submit(fn: Callable[[Callable[[float], None]], Any]) -> str:
    jid = uuid.uuid4().hex[:12]
    job = {"status": "running", "progress": 0.0, "result": None, "error": None}
    with _lock:
        if len(_jobs) > 20:  # 只保留最近的任务
            for k in list(_jobs)[:-20]:
                _jobs.pop(k, None)
        _jobs[jid] = job

    def run():
        try:
            job["result"] = fn(lambda f: job.__setitem__("progress", float(f)))
            job["status"], job["progress"] = "done", 1.0
        except Exception as exc:
            traceback.print_exc()
            job["status"], job["error"] = "failed", str(exc)

    threading.Thread(target=run, daemon=True).start()
    return jid


def get(jid: str) -> dict[str, Any] | None:
    return _jobs.get(jid)
