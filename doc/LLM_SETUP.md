# LLM setup

The app works fully without an LLM. Connecting a provider adds three optional,
on-demand capabilities:

- **Content drafts** – rewrite a single platform piece with the model, falling
  back to the deterministic template on any error.
- **Idea suggestions** – propose extra grounded ideas from the profile and
  recent signals.
- **Intelligence analysis** – enrich signals, score relevance, draft market
  briefs, suggest watch topics, and synthesize opportunities.

Nothing is sent to a provider until you enable assistance and trigger one of the
actions. Approved task content is captured locally in `content_knowledge` and
also improves the offline generator without any model call.

## Configure in the app

1. Open **Settings → AI configuration**.
2. Pick a provider preset, then confirm the base URL and model.
3. Paste the API key. It is encrypted with a key derived from the app's
   `SECRET_KEY` before being written to `generation_settings.llm_api_key`, and is
   never returned by the settings or export endpoints.
4. Enable **LLM assistance** and choose which features may use it.
5. Click **Test connection**.

The intelligence daily cap defaults to 20 calls and is enforced with
`llm_usage_log`. Content generation is bounded by **Max generations per day**.

`SECRET_KEY` resolution order: `CONTENT_SECRET_KEY` env var, then the persisted
`.secret_key` file, then a random per-process key. If you rotate the key, stored
API keys must be re-entered.

## OpenCode Go + DeepSeek V4 Pro

Use this for the OpenCode Go subscription:

| Setting | Value |
| --- | --- |
| Provider | `OpenCode Go` |
| Base URL | `https://opencode.ai/inference/go/openai/v1` |
| Model | `deepseek-v4-pro` (confirm with `GET https://opencode.ai/inference/go/v1/models`) |
| API key | Your `oc_sk_…` key from the OpenCode Console |

The client sends `Authorization: Bearer …`, an `x-opencode-session` header, and
the user agent `contentcreation/1.0`. Enable the **Global** region for DeepSeek
V4 Pro in Console → Settings → Privacy.

> OpenCode Go is intended for coding agents and is abuse-monitored. For
> production content workloads, prefer Console pay-as-you-go
> (`https://opencode.ai/inference/v1`) or a direct provider.

## Other presets

| Provider | Base URL | Request shape |
| --- | --- | --- |
| OpenAI-compatible | `https://api.openai.com/v1` | `/chat/completions` |
| OpenCode / Console | `https://opencode.ai/inference/v1` | `/chat/completions` |
| DeepSeek direct | `https://api.deepseek.com/v1` | `/chat/completions` |
| Anthropic | `https://api.anthropic.com/v1` | `/messages` |
| Google Gemini | `https://generativelanguage.googleapis.com/v1beta` | `/models/{model}:generateContent` |
| Ollama | `http://localhost:11434/v1` | `/chat/completions` (no key) |
| LM Studio | `http://localhost:1234/v1` | `/chat/completions` (no key) |

Local providers (`ollama`, `lmstudio`) are treated as ready without an API key.

## Failure behavior

Every call is wrapped so the app degrades gracefully:

- Provider/network/parse errors fall back to the deterministic output and add a
  warning on the generated piece.
- Intelligence endpoints return a clear `400` (disabled) or `429` (daily cap)
  and never block the rest of the workspace.
- Usage is recorded per feature in `llm_usage_log` for cost tracking.

## Data and export

The JSON organization export includes `content_knowledge` and
`intelligence_briefs`, and always redacts `llm_api_key`.
