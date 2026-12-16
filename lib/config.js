import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

function loadDotEnv(file) {
  if (!fs.existsSync(file)) return;
  for (const line of fs.readFileSync(file, 'utf8').split(/\r?\n/)) {
    const match = line.match(/^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$/);
    if (!match) continue;
    const [, key, raw] = match;
    if (process.env[key] !== undefined) continue;
    process.env[key] = raw.replace(/^(['"])(.*)\1$/, '$2');
  }
}

loadDotEnv(path.join(ROOT, '.env'));

const env = process.env;

export const config = {
  port: Number(env.PORT) || 3000,
  provider: (env.PROVIDER || 'ollama').toLowerCase(),
  model: env.MODEL || (env.PROVIDER === 'openai' ? 'gpt-4o-mini' : 'llama3.2:3b'),
  ollamaUrl: (env.OLLAMA_URL || 'http://127.0.0.1:11434').replace(/\/$/, ''),
  openaiBaseUrl: (env.OPENAI_BASE_URL || 'https://api.openai.com/v1').replace(/\/$/, ''),
  openaiApiKey: env.OPENAI_API_KEY || '',
  temperature: env.TEMPERATURE !== undefined ? Number(env.TEMPERATURE) : 0.85,
  maxHistory: Number(env.MAX_HISTORY_MESSAGES) || 40,
  siteName: env.SITE_NAME || 'Vapez',
  matureEnabled: env.MATURE_CONTENT !== 'false',
  rateLimitPerMinute: Number(env.RATE_LIMIT_PER_MINUTE) || 20,
  trustProxy: env.TRUST_PROXY === 'true',
};
