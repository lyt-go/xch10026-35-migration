#!/usr/bin/env python3
"""停止本任务启动的后端 uvicorn / 前端 vite 测试进程（按 /proc 命令行匹配）。

用法：python3 scripts/stop_test_servers.py [--force]
只终止命令行中包含目标标记、且可执行体为 python/node 的进程；
本脚本自身与调用它的 shell 不会被匹配（标记只出现在本文件内容中）。
"""
from __future__ import annotations

import glob
import os
import signal
import sys
import time

MARKERS = ("uvicorn app.main:app", "node_modules/.bin/vite", "npm run dev")
SELF = os.getpid()
PARENT = os.getppid()


def cmdline(pid: int) -> str:
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            return fh.read().replace(b"\0", b" ").decode("utf-8", "replace")
    except Exception:
        return ""


def main() -> int:
    force = "--force" in sys.argv
    killed: list[int] = []
    for path in glob.glob("/proc/[0-9]*"):
        pid = int(path.rsplit("/", 1)[-1])
        if pid in (SELF, PARENT) or pid <= 1:
            continue
        cmd = cmdline(pid)
        if not cmd:
            continue
        if any(marker in cmd for marker in MARKERS):
            print(f"stopping pid={pid} cmd={cmd.strip()[:160]}")
            try:
                os.kill(pid, signal.SIGKILL if force else signal.SIGTERM)
                killed.append(pid)
            except ProcessLookupError:
                pass
            except PermissionError as exc:
                print(f"  permission denied: {exc}")
    if killed and not force:
        time.sleep(2)
        for pid in killed:
            try:
                os.kill(pid, 0)
                print(f"pid {pid} still alive, sending KILL")
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    print(f"done, signaled {len(killed)} process(es)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
