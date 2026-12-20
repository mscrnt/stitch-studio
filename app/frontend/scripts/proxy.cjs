// Between the browser and the container in the offline and progress suites: it stops the connection, loses an answer
// after the server has acted on it, changes the server's clock as the browser sees it, or offers another app version.
const { execFileSync } = require('node:child_process');
const http = require('node:http');

/** `target` can be changed while it runs: then another installation answers at the same address. */
function startProxy(target) {
  const proxy = { target, up: true, rules: [], log: [], worker: null, ahead: 0 };
  const server = http.createServer((request, response) => {
    if (!proxy.up) { request.socket.destroy(); return; }
    const entry = { method: request.method, url: request.url, user: request.headers['x-stitch-user'] ?? null, library: request.headers['x-stitch-library'] ?? null, status: 0, lost: false, body: '' };
    proxy.log.push(entry);
    const rule = proxy.rules.find(item => item.times > 0 && item.match(entry));
    if (rule) rule.times -= 1;
    const chunks = [];
    request.on('data', chunk => chunks.push(chunk));
    request.on('end', async () => {
      entry.body = Buffer.concat(chunks).toString('utf8');
      if (rule?.before) await rule.before;   // the server has not heard of it yet
      if (rule?.status) { entry.status = rule.status; response.writeHead(rule.status).end(); return; }
      const { hostname, port } = new URL(proxy.target);
      const sent = rule?.edit ? Buffer.from(rule.edit(entry.body)) : Buffer.concat(chunks);
      const upstream = http.request({ hostname, port, path: request.url, method: request.method, headers: { ...request.headers, host: `${hostname}:${port}`, ...(rule?.edit ? { 'content-length': sent.length } : {}) } }, answer => {
        const parts = [];
        answer.on('data', chunk => parts.push(chunk));
        answer.on('end', async () => {
          entry.status = answer.statusCode;
          // The server has finished its work. From here on only the answer can get lost.
          if (rule?.hold) await rule.hold;
          if (rule?.lose || !proxy.up) {
            if (rule?.loseAfterHeaders) {
              response.writeHead(answer.statusCode, answer.headers);
              response.flushHeaders();
              await rule.loseAfterHeaders;
            }
            entry.lost = true; request.socket.destroy(); return;
          }
          let body = Buffer.concat(parts);
          if (rule?.damage) body[body.length >> 1] ^= 0xff;
          const headers = { ...answer.headers };
          if (proxy.ahead) headers.date = new Date(Date.now() + proxy.ahead).toUTCString();
          if (request.url === '/sw.js' && proxy.worker) { body = Buffer.from(proxy.worker(body.toString('utf8'))); headers['content-length'] = String(body.length); }
          response.writeHead(answer.statusCode, headers);
          if (rule?.content) { response.flushHeaders(); entry.begun = true; await rule.content; }   // the first lines are there, the rest takes its time
          response.end(body);
        });
      });
      upstream.on('error', () => request.socket.destroy());
      upstream.end(sent);
    });
  });
  const lose = (match, times = 1) => { const rule = { match, times, lose: true }; proxy.rules.push(rule); return rule; };
  return Object.assign(proxy, { server, lose });
}

/** One statement in the database of a container. Returns its rows. */
function database(container, statement, ...values) {
  const script = 'import json,sqlite3,sys\nc=sqlite3.connect("/data/recipes.db",timeout=15)\n'
    + 'r=c.execute(sys.argv[1],json.loads(sys.argv[2])).fetchall()\nc.commit()\nprint(json.dumps(r))';
  return JSON.parse(execFileSync('docker', ['exec', container, 'python', '-c', script, statement, JSON.stringify(values)], { encoding: 'utf8' }));
}

module.exports = { startProxy, database };
