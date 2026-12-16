import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { config, ROOT } from './lib/config.js';
import { streamChat, listModels } from './lib/providers.js';
import { buildMessages } from './lib/prompt.js';
import { checkMessage, mentionsMinor, validateCharacter } from './lib/safety.js';

const PUBLIC_DIR = path.join(ROOT, 'public');
const BUILTIN_CHARACTERS = JSON.parse(fs.readFileSync(path.join(ROOT, 'data', 'characters.json'), 'utf8'));
const MAX_BODY_BYTES = 256 * 1024;

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.ico': 'image/x-icon',
  '.txt': 'text/plain; charset=utf-8',
};

const SECURITY_HEADERS = {
  'X-Content-Type-Options': 'nosniff',
  'X-Frame-Options': 'DENY',
  'Referrer-Policy': 'same-origin',
  'Content-Security-Policy':
    "default-src 'self'; img-src 'self' data: https:; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; connect-src 'self'",
};

function sendJson(res, status, body) {
  res.writeHead(status, { 'Content-Type': MIME['.json'], 'Cache-Control': 'no-store', ...SECURITY_HEADERS });
  res.end(JSON.stringify(body));
}

function readJson(req) {
  return new Promise((resolve, reject) => {
    let size = 0;
    const chunks = [];
    req.on('data', (chunk) => {
      size += chunk.length;
      if (size > MAX_BODY_BYTES) {
        reject(Object.assign(new Error('Request body too large'), { status: 413 }));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on('end', () => {
      try {
        resolve(chunks.length ? JSON.parse(Buffer.concat(chunks).toString('utf8')) : {});
      } catch {
        reject(Object.assign(new Error('Invalid JSON'), { status: 400 }));
      }
    });
    req.on('error', reject);
  });
}

function clientIp(req) {
  if (config.trustProxy) {
    const forwarded = req.headers['x-forwarded-for'];
    if (forwarded) return String(forwarded).split(',')[0].trim();
  }
  return req.socket.remoteAddress || 'unknown';
}

const rateBuckets = new Map();
function rateLimited(ip) {
  const now = Date.now();
  const windowStart = now - 60_000;
  const hits = (rateBuckets.get(ip) || []).filter((t) => t > windowStart);
  if (hits.length >= config.rateLimitPerMinute) {
    rateBuckets.set(ip, hits);
    return true;
  }
  hits.push(now);
  rateBuckets.set(ip, hits);
  return false;
}
setInterval(() => {
  const windowStart = Date.now() - 60_000;
  for (const [ip, hits] of rateBuckets) {
    if (!hits.some((t) => t > windowStart)) rateBuckets.delete(ip);
  }
}, 60_000).unref();

function sanitizeCustomCharacter(input) {
  const pick = (k, max = 2000) => String(input?.[k] ?? '').slice(0, max);
  return {
    id: `custom-${pick('id', 60).replace(/[^a-z0-9-]/gi, '')}`,
    name: pick('name', 40).trim(),
    age: Number(input?.age),
    tagline: pick('tagline', 140),
    appearance: pick('appearance'),
    personality: pick('personality'),
    scenario: pick('scenario'),
    greeting: pick('greeting'),
    nsfw: Boolean(input?.nsfw),
    custom: true,
  };
}

function resolveCharacter(body) {
  if (body.character && typeof body.character === 'object') {
    const character = sanitizeCustomCharacter(body.character);
    const errors = validateCharacter(character);
    return errors.length ? { errors } : { character };
  }
  const character = BUILTIN_CHARACTERS.find((c) => c.id === body.characterId);
  return character ? { character } : { errors: ['Unknown character.'] };
}

async function handleChat(req, res) {
  if (rateLimited(clientIp(req))) {
    return sendJson(res, 429, { error: 'You are sending messages too fast. Take a breath and try again in a minute.' });
  }
  const body = await readJson(req);
  const { character, errors } = resolveCharacter(body);
  if (errors) return sendJson(res, 400, { error: errors.join(' ') });

  const history = Array.isArray(body.messages) ? body.messages : [];
  const mature = config.matureEnabled && body.ageVerified === true && character.nsfw === true;

  const lastUser = [...history].reverse().find((m) => m?.role === 'user');
  if (!lastUser || typeof lastUser.content !== 'string' || !lastUser.content.trim()) {
    return sendJson(res, 400, { error: 'Message is empty.' });
  }
  if (mature) {
    const check = checkMessage(lastUser.content);
    if (!check.ok) return sendJson(res, 422, { error: check.reason, blocked: true });
  }

  const messages = buildMessages(character, history, {
    userName: String(body.userName || '').slice(0, 40),
    nsfwAllowed: mature,
    maxHistory: config.maxHistory,
  });

  const controller = new AbortController();
  res.on('close', () => controller.abort());

  res.writeHead(200, {
    'Content-Type': 'application/x-ndjson; charset=utf-8',
    'Cache-Control': 'no-store',
    'X-Accel-Buffering': 'no',
    ...SECURITY_HEADERS,
  });

  let output = '';
  try {
    for await (const token of streamChat({ messages, signal: controller.signal })) {
      output += token;
      if (mature && mentionsMinor(output)) {
        res.write(JSON.stringify({ error: 'The reply was blocked by the safety filter.', blocked: true }) + '\n');
        controller.abort();
        return res.end();
      }
      res.write(JSON.stringify({ token }) + '\n');
    }
    res.write(JSON.stringify({ done: true }) + '\n');
  } catch (err) {
    if (!controller.signal.aborted) {
      console.error('[chat]', err.message);
      res.write(JSON.stringify({ error: friendlyModelError(err) }) + '\n');
    }
  }
  res.end();
}

function friendlyModelError(err) {
  const msg = String(err?.message || err);
  if (/ECONNREFUSED|fetch failed/i.test(msg)) {
    return config.provider === 'ollama'
      ? `Can't reach Ollama at ${config.ollamaUrl}. Is it running? (ollama serve)`
      : `Can't reach the model API at ${config.openaiBaseUrl}.`;
  }
  if (/not found|404/i.test(msg) && config.provider === 'ollama') {
    return `Model "${config.model}" isn't installed. Run: ollama pull ${config.model}`;
  }
  return 'The AI model returned an error. Check the server logs.';
}

async function handleHealth(res) {
  try {
    const models = await listModels();
    const modelAvailable =
      config.provider === 'openai' ||
      models.some((m) => m === config.model || m === `${config.model}:latest`);
    sendJson(res, 200, { ok: modelAvailable, provider: config.provider, model: config.model, modelAvailable, models });
  } catch (err) {
    sendJson(res, 200, { ok: false, provider: config.provider, model: config.model, error: friendlyModelError(err) });
  }
}

function serveStatic(req, res, pathname) {
  const requested = pathname === '/' ? '/index.html' : decodeURIComponent(pathname);
  const filePath = path.normalize(path.join(PUBLIC_DIR, requested));
  if (!filePath.startsWith(PUBLIC_DIR + path.sep)) return sendJson(res, 403, { error: 'Forbidden' });

  fs.stat(filePath, (err, stat) => {
    const target = !err && stat.isFile() ? filePath : path.join(PUBLIC_DIR, 'index.html');
    const ext = path.extname(target).toLowerCase();
    res.writeHead(200, {
      'Content-Type': MIME[ext] || 'application/octet-stream',
      'Cache-Control': ext === '.html' ? 'no-cache' : 'public, max-age=3600',
      ...SECURITY_HEADERS,
    });
    if (req.method === 'HEAD') return res.end();
    fs.createReadStream(target).pipe(res);
  });
}

export function createServer() {
  return http.createServer(async (req, res) => {
    const { pathname } = new URL(req.url, 'http://localhost');
    try {
      if (pathname === '/api/config' && req.method === 'GET') {
        return sendJson(res, 200, {
          siteName: config.siteName,
          provider: config.provider,
          model: config.model,
          matureEnabled: config.matureEnabled,
        });
      }
      if (pathname === '/api/health' && req.method === 'GET') return await handleHealth(res);
      if (pathname === '/api/characters' && req.method === 'GET') {
        return sendJson(res, 200, BUILTIN_CHARACTERS);
      }
      if (pathname === '/api/characters/validate' && req.method === 'POST') {
        const errors = validateCharacter(sanitizeCustomCharacter(await readJson(req)));
        return sendJson(res, errors.length ? 400 : 200, { ok: errors.length === 0, errors });
      }
      if (pathname === '/api/chat' && req.method === 'POST') return await handleChat(req, res);
      if (pathname.startsWith('/api/')) return sendJson(res, 404, { error: 'Not found' });
      if (req.method === 'GET' || req.method === 'HEAD') return serveStatic(req, res, pathname);
      sendJson(res, 405, { error: 'Method not allowed' });
    } catch (err) {
      console.error('[server]', err);
      if (!res.headersSent) sendJson(res, err.status || 500, { error: err.status ? err.message : 'Server error' });
      else res.end();
    }
  });
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.join(ROOT, 'server.js')) {
  createServer().listen(config.port, () => {
    console.log(`${config.siteName} running at http://localhost:${config.port}`);
    console.log(`Provider: ${config.provider} | Model: ${config.model}`);
  });
}
