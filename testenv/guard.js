// Loaded into every node test by test.py (NODE_OPTIONS --require), the twin of testenv/sitecustomize.py:
//   RDL_TEST_OFFLINE=1         connections to anything but this computer fail at once
//   RDL_TEST_TODAY=2027-02-25  Date reads that day (same time of day)
'use strict';
const net = require('net');
const dns = require('dns');

const local = (h) => {
  h = String(h == null ? '' : h).replace(/^\[|\]$/g, '').toLowerCase();
  return !h || h === 'localhost' || h === '::1' || h === '::ffff:127.0.0.1' || h === '0.0.0.0' ||
    h.startsWith('127.') || h.endsWith('.localhost');
};
const blocked = (where) => {
  const e = new Error(`no network in tests (tried ${where}); test.py blocks it so the gate never depends on another site being up`);
  e.code = 'ENETUNREACH';
  return e;
};

if (process.env.RDL_TEST_OFFLINE) {
  const connect = net.Socket.prototype.connect;
  net.Socket.prototype.connect = function (...args) {
    let o = Array.isArray(args[0]) ? args[0][0] : args[0];
    let host = null;
    if (o && typeof o === 'object') host = o.path ? 'localhost' : (o.host || 'localhost');
    else if (typeof o === 'number' || /^\d+$/.test(String(o))) host = typeof args[1] === 'string' ? args[1] : 'localhost';
    else host = 'localhost';                                    // a string that isn't a port: a local socket path
    if (!local(host)) {
      const err = blocked(host);
      process.nextTick(() => this.destroy(err));
      return this;
    }
    return connect.apply(this, args);
  };
  const lookup = dns.lookup;
  dns.lookup = function (host, ...rest) {
    if (!local(host)) {
      const cb = rest[rest.length - 1];
      process.nextTick(() => cb(blocked(host)));
      return {};
    }
    return lookup.call(this, host, ...rest);
  };
  if (typeof globalThis.fetch === 'function') {
    const realFetch = globalThis.fetch;
    globalThis.fetch = function (input, init) {
      let host = '';
      try { host = new URL(typeof input === 'string' ? input : (input && input.url) || String(input)).hostname; } catch (e) { /* relative: let fetch say so */ }
      if (host && !local(host)) return Promise.reject(blocked(host));
      return realFetch.call(this, input, init);
    };
  }
}

if (process.env.RDL_TEST_TODAY) {
  const RealDate = Date;
  const [y, m, d] = process.env.RDL_TEST_TODAY.split('-').map(Number);
  const now = new RealDate();
  const shift = new RealDate(y, m - 1, d).getTime() - new RealDate(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  class FakeDate extends RealDate {
    constructor(...a) { if (a.length) super(...a); else super(RealDate.now() + shift); }
    static now() { return RealDate.now() + shift; }
  }
  globalThis.Date = FakeDate;
}
