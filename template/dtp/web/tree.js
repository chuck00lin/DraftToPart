// The design tree panel. A node is one design change on its parent; branches grow from any node.
// Drawn as a vertical history like a git graph: root at the top, the longest line runs straight down,
// shorter branches take a side lane only while they last. Text never indents. Tags are names on nodes.
(function () {
  'use strict';
  const RH = 30, LW = 14;
  const STATUS = { adopted: 'adopted', draft: 'draft', superseded: 'superseded', rejected: 'rejected' };
  const DOT = { adopted: 'var(--ok)', draft: 'var(--draft)', superseded: 'var(--ink-2)', rejected: 'var(--bad)' };

  function el(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (key === 'class') node.className = value;
      else if (key === 'style') node.style.cssText = value;
      else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
      else if (value !== undefined && value !== null && value !== false) node.setAttribute(key, value === true ? '' : value);
    }
    for (const child of children.flat()) if (child !== null && child !== undefined && child !== false) node.append(child instanceof Node ? child : String(child));
    return node;
  }
  const show = (v) => (v === null || v === undefined ? '—' : typeof v === 'number' ? String(Number(v.toFixed(4))) : Array.isArray(v) ? v.join(', ') : String(v));
  const summary = (node) => {
    if (!node.changes.length) return node.parent ? 'no change' : 'model.py defaults';
    const first = node.changes.slice(0, 2).map((c) => `${c.name} ${show(c.after)}`).join(', ');
    return node.changes.length > 2 ? `${first} +${node.changes.length - 2}` : first;
  };

  function DesignTree(host, handlers) {
    let data = null, current = null, draftOn = undefined, tip = null;

    function ancestry(nid) {
      const chain = [];
      while (nid && data.nodes[nid] && !chain.includes(nid)) { chain.unshift(nid); nid = data.nodes[nid].parent; }
      return chain;
    }

    function layout() {
      const size = {};
      const count = (nid) => (size[nid] = 1 + data.nodes[nid].children.reduce((s, k) => s + count(k), 0));
      data.roots.forEach(count);
      const order = Object.keys(data.nodes);
      const kids = (nid) => [...(draftOn === nid ? ['__draft'] : []),
        ...[...data.nodes[nid].children].sort((p, q) => (size[p] - size[q]) || (order.indexOf(p) - order.indexOf(q)))];
      const rows = [];
      const walk = (nid) => { rows.push(nid); if (nid !== '__draft') kids(nid).forEach(walk); };
      if (draftOn === null) rows.push('__draft');
      data.roots.forEach(walk);
      const lane = {}, free = []; let lanes = 0;
      const alloc = () => { let l = 0; while (free[l]) l++; free[l] = true; lanes = Math.max(lanes, l + 1); return l; };
      const assign = (nid, l) => {
        lane[nid] = l;
        if (nid === '__draft') return;
        const children = kids(nid);
        children.forEach((k, i) => { if (i === children.length - 1) assign(k, l); else { const nl = alloc(); assign(k, nl); free[nl] = false; } });
      };
      if (draftOn === null) { lane.__draft = 0; lanes = 1; }
      data.roots.forEach((root) => { const l = alloc(); assign(root, l); free[l] = false; });
      return { rows, lane, lanes: Math.max(lanes, 1) };
    }

    function render() {
      hideTip();
      if (!data) return;
      const ids = Object.keys(data.nodes);
      const onLine = new Set(current ? ancestry(current) : draftOn ? ancestry(draftOn) : []);
      const head = el('div', { class: 'tree-head' },
        el('div', { class: 'tree-title' }, el('h2', {}, 'Design tree'),
          ids.length ? el('span', { class: 'tree-counts' }, `${ids.length} node${ids.length > 1 ? 's' : ''} · ${Object.keys(data.tags).length} tag${Object.keys(data.tags).length === 1 ? '' : 's'}`) : null),
        el('p', { class: 'hint' }, 'Each node is one design change. Click one to see it in 3D; hover for what changed and why.'));
      if (!ids.length && draftOn === undefined) {
        host.replaceChildren(head, el('div', { class: 'tree-empty' },
          el('p', {}, 'No nodes yet. The tree grows as you work with your agent: each change you agree on becomes a node, and you can go back to any node and branch from there.'),
          el('p', {}, 'Start by telling your agent what you want to make, for example:'),
          el('blockquote', {}, 'Design a desk stand for my phone. It is 78 mm wide and 9.5 mm thick with its case. Leave a gap for the charging cable.')));
        return;
      }
      const { rows, lane, lanes } = layout();
      const GW = lanes * LW + 10, x = (l) => 5 + l * LW + LW / 2, y = (i) => i * RH + RH / 2;
      const index = Object.fromEntries(rows.map((nid, i) => [nid, i]));
      const parentOf = (nid) => (nid === '__draft' ? draftOn : data.nodes[nid].parent);
      const NS = 'http://www.w3.org/2000/svg';
      const svg = document.createElementNS(NS, 'svg');
      svg.setAttribute('width', GW); svg.setAttribute('height', rows.length * RH); svg.setAttribute('class', 'tree-graph');
      const add = (tag, attrs) => { const n = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); svg.append(n); return n; };
      for (const nid of rows) {
        const p = parentOf(nid);
        if (!p || !(p in index)) continue;
        const i = index[nid], pi = index[p];
        const cls = (onLine.has(nid) || (nid === '__draft')) && onLine.has(p) ? 'edge on' : 'edge';
        if (lane[nid] === lane[p]) add('line', { x1: x(lane[p]), y1: y(pi), x2: x(lane[p]), y2: y(i), class: cls });
        else {
          const x1 = x(lane[p]), x2 = x(lane[nid]), y0 = y(i) - RH, ym = y(i) - RH / 2;
          add('path', { d: `M${x1} ${y(pi)} L${x1} ${y0} C${x1} ${ym} ${x2} ${ym} ${x2} ${y(i)}`, fill: 'none', class: cls });
        }
      }
      rows.forEach((nid, i) => {
        if (nid === '__draft') { add('circle', { cx: x(lane[nid]), cy: y(i), r: 5, class: 'dot-draft' }); return; }
        const n = data.nodes[nid];
        add('circle', { cx: x(lane[nid]), cy: y(i), r: nid === current ? 6.5 : 4.5,
          fill: onLine.has(nid) ? 'var(--line)' : DOT[n.status] || 'var(--ink-2)', class: nid === current ? 'dot current' : 'dot' });
      });
      const list = el('div', { class: 'tree-list', role: 'list', style: `height:${rows.length * RH}px` });
      list.append(svg);
      rows.forEach((nid) => {
        if (nid === '__draft') {
          list.append(el('div', { class: 'nrow pending current', style: `padding-left:${GW}px`, role: 'listitem',
            onmouseenter: (e) => showTip(nid, e.currentTarget), onmouseleave: hideTip },
            el('span', { class: 'nl' }, 'Unsaved change'), el('span', { class: 'nchange' }, 'draft')));
          return;
        }
        const n = data.nodes[nid];
        const row = el('div', { class: `nrow st-${n.status}${onLine.has(nid) ? ' online' : ''}${nid === current ? ' current' : ''}`, role: 'listitem', tabindex: 0,
          'data-node': nid, style: `padding-left:${GW}px`,
          onclick: () => handlers.onNode(nid), onkeydown: (e) => { if (e.key === 'Enter') handlers.onNode(nid); },
          onmouseenter: (e) => showTip(nid, e.currentTarget), onmouseleave: hideTip, onfocus: (e) => showTip(nid, e.currentTarget), onblur: hideTip },
          n.problems.length ? el('span', { class: 'nwarn', title: n.problems.join('\n') }, '!') : null,
          el('span', { class: 'nl' }, n.label),
          el('span', { class: 'nchange' }, summary(n)),
          ...n.tags.map((t) => el('span', { class: 'tchip' + (data.tags[t] && data.tags[t].stale ? ' stale' : ''), title: data.tags[t] ? data.tags[t].label : t }, t)));
        list.append(row);
      });
      host.replaceChildren(head, list);
      const on = host.querySelector('.nrow.current');
      if (on && on.scrollIntoViewIfNeeded) on.scrollIntoViewIfNeeded(false);
    }

    function showTip(nid, anchor) {
      if (!tip) { tip = el('div', { class: 'tree-tip', role: 'tooltip' }); document.body.append(tip); }
      tip.replaceChildren();
      const put = (...parts) => tip.append(...parts.filter(Boolean));
      if (nid === '__draft') {
        put(el('strong', {}, 'Unsaved change'),
          el('p', {}, `A draft on ${draftOn ? `“${data.nodes[draftOn].label}”` : 'the model.py defaults'}. Save it as a new node to keep it, or use it to replace that node.`));
      } else {
        const n = data.nodes[nid];
        put(el('strong', {}, n.label),
          el('div', { class: 'tip-meta' }, `${STATUS[n.status] || n.status} · ${nid} · ${(n.created || '').slice(0, 10)}`, n.tags.length ? ` · tags: ${n.tags.join(', ')}` : ''),
          n.request ? el('blockquote', {}, n.request) : null,
          n.note ? el('p', {}, n.note) : null,
          n.changes.length ? el('table', {}, ...n.changes.slice(0, 10).map((c) => el('tr', {}, el('td', {}, c.label), el('td', {}, show(c.before)), el('td', {}, '→ ' + show(c.after)))),
            n.changes.length > 10 ? el('tr', {}, el('td', { colspan: 3 }, `… and ${n.changes.length - 10} more`)) : null)
            : el('p', { class: 'hint' }, n.parent ? 'No parameter change.' : 'Root: the model.py defaults.'),
          n.problems.length ? el('ul', { class: 'tip-problems' }, ...n.problems.map((p) => el('li', {}, p))) : null);
      }
      tip.hidden = false;
      const r = anchor.getBoundingClientRect();
      tip.style.left = Math.min(r.right + 8, innerWidth - tip.offsetWidth - 8) + 'px';
      tip.style.top = Math.max(8, Math.min(r.top - 4, innerHeight - tip.offsetHeight - 8)) + 'px';
    }
    function hideTip() { if (tip) tip.hidden = true; }

    return {
      // current: node id shown in 3D (or null); draftOn: node id a draft sits on, null for a draft on the defaults, undefined for no draft
      update(next, state) { data = next; current = state.current; draftOn = state.draftOn; render(); },
    };
  }

  window.DesignTree = DesignTree;
})();
