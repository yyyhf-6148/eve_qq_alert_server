# EVE QQ 告警服务端 (eve_qq_alert_server)

配合 [eve_officer_monitor](https://github.com/yyyhf-6148/eve_officer_monitor)（EVE 官员怪截图监控）使用的 QQ 群提醒服务端。

接收本地监控端的 HTTP 告警，通过**官方 QQ 机器人接口**（QQ 开放平台，非 OneBot）转发到指定 QQ 群。

```
本地监控软件 --HTTP POST--> 本服务端 --QQ官方接口--> QQ 群消息
角色：MaoSama
检测到指定NPC：布瑞恩·杰尔朵拉
```

## 功能

- **告警转发**：`POST /alert` 接收本地告警，发送群消息
- **whoami 指令**：群里 `@机器人 whoami`，机器人回复本群 `group_openid`（填到本地软件的「群组 ID」）
- **健康检查**：`GET /health` 查看 QQ 网关连接状态
- **自动重连**：QQ 网关断线 10 秒自动重连，容器崩溃自动重启

## 部署（Docker Compose，推荐）

### 1. 注册 QQ 机器人

1. 打开 [QQ 开放平台](https://q.qq.com)，创建机器人，拿到 **AppID** 和 **AppSecret**
2. 在「使用范围和人员」里把机器人**添加到目标 QQ 群**
3. 群机器人资料卡中开启「**机器人主动在群聊内发言**」（不开主动消息会发送失败）

### 2. 部署

```bash
git clone https://github.com/yyyhf-6148/eve_qq_alert_server.git
cd eve_qq_alert_server
```

编辑 `docker-compose.yml`，填入机器人凭证：

```yaml
services:
  eve-qq-alert:
    image: ghcr.io/yyyhf-6148/eve_qq_alert_server:latest
    container_name: eve-qq-alert
    restart: unless-stopped
    ports:
      - "8800:8800"        # 宿主机端口:容器端口，可改左侧（如 "9900:8800"）
    environment:
      QQ_APPID: "你的机器人AppID"
      QQ_SECRET: "你的机器人AppSecret"
      LISTEN_HOST: "0.0.0.0"
      LISTEN_PORT: "8800"   # 容器内监听端口，一般不动
```

启动：

```bash
docker compose up -d
```

> 也可以不用 compose，直接构建运行：`docker build -t eve-qq-alert . && docker run -d -p 8800:8800 -e QQ_APPID=xxx -e QQ_SECRET=xxx eve-qq-alert`

> 镜像走 GitHub Actions 自动构建并推送到 GHCR；国内服务器拉取 ghcr 慢的话，可自行 `docker build` 或转推阿里云 ACR。

### 3. 验证

```bash
curl http://127.0.0.1:8800/health
# {"qq_connected": true, "time": "..."}  ← true 即 QQ 网关已连上
```

### 4. 获取群组 ID 并接入本地软件

1. QQ 群里发 `@机器人 whoami`，机器人回复本群 `group_openid`
2. 打开本地监控软件 [eve_officer_monitor](https://github.com/yyyhf-6148/eve_officer_monitor)，填：
   - 服务器 IP = 本服务器地址（防火墙需放行端口）
   - 端口 = compose 里映射的宿主机端口（默认 8800）
   - 群组 ID = 上一步拿到的 `group_openid`
3. 勾选「发送到 QQ 服务器」，开始监控

## HTTP 接口

### POST /alert

```json
{
  "character": "MaoSama",
  "npc": "布瑞恩·杰尔朵拉",
  "group_openid": "群的group_openid"
}
```

返回 `{"ok": true}`；QQ 未连接返回 502。

### GET /health

返回 `{"qq_connected": true/false, "time": "..."}`。

## 配置方式

环境变量优先，也支持同目录 `server_config.json`（本地开发用）：

| 环境变量 | 说明 | 默认 |
|---|---|---|
| `QQ_APPID` | 机器人 AppID（必填） | - |
| `QQ_SECRET` | 机器人 AppSecret（必填） | - |
| `LISTEN_HOST` | HTTP 监听地址 | `0.0.0.0` |
| `LISTEN_PORT` | HTTP 监听端口 | `8800` |

**注意**：不要把填了真实凭证的 compose / 配置文件提交到公开仓库。

## 本地开发（不用 Docker）

```bash
pip install -r requirements.txt
export QQ_APPID=xxx QQ_SECRET=xxx
python qq_alert_server.py
```

## 常见问题

- **群消息发送失败**：检查「机器人主动在群聊内发言」开关；官方主动消息有频控（单群约 20 条/分钟、每天 1000 条），3 秒强提醒可能触发限流，属平台限制
- **whoami 没反应**：确认是 **@机器人** 发送；机器人默认只接收 @ 它的消息
- **group_openid 不是 QQ 群号**：官方接口使用 openid 体系，与群号不同，直接用 whoami 返回的值即可
