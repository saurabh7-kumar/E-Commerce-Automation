// Node sidecar: bridges the user's personal WhatsApp (via whatsapp-web.js)
// to the Python orchestrator over a small local HTTP API on 127.0.0.1.
//
// Endpoints:
//   GET  /health            -> { ok, ready }
//   GET  /poll              -> { messages: [...] }      (drains pending inbound)
//   POST /send  { to, text} -> { ok }
//
// Inbound messages are also POSTed to the configured Python webhook
// (if PYTHON_HOOK_URL is set), but the bot defaults to long-polling /poll
// to keep things simple.

const express = require('express');
const qrcode = require('qrcode-terminal');
const { Client, LocalAuth } = require('whatsapp-web.js');

const HOST = process.env.BRIDGE_HOST || '127.0.0.1';
const PORT = parseInt(process.env.BRIDGE_PORT || '8765', 10);

const app = express();
app.use(express.json({ limit: '1mb' }));

const pending = [];           // FIFO of inbound messages awaiting Python pickup.
let reconnectAttempts = 0;
const MAX_RECONNECTS = 3;

function makeClient() {
  return new Client({
    authStrategy: new LocalAuth({ dataPath: './.wwebjs_auth' }),
    puppeteer: {
      headless: true,
      args: ['--no-sandbox', '--disable-setuid-sandbox'],
    },
  });
}

let client = makeClient();
let isReady = false;

function bindClientEvents(c) {
  c.on('qr', (qr) => {
    console.log('[bridge] Scan this QR with WhatsApp -> Linked Devices:');
    qrcode.generate(qr, { small: true });
  });

  c.on('ready', () => {
    isReady = true;
    reconnectAttempts = 0;
    console.log('[bridge] WhatsApp client ready.');
  });

  c.on('authenticated', () => {
    console.log('[bridge] authenticated.');
  });

  c.on('auth_failure', (msg) => {
    console.error('[bridge] auth failure:', msg);
  });

  c.on('disconnected', async (reason) => {
    isReady = false;
    console.error('[bridge] session disconnected:', reason);
    if (reconnectAttempts < MAX_RECONNECTS) {
      reconnectAttempts += 1;
      console.log(`[bridge] reconnect attempt ${reconnectAttempts}/${MAX_RECONNECTS}...`);
      try {
        await c.destroy();
      } catch (_) {}
      client = makeClient();
      bindClientEvents(client);
      client.initialize();
    } else {
      console.error('[bridge] max reconnect attempts reached. Exiting.');
      process.exit(1);
    }
  });

  c.on('message', async (msg) => {
    // Filter: text messages only (status broadcasts and media handled later by Python).
    if (msg.fromMe) return;
    const hasText = typeof msg.body === 'string' && msg.body.length > 0;
    pending.push({
      from: msg.from,
      body: hasText ? msg.body : '',
      isMedia: msg.hasMedia === true || !hasText,
      type: msg.type,
      timestamp: msg.timestamp,
      id: msg.id ? msg.id._serialized : null,
    });
  });
}

bindClientEvents(client);
client.initialize();

app.get('/health', (_req, res) => {
  res.json({ ok: true, ready: isReady });
});

app.get('/poll', (_req, res) => {
  const drained = pending.splice(0, pending.length);
  res.json({ messages: drained });
});

app.post('/send', async (req, res) => {
  const { to, text } = req.body || {};
  if (!to || !text) {
    return res.status(400).json({ ok: false, error: 'to/text required' });
  }
  if (!isReady) {
    return res.status(503).json({ ok: false, error: 'client not ready' });
  }
  try {
    await client.sendMessage(to, text);
    res.json({ ok: true });
  } catch (e) {
    console.error('[bridge] send failed:', e && e.message);
    res.status(500).json({ ok: false, error: String(e && e.message) });
  }
});

app.listen(PORT, HOST, () => {
  console.log(`[bridge] listening on http://${HOST}:${PORT}`);
});
