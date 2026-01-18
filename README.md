# debate-agent

一个尽量“稳健不崩”的辩论赛 Agent：无论输入是否规范，都尽量返回 **220 字以内**的辩论发言（避免接口异常直接判负）。

## 运行（HTTP）

```powershell
python server.py
```

- 健康检查：`GET http://127.0.0.1:8000/health`
- 简单接口：`POST http://127.0.0.1:8000/respond`（返回纯文本；请求体可为任意 JSON 或纯文本）
- 调试接口：`POST http://127.0.0.1:8000/respond_json`（返回 JSON，含 `backend/provider/model/error`，便于排查是否回退模板）
- OpenAI 兼容：`POST http://127.0.0.1:8000/v1/chat/completions`

## 运行（CLI）

```powershell
echo '{\"topic\":\"AI是否应监管\",\"stance\":\"反方\",\"opponent\":\"监管会扼杀创新\"}' | python cli.py
```

## 本地评估（通过率/延迟）

```powershell
python -m unittest -q
python evaluate.py --backend template --cases 220
python evaluate.py --backend auto --cases 50 --show 10
```

## 前端 UI（React + Tailwind + shadcn/ui）

先启动后端：

```powershell
python server.py
```

再启动前端（默认 `http://127.0.0.1:5173`）：

```powershell
cd web
npm install
npm run dev
```

前端会请求 `POST /respond`，并支持在请求里传 `provider`/`model` 做多模型对比。

## 可选：接入 OpenAI 兼容模型

设置环境变量后会优先走模型，否则走本地模板兜底：

- 提供方（可选）：`DEBATE_AGENT_PROVIDER=auto|ark|nvidia|openai`
- Ark：`ARK_API_KEY` + `ARK_ENDPOINT_ID`（base：`https://ark.cn-beijing.volces.com/api/v3`）
- NVIDIA：`NVIDIA_API_KEY` + `NVIDIA_MODEL`（base：`https://integrate.api.nvidia.com/v1`）
- 通用：`DEBATE_AGENT_MODEL`（可覆盖模型 id）、`DEBATE_AGENT_TIMEOUT_S`（默认 `3.8`）

多模型对比（先在 `.env` 里填 `DEBATE_AGENT_COMPARE_MODELS`）：

```powershell
python evaluate.py --backend auto --cases 50 --compare --show 1
```

强制不走模型（只用模板）：`DEBATE_AGENT_BACKEND=template`

也可以复制 `.env.example` 为 `.env` 填写（`.env` 已在 `.gitignore` 中忽略）。
