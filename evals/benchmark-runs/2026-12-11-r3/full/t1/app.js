// Optional progressive enhancement: fills in the current year. Page works without it.
(function () {
  try {
    var year = String(new Date().getFullYear());
    var spans = document.querySelectorAll('.site-footer__text .js-year');
    for (var i = 0; i < spans.length; i++) {
      if (spans[i]) spans[i].textContent = year;
    }
  } catch (e) {
    /* fail silently */
  }
})();
