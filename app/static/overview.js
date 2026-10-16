(() => {
  const $ = id => document.getElementById(id);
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
      $('serverState').textContent = '地址已配置';
      $('serverHint').textContent = '点击「进入服务器版」访问；连接状态以实际打开结果为准。';
      $('serverAddress').value = address;
    } else {
      $('serverLink').hidden = true;
      $('serverState').textContent = '尚未配置';
      $('serverHint').textContent = '尚未配置服务器地址；填写已部署服务的地址后即可跳转。';
      $('serverAddress').value = '';
    }
    $('clearServer').hidden = !readAddress();
  }
  $('serverForm').addEventListener('submit', event => {
    event.preventDefault();
    const address = serverAddress($('serverAddress').value);
    if (!address) { $('serverHint').textContent = '请输入 HTTP 或 HTTPS 地址，不要在地址中填写账号或密码。'; return; }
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
    const labels = {local:'本机模式',server:'服务器模式',desktop:'桌面模式'};
    $('currentMode').textContent = '当前：' + (labels[info.mode] || '未知模式');
    $('connection').textContent = '当前服务已连接。请选择使用入口。';
    if (info.local_url) { setLink('localLink', info.local_url); $('localState').textContent = '当前正在运行'; }
    else { $('localHelp').hidden = false; $('localState').textContent = '需在电脑上启动'; }
    if (info.mode === 'server') {
      setLink('serverLink', info.server_url);
      $('serverState').textContent = '当前正在运行';
      $('serverForm').hidden = true;
      $('clearServer').hidden = true;
    } else {
      configured = serverAddress(info.server_url || '');
      renderServer(serverAddress(readAddress()) || configured);
    }
    if (info.desktop_url) {
      setLink('desktopLink', info.desktop_url);
      $('desktopState').textContent = '当前正在运行';
      $('desktopHelp').textContent = '桌面软件已启动，点击上方入口进入下载界面。';
    } else if (info.desktop_download) {
      setLink('desktopDownload', info.desktop_download);
      $('desktopState').textContent = '软件包已就绪';
    } else {
      $('desktopState').textContent = '本服务未提供软件包';
      $('desktopHelp').textContent = '请从本机主项目总览获取软件包，完整解压后运行 Freddeazy.exe。';
    }
  }).catch(() => {
    $('currentMode').textContent = '服务未连接';
    $('connection').textContent = '无法读取项目状态，请确认程序仍在运行后刷新页面。';
    $('localLink').hidden = true;
    $('localHelp').hidden = false;
    $('desktopState').textContent = '暂时无法检查';
    renderServer(serverAddress(readAddress()));
  });
})();
