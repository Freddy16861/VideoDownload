const button = document.querySelector('#download');
const copy = document.querySelector('#copy-download');
const status = document.querySelector('#release-status');
const detail = document.querySelector('#release-detail');
let downloadUrl = null;

async function loadRelease() {
  try {
    const response = await fetch('./release.json', { cache: 'no-store' });
    if (!response.ok) throw new Error('release unavailable');
    const release = await response.json();
    const win = release.windows;
    if (!release.published || !win) return;
    const url = new URL(win.url);
    if (url.protocol !== 'https:' || url.username || url.password || !/^\d+(\.\d+)*([-.][a-zA-Z0-9.]+)?$/.test(release.version) ||
        !Number.isSafeInteger(win.bytes) || win.bytes <= 0 || !/^[a-f0-9]{64}$/i.test(win.sha256)) throw new Error('invalid release');
    downloadUrl = url.href;
    button.href = downloadUrl;
    button.removeAttribute('aria-disabled');
    button.textContent = '下载 Windows 完整版 ↗';
    copy.disabled = false;
    status.textContent = 'v' + release.version + ' · Windows x64';
    detail.textContent = 'ZIP 便携版 · ' + (win.bytes / 1024 / 1024).toFixed(1) + ' MB · 完整解压后启动';
    document.querySelector('#checksum').textContent = 'SHA-256：' + win.sha256;
    document.querySelector('#checksum').hidden = false;
  } catch {
    status.textContent = '暂时无法获取发布信息';
    detail.textContent = '请稍后刷新，或查看下方的软件使用说明。';
  }
}
button.addEventListener('click', (event) => {
  if (!downloadUrl) {
    event.preventDefault();
    document.querySelector('#download-section').scrollIntoView({ behavior: 'smooth' });
  }
});
copy.addEventListener('click', async () => {
  if (!downloadUrl) return;
  try {
    await navigator.clipboard.writeText(downloadUrl);
    copy.textContent = '链接已复制';
  } catch {
    copy.textContent = '请右键下载按钮，复制链接';
  }
});
loadRelease();
