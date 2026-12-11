/* site: search box (BM25 index loaded on first use), keyboard nav, outline highlight. */
(function () {
  "use strict";
  var root = document.body.dataset.root || ".";
  var q = document.getElementById("q"), box = document.getElementById("results");
  var loading = null, sel = -1;

  function loadIndex() {
    if (window.KB_INDEX) return Promise.resolve();
    if (loading) return loading;
    loading = new Promise(function (ok) {
      var s = document.createElement("script");
      s.src = root + "/assets/search-index.js";
      s.onload = ok;
      document.head.appendChild(s);
    });
    return loading;
  }
  function href(doc) {
    return doc.k === "c" ? root + "/" + doc.id + ".html" : root + "/" + doc.h;
  }
  function render() {
    var text = q.value.trim();
    if (!text) { box.hidden = true; return; }
    loadIndex().then(function () {
      var r = KBSearch.search(text, {limit: 10, rawLimit: 5}), E = KBSearch.esc, h = "";
      if (r.concepts.length) {
        h += '<div class=grp>Concepts</div>' + r.concepts.map(function (x) {
          return '<a href="' + href(x.doc) + '"><span class="dot t-' + x.doc.y + '"></span> <span class=rt>'
            + E(x.doc.t) + '</span><span class=rs>' + E(x.doc.d) + '</span></a>';
        }).join("");
      }
      if (r.raw.length) {
        h += '<div class=grp>In the raw sources</div>' + r.raw.map(function (x) {
          return '<a href="' + href(x.doc) + '"><span class=rt>' + E(x.doc.t) + '</span>'
            + (x.doc.d ? ' <span class=rs>§ ' + E(x.doc.d) + '</span>' : '')
            + '<span class=rs>' + x.snippet + '</span></a>';
        }).join("");
      }
      box.innerHTML = h || '<div class=empty>No matches for “' + E(text) + '”.</div>';
      box.hidden = false;
      sel = -1;
    });
  }
  function move(d) {
    var items = box.querySelectorAll("a");
    if (!items.length) return;
    if (items[sel]) items[sel].classList.remove("sel");
    sel = (sel + d + items.length) % items.length;
    items[sel].classList.add("sel");
    items[sel].scrollIntoView({block: "nearest"});
  }
  var t;
  q.addEventListener("focus", loadIndex);
  q.addEventListener("input", function () { clearTimeout(t); t = setTimeout(render, 80); });
  q.addEventListener("keydown", function (e) {
    if (e.key === "ArrowDown") { e.preventDefault(); move(1); }
    else if (e.key === "ArrowUp") { e.preventDefault(); move(-1); }
    else if (e.key === "Enter") {
      var a = box.querySelectorAll("a")[sel < 0 ? 0 : sel];
      if (a) location.href = a.href;
    } else if (e.key === "Escape") { box.hidden = true; q.blur(); }
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "/" && document.activeElement !== q) { e.preventDefault(); q.focus(); q.select(); }
  });
  document.addEventListener("click", function (e) {
    if (!e.target.closest(".search")) box.hidden = true;
  });

  // highlight the outline entry of the section in view
  var toc = document.querySelectorAll(".toc a");
  if (toc.length && "IntersectionObserver" in window) {
    var map = {};
    toc.forEach(function (a) { map[a.getAttribute("href").slice(1)] = a; });
    var io = new IntersectionObserver(function (es) {
      es.forEach(function (en) {
        if (en.isIntersecting && map[en.target.id]) {
          toc.forEach(function (a) { a.classList.remove("on"); });
          map[en.target.id].classList.add("on");
        }
      });
    }, {rootMargin: "-10% 0px -70% 0px"});
    Object.keys(map).forEach(function (id) {
      var el = document.getElementById(id);
      if (el) io.observe(el);
    });
  }
  // keep the current page visible in the sidebar
  var cur = document.querySelector(".side [aria-current]");
  if (cur) { var side = document.querySelector(".side"); side.scrollTop = cur.offsetTop - side.clientHeight / 2; }
})();
