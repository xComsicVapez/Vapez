# Vapez — self-hosted AI companion website

An 18+ AI companion chat site (in the style of Joi AI / Candy AI) that you run on your own server.
It talks to a **local model through [Ollama](https://ollama.com)** (free, private, no API bills) or to any
**OpenAI-compatible API** (OpenAI, OpenRouter, Groq, Together, LM Studio, vLLM, llama.cpp…).

- Gallery of AI companions with tags and filters
- Real-time streamed chat with in-character roleplay (`*actions*` styled)
- Create / edit your own companions (name, age, looks, personality, scenario, first message, colors)
- Chat history, regenerate, delete, reset — stored in the visitor's browser
- 18+ age gate, adults-only characters, and a server-side safety filter that blocks minors and other illegal content
- Mature mode per character (toggle the whole site SFW with `MATURE_CONTENT=false`)
- Rate limiting, security headers, Terms / Privacy templates
- Zero npm dependencies, plus Docker Compose with automatic HTTPS (Caddy)

## Run it locally

```bash
# 1. Install Ollama (https://ollama.com/download) and pull a model
ollama pull llama3.2:3b

# 2. Start the site (Node 18+)
cp .env.example .env
npm start
# open http://localhost:3000
```

### Picking a model

| Model | RAM / VRAM | Notes |
| --- | --- | --- |
| `llama3.2:3b` | ~4 GB | Runs on almost anything, CPU OK |
| `llama3.1:8b` / `mistral-nemo` | 8–12 GB | Much better roleplay, wants a GPU |
| `mistral-small` / 20–30B models | 24 GB+ | High quality, needs a strong GPU |

Set `MODEL=` in `.env` to whatever you've pulled. Mainstream models will refuse some explicit requests;
community roleplay fine-tunes on Ollama/Hugging Face are what most companion sites use. Whichever model
you pick, the platform's hard safety rules still apply.

To use a hosted API instead of a local GPU:

```env
PROVIDER=openai
OPENAI_BASE_URL=https://openrouter.ai/api/v1
OPENAI_API_KEY=sk-or-...
MODEL=some/model-name
```

Check the provider's content policy. Many hosted APIs ban adult content.

## Put it on your server

### Option A: Docker Compose (recommended)

On a Linux VPS or GPU server with Docker installed and a domain pointing at it:

```bash
git clone <this repo> vapez && cd vapez
cp .env.example .env            # edit SITE_NAME, MODEL, etc.
echo "DOMAIN=yourdomain.com" >> .env
docker compose --env-file .env up -d --build
docker compose exec ollama ollama pull llama3.2:3b   # same as MODEL in .env
```

Caddy gets a free HTTPS certificate automatically. For an NVIDIA GPU, uncomment the `deploy:` block in
`docker-compose.yml` and install `nvidia-container-toolkit`.

### Option B: plain Node + systemd

```bash
sudo useradd -r vapez && sudo mkdir -p /opt/vapez && sudo cp -r . /opt/vapez && sudo chown -R vapez /opt/vapez
sudo cp deploy/vapez.service /etc/systemd/system/ && sudo systemctl enable --now vapez
```

Put Nginx or Caddy in front for HTTPS and set `TRUST_PROXY=true`.

## Configuration (`.env`)

| Variable | Default | Purpose |
| --- | --- | --- |
| `PORT` | `3000` | HTTP port |
| `SITE_NAME` | `Vapez` | Brand name in the UI |
| `PROVIDER` | `ollama` | `ollama` or `openai` |
| `MODEL` | `llama3.2:3b` | Model name |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Ollama address |
| `OPENAI_BASE_URL` / `OPENAI_API_KEY` | | OpenAI-compatible endpoint |
| `TEMPERATURE` | `0.85` | Creativity |
| `MAX_HISTORY_MESSAGES` | `40` | Messages of context sent to the model |
| `MATURE_CONTENT` | `true` | Allow 18+ mode on characters marked `nsfw` |
| `RATE_LIMIT_PER_MINUTE` | `20` | Chat messages per IP per minute |
| `TRUST_PROXY` | `false` | Read client IP from `X-Forwarded-For` |

Built-in companions live in `data/characters.json`. Edit or add entries there (add an `"image"` URL to use a portrait instead of an emoji).

## Safety rules (not optional)

`lib/safety.js` enforces limits no matter which model or character is used: every character must be 18+,
and in mature sessions the server blocks user messages and stops model replies that reference minors,
non-consensual sex, bestiality, or incest. The system prompt repeats these rules to the model.
Keyword filters aren't perfect. Before you launch publicly, add a moderation model as a second layer and keep logs so you can act on abuse reports.

## Turning it into a business: launch checklist

Have a lawyer in your country review the plan. The main things adult AI sites have to handle:

- **Payments:** Stripe, PayPal, and Square prohibit adult content. Use a high-risk/adult processor such as CCBill, Segpay, Verotel, or Epoch, or crypto. Expect a merchant application and higher fees.
- **Age verification:** a date-of-birth gate is the minimum. The UK (Online Safety Act), France, and a growing list of US states (e.g. Texas, Utah, Louisiana, Virginia) require real age verification for adult sites. Integrate a provider (Yoti, Veriff, VerifyMy, AgeChecked) or geo-block those regions.
- **Accounts:** this version has no logins and keeps chats in the browser. For subscriptions you'll need user accounts, a database, and server-side message limits per plan.
- **Legal pages:** fill in `public/terms.html` and `public/privacy.html`. Add a contact address and an abuse-report process. US operators must report CSAM to NCMEC.
- **Hosting:** check that your VPS/host's acceptable-use policy allows adult content.
- **Model licence:** check that your model's licence allows commercial use.

## Development

```bash
npm run dev    # restart on file changes
npm test       # unit + API tests (uses a fake model server, no GPU needed)
```

Project layout: `server.js` (HTTP + API), `lib/` (config, model providers, prompt builder, safety),
`data/characters.json` (built-in companions), `public/` (frontend), `test/`.
