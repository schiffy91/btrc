(function () {
  'use strict';
  var input = document.getElementById('search');
  var list = document.getElementById('results');
  var root = document.body.getAttribute('data-root') || '';
  var index = window.BTRCDOC_INDEX || [];
  function rank(entry, query) {
    var name = entry[0].toLowerCase();
    if (name === query) { return 0; }
    if (name.indexOf(query) === 0) { return 1; }
    if (name.indexOf(query) > 0) { return 2; }
    return 3;
  }
  function show() {
    var query = input.value.trim().toLowerCase();
    var words = query.split(/\s+/).filter(Boolean);
    list.textContent = '';
    if (!words.length) { list.hidden = true; return; }
    var hits = index.filter(function (entry) {
      var text = (entry[0] + ' ' + entry[3]).toLowerCase();
      return words.every(function (word) { return text.indexOf(word) >= 0; });
    });
    hits.sort(function (left, right) { return rank(left, query) - rank(right, query) || left[0].localeCompare(right[0]); });
    hits.slice(0, 40).forEach(function (entry) {
      var item = document.createElement('li');
      var link = document.createElement('a');
      var detail = document.createElement('small');
      link.href = root + entry[2];
      link.textContent = entry[0];
      detail.textContent = entry[1] + (entry[3] ? ' · ' + entry[3] : '');
      link.appendChild(detail);
      item.appendChild(link);
      list.appendChild(item);
    });
    if (!hits.length) {
      var none = document.createElement('li');
      none.textContent = 'Nothing matches.';
      none.style.padding = '0.45em 0.7em';
      list.appendChild(none);
    }
    list.hidden = false;
  }
  input.addEventListener('input', show);
  input.addEventListener('focus', show);
  document.addEventListener('keydown', function (event) {
    if (event.key === '/' && document.activeElement !== input) { event.preventDefault(); input.focus(); }
    if (event.key === 'Escape') { input.value = ''; list.hidden = true; input.blur(); }
  });
  document.addEventListener('click', function (event) {
    if (!event.target.closest('.search')) { list.hidden = true; }
  });
})();
