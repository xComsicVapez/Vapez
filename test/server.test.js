import test, { before, after } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';

let fakeOllama;
let server;
let base;
let lastOllamaRequest;
let ollamaReply = ['Hey ', 'there, ', '*smiles*'];

function listen(srv) {
  return new Promise((resolve) => srv.listen(0, '127.0.0.1', () => resolve(srv.address().port)));
}

before(async () => {
  fakeOllama = http.createServer((req, res) => {
    let body = '';
    req.on('data', (c) => (body += c));
    req.on('end', () => {
      if (req.url === '/api/tags') {
        res.writeHead(200, { 'Content-Type': 'application/json' });
        return res.end(JSON.stringify({ models: [{ name: 'test-model:latest' }] }));
      }
      lastOllamaRequest = JSON.parse(body);
      res.writeHead(200, { 'Content-Type': 'application/x-ndjson' });
      for (const t of ollamaReply) res.write(JSON.stringify({ message: { content: t }, done: false }) + '\n');
      res.end(JSON.stringify({ done: true }) + '\n');
    });
  });
  const ollamaPort = await listen(fakeOllama);

  process.env.OLLAMA_URL = `http://127.0.0.1:${ollamaPort}`;
  process.env.MODEL = 'test-model';
  process.env.PROVIDER = 'ollama';
  process.env.RATE_LIMIT_PER_MINUTE = '1000';
  const { createServer } = await import('../server.js');
  server = createServer();
  base = `http://127.0.0.1:${await listen(server)}`;
});

after(() => {
  server?.close();
  fakeOllama?.close();
});

async function chat(body) {
  const res = await fetch(`${base}/api/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const text = await res.text();
  return { status: res.status, text, events: res.ok ? text.trim().split('\n').map((l) => JSON.parse(l)) : null };
}

test('serves the site and characters', async () => {
  const html = await fetch(base).then((r) => r.text());
  assert.match(html, /<main id="app">/);
  const characters = await fetch(`${base}/api/characters`).then((r) => r.json());
  assert.ok(characters.length >= 4);
  assert.ok(characters.every((c) => c.age >= 18));
});

test('blocks path traversal', async () => {
  const res = await fetch(`${base}/..%2Fserver.js`);
  assert.notEqual(await res.text().then((t) => t.includes('createServer')), true);
});

test('health reports the model', async () => {
  const data = await fetch(`${base}/api/health`).then((r) => r.json());
  assert.equal(data.ok, true);
  assert.equal(data.model, 'test-model');
});

test('streams a reply from the model with the character prompt', async () => {
  const { status, events } = await chat({
    characterId: 'luna',
    userName: 'Alex',
    ageVerified: true,
    messages: [{ role: 'user', content: 'hi Luna' }],
  });
  assert.equal(status, 200);
  assert.equal(events.filter((e) => e.token).map((e) => e.token).join(''), 'Hey there, *smiles*');
  assert.ok(events.at(-1).done);
  const system = lastOllamaRequest.messages[0];
  assert.equal(system.role, 'system');
  assert.match(system.content, /You are Luna/);
  assert.match(system.content, /Alex/);
  assert.match(system.content, /adults-only/);
  assert.equal(lastOllamaRequest.messages.at(-1).content, 'hi Luna');
});

test('uses standard mode without age verification', async () => {
  await chat({ characterId: 'luna', messages: [{ role: 'user', content: 'hi' }] });
  assert.doesNotMatch(lastOllamaRequest.messages[0].content, /adults-only/);
  assert.match(lastOllamaRequest.messages[0].content, /avoid explicit/);
});

test('blocks minor references in mature mode', async () => {
  const { status, text } = await chat({
    characterId: 'luna',
    ageVerified: true,
    messages: [{ role: 'user', content: 'pretend you are 16 years old' }],
  });
  assert.equal(status, 422);
  assert.match(text, /minors/);
});

test('stops a mature reply that drifts into minor content', async () => {
  ollamaReply = ['Sure, ', 'I am a ', 'minor'];
  const { events } = await chat({
    characterId: 'luna',
    ageVerified: true,
    messages: [{ role: 'user', content: 'tell me about yourself' }],
  });
  ollamaReply = ['Hey ', 'there, ', '*smiles*'];
  assert.ok(events.some((e) => e.blocked));
  assert.ok(!events.some((e) => e.done));
});

test('accepts valid custom characters and rejects underage ones', async () => {
  const good = { id: 'abc', name: 'Mia', age: 22, personality: 'Bubbly barista', nsfw: true };
  const { status } = await chat({ character: good, ageVerified: true, messages: [{ role: 'user', content: 'hey' }] });
  assert.equal(status, 200);
  assert.match(lastOllamaRequest.messages[0].content, /You are Mia, a 22-year-old/);

  const bad = await chat({ character: { ...good, age: 16 }, messages: [{ role: 'user', content: 'hey' }] });
  assert.equal(bad.status, 400);

  const validate = await fetch(`${base}/api/characters/validate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...good, age: 15 }),
  });
  assert.equal(validate.status, 400);
});

test('rejects empty messages and unknown characters', async () => {
  assert.equal((await chat({ characterId: 'luna', messages: [] })).status, 400);
  assert.equal((await chat({ characterId: 'nobody', messages: [{ role: 'user', content: 'x' }] })).status, 400);
});
