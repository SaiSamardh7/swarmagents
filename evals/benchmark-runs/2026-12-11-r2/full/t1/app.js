/* Lumen: optional progressive enhancement. Nothing here is required by the page. */
(function () {
  'use strict';
  try {
    if (!document || !document.querySelectorAll) return;

    var reduce = false;
    try {
      reduce = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
    } catch (e) {}

    // Smooth in-page scrolling (skipped under reduced motion); moves focus to target for keyboard users.
    var links = document.querySelectorAll('a[href^="#"]');
    Array.prototype.forEach.call(links, function (a) {
      a.addEventListener('click', function (ev) {
        var id = (a.getAttribute('href') || '').slice(1);
        if (!id) return;
        var target = document.getElementById(id);
        if (!target) return;
        ev.preventDefault();
        if (target.scrollIntoView) {
          target.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' });
        }
        if (!target.hasAttribute('tabindex')) target.setAttribute('tabindex', '-1');
        try { target.focus({ preventScroll: true }); } catch (e) { target.focus(); }
        if (window.history && history.pushState) history.pushState(null, '', '#' + id);
      });
    });

    // FAQ: opening one <details> closes the others (native details stays the base behavior).
    var faq = document.getElementById('faq');
    if (faq) {
      var items = faq.querySelectorAll('details');
      Array.prototype.forEach.call(items, function (d) {
        d.addEventListener('toggle', function () {
          if (!d.open) return;
          Array.prototype.forEach.call(items, function (o) {
            if (o !== d && o.open) o.open = false;
          });
        });
      });
    }
  } catch (err) {
    /* fail silently */
  }
})();
