/* BM25 search in the browser, same ranking as `kb.py search` (ADR-0010, ADR-0013).
   The index (window.KB_INDEX, from search-index.js) holds per-doc weighted term
   frequencies already stemmed by SQLite FTS5 (unicode61 + Porter). Here we only
   tokenize and stem the query the same way and score like FTS5's bm25():
   idf = ln((N - n + 0.5) / (n + 0.5)) (min 1e-6), k1 = 1.2, b = 0.75,
   tf = 5*title + 3*description + 1*body, dl = tokens in all columns. */
(function (root) {
  "use strict";

  // ---- Porter stemmer (the classic algorithm, as in SQLite's porter tokenizer)
  var step2 = {ational: "ate", tional: "tion", enci: "ence", anci: "ance", izer: "ize",
    bli: "ble", alli: "al", entli: "ent", eli: "e", ousli: "ous", ization: "ize",
    ation: "ate", ator: "ate", alism: "al", iveness: "ive", fulness: "ful",
    ousness: "ous", aliti: "al", iviti: "ive", biliti: "ble", logi: "log"};
  var step3 = {icate: "ic", ative: "", alize: "al", iciti: "ic", ical: "ic", ful: "", ness: ""};
  var c = "[^aeiou]", v = "[aeiouy]", C = c + "[^aeiouy]*", V = v + "[aeiou]*";
  var mgr0 = new RegExp("^(" + C + ")?" + V + C);
  var meq1 = new RegExp("^(" + C + ")?" + V + C + "(" + V + ")?$");
  var mgr1 = new RegExp("^(" + C + ")?" + V + C + V + C);
  var sv = new RegExp("^(" + C + ")?" + v);
  var cvc = new RegExp("^" + C + v + "[^aeiouwxy]$");

  function stem(w) {
    if (w.length < 3 || !/^[a-z]+$/.test(w)) return w;
    var fp, s, y = w[0] === "y";
    if (y) w = "Y" + w.slice(1);
    if (/^(.+?)(ss|i)es$/.test(w)) w = w.replace(/^(.+?)(ss|i)es$/, "$1$2");
    else if (/^(.+?)([^s])s$/.test(w)) w = w.replace(/^(.+?)([^s])s$/, "$1$2");
    if ((fp = /^(.+?)eed$/.exec(w))) {
      if (mgr0.test(fp[1])) w = w.slice(0, -1);
    } else if ((fp = /^(.+?)(ed|ing)$/.exec(w)) && sv.test(fp[1])) {
      w = fp[1];
      if (/(at|bl|iz)$/.test(w)) w += "e";
      else if (/([^aeiouylsz])\1$/.test(w)) w = w.slice(0, -1);
      else if (cvc.test(w)) w += "e";
    }
    if ((fp = /^(.+?)y$/.exec(w)) && sv.test(fp[1])) w = fp[1] + "i";
    if ((fp = /^(.+?)(ational|tional|enci|anci|izer|bli|alli|entli|eli|ousli|ization|ation|ator|alism|iveness|fulness|ousness|aliti|iviti|biliti|logi)$/.exec(w))
        && mgr0.test(fp[1])) w = fp[1] + step2[fp[2]];
    if ((fp = /^(.+?)(icate|ative|alize|iciti|ical|ful|ness)$/.exec(w)) && mgr0.test(fp[1]))
      w = fp[1] + step3[fp[2]];
    if ((fp = /^(.+?)(al|ance|ence|er|ic|able|ible|ant|ement|ment|ent|ou|ism|ate|iti|ous|ive|ize)$/.exec(w))) {
      if (mgr1.test(fp[1])) w = fp[1];
    } else if ((fp = /^(.+?)(s|t)(ion)$/.exec(w))) {
      s = fp[1] + fp[2];
      if (mgr1.test(s)) w = s;
    }
    if ((fp = /^(.+?)e$/.exec(w))) {
      s = fp[1];
      if (mgr1.test(s) || (meq1.test(s) && !cvc.test(s))) w = s;
    }
    if (/ll$/.test(w) && mgr1.test(w)) w = w.slice(0, -1);
    if (y) w = "y" + w.slice(1);
    return w;
  }

  // ---- tokenizing like kb.query_terms + FTS5 unicode61 (lowercase, no diacritics)
  function fold(s) { return s.toLowerCase().normalize("NFKD").replace(/\p{M}/gu, ""); }
  var stop = null;
  function terms(query) {
    stop = stop || new Set((root.KB_INDEX || {}).stop || []);
    var seen = [];
    (query.toLowerCase().match(/[\p{L}\p{N}_]+/gu) || []).forEach(function (t) {
      t = t.replace(/^_+|_+$/g, "");
      if ((t.length > 1 || /^\d+$/.test(t)) && !stop.has(t) && seen.indexOf(t) < 0) seen.push(t);
    });
    return seen;
  }
  function stems(term) {
    return (fold(term).match(/[\p{L}\p{N}]+/gu) || []).map(stem);
  }

  // ---- scoring
  function search(query, opts) {
    var ix = root.KB_INDEX;
    opts = opts || {};
    var limit = opts.limit || 10, rawLimit = opts.rawLimit == null ? 5 : opts.rawLimit;
    var qs = terms(query);
    if (!ix || !qs.length) return {terms: qs, concepts: [], raw: []};
    var k1 = 1.2, b = 0.75, score = {}, matched = {};
    qs.forEach(function (q) {
      var ss = stems(q);
      if (!ss.length) return;
      // a multi-token term is a phrase in FTS5; approximate it by its first token
      var post = ix.post[ss[0]];
      if (!post) return;
      var n = post.length / 2;
      var idf = Math.log((ix.n - n + 0.5) / (n + 0.5));
      if (idf <= 0) idf = 1e-6;
      for (var i = 0; i < post.length; i += 2) {
        var d = post[i], tf = post[i + 1];
        var s = idf * (tf * (k1 + 1)) / (tf + k1 * (1 - b + b * ix.dl[d] / ix.avgdl));
        score[d] = (score[d] || 0) + s;
        (matched[d] = matched[d] || []).push(q);
      }
    });
    var ranked = Object.keys(score).map(Number).sort(function (a, b2) {
      return score[b2] - score[a] || a - b2;
    });
    var out = {terms: qs, concepts: [], raw: []}, seen = {};
    for (var j = 0; j < ranked.length; j++) {
      var d = ranked[j], doc = ix.docs[d], key = doc.k + doc.id;
      var list = doc.k === "c" ? out.concepts : out.raw;
      if (seen[key] || list.length >= (doc.k === "c" ? limit : rawLimit)) continue;
      seen[key] = 1;
      list.push({doc: doc, score: Math.round(score[d] * 1000) / 1000, matched: matched[d],
                 snippet: snippet(doc.x || "", matched[d])});
      if (out.concepts.length >= limit && out.raw.length >= rawLimit) break;
    }
    return out;
  }

  // ---- snippet: the ~30-word window with most matched stems, matches in <mark>
  function esc(s) {
    return s.replace(/[&<>"]/g, function (ch) {
      return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[ch];
    });
  }
  function snippet(text, qterms) {
    var want = new Set();
    (qterms || []).forEach(function (q) { stems(q).forEach(function (s) { want.add(s); }); });
    var words = text.split(/\s+/), hit = words.map(function (w) {
      var t = (fold(w).match(/[\p{L}\p{N}]+/gu) || []);
      return t.some(function (x) { return want.has(stem(x)); });
    });
    var W = 30, best = 0, bestAt = 0, cur = 0;
    for (var i = 0; i < words.length; i++) {
      cur += hit[i] ? 1 : 0;
      if (i >= W) cur -= hit[i - W] ? 1 : 0;
      if (cur > best) { best = cur; bestAt = Math.max(0, i - W + 1); }
    }
    var parts = [];
    for (var k = bestAt; k < Math.min(words.length, bestAt + W); k++) {
      parts.push(hit[k] ? "<mark>" + esc(words[k]) + "</mark>" : esc(words[k]));
    }
    return (bestAt > 0 ? "… " : "") + parts.join(" ") + (bestAt + W < words.length ? " …" : "");
  }

  root.KBSearch = {search: search, stem: stem, terms: terms, snippet: snippet, esc: esc};
})(typeof window !== "undefined" ? window : globalThis);
