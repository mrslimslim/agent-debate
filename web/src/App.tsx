import { useEffect, useMemo, useState } from "react"
import { Copy, Loader2, Moon, Sun } from "lucide-react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Separator } from "@/components/ui/separator"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Textarea } from "@/components/ui/textarea"

type Provider = "auto" | "ark" | "nvidia" | "openai"

type ReplyResult = {
  reply: string
  latencyMs: number
  backend: "llm" | "template" | "unknown"
  provider?: string | null
  usedModel?: string | null
  responseModel?: string | null
  error?: string | null
  llmMs?: number | null
}

type CompareItem = {
  model: string
  ok: boolean
  reply: string
  latencyMs: number
  backend: "llm" | "template" | "unknown"
  provider?: string | null
  usedModel?: string | null
  responseModel?: string | null
  llmMs?: number | null
  error?: string
}

type CompareModelSpec = {
  key: string
  model: string
  provider: Provider | null
}

type CompareSelection = { mode: "all" } | { mode: "some"; keys: string[] }

function normalizeBaseUrl(url: string) {
  return url.trim().replace(/\/+$/, "")
}

function parseCompareModelSpecs(text: string): CompareModelSpec[] {
  const parts = text
    .split(/[\n,，]+/)
    .map((s) => s.trim())
    .filter(Boolean)

  const seen = new Set<string>()
  const out: CompareModelSpec[] = []

  for (const raw of parts) {
    let model = raw.trim()
    let provider: Provider | null = null

    const m = raw.match(/^([a-zA-Z0-9_-]+)\s*:\s*(.+)$/)
    if (m) {
      const p = m[1].toLowerCase()
      if (p === "auto" || p === "ark" || p === "nvidia" || p === "openai") {
        provider = p as Provider
        model = m[2].trim()
      }
    }

    model = model.trim()
    if (!model) continue

    const key = provider ? `${provider}:${model}` : model
    if (seen.has(key)) continue
    seen.add(key)
    out.push({ key, model, provider })
  }
  return out
}

async function postRespond(baseUrl: string, payload: Record<string, unknown>): Promise<ReplyResult> {
  const base = normalizeBaseUrl(baseUrl)
  const url = `${base}/respond_json`
  const started = performance.now()
  const resp = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  })
  const latencyMs = performance.now() - started

  const contentType = resp.headers.get("content-type") || ""
  if (!resp.ok) {
    const text = await resp.text()
    throw new Error(`HTTP ${resp.status}: ${text.slice(0, 220)}`)
  }

  if (!contentType.includes("application/json")) {
    const text = await resp.text()
    return { reply: text.trim(), latencyMs, backend: "unknown" }
  }

  const obj = (await resp.json()) as Record<string, unknown>
  const reply = typeof obj.reply === "string" ? obj.reply : ""
  const backend = obj.backend === "llm" || obj.backend === "template" ? (obj.backend as "llm" | "template") : "unknown"
  const provider = typeof obj.provider === "string" ? obj.provider : null
  const usedModel = typeof obj.model === "string" ? obj.model : null
  const responseModel = typeof obj.response_model === "string" ? obj.response_model : null
  const error = typeof obj.error === "string" ? obj.error : null
  const llmMs = typeof obj.llm_ms === "number" ? obj.llm_ms : null
  return { reply: reply.trim(), latencyMs, backend, provider, usedModel, responseModel, error, llmMs }
}

function useLocalStorageState<T>(key: string, initial: T) {
  const [value, setValue] = useState<T>(() => {
    try {
      const raw = localStorage.getItem(key)
      if (!raw) return initial
      return JSON.parse(raw) as T
    } catch {
      return initial
    }
  })
  useEffect(() => {
    try {
      localStorage.setItem(key, JSON.stringify(value))
    } catch {
      return
    }
  }, [key, value])
  return [value, setValue] as const
}

function charBadgeVariant(len: number, max: number): "default" | "secondary" | "destructive" {
  if (len > max) return "destructive"
  if (len > Math.floor(max * 0.9)) return "secondary"
  return "default"
}

const LEGACY_DEFAULT_COMPARE_MODELS = "moonshotai/kimi-k2-instruct-0905,moonshotai/kimi-k2-instruct"

export default function App() {
  const [theme, setTheme] = useLocalStorageState<"light" | "dark">("debate.ui.theme", "light")
  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark")
  }, [theme])

  const [baseUrl, setBaseUrl] = useLocalStorageState("debate.ui.baseUrl", "http://127.0.0.1:8000")
  const [provider, setProvider] = useLocalStorageState<Provider>("debate.ui.provider", "auto")

  const [topic, setTopic] = useLocalStorageState("debate.ui.topic", "AI是否应被严格监管")
  const [stance, setStance] = useLocalStorageState("debate.ui.stance", "反方")
  const [opponent, setOpponent] = useLocalStorageState("debate.ui.opponent", "监管会扼杀创新，企业会被拖慢。")

  const [model, setModel] = useLocalStorageState("debate.ui.model", "")
  const [reply, setReply] = useState("")
  const [latencyMs, setLatencyMs] = useState<number | null>(null)
  const [backendUsed, setBackendUsed] = useState<"llm" | "template" | "unknown">("unknown")
  const [providerUsed, setProviderUsed] = useState<string | null>(null)
  const [usedModel, setUsedModel] = useState<string | null>(null)
  const [responseModel, setResponseModel] = useState<string | null>(null)
  const [llmMs, setLlmMs] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  const maxChars = 220

  const replyLen = reply.length
  const replyBadge = useMemo(() => charBadgeVariant(replyLen, maxChars), [replyLen])

  const payload = useMemo(() => {
    const p: Record<string, unknown> = { topic, stance, opponent }
    if (provider !== "auto") p.provider = provider
    if (model.trim()) p.model = model.trim()
    return p
  }, [topic, stance, opponent, provider, model])

  async function runOnce() {
    setLoading(true)
    setError(null)
    try {
      const res = await postRespond(baseUrl, payload)
      setReply(res.reply)
      setLatencyMs(res.latencyMs)
      setBackendUsed(res.backend)
      setProviderUsed(res.provider ?? null)
      setUsedModel(res.usedModel ?? null)
      setResponseModel(res.responseModel ?? null)
      setLlmMs(res.llmMs ?? null)
      if (res.backend === "template" && res.error) {
        setError(`已回退到模板：${res.error}`)
      }
    } catch (e) {
      setLatencyMs(null)
      setReply("")
      setBackendUsed("unknown")
      setProviderUsed(null)
      setUsedModel(null)
      setResponseModel(null)
      setLlmMs(null)
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setLoading(false)
    }
  }

  const [compareModelsText, setCompareModelsText] = useLocalStorageState(
    "debate.ui.compareModels",
    LEGACY_DEFAULT_COMPARE_MODELS,
  )
  const comparePool = useMemo(() => parseCompareModelSpecs(compareModelsText), [compareModelsText])
  const [compareSelection, setCompareSelection] = useLocalStorageState<CompareSelection>(
    "debate.ui.compareSelection",
    { mode: "all" },
  )
  const compareSelectedKeys = useMemo(() => {
    if (compareSelection.mode === "all") return comparePool.map((m) => m.key)
    return compareSelection.keys
  }, [comparePool, compareSelection])
  const compareSelectedKeySet = useMemo(() => new Set(compareSelectedKeys), [compareSelectedKeys])
  const compareSelectedSpecs = useMemo(() => {
    return comparePool.filter((m) => compareSelectedKeySet.has(m.key))
  }, [comparePool, compareSelectedKeySet])
  const [compareItems, setCompareItems] = useState<CompareItem[]>([])
  const [comparing, setComparing] = useState(false)
  const [modelPoolLoading, setModelPoolLoading] = useState(false)
  const [modelPoolError, setModelPoolError] = useState<string | null>(null)

  async function loadModelsFromBackend() {
    setModelPoolLoading(true)
    setModelPoolError(null)
    try {
      const base = normalizeBaseUrl(baseUrl)
      const url = `${base}/ui/models`
      const resp = await fetch(url)
      if (!resp.ok) {
        const text = await resp.text()
        throw new Error(`HTTP ${resp.status}: ${text.slice(0, 220)}`)
      }
      const obj = (await resp.json()) as Record<string, unknown>
      const modelsRaw = obj.models
      const models = Array.isArray(modelsRaw)
        ? modelsRaw
            .filter((m): m is string => typeof m === "string")
            .map((m) => m.trim())
            .filter(Boolean)
        : []
      if (!models.length) throw new Error("后端未返回可用 models")
      setCompareModelsText(models.join("\n"))
      setCompareSelection({ mode: "all" })
    } catch (e) {
      setModelPoolError(e instanceof Error ? e.message : String(e))
    } finally {
      setModelPoolLoading(false)
    }
  }

  useEffect(() => {
    const trimmed = compareModelsText.trim()
    if (trimmed && trimmed !== LEGACY_DEFAULT_COMPARE_MODELS) return
    void loadModelsFromBackend()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [baseUrl, compareModelsText])

  useEffect(() => {
    if (compareSelection.mode !== "some") return
    const poolKeySet = new Set(comparePool.map((m) => m.key))
    const cleaned = compareSelection.keys.filter((k) => poolKeySet.has(k))
    if (cleaned.length === compareSelection.keys.length) return
    if (cleaned.length === comparePool.length) setCompareSelection({ mode: "all" })
    else setCompareSelection({ mode: "some", keys: cleaned })
  }, [comparePool, compareSelection, setCompareSelection])

  function setCompareKeyChecked(key: string, checked: boolean) {
    const poolKeys = comparePool.map((m) => m.key)
    const baseKeys = compareSelection.mode === "all" ? poolKeys : compareSelection.keys
    const next = new Set(baseKeys)
    if (checked) next.add(key)
    else next.delete(key)
    const nextKeys = poolKeys.filter((k) => next.has(k))
    if (nextKeys.length === poolKeys.length) setCompareSelection({ mode: "all" })
    else setCompareSelection({ mode: "some", keys: nextKeys })
  }

  async function runCompare() {
    const items = compareSelectedSpecs
    if (!items.length) return

    setComparing(true)
    setCompareItems([])
    try {
      const results = await Promise.all(
        items.map(async (spec) => {
          try {
            const req: Record<string, unknown> = { topic, stance, opponent, model: spec.model }
            const providerOverride = spec.provider && spec.provider !== "auto" ? spec.provider : provider !== "auto" ? provider : null
            if (providerOverride) req.provider = providerOverride
            const res = await postRespond(baseUrl, req)
            const ok = res.backend === "llm" && !!res.reply
            return {
              model: spec.provider ? `${spec.provider}:${spec.model}` : spec.model,
              ok,
              reply: res.reply,
              latencyMs: res.latencyMs,
              backend: res.backend,
              provider: res.provider ?? null,
              usedModel: res.usedModel ?? null,
              responseModel: res.responseModel ?? null,
              llmMs: res.llmMs ?? null,
              error: res.backend === "template" ? res.error ?? "fallback to template" : undefined,
            } satisfies CompareItem
          } catch (e) {
            return {
              model: spec.model,
              ok: false,
              reply: "",
              latencyMs: 0,
              backend: "unknown",
              error: e instanceof Error ? e.message : String(e),
            } satisfies CompareItem
          }
        }),
      )
      setCompareItems(results)
    } finally {
      setComparing(false)
    }
  }

  async function copy(text: string) {
    try {
      await navigator.clipboard.writeText(text)
    } catch {
      return
    }
  }

  return (
    <div className="min-h-screen">
      <div className="mx-auto flex max-w-5xl flex-col gap-6 px-4 py-8">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <div className="text-xl font-semibold">Debate Agent UI</div>
            <div className="text-sm text-muted-foreground">调用本地 `server.py` 的 `/respond`，展示发言与延迟。</div>
          </div>
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
              aria-label="toggle theme"
            >
              {theme === "dark" ? <Sun /> : <Moon />}
            </Button>
          </div>
        </div>

        <Card>
           <CardHeader>
             <CardTitle>连接设置</CardTitle>
             <CardDescription>API Key 仅保存在后端 `.env`；前端只请求你的本地服务。</CardDescription>
           </CardHeader>
          <CardContent className="grid gap-4">
            <div className="grid gap-2">
              <Label htmlFor="baseUrl">后端地址</Label>
              <Input id="baseUrl" value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="provider">provider（可选）</Label>
              <Select value={provider} onValueChange={(v) => setProvider(v as Provider)}>
                <SelectTrigger id="provider">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="auto">auto</SelectItem>
                  <SelectItem value="ark">ark</SelectItem>
                  <SelectItem value="nvidia">nvidia</SelectItem>
                  <SelectItem value="openai">openai</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="grid gap-2">
              <Label htmlFor="model">model（可选：单轮发言用）</Label>
              <Input
                id="model"
                placeholder="例如：moonshotai/kimi-k2-instruct"
                value={model}
                onChange={(e) => setModel(e.target.value)}
              />
            </div>
          </CardContent>
        </Card>

        <Tabs defaultValue="single">
          <TabsList>
            <TabsTrigger value="single">单轮发言</TabsTrigger>
            <TabsTrigger value="compare">模型对比</TabsTrigger>
          </TabsList>

          <TabsContent value="single">
            <div className="grid gap-6 lg:grid-cols-2">
              <Card>
                <CardHeader>
                  <CardTitle>输入</CardTitle>
                  <CardDescription>填好辩题/立场/对方观点，点击生成。</CardDescription>
                </CardHeader>
                <CardContent className="grid gap-4">
                  <div className="grid gap-2">
                    <Label htmlFor="topic">辩题</Label>
                    <Input id="topic" value={topic} onChange={(e) => setTopic(e.target.value)} />
                  </div>
                  <div className="grid gap-2">
                    <Label htmlFor="stance">立场</Label>
                    <Input id="stance" value={stance} onChange={(e) => setStance(e.target.value)} />
                  </div>
                  <div className="grid gap-2">
                    <Label htmlFor="opponent">对方观点</Label>
                    <Textarea id="opponent" value={opponent} onChange={(e) => setOpponent(e.target.value)} />
                  </div>
                  <div className="flex items-center gap-2">
                    <Button onClick={runOnce} disabled={loading}>
                      {loading ? <Loader2 className="animate-spin" /> : null}
                      生成发言
                    </Button>
                    {latencyMs != null ? (
                      <Badge variant="secondary">latency {latencyMs.toFixed(1)} ms</Badge>
                    ) : null}
                    {llmMs != null ? <Badge variant="secondary">llm {llmMs.toFixed(1)} ms</Badge> : null}
                    {backendUsed !== "unknown" ? (
                      <Badge variant={backendUsed === "llm" ? "default" : "secondary"}>{backendUsed}</Badge>
                    ) : null}
                    {reply ? <Badge variant={replyBadge}>{replyLen}/{maxChars}</Badge> : null}
                  </div>
                  {error ? <div className="text-sm text-destructive">错误：{error}</div> : null}
                  {providerUsed || usedModel || responseModel ? (
                    <div className="text-xs text-muted-foreground">
                      {providerUsed ? `provider=${providerUsed}` : null}
                      {usedModel ? ` model=${usedModel}` : null}
                      {responseModel ? ` response_model=${responseModel}` : null}
                    </div>
                  ) : null}
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle>输出</CardTitle>
                  <CardDescription>只展示正文（≤200字）。</CardDescription>
                </CardHeader>
                <CardContent className="grid gap-3">
                  <div className="flex items-center justify-between">
                    <div className="text-sm text-muted-foreground">reply</div>
                    <Button variant="outline" size="sm" onClick={() => copy(reply)} disabled={!reply}>
                      <Copy />
                      复制
                    </Button>
                  </div>
                  <Separator />
                  <div className="whitespace-pre-wrap text-sm leading-relaxed">{reply || "（尚未生成）"}</div>
                </CardContent>
              </Card>
            </div>
          </TabsContent>

          <TabsContent value="compare">
            <Card>
              <CardHeader>
                <CardTitle>对比</CardTitle>
                <CardDescription>
                  同一输入，分别请求不同 `model`，观察输出差异与延迟。若全部显示 `template`，说明后端模型调用失败回退了。
                </CardDescription>
              </CardHeader>
              <CardContent className="grid gap-4">
                <div className="grid gap-2">
                  <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                    <Label htmlFor="compareModelPool">models（逗号/换行分隔）</Label>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={loadModelsFromBackend}
                      disabled={modelPoolLoading}
                    >
                      {modelPoolLoading ? <Loader2 className="animate-spin" /> : null}
                      从后端载入
                    </Button>
                  </div>
                  <Textarea
                    id="compareModelPool"
                    value={compareModelsText}
                    onChange={(e) => setCompareModelsText(e.target.value)}
                  />
                  <div className="text-xs text-muted-foreground">
                    解析到 {comparePool.length} 个，已选 {compareSelectedSpecs.length} 个。
                  </div>
                  {modelPoolError ? <div className="text-xs text-destructive">载入失败：{modelPoolError}</div> : null}
                </div>

                <div className="grid gap-2">
                  <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                    <Label>选择要对比的模型</Label>
                    <div className="flex flex-wrap items-center gap-2">
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => setCompareSelection({ mode: "all" })}
                        disabled={!comparePool.length}
                      >
                        全选
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => setCompareSelection({ mode: "some", keys: [] })}
                        disabled={!comparePool.length}
                      >
                        全不选
                      </Button>
                    </div>
                  </div>
                  <div className="grid gap-2 rounded-md border p-3 sm:grid-cols-2">
                    {comparePool.length ? (
                      comparePool.map((spec) => (
                        <label key={spec.key} className="flex min-w-0 items-center gap-2 text-sm">
                          <input
                            type="checkbox"
                            className="h-4 w-4 accent-primary"
                            checked={compareSelectedKeySet.has(spec.key)}
                            onChange={(e) => setCompareKeyChecked(spec.key, e.target.checked)}
                          />
                          <span className="truncate">{spec.provider ? `${spec.provider}:${spec.model}` : spec.model}</span>
                        </label>
                      ))
                    ) : (
                      <div className="text-sm text-muted-foreground">（暂无模型）</div>
                    )}
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  <Button onClick={runCompare} disabled={comparing || !compareSelectedSpecs.length}>
                    {comparing ? <Loader2 className="animate-spin" /> : null}
                    开始对比
                  </Button>
                </div>

                <div className="grid gap-4 lg:grid-cols-2">
                  {compareItems.map((item) => (
                    <Card key={item.model} className="overflow-hidden">
                      <CardHeader className="space-y-2">
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <CardTitle className="truncate text-base">{item.model}</CardTitle>
                            <CardDescription>
                              {item.ok
                                ? `latency ${item.latencyMs.toFixed(1)} ms`
                                : item.backend === "template"
                                  ? `template fallback (${item.latencyMs.toFixed(1)} ms)`
                                  : "请求失败"}
                            </CardDescription>
                          </div>
                          <div className="flex flex-col items-end gap-2">
                            {item.ok ? (
                              <Badge variant={charBadgeVariant(item.reply.length, maxChars)}>
                                {item.reply.length}/{maxChars}
                              </Badge>
                            ) : item.backend === "template" ? (
                              <Badge variant="secondary">template</Badge>
                            ) : (
                              <Badge variant="destructive">error</Badge>
                            )}
                            <Button variant="outline" size="sm" onClick={() => copy(item.reply)} disabled={!item.reply}>
                              <Copy />
                              复制
                            </Button>
                          </div>
                        </div>
                        <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                          {item.backend !== "unknown" ? (
                            <Badge variant={item.backend === "llm" ? "default" : "secondary"}>{item.backend}</Badge>
                          ) : null}
                          {item.provider ? <span>provider={item.provider}</span> : null}
                          {item.usedModel ? <span>model={item.usedModel}</span> : null}
                          {item.responseModel ? <span>response_model={item.responseModel}</span> : null}
                          {item.llmMs != null ? <span>llm={item.llmMs.toFixed(1)}ms</span> : null}
                        </div>
                      </CardHeader>
                      <CardContent className="text-sm leading-relaxed">
                        {item.reply ? <div className="whitespace-pre-wrap">{item.reply}</div> : null}
                        {!item.reply && item.error ? <div className="text-destructive">{item.error}</div> : null}
                        {item.reply && item.error ? (
                          <div className="mt-3 text-xs text-destructive">fallback reason: {item.error}</div>
                        ) : null}
                      </CardContent>
                    </Card>
                  ))}
                </div>
              </CardContent>
            </Card>
          </TabsContent>
        </Tabs>
      </div>
    </div>
  )
}
