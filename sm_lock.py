#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨进程 + 跨线程互斥锁。

单独成模块的原因：`python hub.py` 以 `__main__` 运行，而 catalog.py 里
`import hub` 会再加载一份 `hub` 模块 —— 同一个进程里存在两份 hub 实例。
如果锁状态放在 hub 里，这两份实例各有一把锁，同进程二次文件锁必然失败
（Windows 的 msvcrt.locking 对同进程不同句柄锁同一文件直接报错）。

本模块名固定为 `sm_lock`，sys.modules 里只会有一份，
无论 hub 被加载几次，拿到的都是同一套锁。

两层：
  1. 进程内 threading.RLock —— 挡同进程多线程（ThreadingHTTPServer 的 handler 线程），可重入；
  2. 跨进程文件锁 —— msvcrt.locking / fcntl.flock，挡其它 MCP 进程。
只有拿到进程内锁的线程才去抢文件锁，避免同进程自己把自己堵死。
"""
import contextlib
import os
import threading
import time
from pathlib import Path

_thread_local = threading.local()
_proc_locks: dict[str, threading.RLock] = {}
_proc_locks_guard = threading.Lock()


def _proc_lock(name: str) -> threading.RLock:
    with _proc_locks_guard:
        lk = _proc_locks.get(name)
        if lk is None:
            lk = _proc_locks[name] = threading.RLock()
        return lk


def _unlock_file(fh, locked: bool) -> None:
    if not locked:
        return
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


@contextlib.contextmanager
def file_lock(name="hub", timeout=20.0, lock_dir=None):
    """跨进程 + 跨线程互斥锁（同一线程可重入）。

    lock_dir 必须是所有进程一致的目录；默认用本模块所在目录下的 tmp/。
    """
    held = getattr(_thread_local, "held", None)
    if held is None:
        held = _thread_local.held = {}
    if held.get(name):
        # 同一线程已持有：只加深度，不再抢文件锁
        held[name] += 1
        try:
            yield
        finally:
            held[name] -= 1
        return

    plk = _proc_lock(name)
    if not plk.acquire(timeout=timeout):
        raise TimeoutError(f"等待进程内锁超时: {name}")
    try:
        base = Path(lock_dir) if lock_dir else (Path(__file__).resolve().parent / "tmp")
        base.mkdir(parents=True, exist_ok=True)
        path = base / f".{name}.lock"
        fh = open(path, "a+b")
        deadline = time.time() + timeout
        locked = False
        try:
            if os.name == "nt":
                import msvcrt
                while True:
                    try:
                        fh.seek(0)
                        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                        locked = True
                        break
                    except OSError:
                        if time.time() >= deadline:
                            raise TimeoutError(f"等待锁超时: {name}")
                        time.sleep(0.05)
            else:
                import fcntl
                while True:
                    try:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        locked = True
                        break
                    except OSError:
                        if time.time() >= deadline:
                            raise TimeoutError(f"等待锁超时: {name}")
                        time.sleep(0.05)
            held[name] = 1
            yield
        finally:
            held.pop(name, None)
            _unlock_file(fh, locked)
            try:
                fh.close()
            except OSError:
                pass
    finally:
        plk.release()
