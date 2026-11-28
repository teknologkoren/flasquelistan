// Unit tests for confirmDialog.js. Run with:
//   node --test 'tests/js/*.test.js'
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { DEFAULT_MESSAGE, handleConfirmClick } = require(
  '../../flasquelistan/static/js/confirmDialog.js'
);

function makeEvent(target) {
  let prevented = false;
  return {
    currentTarget: target,
    preventDefault() {
      prevented = true;
    },
    get defaultPrevented() {
      return prevented;
    },
  };
}

test('uses data-confirm when present and falls back to default message', () => {
  const seen = [];
  const accept = (msg) => {
    seen.push(msg);
    return true;
  };

  const e1 = makeEvent({
    type: 'submit',
    dataset: { confirm: 'Are you sure you want to submit an admin transaction?' },
    form: { noValidate: false, reportValidity: () => true },
  });
  handleConfirmClick(e1, accept);
  assert.equal(e1.defaultPrevented, false);

  const e2 = makeEvent({
    type: 'submit',
    dataset: {},
    form: { noValidate: false, reportValidity: () => true },
  });
  handleConfirmClick(e2, accept);
  assert.equal(e2.defaultPrevented, false);

  assert.deepEqual(seen, [
    'Are you sure you want to submit an admin transaction?',
    DEFAULT_MESSAGE,
  ]);
});

test('prevents default when user cancels confirmation', () => {
  const e = makeEvent({
    type: 'submit',
    dataset: { confirm: 'Confirm?' },
    form: { noValidate: false, reportValidity: () => true },
  });
  handleConfirmClick(e, () => false);
  assert.equal(e.defaultPrevented, true);
});

test('skips confirmation when form constraint validation fails', () => {
  let asked = false;
  let reported = false;
  const e = makeEvent({
    type: 'submit',
    formNoValidate: false,
    dataset: { confirm: 'Confirm?' },
    form: {
      noValidate: false,
      reportValidity() {
        reported = true;
        return false;
      },
    },
  });

  handleConfirmClick(e, () => {
    asked = true;
    return true;
  });

  assert.equal(reported, true);
  assert.equal(asked, false);
  assert.equal(e.defaultPrevented, true);
});

test('prompts without validation when formNoValidate, form.noValidate, or no form is set', () => {
  for (const target of [
    {
      type: 'submit',
      formNoValidate: true,
      dataset: { confirm: 'Bypass via button' },
      form: { noValidate: false, reportValidity: () => { throw new Error('should not validate'); } },
    },
    {
      type: 'submit',
      formNoValidate: false,
      dataset: { confirm: 'Bypass via form' },
      form: { noValidate: true, reportValidity: () => { throw new Error('should not validate'); } },
    },
    {
      type: 'button',
      dataset: { confirm: 'Non-submit button' },
      form: null,
    },
  ]) {
    let asked = null;
    const e = makeEvent(target);
    handleConfirmClick(e, (msg) => {
      asked = msg;
      return true;
    });
    assert.equal(asked, target.dataset.confirm);
    assert.equal(e.defaultPrevented, false);
  }
});
