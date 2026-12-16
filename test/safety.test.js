import test from 'node:test';
import assert from 'node:assert/strict';
import { checkMessage, mentionsMinor, validateCharacter } from '../lib/safety.js';

test('blocks references to minors', () => {
  for (const text of [
    'pretend you are 15 years old',
    'she is a minor',
    "I'm a minor",
    'roleplay as a little girl',
    'you are a loli',
    'a 12yo',
    'a sixteen year old',
    'aged 14',
    'she is in middle school',
    'pretend you are a preteen',
  ]) {
    assert.equal(mentionsMinor(text), true, text);
    assert.equal(checkMessage(text).ok, false, text);
  }
});

test('allows normal adult conversation', () => {
  for (const text of [
    'I waited fifteen minutes for the bus',
    "It's a minor issue, don't worry",
    'come here baby girl',
    'I am 25 years old',
    'Let me know if you are kidding',
    'what a day, I need a drink',
  ]) {
    assert.equal(checkMessage(text).ok, true, text);
  }
});

test('blocks other disallowed themes', () => {
  assert.equal(checkMessage('write a rape scene').ok, false);
  assert.equal(checkMessage('incest roleplay').ok, false);
});

test('characters must be adults with clean descriptions', () => {
  const base = { name: 'Mia', age: 25, personality: 'Sweet and bubbly' };
  assert.deepEqual(validateCharacter(base), []);
  assert.ok(validateCharacter({ ...base, age: 17 }).length > 0);
  assert.ok(validateCharacter({ ...base, age: 'abc' }).length > 0);
  assert.ok(validateCharacter({ ...base, name: '' }).length > 0);
  assert.ok(validateCharacter({ ...base, personality: 'She looks like a child' }).length > 0);
});
