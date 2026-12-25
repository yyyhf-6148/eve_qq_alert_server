# -*- coding: utf-8 -*-
"""
EVE 官员怪提醒 - QQ 服务端(官方 QQ 机器人接口)
- 通过 WebSocket 连接 QQ 官方机器人网关(需 q.qq.com 注册机器人,拿到 AppID/AppSecret)
- HTTP 接口接收本地监控端发来的告警,转发到指定 QQ 群
- 群内 @机器人 发送 whoami 可获取本群 group_openid

配置(环境变量优先,其次同目录 server_config.json):
  QQ_APPID      机器人 AppID
  QQ_SECRET     机器人 AppSecret
  LISTEN_HOST   HTTP 监听地址(默认 0.0.0.0)
  LISTEN_PORT   HTTP 监听端口(默认 8800)

HTTP 接口:
  POST /alert   {"character": "角色名", "npc": "NPC名", "group_openid": "群的openid"}
  GET  /health  查看 QQ 网关连接状态
"""
import asyncio
import json
import os
import re
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import botpy
from botpy.connection import ConnectionState
from botpy.message import GroupMessage


# botpy 1.2.1 未注册 GROUP_MESSAGE_CREATE(群全量消息)事件的解析器,
# 网关收到后只会报 "_parser unknown event group_message_create." 然后丢弃,
# 这里手动补上,使 on_group_message_create 回调能正常触发。
def _parse_group_message_create(self, payload):
    _message = GroupMessage(self.api, payload.get("id", None), payload.get("d", {}))
    self._dispatch("group_message_create", _message)


if not hasattr(ConnectionState, "parse_group_message_create"):
    ConnectionState.parse_group_message_create = _parse_group_message_create

BASE_DIR = Path(__file__).resolve().parent


def log(msg: str):
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def load_config() -> dict:
    cfg = {}
    cfg_file = BASE_DIR / "server_config.json"
    if cfg_file.exists():
        try:
            cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
        except Exception as e:
            log(f"server_config.json 读取失败: {e}")
    return {
        "appid": os.environ.get("QQ_APPID") or cfg.get("appid", ""),
        "secret": os.environ.get("QQ_SECRET") or cfg.get("secret", ""),
        "listen_host": os.environ.get("LISTEN_HOST") or cfg.get("listen_host", "0.0.0.0"),
        "listen_port": int(os.environ.get("LISTEN_PORT") or cfg.get("listen_port", 8800)),
    }


CFG = load_config()


class AlertBot(botpy.Client):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.qq_ready = threading.Event()
        self.bot_loop: asyncio.AbstractEventLoop | None = None

    async def on_ready(self):
        self.bot_loop = asyncio.get_running_loop()
        self.qq_ready.set()
        log(f"QQ 机器人已上线: {self.robot.name}")

    async def _handle_whoami(self, message: GroupMessage):
        # 去掉 @机器人 产生的 <@!xxx> 等标签,容忍多余空格/大小写
        content = re.sub(r"<[^>]+>", "", message.content or "").strip().lower()
        if content == "whoami":
            gid = message.group_openid
            log(f"收到 whoami 指令,群 group_openid={gid}")
            await self.api.post_group_message(
                group_openid=gid,
                msg_type=0,
                content=f"本群 group_openid：\n{gid}\n\n把它填到本地监控软件的「群组ID」里。",
                msg_id=message.id,
            )

    async def on_group_at_message_create(self, message: GroupMessage):
        await self._handle_whoami(message)

    # 若在开放平台开启了「接收所有消息」
    async def on_group_message_create(self, message: GroupMessage):
        await self._handle_whoami(message)


bot = AlertBot(intents=botpy.Intents(public_messages=True))


def send_group_alert(character: str, npc: str, group_openid: str) -> tuple[bool, str]:
    """在 bot 的事件循环里发送群消息(线程安全)"""
    if not bot.qq_ready.is_set() or bot.bot_loop is None:
        return False, "QQ 机器人未连接"
    text = f"角色：{character}\n检测到指定NPC：{npc}"
    future = asyncio.run_coroutine_threadsafe(
        bot.api.post_group_message(group_openid=group_openid, msg_type=0, content=text),
        bot.bot_loop,
    )
    try:
        future.result(timeout=15)
        return True, "ok"
    except Exception as e:
        return False, str(e)


class AlertHTTPHandler(BaseHTTPRequestHandler):
    def _respond(self, code: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._respond(200, {"qq_connected": bot.qq_ready.is_set(),
                                "time": f"{datetime.now():%Y-%m-%d %H:%M:%S}"})
        else:
            self._respond(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/alert":
            self._respond(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            character = str(data["character"])
            npc = str(data["npc"])
            group_openid = str(data["group_openid"])
        except (ValueError, KeyError) as e:
            self._respond(400, {"error": f"参数错误: {e}"})
            return

        ok, detail = send_group_alert(character, npc, group_openid)
        log(f"告警转发 [{character}] 发现 [{npc}] -> 群 {group_openid} : {'成功' if ok else '失败 ' + detail}")
        self._respond(200 if ok else 502, {"ok": ok, "detail": detail})

    def log_message(self, *args):
        pass  # 关闭默认访问日志


def main():
    if not CFG["appid"] or not CFG["secret"] or "在此填入" in CFG["appid"]:
        log("未配置 QQ_APPID / QQ_SECRET(环境变量或 server_config.json)")
        return

    httpd = ThreadingHTTPServer((CFG["listen_host"], CFG["listen_port"]), AlertHTTPHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    log(f"HTTP 告警接口已启动: http://{CFG['listen_host']}:{CFG['listen_port']}/alert")
    log("正在连接 QQ 机器人网关...")

    while True:
        try:
            bot.run(appid=CFG["appid"], secret=CFG["secret"])
        except KeyboardInterrupt:
            break
        except Exception as e:
            log(f"QQ 连接断开: {e},10秒后重连")
            bot.qq_ready.clear()
            bot.bot_loop = None
            time.sleep(10)


if __name__ == "__main__":
    main()
