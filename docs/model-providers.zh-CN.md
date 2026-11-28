# 模型与接口说明

目录核对日期：2026-09-18。模型可用性还取决于账号权限、地区、套餐和网关；列表不是连通性测试，不会依次试调用。旧型号保留兼容，未知型号可用 `/model <model-id> <provider>` 指定。

custom-openai 现通过配置的 Base URL + `/models`，使用已保存密钥读取实时目录，替换旧的中转站参考列表。每次打开选择器重新读取；失败时显示明确提示并保留参考列表。密钥只在后端使用，不发给浏览器。中转站网页选择的分组不自动传入项目，请使用目标分组对应的 API 令牌。目录可见不等于已验证调用权限。

| 厂商 | 本次核实的当前型号 | 项目接口 / 官方目录 |
| --- | --- | --- |
| OpenAI | gpt-6-astra、gpt-5.6-sol、gpt-5.6-terra、gpt-5.6-luna | Responses 或 Chat Completions，取决于模型及服务端设置；[官方目录](https://developers.openai.com/api/docs/models) |
| Anthropic | claude-fable-5-1、claude-opus-5、claude-sonnet-5、claude-haiku-4-5 | Messages；[官方目录](https://platform.claude.com/docs/en/about-claude/models/overview) |
| Google | gemini-3.8-flash、gemini-3.5-flash-lite、gemini-3.1-pro-preview | Gemini 原生 generateContent / streamGenerateContent；[官方目录](https://ai.google.dev/gemini-api/docs/models) |
| DeepSeek | deepseek-flash（V4.1）、deepseek-v4-pro | 本项目使用 OpenAI 兼容接口；厂商也提供 Responses / Anthropic 协议；[官方目录](https://api-docs.deepseek.com/quick_start/pricing) |
| 阿里百炼 | qwen3.8-max、qwen3.7-plus、qwen3.8-flash | OpenAI 兼容接口；普通 API 与 Coding Plan 使用不同地址，不能假定套餐有普通 API 全部型号；[官方目录](https://help.aliyun.com/zh/model-studio/models) |
| 智谱 | glm-5.3 | OpenAI 兼容接口，普通和 Coding Plan 地址不同；[官方目录](https://docs.bigmodel.cn/cn/guide/models/text) |
| MiniMax | MiniMax-M3、MiniMax-M2.7 | 本项目使用 Anthropic 兼容接口；[官方目录](https://platform.minimax.io/docs/guides/models-intro) |
| Moonshot | kimi-k3、kimi-k2.7-code-highspeed、kimi-k2.6 | OpenAI 兼容；Kimi Coding 是另一条 Anthropic 兼容线路；[官方目录](https://platform.moonshot.ai/docs/intro) |
| 火山引擎 | 按控制台模型 ID 或推理接入点 ep-* 填写 | OpenAI 兼容；[官方目录](https://www.volcengine.com/docs/82379/1330310) |
| NVIDIA / 硅基流动 / OpenRouter | 保留现有型号；各平台上架情况独立于原厂发布 | [NVIDIA](https://docs.api.nvidia.com/nim/reference/models)、[硅基流动](https://docs.siliconflow.cn/cn/userguide/models)、[OpenRouter](https://openrouter.ai/models) |
| 自定义网关 | 填写网关实际支持的 ID | custom-openai 对应 OpenAI 兼容协议；custom-anthropic 对应 Messages，不应只改地址而混用协议 |
| Ollama | 自动发现本地已下载模型 | Ollama 原生 /api/chat，无云端厂商密钥 |

## 调用行为

WebUI 每次发送/恢复对话都会要求后端读取当前 API 配置中的 model/provider；旧会话 metadata 不覆盖当前选择。选择型号会同时使用该 provider 保存的密钥。认证失败、型号不存在或无权限会直接报错，不会切换其他厂商或备用模型。同一型号的 SDK 网络重试仍可能发生。

`/chat/completions` 使用 messages，`/responses` 使用 input，Anthropic `/v1/messages` 使用独立的 system/messages 和 x-api-key，Gemini 使用 contents。它们不能仅通过替换 URL 混用。OpenAI 路线支持服务端 `WITAISCIENTIST_USE_RESPONSES_API` 配置；兼容平台是否支持 Responses 要以该平台为准。

## 本次日志诊断

2026-09-18 14:31:43 UTC，DashScope 返回 401；随后存在网络重试和其他服务调用，整轮约 44 秒。未修改密钥，请在 API 设置中为所选平台配置有效凭据。

Image Memory 启动任务在事件循环中执行路径解析，触发 `BlockingError: Blocking call to os.getcwd`。异步任务的请求构造和 payload 构造均已移至线程执行，避免阻塞聊天服务。

## 长对话的网关连接

`user-config/config.yaml` 支持 `gateway_proxy`，默认空字符串，沿用进程环境；可显式设置 HTTP(S) 代理，例如 `http://127.0.0.1:7890`。配置后，统一网关客户端及模型目录请求使用该代理，忽略环境代理变量。显式提供的模型客户端或 `openai_proxy` 仍优先。修改配置后重启后端，使已创建的客户端重新加载。

本机 2026-09-20 验收使用 `gateway_tls_profile: x25519` 和上述本地代理。FlClash 必须处于运行状态并监听 7890；仅打开软件窗口不代表代理已启动。无需为本项目开启系统代理或虚拟网卡。不要在代理停止时反复恢复任务；先恢复监听，或将 `gateway_proxy` 清空并验证直连线路可承载长请求。

`APIConnectionError` 是 SDK 的概括错误，不能仅据此判断密钥、模型分组或服务端是否收到请求。服务日志中的 `Gateway transport failed` 记录失败阶段、请求字节数、耗时和异常类型，不记录请求正文或密钥。长请求应验证完整流及结束标记；对话完成还需确认保存了最终答复、`next` 为空且没有待批准中断。
