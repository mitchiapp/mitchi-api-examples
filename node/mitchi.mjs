import process from 'node:process';

const usage = 'Usage: node node/mitchi.mjs [channels | draft --approve-draft]';
const identifier = /^[A-Za-z0-9_-]{1,128}$/;
const code = (value) => typeof value === 'string' && identifier.test(value) ? value : 'unknown';
const output = (value) => console.log(JSON.stringify(value));

async function main(args, env) {
  const command = args.join(' ') || 'channels';
  if (command === '--help') {
    console.log(usage);
    return;
  }
  if (command !== 'channels' && command !== 'draft --approve-draft') throw new Error(usage);

  const key = env.MITCHI_REST_KEY || '';
  if (!key || !/^[A-Za-z0-9_-]+$/.test(key)) throw new Error('Set MITCHI_REST_KEY to a workspace REST key.');
  let origin = 'https://publisher.mitchi.app/v1';
  if (env.MITCHI_TEST_PORT) {
    const port = Number(env.MITCHI_TEST_PORT);
    if (key !== 'fixture-key' || !/^[0-9]{1,5}$/.test(env.MITCHI_TEST_PORT) || port < 1 || port > 65535) {
      throw new Error('The loopback test requires the synthetic fixture key and a valid port.');
    }
    origin = 'http://127.0.0.1:' + port + '/v1';
  }

  async function request(path, body, operationKey) {
    const headers = { Accept: 'application/json', Authorization: 'Bearer ' + key };
    if (operationKey) {
      headers['Idempotency-Key'] = operationKey;
      headers['Content-Type'] = 'application/json';
    }
    let response;
    try {
      response = await fetch(origin + path, {
        method: operationKey ? 'POST' : 'GET',
        body: operationKey ? JSON.stringify(body) : undefined,
        headers,
        redirect: 'error',
        signal: AbortSignal.timeout(15_000),
      });
    } catch {
      throw new Error('Mitchi request failed, timed out or redirected.');
    }
    const data = await response.json().catch(() => null);
    if (!response.ok) {
      throw new Error('Mitchi HTTP ' + response.status + ' (' + code(data?.code) +
        ', request ' + code(data?.requestId || response.headers.get('x-request-id')) + ').');
    }
    if (!data || typeof data !== 'object') throw new Error('Mitchi did not return a JSON object.');
    return data;
  }

  if (command === 'channels') {
    const cursors = new Set();
    let cursor = null;
    for (let page = 0; page < 50; page++) {
      const query = new URLSearchParams({ limit: '30' });
      if (cursor !== null) query.set('cursor', cursor);
      const { items, nextCursor } = await request('/channels?' + query);
      if (!Array.isArray(items)) throw new Error('Mitchi returned an invalid channels page.');
      for (const { id, name, provider, state } of items) output({ id, name, provider, state });
      if (nextCursor === null) return;
      if (typeof nextCursor !== 'string' || !nextCursor || cursors.has(nextCursor)) {
        throw new Error('Mitchi returned an invalid or repeated channel cursor.');
      }
      cursors.add(nextCursor);
      cursor = nextCursor;
    }
    throw new Error('Stopped after 50 channel pages.');
  }

  const { MITCHI_CHANNEL_ID: channelId = '', MITCHI_DRAFT_TEXT: text = '', MITCHI_OPERATION_ID: operationId = '' } = env;
  if (!identifier.test(channelId) || !text.trim() || !/^[A-Za-z0-9_-]{16,112}$/.test(operationId)) {
    throw new Error('Set MITCHI_CHANNEL_ID, MITCHI_DRAFT_TEXT and a stable MITCHI_OPERATION_ID (16–112 letters, digits, hyphens or underscores).');
  }
  const channel = await request('/channels/' + channelId);
  if (channel.id !== channelId || channel.state !== 'connected' || channel.provider !== 'bluesky') {
    throw new Error('Select a connected Bluesky channel in this workspace.');
  }
  const capabilities = await request('/channels/' + channelId + '/capabilities');
  if (!capabilities.features?.some(({ feature, available }) => feature === 'text' && available === true)) {
    throw new Error('This channel does not support text posts.');
  }

  const { id, revision, state } = await request('/posts', {
    title: 'API example draft',
    sharedContent: { segments: [{ text, media: [] }] },
    targets: [{ channelId, settings: { provider: 'bluesky' } }],
  }, operationId + '-create');
  if (typeof id !== 'string' || !identifier.test(id) || !Number.isSafeInteger(revision) || revision < 1 || state !== 'draft') {
    throw new Error('Mitchi returned an invalid draft receipt.');
  }
  output({ id, revision, state });

  const report = await request('/posts/' + id + '/validate', { expectedRevision: revision }, operationId + '-validate');
  if (report.postId !== id || report.revision !== revision || typeof report.valid !== 'boolean' || !Array.isArray(report.issues)) {
    throw new Error('Mitchi returned an invalid validation receipt.');
  }
  output({
    postId: id,
    revision,
    valid: report.valid,
    issues: report.issues.map(({ code, path, severity }) => ({ code, path, severity })),
  });
  if (!report.valid) process.exitCode = 1;
}

main(process.argv.slice(2), process.env).catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
