// DraftToPart workbench. The 3D view and every number come from the server, which runs model.py.
(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const TREE = 220;
  const POLL_MS = 1500;
  const S = {
    viewing: 'default',      // design name or "candidate:<id>"
    data: null,              // /api/design payload for what is shown
    scene: null,
    selected: null,
    picked: [],
    fingerprint: null,
    designsKey: '',
    lastProposal: undefined,
    viewer: null, display: null, rendered: false, distanceShown: false,
    loading: false,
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
    clearTimeout(toastTimer); toastTimer = setTimeout(() => { box.hidden = true; }, 4200);
  }
  const nodes = () => S.data ? S.data.contract.nodes : [];
  const node = (id) => nodes().find((n) => n.id === id);
  const isCandidate = () => S.viewing.startsWith('candidate:');

  // ------------------------------------------------------------------ 3D view
  function dark() { return matchMedia('(prefers-color-scheme: dark)').matches; }
  function viewSize() {
    const host = $('viewport');
    return { width: Math.max(320, host.clientWidth - TREE), height: Math.max(240, host.clientHeight - 48) };
  }
  function ensureViewer() {
    if (S.viewer) return;
    if (!window.CadViewer) throw new Error('The 3D viewer did not load. Run "npm ci" in the project folder, then reload.');
    const { width, height } = viewSize();
    const options = { cadWidth: width, height, treeWidth: TREE, theme: dark() ? 'dark' : 'light', pinning: false, glass: false,
      tools: true, measureTools: false, selectTool: true, explodeTool: false, zebraTool: false };
    S.display = new CadViewer.Display($('cad'), options);
    S.viewer = new CadViewer.Viewer(S.display, options, onViewerChange);
    new ResizeObserver(() => {
      if (!S.rendered) return;
      const next = viewSize();
      S.viewer.resizeCadView(next.width, TREE, next.height);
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
    S.rendered = true; S.distanceShown = false; S.picked = [];
    $('viewportMessage').hidden = true;
    renderPicked();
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
      const data = await api('/api/design?design=' + encodeURIComponent(ref));
      const scene = await api('/api/scene?design=' + encodeURIComponent(ref));
      S.viewing = ref; S.data = data; S.scene = scene;
      if (S.selected && !node(S.selected)) S.selected = null;
      renderScene(scene, keepCamera);
      renderAll();
      publishContext();
    } catch (error) {
      if (!quiet) toast(error.message);
      if (!S.rendered) { $('viewportMessage').hidden = false; $('viewportMessage').textContent = error.message; }
      throw error;
    } finally {
      S.loading = false;
    }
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
    const designsKey = JSON.stringify(state.designs);
    if (designsKey !== S.designsKey) { S.designsKey = designsKey; renderDesignSelect(state.designs); }
    const changedModel = S.fingerprint !== null && S.fingerprint !== state.fingerprint;
    const firstLoad = S.data === null;
    S.fingerprint = state.fingerprint;
    if (firstLoad || changedModel) {
      try {
        await load(S.viewing, { keepCamera: !firstLoad, quiet: changedModel });
        if (changedModel) toast('model.py changed. The design was rebuilt.');
      } catch (error) {
        if (isCandidate() && S.data) { try { await load(S.data.candidate ? S.data.candidate.base : 'default', { quiet: true }); } catch (_) { /* shown below */ } }
      }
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

  // ------------------------------------------------------------------ rendering
  function setPill(text, kind) { const pill = $('statusPill'); pill.textContent = text; pill.className = 'pill ' + (kind || ''); }

  function renderDesignSelect(designs) {
    const select = $('designSelect');
    select.replaceChildren(...designs.map((d) => el('option', { value: d.name }, d.name === 'default' ? 'default · values in model.py' : `${d.name} · ${d.label}`)));
    if (isCandidate()) select.prepend(el('option', { value: S.viewing }, 'unsaved preview'));
    select.value = S.viewing;
  }

  function renderAll() {
    const data = S.data;
    renderDesignSelect(JSON.parse(S.designsKey || '[]'));
    if (isCandidate()) setPill('preview · not saved', 'cand');
    else setPill(data.passed ? 'checks pass' : 'checks fail', data.passed ? 'ok' : 'bad');
    renderBanners(null);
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
        el('p', {}, 'Open a terminal in this project folder, start Claude Code or Codex, and describe what you want to make. Your agent edits model.py; this page rebuilds by itself.'),
        el('div', { class: 'actions' }, el('a', { href: '/guide/', target: '_blank' }, 'Read the guide'),
          el('button', { class: 'ghost', onclick: () => { localStorage.setItem('dtp-welcome-done', '1'); renderBanners(null); } }, 'Got it'))));
    }
    if (S.data.notes && S.data.notes.length) host.append(el('div', { class: 'banner' }, ...S.data.notes.map((note) => el('p', {}, note))));
    if (!isCandidate()) return;
    const candidate = S.data.candidate;
    const inputs = candidate.diff.filter((d) => d.id.startsWith('p.'));
    const derived = candidate.diff.filter((d) => d.id.startsWith('d.'));
    const failed = candidate.checks.filter((c) => !c.passed);
    host.append(el('div', { class: 'banner candidate' },
      el('h3', {}, candidate.source === 'browser' ? 'Previewing your edit' : 'Your agent proposed this change'),
      candidate.note ? el('p', {}, candidate.note) : null,
      el('p', { class: 'small' }, `Compared with "${candidate.base}". Nothing is saved yet.`),
      el('table', {}, ...inputs.map((d) => el('tr', {}, el('td', {}, d.label), el('td', {}, `${fmt(d.before)} → ${fmt(d.after)}`)))),
      derived.length ? el('details', {}, el('summary', { class: 'small' }, `${derived.length} calculated dimension(s) change`),
        el('table', {}, ...derived.map((d) => el('tr', {}, el('td', {}, d.label), el('td', {}, `${fmt(d.before)} → ${fmt(d.after)}`))))) : null,
      candidate.geometry_diff.length ? el('p', { class: 'small' }, 'Parts: ' + candidate.geometry_diff.map((g) => `${g.part} ${g.change}`).join(', ')) : null,
      el('p', { class: 'small' }, failed.length ? `✗ ${failed.length} check(s) fail: ${failed.map((c) => c.label).join('; ')}` : '✓ All checks pass (see what they cover below).'),
      el('div', { class: 'actions' },
        el('button', { onclick: openSave }, 'Save as…'),
        el('button', { class: 'ghost', onclick: () => backToBase(false) }, `Back to ${candidate.base}`),
        el('button', { class: 'ghost', onclick: () => backToBase(true) }, 'Discard'))));
  }

  async function backToBase(discard) {
    const base = S.data.candidate ? S.data.candidate.base : 'default';
    if (discard) await api('/api/proposal/dismiss', {}).catch(() => {});
    await load(base);
  }

  function changedInputs() {
    return new Set(isCandidate() ? S.data.candidate.diff.filter((d) => d.id.startsWith('p.')).map((d) => d.id) : []);
  }

  function row(n, valueNode, extraClass = '') {
    return el('div', { class: `row ${extraClass} ${S.selected === n.id ? 'on' : ''}`, 'data-id': n.id, onclick: (event) => { if (!['INPUT', 'SELECT'].includes(event.target.tagName)) select(n.id); } },
      el('div', { class: 'label' }, n.label, n.label !== n.id.slice(2) ? el('small', {}, n.id.slice(2)) : null), valueNode);
  }

  function renderParams() {
    const changed = changedInputs();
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
    $('checkSummary').textContent = failed ? `${failed} failing` : `${checks.length} passing`;
    $('checks').replaceChildren(...checks.map((c) => {
      const state = c.passed ? 'pass' : c.severity === 'warning' ? 'warn' : 'fail';
      return el('li', { class: state, onclick: () => select('check.' + c.id) }, el('span', { class: 'mark' }, c.passed ? '✓' : state === 'warn' ? '!' : '✗'),
        el('span', {}, c.label, c.detail ? el('small', {}, c.detail) : null));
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
      return row(n, el('span', { class: 'value' }, size(m.bbox).map((v) => fmt(v)).join(' × ') + ' mm'));
    }));
  }

  function select(id, { fromViewer = false } = {}) {
    S.selected = id;
    document.querySelectorAll('.row').forEach((r) => r.classList.toggle('on', r.dataset.id === id));
    renderSelected();
    if (!fromViewer && id && id.startsWith('part.') && S.viewer) {
      try { S.viewer.setBoundingBox('/model/' + id.slice(5)); } catch (_) { /* viewer may not support highlight for this id */ }
    }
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
    else if (n.kind === 'check') value = el('div', {}, n.value ? '✓ passes' : (n.severity === 'warning' ? '! warning' : '✗ fails'), n.detail ? el('div', { class: 'hint' }, n.detail) : null);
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

  // ------------------------------------------------------------------ measure, export, save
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
  function openSave() {
    $('saveError').textContent = ''; $('saveName').value = ''; $('saveLabel').value = '';
    $('saveNote').value = S.data.candidate && S.data.candidate.note || '';
    $('saveDialog').showModal();
  }
  $('saveCancel').onclick = () => $('saveDialog').close();
  $('saveForm').onsubmit = async (event) => {
    event.preventDefault();
    try {
      const result = await api('/api/save', { candidate: S.data.candidate.id, name: $('saveName').value, label: $('saveLabel').value, note: $('saveNote').value });
      $('saveDialog').close();
      await api('/api/proposal/dismiss', {}).catch(() => {});
      S.designsKey = '';
      await poll();
      await load(result.name);
      toast(`Saved as ${result.path}. Commit it to keep it in the design history.`);
    } catch (error) { $('saveError').textContent = error.message; }
  };
  $('designSelect').onchange = (event) => load(event.target.value).catch(() => {});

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
