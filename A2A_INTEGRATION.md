# A2A 接入文档（debate-agent）

本服务基于 A2A（Agent2Agent）协议的 **HTTP+JSON/REST Binding** 实现，封装了一个“辩论发言”Agent，并默认使用 NVIDIA integrate 的 `moonshotai/kimi-k2-instruct-0905` 作为后端模型（OpenAI 兼容 `chat/completions`）。

## 1. 启动方式

### 1.1 环境变量（最小集）

- `NVIDIA_API_KEY`：NVIDIA integrate 的 API Key
- `NVIDIA_MODEL=moonshotai/kimi-k2-instruct-0905`
- `DEBATE_AGENT_PROVIDER=nvidia`
- `DEBATE_AGENT_BACKEND=auto`（默认即可；若强制走模板兜底可设为 `template`）
- `HOST=0.0.0.0`
- `PORT=8000`

可选：

- `A2A_PUBLIC_URL`：AgentCard 里对外暴露的基地址（默认用 `http://localhost:{PORT}/`）
- `A2A_PROTOCOL_VERSIONS`：支持的 A2A 版本（默认 `1.0,0.3`）

### 1.2 本地运行

```bash
python a2a_server.py
```

## 2. AgentCard（发现）

### 2.1 获取 AgentCard

`GET /.well-known/agent-card.json`

```bash
curl http://127.0.0.1:8000/.well-known/agent-card.json
```

## 3. 发送消息（非流式）

`POST /v1/message:send`

### 3.1 文本输入示例

```bash
curl -X POST http://127.0.0.1:8000/v1/message:send \
  -H "Content-Type: application/json" \
  -H "A2A-Version: 1.0" \
  -d '{
    "message": {
      "role": "ROLE_USER",
      "parts": [{"text": "辩题：AI是否应监管。我方反方。对方说：监管会扼杀创新。"}]
    }
  }'
```

返回体为 `SendMessageResponse`，主要字段为 `task`（内含 `history` 与 `artifacts`，其中 `artifacts[0].parts[0].text` 即回复文本）。

## 4. 发送消息（SSE 流式）

`POST /v1/message:stream`

```bash
curl -N -X POST http://127.0.0.1:8000/v1/message:stream \
  -H "Content-Type: application/json" \
  -H "A2A-Version: 1.0" \
  -d '{
    "message": {
      "role": "ROLE_USER",
      "parts": [{"text": "辩题：AI是否应监管。我方反方。对方说：监管会扼杀创新。"}]
    }
  }'
```

响应为 `text/event-stream`，每条事件形如：

```
data: {"task": {...}}

data: {"artifactUpdate": {...}}

data: {"statusUpdate": {...}}
```

## 5. 任务查询/列表/取消

### 5.1 查询任务

`GET /v1/tasks/{id}`

```bash
curl http://127.0.0.1:8000/v1/tasks/<taskId>
```

### 5.2 列表任务

`GET /v1/tasks?contextId=...&pageSize=...`

```bash
curl "http://127.0.0.1:8000/v1/tasks?pageSize=20"
```

### 5.3 取消任务

`POST /v1/tasks/{id}:cancel`

```bash
curl -X POST http://127.0.0.1:8000/v1/tasks/<taskId>:cancel
```

## 6. 结构化输入（推荐）

如果你希望显式传入 `topic/stance/opponent`，可使用 `data` Part：

```bash
curl -X POST http://127.0.0.1:8000/v1/message:send \
  -H "Content-Type: application/json" \
  -d '{
    "message": {
      "role": "ROLE_USER",
      "parts": [
        {"data": {"data": {"topic": "AI是否应监管", "stance": "反方", "opponent": "监管会扼杀创新"}}}
      ]
    }
  }'
```

可选：也可在 `metadata` 中传入 `provider/model` 覆盖后端选择（会转发给内部的 OpenAI 兼容调用逻辑）：

```json
{
  "metadata": { "provider": "nvidia", "model": "moonshotai/kimi-k2-instruct-0905" }
}
```

## 7. 错误返回（Problem Details）

当发生 A2A 规范定义的错误时，服务使用 RFC 9457 Problem Details：

- `Content-Type: application/problem+json`
- `type` 使用 A2A 规范的错误 URI（如 `https://a2a-protocol.org/errors/task-not-found`）

## 8. Docker 部署

参考仓库根目录的 `Dockerfile`，示例：

```bash
docker build -t debate-agent-a2a .
docker run --rm -p 8000:8000 \
  -e NVIDIA_API_KEY=... \
  -e NVIDIA_MODEL=moonshotai/kimi-k2-instruct-0905 \
  -e DEBATE_AGENT_PROVIDER=nvidia \
  debate-agent-a2a
```

