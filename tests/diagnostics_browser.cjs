const {chromium}=require('playwright-core');
const {spawn}=require('node:child_process');
const fs=require('node:fs'), path=require('node:path'), assert=require('node:assert/strict');
(async()=>{
 const root=path.resolve(__dirname,'..'),runtime=process.env.FREDDEAZY_TEST_EXE?'desktop':'source';
 const out=path.join(root,'validation_modes','diagnostics-'+runtime), data=path.join(out,'data-'+Date.now());fs.mkdirSync(out,{recursive:true});
 const env={...process.env,FREDDEAZY_DATA_DIR:data,FREDDEAZY_NO_ERROR_DIALOG:'1'};delete env.ORBIT_API_KEY;
 const server=spawn(process.env.FREDDEAZY_TEST_EXE||'python',process.env.FREDDEAZY_TEST_EXE?['--no-browser','--port','0']:['run.py','--no-browser','--port','0'],{cwd:root,env,windowsHide:true});
 let log='',browser;server.stdout.on('data',v=>log+=v);server.stderr.on('data',v=>log+=v);
 const checks=[];
 try{
  let base;for(let i=0;i<250;i++){base=log.match(/http:\/\/127\.0\.0\.1:\d+/)?.[0];if(base)break;await new Promise(r=>setTimeout(r,100));}assert(base,'server started');
  browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
  const page=await browser.newPage({viewport:{width:1280,height:900}});await page.addInitScript(()=>{try{localStorage.setItem('freddeazy.lang','zh-CN')}catch{}});await page.goto(base);await page.locator('#serviceStatus.online').waitFor();
  await page.evaluate(()=>{setTimeout(()=>{throw new Error('diagnostic fixture https://example.com/?token=private-value');},0);});
  const dialog=page.getByRole('dialog',{name:'错误报告已保存'});await dialog.waitFor();checks.push('uncaught browser error creates report and opens prompt');
  const filename=(await dialog.textContent()).match(/error-[a-f0-9]{32}\.json/)[0];
  const report=JSON.parse(fs.readFileSync(path.join(data,'error_reports',filename),'utf8'));assert(!JSON.stringify(report).includes('private-value'));assert(report.build.revision);checks.push('real local report includes version and excludes signed URL');
  await page.screenshot({path:path.join(out,'report-prompt.png')});
  const [download]=await Promise.all([page.waitForEvent('download'),dialog.getByRole('link',{name:'下载报告文件'}).click()]);assert.equal(download.suggestedFilename(),filename);checks.push('report can be downloaded');
  await dialog.getByRole('button',{name:'暂不打开'}).click();
  await page.evaluate(async()=>{await fetch('/api/diagnostics/recent');});await page.waitForTimeout(5500);assert.equal(await dialog.count(),0);checks.push('same error does not repeatedly prompt');
  await page.evaluate(async()=>{await fetch('/api/diagnostics/frontend',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message:'second fixture'})});});
  await dialog.waitFor();let opened=false;
  await page.route('**/api/diagnostics/*/open-folder',route=>{opened=true;return route.fulfill({json:{status:'ok'}});});
  await dialog.getByRole('button',{name:'打开所在文件夹'}).click();await dialog.waitFor({state:'detached'});assert(opened);checks.push('folder request requires explicit user click');
  fs.writeFileSync(path.join(out,'report.json'),JSON.stringify({passed:true,runtime,checks,build:report.build},null,2));console.log(JSON.stringify({passed:true,runtime,checks,build:report.build}));
 }finally{await browser?.close();server.kill();fs.writeFileSync(path.join(out,'server.log'),log);}
})().catch(e=>{console.error(e);process.exitCode=1;});
