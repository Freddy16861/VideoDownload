const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const script = fs.readFileSync(path.join(__dirname, '../website/app.js'), 'utf8');
async function page(release, ok = true) {
  const elements = new Map();
  for (const id of ['download', 'copy-download', 'release-status', 'release-detail', 'checksum']) {
    elements.set('#'+id, { textContent:'', disabled: id === 'copy-download', hidden: true, attrs: {'aria-disabled':'true'},
      removeAttribute(name) { delete this.attrs[name]; }, addEventListener() {} });
  }
  const context = vm.createContext({document:{querySelector:id=>elements.get(id)}, URL,
    fetch: async()=>({ok,json:async()=>release}), navigator: {}});
  vm.runInContext(script, context);
  await new Promise(resolve=>setImmediate(resolve));
  return elements;
}
const valid = {version:'0.1.0',published:true,windows:{url:'https://downloads.example/app.zip',bytes:1024,sha256:'a'.repeat(64)}};
test('unpublished release never exposes a download', async()=>{
  const nodes=await page({published:false,windows:null});
  assert.equal(nodes.get('#download').href,undefined);
  assert.equal(nodes.get('#copy-download').disabled,true);
});
test('real release displays download, version, checksum and size', async()=>{
  const nodes=await page(valid);
  assert.equal(nodes.get('#download').href,valid.windows.url);
  assert.equal(nodes.get('#copy-download').disabled,false);
  assert.match(nodes.get('#release-status').textContent,/0.1.0/);
  assert.equal(nodes.get('#checksum').hidden,false);
});
test('invalid or credential-bearing release URLs stay disabled', async()=>{
  for(const url of ['javascript:alert(1)','http://example.com/a.zip','https://user:password@example.com/a.zip']) {
    const nodes=await page({...valid,windows:{...valid.windows,url}});
    assert.equal(nodes.get('#download').href,undefined);
    assert.equal(nodes.get('#copy-download').disabled,true);
  }
});
test('missing release reports a usable error state', async()=>{
  const nodes=await page(null,false);
  assert.match(nodes.get('#release-status').textContent,/无法获取/);
  assert.equal(nodes.get('#copy-download').disabled,true);
});
