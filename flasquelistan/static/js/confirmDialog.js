'use strict';

(function () {
  var DEFAULT_MESSAGE = 'Är du säker?';

  function handleConfirmClick(e, confirmFn) {
    var el = e.currentTarget;
    var form = el && el.form;

    // Let native browser constraint validation run before prompting, so invalid
    // inputs show validation feedback instead of asking for confirmation first.
    if (
      form &&
      el.type === 'submit' &&
      !el.formNoValidate &&
      !form.noValidate &&
      typeof form.reportValidity === 'function' &&
      !form.reportValidity()
    ) {
      e.preventDefault();
      return;
    }

    var message = (el && el.dataset && el.dataset.confirm) || DEFAULT_MESSAGE;
    var ask = confirmFn || window.confirm;
    if (!ask(message)) e.preventDefault();
  }

  function addConfirmListener() {
    var confirms = document.getElementsByClassName('confirm');
    for (var i = 0; i < confirms.length; i++) {
      confirms[i].addEventListener('click', function (e) {
        handleConfirmClick(e);
      }, false);
    }
  }

  if (typeof module === 'object' && module.exports) {
    module.exports = {
      DEFAULT_MESSAGE: DEFAULT_MESSAGE,
      handleConfirmClick: handleConfirmClick,
    };
  } else if (typeof document !== 'undefined') {
    addConfirmListener();
  }
})();
