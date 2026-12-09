const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const script = fs.readFileSync(
  path.join(__dirname, '..', 'static', 'js', 'account_deactivation.js'),
  'utf8',
);

function makeElement(extra = {}) {
  return {
    handlers: {},
    disabled: false,
    textContent: '',
    hidden: false,
    value: '',
    addEventListener(name, callback) { this.handlers[name] = callback; },
    async fire(name, event = {}) { return this.handlers[name]?.(event); },
    focus() { this.focused = true; },
    ...extra,
  };
}

function setup(fetchImpl = async () => ({ ok: true, json: async () => ({}) })) {
  const elements = {
    'deactivation-dialog': makeElement({
      dataset: { endpoint: '/api/auth/profile/', loginUrl: '/accounts/login/' },
      showModal() { this.open = true; },
      close() { this.open = false; },
    }),
    'open-deactivation-dialog': makeElement(),
    'cancel-deactivation': makeElement(),
    'deactivation-form': makeElement({ querySelector: () => ({ value: 'csrf-token' }) }),
    'deactivation-password': makeElement(),
    'confirm-deactivation': makeElement(),
    'deactivation-error': makeElement(),
  };
  const redirects = [];
  const context = {
    document: { getElementById: (id) => elements[id] },
    window: { location: { assign: (url) => redirects.push(url) } },
    fetch: fetchImpl,
  };
  vm.runInNewContext(script, context);
  return { elements, redirects };
}

test('confirmation dialog opens and can be canceled', async () => {
  const { elements } = setup();
  await elements['open-deactivation-dialog'].fire('click');
  assert.equal(elements['deactivation-dialog'].open, true);
  await elements['cancel-deactivation'].fire('click');
  assert.equal(elements['deactivation-dialog'].open, false);
});

test('wrong password displays backend validation message', async () => {
  const { elements } = setup(async () => ({
    ok: false,
    json: async () => ({ password: ['Password saat ini salah.'] }),
  }));
  elements['deactivation-password'].value = 'wrong';
  await elements['deactivation-form'].fire('submit', { preventDefault() {} });
  assert.equal(elements['deactivation-error'].textContent, 'Password saat ini salah.');
});

test('successful request sends session and CSRF details once then redirects', async () => {
  let resolveFetch;
  let requestCount = 0;
  let requestUrl;
  let requestOptions;
  const { elements, redirects } = setup((url, options) => {
    requestCount += 1;
    requestUrl = url;
    requestOptions = options;
    return new Promise((resolve) => { resolveFetch = resolve; });
  });
  elements['deactivation-password'].value = 'correct';

  const firstRequest = elements['deactivation-form'].fire('submit', { preventDefault() {} });
  await Promise.resolve();
  const duplicateRequest = elements['deactivation-form'].fire('submit', { preventDefault() {} });

  assert.equal(requestCount, 1);
  assert.equal(elements['confirm-deactivation'].disabled, true);
  resolveFetch({ ok: true, json: async () => ({ detail: 'Akun berhasil dinonaktifkan.' }) });
  await Promise.all([firstRequest, duplicateRequest]);
  assert.equal(requestUrl, '/api/auth/profile/');
  assert.equal(requestOptions.method, 'DELETE');
  assert.equal(requestOptions.credentials, 'same-origin');
  assert.equal(requestOptions.headers['X-CSRFToken'], 'csrf-token');
  assert.deepEqual(JSON.parse(requestOptions.body), { password: 'correct' });
  assert.deepEqual(redirects, ['/accounts/login/']);
});
