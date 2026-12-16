import { config } from './config.js';

async function* readLines(body) {
  const decoder = new TextDecoder();
  let buffer = '';
  for await (const chunk of body) {
    buffer += decoder.decode(chunk, { stream: true });
    let index;
    while ((index = buffer.indexOf('\n')) >= 0) {
      const line = buffer.slice(0, index).trim();
      buffer = buffer.slice(index + 1);
      if (line) yield line;
    }
  }
  if (buffer.trim()) yield buffer.trim();
}

async function assertOk(res, label) {
  if (res.ok) return;
  const text = await res.text().catch(() => '');
  throw new Error(`${label} returned ${res.status}: ${text.slice(0, 300)}`);
}

async function* streamOllama({ messages, model, signal }) {
  const res = await fetch(`${config.ollamaUrl}/api/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      model,
      messages,
      stream: true,
      options: { temperature: config.temperature, repeat_penalty: 1.1 },
    }),
    signal,
  });
  await assertOk(res, 'Ollama');
  for await (const line of readLines(res.body)) {
    const data = JSON.parse(line);
    if (data.error) throw new Error(data.error);
    if (data.message?.content) yield data.message.content;
    if (data.done) return;
  }
}

async function* streamOpenAI({ messages, model, signal }) {
  const res = await fetch(`${config.openaiBaseUrl}/chat/completions`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(config.openaiApiKey ? { Authorization: `Bearer ${config.openaiApiKey}` } : {}),
    },
    body: JSON.stringify({ model, messages, stream: true, temperature: config.temperature }),
    signal,
  });
  await assertOk(res, 'Model API');
  for await (const line of readLines(res.body)) {
    if (!line.startsWith('data:')) continue;
    const payload = line.slice(5).trim();
    if (payload === '[DONE]') return;
    const data = JSON.parse(payload);
    const token = data.choices?.[0]?.delta?.content;
    if (token) yield token;
  }
}

export function streamChat({ messages, model = config.model, signal }) {
  return config.provider === 'openai'
    ? streamOpenAI({ messages, model, signal })
    : streamOllama({ messages, model, signal });
}

export async function listModels() {
  if (config.provider === 'openai') {
    const res = await fetch(`${config.openaiBaseUrl}/models`, {
      headers: config.openaiApiKey ? { Authorization: `Bearer ${config.openaiApiKey}` } : {},
      signal: AbortSignal.timeout(5000),
    });
    await assertOk(res, 'Model API');
    const data = await res.json();
    return (data.data || []).map((m) => m.id);
  }
  const res = await fetch(`${config.ollamaUrl}/api/tags`, { signal: AbortSignal.timeout(5000) });
  await assertOk(res, 'Ollama');
  const data = await res.json();
  return (data.models || []).map((m) => m.name);
}
