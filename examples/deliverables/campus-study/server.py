"""校园自习空间查询 · 服务层（MOD-02）。

用 Python 标准库 ``http.server`` 暴露只读 HTTP 接口，满足 IF-001：

    GET /api/spaces  →  JSON 数组，每项含 id/name/building/hours/source/updated_at。

静态文件由本模块同目录下的 ``static/`` 提供；仅实现只读查询，无写接口。
"""

from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# 独立交付文件：把本文件所在目录加入 sys.path，使 `from data import ...` 可被
# 直接 `python server.py` 运行，也可被外部测试通过 importlib 加载。
_SELF_DIR = str(Path(__file__).resolve().parent)
if _SELF_DIR not in sys.path:
    sys.path.insert(0, _SELF_DIR)

from data import list_spaces  # noqa: E402  # 必须在 sys.path 调整之后导入

_STATIC_DIR = Path(__file__).resolve().parent / "static"

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
}


class Handler(BaseHTTPRequestHandler):
    """只读接口 + 静态文件；不写日志噪音，避免干扰测试输出。"""

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/api/spaces" or self.path.startswith("/api/spaces?"):
            self._serve_spaces()
            return
        self._serve_static(self.path)

    def _serve_spaces(self) -> None:
        body = json.dumps(list_spaces(), ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_static(self, path: str) -> None:
        # 去掉查询串，默认首页；拒绝路径穿越。
        clean = path.split("?", 1)[0]
        if clean in ("", "/"):
            clean = "/index.html"
        relative = clean.lstrip("/")
        target = (_STATIC_DIR / relative).resolve()
        if not target.is_relative_to(_STATIC_DIR.resolve()) or not target.is_file():
            self.send_error(404)
            return
        body = target.read_bytes()
        self.send_response(200)
        self.send_header(
            "Content-Type", _CONTENT_TYPES.get(target.suffix, "application/octet-stream")
        )
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


def make_server(host: str = "127.0.0.1", port: int = 0):
    """构造一个绑定 (host, port) 的服务器；port=0 表示由系统分配空闲端口。"""
    return ThreadingHTTPServer((host, port), Handler)


def main() -> None:
    host = "127.0.0.1"
    port = 8000
    server = make_server(host, port)
    print(f"校园自习空间查询服务已启动：http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
