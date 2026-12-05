const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const page = fs.readFileSync(path.join(__dirname, 'phone.html'), 'utf8');
const script = page.split('<script>').pop().split('</script>')[0];

for (const type of ['audio/wav', 'application/json']) {
  test(type + ' retries the same busy turn and releases it on discard', async () => {
    const elements = new Map();
    function element(id) {
      if (!elements.has(id)) elements.set(id, {
        value: '', dataset: {}, addEventListener(event, fn) { this[event] = fn; }
      });
      return elements.get(id);
    }
    const calls = [];
    const context = vm.createContext({
      document: { getElementById: element }, window: { addEventListener() {} },
      location: { pathname: '/join/' + 'a'.repeat(32), hash: '', hostname: 'localhost' },
      URL, URLSearchParams, Blob, setInterval() {}, Audio: class { async play() {} }, crypto: require('node:crypto').webcrypto, performance,
      fetch: async (_, request) => { calls.push(request); return { status: 409 }; },
      body: type === 'audio/wav' ? new Blob(['sample']) : '{"text":"hello"}', type,
    });
    vm.runInContext(script, context);
    await vm.runInContext('submit(body, type, invite, performance.now())', context);
    assert.equal(element('retry-controls').hidden, false);
    await element('retry').click();
    assert.equal(calls.length, 2);
    assert.equal(calls[0].body, calls[1].body);
    assert.deepEqual(calls[0].headers, calls[1].headers);
    element('discard').click();
    await element('retry').click();
    assert.equal(calls.length, 2);
    assert.equal(element('retry-controls').hidden, true);
    assert.equal(element('talk').disabled, false);
  });
}
