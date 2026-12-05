// DraftToPart workbench. The 3D view and every number come from the server, which runs model.py.
// The design tree (left) is the history of the design; the 3D view shows one node of it, or a draft on a node.
(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const PARTS_TREE = 190;   // the viewer's own part list, a small overlay inside the 3D view
  const POLL_MS = 1500;
  const STATUSES = ['adopted', 'draft', 'superseded', 'rejected'];
  const S = {
    viewing: null,           // "default", "node:<id>", "tag:<name>" or "candidate:<id>"
    data: null,              // /api/design payload for what is shown
    scene: null,
    tree: null, treeKey: null, treeView: null, knownNodes: null,
    selected: null,
    picked: [],
    fingerprint: null,
    lastProposal: undefined,
    viewer: null, display: null, rendered: false, distanceShown: false, highlightShown: false,
    loading: false,
    dialog: null,            // what the node dialog will do
  };

  // ------------------------------------------------------------------ helpers
  async function api(path, body) {
    const options = body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
    const response = await fetch(path, options);
    const data = await response.json().catch(() => ({ error: response.statusText }));
    if (!response.ok) { const error = new Error(data.error || response.statusText); error.detail = data.detail; error.modelError = data.model_error; throw error; }
    return data;
  }
  function el(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (key === 'class') node.className = value;
      else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
      else if (value !== undefined && value !== null && value !== false) node.setAttribute(key, value === true ? '' : value);
    }
    for (const child of children.flat()) if (child !== null && child !== undefined && child !== false) node.append(child instanceof Node ? child : String(child));
    return node;
  }
  function fmt(value, unit) {
    if (value === null || value === undefined) return '—';
    if (typeof value === 'boolean') return value ? 'yes' : 'no';
    if (typeof value === 'number') {
      const text = Math.abs(value) >= 1000 ? value.toFixed(1) : String(Number(value.toFixed(3)));
      return unit ? `${text} ${unit}` : text;
    }
    if (Array.isArray(value)) return value.map((v) => fmt(v)).join(', ');
    if (typeof value === 'object') return JSON.stringify(value);
    return String(value);
  }
  const size = (box) => [0, 1, 2].map((i) => box[i + 3] - box[i]);
  let toastTimer;
  function toast(text) {
    const box = $('toast'); box.textContent = text; box.hidden = false;
    clearTimeout(toastTimer); toastTimer = setTimeout(() => { box.hidden = true; }, 4800);
  }
  const nodes = () => S.data ? S.data.contract.nodes : [];
  const node = (id) => nodes().find((n) => n.id === id);
  const isDraft = () => Boolean(S.viewing && S.viewing.startsWith('candidate:'));
  const currentNode = () => (S.data && !isDraft() ? S.data.node : null) || null;
  const treeNode = (id) => (S.treeView && S.treeView.nodes[id]) || null;

  // ------------------------------------------------------------------ 3D view
  function dark() { return matchMedia('(prefers-color-scheme: dark)').matches; }
  function viewSize() {
    const host = $('viewport');
    return { width: Math.max(320, host.clientWidth), height: Math.max(240, host.clientHeight - 48) };
  }
  function ensureViewer() {
    if (S.viewer) return;
    if (!window.CadViewer) throw new Error('The 3D viewer did not load. Run "npm ci" in the project folder, then reload.');
    const { width, height } = viewSize();
    const options = { cadWidth: width, height, treeWidth: PARTS_TREE, theme: dark() ? 'dark' : 'light', pinning: false, glass: true,
      tools: true, measureTools: false, selectTool: true, explodeTool: false, zebraTool: false };
    S.display = new CadViewer.Display($('cad'), options);
    S.viewer = new CadViewer.Viewer(S.display, options, onViewerChange);
    new ResizeObserver(() => {
      if (!S.rendered) return;
      const next = viewSize();
      S.viewer.resizeCadView(next.width, PARTS_TREE, next.height, true);
    }).observe($('viewport'));
  }
  function renderScene(scene, keepCamera) {
    ensureViewer();
    const camera = S.rendered && keepCamera ? S.viewer.getCameraLocationSettings() : null;
    if (S.rendered) S.viewer.clear();
    S.viewer.render(scene.shapes, { edgeColor: dark() ? 0xc9ced6 : 0x343940, defaultOpacity: 0.35 },
      { up: 'Z', ortho: true, collapse: 2, measureTools: false, selectTool: true, externalMeasurementBackend: true });
    S.display.setTool('select', true);
    if (camera) S.viewer.setCameraLocationSettings(camera.position, camera.quaternion, camera.target, camera.zoom, false);
    S.rendered = true; S.distanceShown = false; S.highlightShown = false; S.picked = [];
    $('viewportMessage').hidden = true;
    renderPicked();
  }
  // Faces a check names (for example the overhangs of a printed part), drawn in magenta on top of
  // everything, so they show through the part from any camera angle (overhangs are usually on the
  // underside). Built from the scene's mesh, so it needs no server call.
  const HIGHLIGHT = '#e6007e';
  const LIFT_MM = 0.05;
  function clearHighlight() {
    if (S.highlightShown && S.viewer) { try { S.viewer.removePart('/model/_highlight'); } catch (_) { /* already gone */ } }
    S.highlightShown = false;
  }
  function highlightFaces(ids) {
    clearHighlight();
    if (!ids || !ids.length || !S.scene || !S.rendered) return;
    const wanted = {};
    for (const id of ids) {
      const match = /^\/model\/(.+)\/faces\/faces_(\d+)$/.exec(id);
      if (match) (wanted[match[1]] = wanted[match[1]] || new Set()).add(Number(match[2]));
    }
    const vertices = [], normals = [], triangles = [], perFace = [];
    for (const leaf of S.scene.shapes.parts) {
      const faces = wanted[leaf.name];
      if (!faces || !leaf.shape || !leaf.shape.triangles_per_face) continue;
      const mesh = leaf.shape;
      let start = 0;
      Array.from(mesh.triangles_per_face).forEach((count, face) => {
        if (faces.has(face)) {
          for (let k = start * 3; k < (start + count) * 3; k++) {
            const v = mesh.triangles[k];
            for (let a = 0; a < 3; a++) {
              vertices.push(mesh.vertices[v * 3 + a] + mesh.normals[v * 3 + a] * LIFT_MM);
              normals.push(mesh.normals[v * 3 + a]);
            }
            triangles.push(triangles.length);
          }
          perFace.push(count);
        }
        start += count;
      });
    }
    if (!triangles.length) return;
    S.viewer.addPart('/model', { name: '_highlight', type: 'shapes', subtype: 'solid', state: [1, 3], color: HIGHLIGHT, alpha: 1,
      renderback: true, loc: [[0, 0, 0], [0, 0, 0, 1]],
      shape: { vertices, normals, triangles, edges: [], obj_vertices: [], face_types: perFace.map(() => 0), edge_types: [],
        triangles_per_face: perFace, segments_per_edge: [] } });
    S.highlightShown = true;
    const group = S.viewer.rendered && S.viewer.rendered.nestedGroup.groups['/model/_highlight'];
    if (group) {
      group.traverse((object) => {
        if (!object.material) return;
        for (const material of [].concat(object.material)) {
          material.depthTest = false; material.depthWrite = false; material.transparent = true; material.opacity = 0.7;
        }
        object.renderOrder = 1000;
      });
      S.viewer.update(true);
    }
  }
  function syncHighlight() {
    const check = S.selected && S.selected.startsWith('check.') && S.data ? S.data.checks.find((c) => 'check.' + c.id === S.selected) : null;
    try { highlightFaces(check && !check.passed ? check.faces : null); } catch (error) { console.warn('highlight failed', error); }
  }
  function onViewerChange(changes) {
    if (!S.scene) return;
    if (changes.selected) {
      const shapes = S.viewer.cadTools && S.viewer.cadTools.selectObject ? S.viewer.cadTools.selectObject.selectedShapes : [];
      const ids = (shapes || []).map((shape) => shape.backendId).filter((id) => typeof id === 'string' && id.startsWith('/model/'));
      S.picked = ids.slice(-2);
      renderPicked();
      const last = S.picked[S.picked.length - 1];
      if (last) {
        const part = last.split('/')[2];
        if (S.data.metrics[part]) select('part.' + part, { fromViewer: true });
      }
      publishContext();
    }
    if (changes.position || changes.quaternion || changes.zoom || changes.target) publishContext();
  }

  // ------------------------------------------------------------------ loading
  async function load(ref, { keepCamera = true, quiet = false } = {}) {
    if (S.loading) return;
    S.loading = true;
    try {
      if (!S.rendered) $('viewportMessage').textContent = 'Building the model…';
      else setPill('rebuilding…', '');
      const data = await api('/api/design?design=' + encodeURIComponent(ref));
      const scene = await api('/api/scene?design=' + encodeURIComponent(ref));
      S.viewing = ref; S.data = data; S.scene = scene;
      if (!isDraft()) localStorage.setItem('dtp-viewing:' + location.port, ref);
      if (S.selected && !node(S.selected)) S.selected = null;
      renderScene(scene, keepCamera);
      renderAll();
      syncHighlight();
      publishContext();
    } catch (error) {
      if (!quiet) toast(error.message);
      if (!S.rendered) { $('viewportMessage').hidden = false; $('viewportMessage').textContent = error.message; }
      throw error;
    } finally {
      S.loading = false;
    }
  }

  function startingRef() {
    const remembered = localStorage.getItem('dtp-viewing:' + location.port);
    const view = S.treeView;
    if (remembered && view) {
      const [kind, name] = remembered.split(':');
      if (remembered === 'default' || (kind === 'node' && view.nodes[name]) || (kind === 'tag' && view.tags[name])) return remembered;
    }
    return view && view.latest ? 'node:' + view.latest : 'default';
  }

  async function poll() {
    let state;
    try { state = await api('/api/state'); } catch (error) { setPill('server offline', 'bad'); return; }
    $('title').textContent = state.project;
    document.title = `${state.project} · DraftToPart`;
    if (!state.model.ok) {
      setPill('model.py error', 'bad');
      renderBanners(state.model);
      if (!S.rendered) { $('viewportMessage').hidden = false; $('viewportMessage').textContent = 'model.py has an error. See the panel on the right.'; }
      S.fingerprint = state.fingerprint;
      return;
    }
    const changedModel = S.fingerprint !== null && S.fingerprint !== state.fingerprint;
    const firstLoad = S.data === null;
    S.fingerprint = state.fingerprint;
    let newNode = null;
    if (state.tree !== S.treeKey || changedModel) { S.treeKey = state.tree; newNode = await refreshTree(); }
    if (firstLoad) {
      try { await load(startingRef(), { keepCamera: false }); } catch (_) { try { await load('default', { keepCamera: false }); } catch (__) { /* shown */ } }
    } else if (newNode && !(isDraft() && S.data.candidate.source === 'browser')) {
      await load('node:' + newNode.id).catch(() => {});
      toast(`New node in the design tree: ${newNode.label}`);
    } else if (changedModel) {
      try {
        await load(S.viewing, { quiet: true });
        toast('model.py changed. The design was rebuilt.');
      } catch (error) {
        await load(currentNodeRef() || 'default', { quiet: true }).catch(() => {});
      }
    } else if (S.viewing && !refExists(S.viewing)) {
      await load(startingRef()).catch(() => {});
    }
    const proposal = state.proposal;
    if (S.lastProposal === undefined) { S.lastProposal = proposal ? proposal.id : null; return; }
    if (proposal && proposal.id !== S.lastProposal) {
      S.lastProposal = proposal.id;
      if (proposal.source !== 'browser' && S.viewing !== 'candidate:' + proposal.id) {
        try {
          await load('candidate:' + proposal.id);
          document.querySelector('.rail').scrollTop = 0;
          toast('Your agent previewed a change. It is shown now and is not saved yet.');
        } catch (_) { /* toast already shown */ }
      }
    }
    if (!proposal) S.lastProposal = null;
  }
  function refExists(ref) {
    const view = S.treeView;
    if (!view || ref === 'default' || ref.startsWith('candidate:')) return true;
    const [kind, name] = ref.split(':');
    return kind === 'node' ? Boolean(view.nodes[name]) : kind === 'tag' ? Boolean(view.tags[name]) : true;
  }
  function currentNodeRef() { const n = S.data && S.data.node; return n ? 'node:' + n : null; }

  // ------------------------------------------------------------------ design tree
  async function refreshTree() {
    let view;
    try { view = await api('/api/tree'); } catch (error) { return null; }
    const fresh = S.knownNodes ? Object.values(view.nodes).filter((n) => !S.knownNodes.has(n.id) && n.source !== 'browser') : [];
    S.knownNodes = new Set(Object.keys(view.nodes));
    S.treeView = view;
    if (!S.tree) S.tree = DesignTree($('designTree'), { onNode: (nid) => load('node:' + nid).catch(() => {}) });
    renderTree();
    if (S.data) { renderTagSelect(); renderNodeCard(); }
    return fresh.sort((a, b) => (a.created || '').localeCompare(b.created || '')).pop() || null;
  }
  function renderTree() {
    if (!S.tree || !S.treeView) return;
    const draftOn = isDraft() ? (S.data.node || null) : undefined;
    S.tree.update(S.treeView, { current: currentNode(), draftOn });
  }

  // ------------------------------------------------------------------ rendering
  function setPill(text, kind) { const pill = $('statusPill'); pill.textContent = text; pill.className = 'pill ' + (kind || ''); }

  function tagState(tag) {
    if (tag.error) return '✗ ' + tag.error;
    if (tag.stale) return '! check again';
    return tag.verified && tag.verified.passed ? '✓ checks pass' : '✗ checks fail';
  }
  function renderTagSelect() {
    const select = $('tagSelect');
    const view = S.treeView || { tags: {}, nodes: {} };
    const options = [];
    const viewingTag = S.viewing && S.viewing.startsWith('tag:');
    if (!viewingTag) {
      const label = isDraft() ? 'unsaved change (draft)' : S.viewing === 'default' ? 'model.py defaults (no node yet)'
        : `node · ${S.data ? S.data.label : ''}`;
      options.push(el('option', { value: S.viewing || '' }, label));
    }
    for (const tag of Object.values(view.tags)) options.push(el('option', { value: 'tag:' + tag.name }, `${tag.label} · ${tagState(tag)}`));
    select.replaceChildren(...options);
    select.value = S.viewing || '';
    select.disabled = !Object.keys(view.tags).length;
    select.title = Object.keys(view.tags).length ? 'Switch to a tagged design' : 'No tags yet. Tag a node to find it here.';
  }

  function renderAll() {
    const data = S.data;
    renderTagSelect();
    if (isDraft()) setPill('draft · not saved', 'cand');
    else setPill(data.passed ? 'checks pass' : 'checks fail', data.passed ? 'ok' : 'bad');
    renderBanners(null);
    renderNodeCard();
    renderTree();
    renderParams(); renderChecks(); renderDerived(); renderRequirements(); renderParts(); renderSelected();
    $('exportResult').textContent = '';
  }

  function renderBanners(modelError) {
    const host = $('banners'); host.replaceChildren();
    if (modelError && !modelError.ok) {
      host.append(el('div', { class: 'banner error' },
        el('h3', {}, 'model.py could not be loaded'),
        el('p', {}, modelError.error),
        modelError.detail ? el('pre', {}, modelError.detail) : null,
        el('p', { class: 'hint' }, 'Ask your agent to fix it, or fix it yourself. The view updates when model.py loads again.')));
      return;
    }
    if (!S.data) return;
    if (!localStorage.getItem('dtp-welcome-done')) {
      host.append(el('div', { class: 'banner' },
        el('h3', {}, 'Start designing'),
        el('p', {}, 'Open a terminal in this project folder, start Claude Code or Codex, and describe what you want to make. Your agent edits model.py and this page rebuilds by itself. Each change you agree on becomes a node in the design tree on the left.'),
        el('div', { class: 'actions' }, el('a', { href: '/guide/', target: '_blank' }, 'Read the guide'),
          el('button', { class: 'ghost', onclick: () => { localStorage.setItem('dtp-welcome-done', '1'); renderBanners(null); } }, 'Got it'))));
    }
    if (S.data.notes && S.data.notes.length) host.append(el('div', { class: 'banner' }, ...S.data.notes.map((note) => el('p', {}, note))));
  }

  // The card at the top of the right column: what the 3D view shows, and what you can do with it.
  function renderNodeCard() {
    const host = $('nodeCard'); host.replaceChildren();
    if (!S.data) return;
    if (isDraft()) { host.append(draftCard()); return; }
    const nid = S.data.node;
    const n = nid && treeNode(nid);
    if (!n) {
      const empty = !S.treeView || !Object.keys(S.treeView.nodes).length;
      host.append(el('div', { class: 'banner' },
        el('h3', {}, 'The defaults in model.py'),
        el('p', {}, empty ? 'Nothing is in the design tree yet. When this design is the starting point you want, save it as the first node.'
          : 'This is model.py without any node applied. Click a node in the design tree to see a saved design.'),
        el('div', { class: 'actions' }, el('button', { onclick: () => openNodeDialog({ mode: 'branch', parent: null }) }, empty ? 'Save as the first node…' : 'Save as a new root…'))));
      return;
    }
    const tagsHere = n.tags.map((t) => S.treeView.tags[t]).filter(Boolean);
    const status = el('select', { 'aria-label': 'Status', onchange: async (e) => {
      try { await api('/api/tree/node/update', { node: nid, status: e.target.value }); await refreshTree(); } catch (error) { toast(error.message); }
    } }, ...STATUSES.map((s) => el('option', { value: s }, s)));
    status.value = n.status;
    const parent = n.parent && treeNode(n.parent);
    host.append(el('div', { class: 'banner node-card' },
      el('div', { class: 'kind' }, S.viewing.startsWith('tag:') ? `Tag ${S.viewing.slice(4)} → node ${nid}` : `Node ${nid}`),
      el('h3', {}, n.label),
      el('div', { class: 'node-meta' }, status, el('span', { class: 'hint' }, parent ? `on “${parent.label}”` : 'root', ` · ${(n.created || '').slice(0, 10)} · code ${n.code || '?'}`)),
      n.request ? el('blockquote', {}, n.request) : null,
      n.note ? el('p', {}, n.note) : null,
      n.changes.length ? el('table', { class: 'changes' }, ...n.changes.map((c) => el('tr', { onclick: () => node('p.' + c.name) && select('p.' + c.name) },
        el('td', {}, c.label), el('td', {}, `${fmt(c.before)} → ${fmt(c.after)}`)))) : el('p', { class: 'hint' }, n.parent ? 'No parameter change.' : 'Root: the model.py defaults.'),
      n.problems.length ? el('ul', { class: 'problems' }, ...n.problems.map((p) => el('li', {}, p))) : null,
      el('div', { class: 'tag-row' },
        ...tagsHere.map((t) => el('span', { class: 'tchip' + (t.stale ? ' stale' : ''), title: tagState(t) }, t.name,
          el('button', { class: 'x', title: `Remove tag ${t.name} (the node stays)`, onclick: () => deleteTag(t.name) }, '×'))),
        el('button', { class: 'ghost small-btn', onclick: () => openTagDialog(nid) }, '+ Tag')),
      ...tagsHere.filter((t) => t.stale || !(t.verified && t.verified.passed)).map((t) => el('div', { class: 'actions' },
        el('span', { class: 'hint' }, `Tag ${t.name}: ${tagState(t)}`),
        el('button', { class: 'ghost small-btn', onclick: () => verifyTag(t.name) }, 'Run checks again'))),
      el('p', { class: 'hint' }, 'Edit a parameter below to start a draft on this node.')));
  }

  function draftCard() {
    const candidate = S.data.candidate;
    const base = S.data.node;
    const baseNode = base && treeNode(base);
    const inputs = candidate.diff.filter((d) => d.id.startsWith('p.'));
    const derived = candidate.diff.filter((d) => d.id.startsWith('d.'));
    const failed = candidate.checks.filter((c) => !c.passed && c.severity === 'error');
    const descendants = baseNode ? countDescendants(base) : 0;
    return el('div', { class: 'banner candidate' },
      el('h3', {}, candidate.source === 'browser' ? 'Your unsaved change' : 'Your agent proposed this change'),
      candidate.note ? el('p', {}, candidate.note) : null,
      el('p', { class: 'small' }, baseNode ? `A draft on “${baseNode.label}”. Nothing is saved yet.` : 'A draft on the model.py defaults. Nothing is saved yet.'),
      el('table', {}, ...inputs.map((d) => el('tr', {}, el('td', {}, d.label), el('td', {}, `${fmt(d.before)} → ${fmt(d.after)}`)))),
      derived.length ? el('details', {}, el('summary', { class: 'small' }, `${derived.length} calculated dimension(s) change`),
        el('table', {}, ...derived.map((d) => el('tr', {}, el('td', {}, d.label), el('td', {}, `${fmt(d.before)} → ${fmt(d.after)}`))))) : null,
      candidate.geometry_diff.length ? el('p', { class: 'small' }, 'Parts: ' + candidate.geometry_diff.map((g) => `${g.part} ${g.change}`).join(', ')) : null,
      el('p', { class: 'small' }, failed.length ? `✗ ${failed.length} check(s) fail: ${failed.map((c) => c.label).join('; ')}` : '✓ All checks pass (see what they cover below).'),
      el('div', { class: 'actions' },
        el('button', { onclick: () => openNodeDialog({ mode: 'branch', parent: base || null, candidate: candidate.id }) }, baseNode ? 'Save as a new node' : 'Save as the first node'),
        baseNode ? el('button', { class: 'ghost', title: `Rewrite “${baseNode.label}” in place; ${descendants} node(s) after it follow`,
          onclick: () => openNodeDialog({ mode: 'amend', node: base, candidate: candidate.id, descendants }) }, 'Replace this node') : null,
        el('button', { class: 'ghost', onclick: () => discardDraft() }, 'Discard')),
      el('p', { class: 'hint' }, baseNode ? 'A new node is a branch from the node you started on; other lines are untouched. Replacing rewrites that node, and every node after it follows.' : ''));
  }
  function countDescendants(nid) {
    let count = 0; const stack = [...(treeNode(nid) ? treeNode(nid).children : [])];
    while (stack.length) { const id = stack.pop(); count += 1; stack.push(...treeNode(id).children); }
    return count;
  }
  async function discardDraft() {
    const base = S.data.node;
    await api('/api/proposal/dismiss', {}).catch(() => {});
    await load(base ? 'node:' + base : 'default').catch(() => {});
  }

  function renderParams() {
    const changed = new Set(isDraft() ? S.data.candidate.diff.filter((d) => d.id.startsWith('p.')).map((d) => d.id) : []);
    const host = $('params'); host.replaceChildren();
    for (const n of nodes().filter((x) => x.kind === 'input')) {
      let editor;
      if (n.type === 'bool') {
        editor = el('input', { type: 'checkbox', 'aria-label': n.label, onchange: (e) => edit(n, e.target.checked) });
        editor.checked = Boolean(n.value);
      } else if (n.type === 'choice') {
        editor = el('select', { 'aria-label': n.label, onchange: (e) => edit(n, n.choices.find((c) => String(c) === e.target.value)) },
          ...n.choices.map((c) => el('option', { value: String(c) }, String(c))));
        editor.value = String(n.value);
      } else if (n.type === 'int' || n.type === 'float') {
        editor = el('input', { type: 'number', step: n.type === 'int' ? '1' : 'any', 'aria-label': n.label, value: n.value === null ? '' : n.value,
          placeholder: n.nullable ? 'auto' : '', onchange: (e) => edit(n, e.target.value === '' ? null : Number(e.target.value)) });
      } else {
        editor = el('input', { type: 'text', 'aria-label': n.label, value: n.value === null ? '' : fmt(n.value), onchange: (e) => edit(n, e.target.value) });
      }
      host.append(row(n, el('span', { class: 'value' }, editor, n.unit ? el('span', { class: 'unit' }, n.unit) : null), changed.has(n.id) ? 'changed' : ''));
    }
  }
  function row(n, valueNode, extraClass = '') {
    return el('div', { class: `row ${extraClass} ${S.selected === n.id ? 'on' : ''}`, 'data-id': n.id, onclick: (event) => { if (!['INPUT', 'SELECT'].includes(event.target.tagName)) select(n.id); } },
      el('div', { class: 'label' }, n.label, n.label !== n.id.slice(2) ? el('small', {}, n.id.slice(2)) : null), valueNode);
  }
  async function edit(n, value) {
    const name = n.id.slice(2);
    try {
      setPill('rebuilding…', '');
      const result = await api('/api/preview', { base: S.viewing, changes: { [name]: value }, source: 'browser' });
      S.lastProposal = result.id;
      await load('candidate:' + result.id);
    } catch (error) {
      toast(error.message);
      renderAll();
    }
  }

  function renderChecks() {
    const checks = S.data.checks;
    const failed = checks.filter((c) => !c.passed && c.severity === 'error').length;
    const warnings = checks.filter((c) => !c.passed && c.severity !== 'error').length;
    $('checkSummary').textContent = [failed ? `${failed} failing` : null, `${checks.filter((c) => c.passed).length} passing`,
      warnings ? `${warnings} warning${warnings === 1 ? '' : 's'}` : null].filter(Boolean).join(' · ');
    $('checks').replaceChildren(...checks.map((c) => {
      const state = c.passed ? 'pass' : c.severity === 'warning' ? 'warn' : 'fail';
      return el('li', { class: state, onclick: () => select('check.' + c.id) }, el('span', { class: 'mark' }, c.passed ? '✓' : state === 'warn' ? '!' : '✗'),
        el('span', {}, c.label, c.detail ? el('small', {}, c.detail) : null,
          !c.passed && c.faces && c.faces.length ? el('small', { class: 'show-faces' }, 'Click to see them in the 3D view.') : null));
    }));
  }
  function renderDerived() {
    const items = nodes().filter((n) => n.kind === 'derived');
    $('derived').replaceChildren(...(items.length ? items.map((n) => row(n, el('span', { class: 'value' }, fmt(n.value, n.unit)))) :
      [el('p', { class: 'hint' }, 'model.py has no derive(p). Calculated dimensions appear here once it does.')]));
  }
  function renderRequirements() {
    const items = nodes().filter((n) => n.kind === 'requirement');
    $('requirementsBlock').hidden = !items.length;
    $('requirements').replaceChildren(...items.map((n) => el('li', { onclick: () => select(n.id) }, n.label)));
  }
  function renderParts() {
    $('parts').replaceChildren(...Object.entries(S.data.metrics).map(([name, m]) => {
      const n = node('part.' + name) || { id: 'part.' + name, label: name };
      const role = m.role && m.role !== 'printed' ? ` (${m.role})` : '';
      return row(n, el('span', { class: 'value' }, size(m.bbox).map((v) => fmt(v)).join(' × ') + ' mm' + role));
    }));
  }
  function select(id, { fromViewer = false } = {}) {
    S.selected = id;
    document.querySelectorAll('.row').forEach((r) => r.classList.toggle('on', r.dataset.id === id));
    renderSelected();
    const target = document.querySelector(`.row[data-id="${CSS.escape(id)}"]`);
    if (target && !fromViewer) target.scrollIntoView({ block: 'nearest' });
    if (!fromViewer && id && id.startsWith('part.') && S.viewer) {
      try { S.viewer.setBoundingBox('/model/' + id.slice(5)); } catch (_) { /* viewer may not support highlight for this id */ }
    }
    syncHighlight();
    publishContext();
  }
  function renderSelected() {
    const host = $('selected');
    const n = S.selected && node(S.selected);
    if (!n) { host.replaceChildren(el('p', { class: 'hint' }, 'Click a parameter, a dimension or a part. Your agent sees what you select.')); return; }
    const all = nodes();
    const chip = (id) => { const target = all.find((x) => x.id === id); return el('button', { class: 'chip', onclick: () => select(id), title: id }, target ? target.label : id); };
    const affects = [];
    const seen = new Set([n.id]);
    let frontier = [n.id];
    while (frontier.length) {
      const next = all.filter((x) => !seen.has(x.id) && x.depends_on.some((d) => frontier.includes(d)));
      next.forEach((x) => seen.add(x.id)); affects.push(...next); frontier = next.map((x) => x.id);
    }
    const kindLabel = { input: 'Parameter', derived: 'Calculated', part: 'Part', check: 'Check', requirement: 'Requirement', geometry: 'Build' }[n.kind] || n.kind;
    let value = null;
    if (n.kind === 'part' && n.value) value = el('div', { class: 'mono small' }, `size ${size(n.value.bbox).map((v) => fmt(v)).join(' × ')} mm`, el('br'), `volume ${fmt(n.value.volume)} mm³ · ${n.value.solids} solid(s)`);
    else if (n.kind === 'check') {
      const check = S.data.checks.find((c) => 'check.' + c.id === n.id);
      const shown = check && !check.passed && check.faces && check.faces.length;
      value = el('div', {}, n.value ? '✓ passes' : (n.severity === 'warning' ? '! warning' : '✗ fails'), n.detail ? el('div', { class: 'hint' }, n.detail) : null,
        shown ? el('div', { class: 'hint shown' }, `The ${check.faces.length === 1 ? 'surface is' : `${check.faces.length} surfaces are`} shown in magenta in the 3D view, through the part.`) : null);
    }
    else if (n.kind !== 'requirement' && n.kind !== 'geometry') value = el('div', { class: 'big' }, fmt(n.value, n.unit));
    const motivated = (S.data.contract.relations || []).filter((r) => r.source === n.id).map((r) => r.target);
    host.replaceChildren(
      el('div', { class: 'kind' }, `${kindLabel} · ${n.id}`),
      el('strong', {}, n.label),
      value,
      n.formula ? el('div', { class: 'formula' }, n.formula) : null,
      n.depends_on.length && n.kind !== 'part' && n.kind !== 'check' ? el('div', {}, el('div', { class: 'hint' }, 'Depends on'), el('div', { class: 'chips' }, ...n.depends_on.map(chip))) : null,
      motivated.length ? el('div', {}, el('div', { class: 'hint' }, 'Drives'), el('div', { class: 'chips' }, ...motivated.map(chip))) : null,
      affects.length && n.kind !== 'part' && n.kind !== 'check' ? el('div', {}, el('div', { class: 'hint' }, 'Changing it can affect'), el('div', { class: 'chips' }, ...affects.filter((x) => x.kind !== 'check').slice(0, 30).map((x) => chip(x.id)))) : null);
  }

  // ------------------------------------------------------------------ node and tag dialogs
  function openNodeDialog(plan) {
    S.dialog = plan;
    const amend = plan.mode === 'amend';
    const target = amend ? treeNode(plan.node) : plan.parent ? treeNode(plan.parent) : null;
    $('nodeDialogTitle').textContent = amend ? `Replace “${target.label}”` : target ? `New node on “${target.label}”` : 'Save as a root node';
    $('nodeDialogHint').textContent = amend
      ? `The node keeps its id and its place; its change becomes this draft. ${plan.descendants} node(s) after it follow, and tags on them will need their checks run again.`
      : 'A node is one design change. It is saved to tree/nodes/ and never overwritten; commit it to keep it in git.';
    $('nodeId').value = amend ? plan.node : ''; $('nodeId').disabled = amend;
    $('nodeLabel').value = amend ? target.label : (S.data.candidate && S.data.candidate.note) || '';
    $('nodeRequest').value = amend ? target.request || '' : '';
    $('nodeNote').value = amend ? target.note || '' : '';
    $('nodeError').textContent = '';
    $('nodeSubmit').textContent = amend ? 'Replace' : 'Save node';
    $('nodeDialog').showModal();
  }
  $('nodeCancel').onclick = () => $('nodeDialog').close();
  $('nodeForm').onsubmit = async (event) => {
    event.preventDefault();
    const plan = S.dialog;
    const body = { mode: plan.mode, label: $('nodeLabel').value, request: $('nodeRequest').value, note: $('nodeNote').value, source: 'browser' };
    if (plan.candidate) body.candidate = plan.candidate;
    if (plan.mode === 'amend') body.node = plan.node; else { body.name = $('nodeId').value; body.parent = plan.parent; }
    try {
      const result = await api('/api/tree/node', body);
      $('nodeDialog').close();
      await api('/api/proposal/dismiss', {}).catch(() => {});
      await refreshTree();
      await load('node:' + result.id);
      toast(plan.mode === 'amend' ? `Replaced ${result.id}. ${result.stale_tags && result.stale_tags.length ? 'Tags to check again: ' + result.stale_tags.join(', ') : ''}`
        : `Saved node ${result.id}. Commit tree/ to keep it in git.`);
    } catch (error) { $('nodeError').textContent = error.message; }
  };
  function openTagDialog(nid) {
    S.dialog = { node: nid };
    $('tagDialogTitle').textContent = `Tag “${treeNode(nid).label}”`;
    $('tagName').value = ''; $('tagLabel').value = ''; $('tagNote').value = ''; $('tagError').textContent = '';
    $('tagDialog').showModal();
  }
  $('tagCancel').onclick = () => $('tagDialog').close();
  $('tagForm').onsubmit = async (event) => {
    event.preventDefault();
    try {
      const result = await api('/api/tree/tag', { name: $('tagName').value, node: S.dialog.node, label: $('tagLabel').value, note: $('tagNote').value });
      $('tagDialog').close();
      await refreshTree();
      toast(`Tagged ${result.node} as ${result.name}: ${result.verified.passed ? 'checks pass' : 'checks fail'}.`);
    } catch (error) { $('tagError').textContent = error.message; }
  };
  async function deleteTag(name) {
    if (!confirm(`Remove tag “${name}”? The node stays in the tree.`)) return;
    try {
      await api('/api/tree/tag/delete', { name });
      if (S.viewing === 'tag:' + name) S.viewing = currentNodeRef() || 'default';
      await refreshTree(); renderTagSelect();
    } catch (error) { toast(error.message); }
  }
  async function verifyTag(name) {
    try {
      const result = await api('/api/tree/verify', { tag: name });
      toast(`Tag ${name}: ${result.verified.passed ? 'checks pass' : 'checks fail: ' + result.verified.failed.join('; ')}`);
      await refreshTree();
    } catch (error) { toast(error.message); }
  }
  $('tagSelect').onchange = (event) => load(event.target.value).catch(() => {});

  // ------------------------------------------------------------------ measure, export
  function renderPicked() {
    $('picked').textContent = S.picked.length ? S.picked.join('\n') : 'Nothing picked.';
    $('measureResult').textContent = '';
  }
  $('clearPicks').onclick = () => {
    S.picked = []; if (S.viewer) S.viewer.clearSelection();
    if (S.distanceShown) { S.viewer.removePart('/model/_distance'); S.distanceShown = false; }
    renderPicked(); publishContext();
  };
  $('measureBtn').onclick = async () => {
    if (!S.picked.length) { toast('Pick one or two items in the 3D view first.'); return; }
    try {
      const result = await api('/api/measure', { design: S.viewing, scene_id: S.scene.scene_id, ids: S.picked });
      const lines = result.items.map((item) => [item.id, `bounding size ${item.size.map((v) => v.toFixed(3)).join(' × ')} mm`,
        item.length_mm !== undefined ? `length ${item.length_mm.toFixed(4)} mm` : null, item.radius_mm !== undefined ? `radius ${item.radius_mm.toFixed(4)} mm` : null,
        item.area_mm2 !== undefined ? `area ${item.area_mm2.toFixed(3)} mm²` : null, item.volume_mm3 !== undefined ? `volume ${item.volume_mm3.toFixed(3)} mm³` : null]
        .filter(Boolean).join('\n'));
      if (result.distance_mm !== undefined) {
        lines.push(`distance ${result.distance_mm.toFixed(4)} mm` + (result.overlap_volume_mm3 !== undefined ? `\noverlap volume ${result.overlap_volume_mm3.toFixed(4)} mm³` : ''));
        if (S.distanceShown) S.viewer.removePart('/model/_distance');
        const points = result.closest_points.flat();
        S.viewer.addPart('/model', { name: '_distance', type: 'edges', state: [3, 1], color: '#ff0066',
          shape: { edges: points, vertices: [], triangles: [], normals: [], obj_vertices: points, face_types: [], edge_types: [0], segments_per_edge: [1] } });
        S.distanceShown = true;
      }
      $('measureResult').textContent = lines.join('\n\n');
      publishContext();
    } catch (error) { toast(error.message); }
  };
  $('exportBtn').onclick = async () => {
    const button = $('exportBtn'); button.disabled = true;
    try {
      const result = await api('/api/export', { design: S.viewing });
      $('exportResult').textContent = `Written to ${result.folder}/\n` + result.files.map((f) => f.split('/').pop()).join(', ') +
        (result.checks_passed ? '' : '\nWarning: some checks fail for this design.');
    } catch (error) { toast(error.message); } finally { button.disabled = false; }
  };

  // ------------------------------------------------------------------ agent context
  let contextTimer;
  function publishContext() {
    clearTimeout(contextTimer);
    contextTimer = setTimeout(() => {
      if (!S.data) return;
      let camera = null;
      try { camera = S.viewer ? S.viewer.getCameraLocationSettings() : null; } catch (_) { camera = null; }
      api('/api/context', { design: S.viewing, selected: S.selected && node(S.selected) ? S.selected : null, picked: S.picked, camera }).catch(() => {});
    }, 350);
  }

  poll();
  setInterval(poll, POLL_MS);
})();
