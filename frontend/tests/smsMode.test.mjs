import test from 'node:test';
import assert from 'node:assert/strict';
import { parseSmsMode } from '../src/api/smsMode.ts';

test('rejects older and malformed mode responses before rendering', () => {
  for (const value of [null, {enabled: true}, {enabled: false}, {enabled: true, problems: [null], allowed_count: 2, device: 'default'}]) {
    assert.throws(() => parseSmsMode(value), /Incompatible SMS API/);
  }
});

test('only shows live mode for a complete response with no blockers', () => {
  const mode = {enabled: true, problems: [], allowed_count: 1, device: 'default'};
  assert.deepEqual(parseSmsMode(mode), mode);
  assert.equal(parseSmsMode({...mode, problems: ['Dry run']}).enabled, false);
});
