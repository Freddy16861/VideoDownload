(() => {
  const $ = id => document.getElementById(id);
  const t = (key, vars) => I18N.t(key, vars);
  // Each dynamic line is stored as a thunk and re-rendered when the language changes.
  const slots = {};
  function show(id, thunk, attr) { slots[id + (attr || '')] = [id, thunk, attr]; paint(id, thunk, attr); }
  function paint(id, thunk, attr) { if (attr) $(id)[attr] = thunk(); else $(id).textContent = thunk(); }
  I18N.onLanguageChange(() => { for (const [id, thunk, attr] of Object.values(slots)) paint(id, thunk, attr); });
  const storageKey = 'freddeazy.serverAddress';
  function serverAddress(value) {
    try {
      const url = new URL(value.trim());
      return ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password ? url.href : null;
    } catch { return null; }
  }
  function readAddress() { try { return localStorage.getItem(storageKey) || ''; } catch { return ''; } }
  function setLink(id, url) { $(id).href = url; $(id).hidden = false; }
  let configured = null;
  function renderServer(address) {
    if (address) {
      setLink('serverLink', address);
      show('serverState', () => t('ov.server.configured'));
      show('serverHint', () => t('ov.server.configuredHint'));
      $('serverAddress').value = address;
    } else {
      $('serverLink').hidden = true;
      show('serverState', () => t('ov.server.notConfigured'));
      show('serverHint', () => t('ov.server.notConfiguredHint'));
      $('serverAddress').value = '';
    }
    $('clearServer').hidden = !readAddress();
  }
  $('serverForm').addEventListener('submit', event => {
    event.preventDefault();
    const address = serverAddress($('serverAddress').value);
    if (!address) { show('serverHint', () => t('ov.server.badAddress')); return; }
    try { localStorage.setItem(storageKey, address); } catch {}
    renderServer(address);
  });
  $('clearServer').addEventListener('click', () => {
    try { localStorage.removeItem(storageKey); } catch {}
    renderServer(configured);
  });
  fetch('/api/project').then(async response => {
    if (response.status === 401) { location.assign('/login'); return; }
    if (!response.ok) throw new Error('unavailable');
    return response.json();
  }).then(info => {
    if (!info) return;
    show('currentMode', () => t('ov.mode.current', {mode: t(['local','server','desktop'].includes(info.mode) ? 'ov.mode.' + info.mode : 'ov.mode.unknown')}));
    show('connection', () => t('ov.connected'));
    if (info.local_url) { setLink('localLink', info.local_url); show('localState', () => t('ov.state.running')); }
    else { $('localHelp').hidden = false; show('localState', () => t('ov.state.needStart')); }
    if (info.mode === 'server') {
      setLink('serverLink', info.server_url);
      show('serverState', () => t('ov.state.running'));
      $('serverForm').hidden = true;
      $('clearServer').hidden = true;
    } else {
      configured = serverAddress(info.server_url || '');
      renderServer(serverAddress(readAddress()) || configured);
    }
    if (info.desktop_url) {
      setLink('desktopLink', info.desktop_url);
      show('desktopState', () => t('ov.state.running'));
      show('desktopHelp', () => t('ov.desktop.running'));
    } else if (info.desktop_download) {
      setLink('desktopDownload', info.desktop_download);
      show('desktopState', () => t('ov.desktop.ready'));
    } else {
      show('desktopState', () => t('ov.desktop.none'));
      show('desktopHelp', () => t('ov.desktop.noneHelp'));
    }
  }).catch(() => {
    show('currentMode', () => t('ov.disconnected'));
    show('connection', () => t('ov.disconnectedText'));
    $('localLink').hidden = true;
    $('localHelp').hidden = false;
    show('desktopState', () => t('ov.desktop.cantCheck'));
    renderServer(serverAddress(readAddress()));
  });
})();
