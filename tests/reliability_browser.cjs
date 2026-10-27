const {chromium}=require('playwright-core');
const {spawn}=require('node:child_process');
const fs=require('node:fs');const path=require('node:path');const assert=require('node:assert/strict');
(async()=>{
 const root=path.resolve(__dirname,'..'),out=path.join(root,'validation_modes','reliability-browser');fs.mkdirSync(out,{recursive:true});
 const env={...process.env,FREDDEAZY_DATA_DIR:path.join(out,'data'),FREDDEAZY_MODE:'local'};delete env.ORBIT_API_KEY;
 const server=spawn('python',['run.py','--no-browser','--port','0'],{cwd:root,env,windowsHide:true});let log='';server.stdout.on('data',v=>log+=v);server.stderr.on('data',v=>log+=v);
 let browser;const checks=[];
 try{
  let base;for(let i=0;i<200;i++){base=log.match(/http:\/\/127\.0\.0\.1:\d+/)?.[0];if(base)break;await new Promise(r=>setTimeout(r,100));}assert(base,'server started');
  browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
  const context=await browser.newContext({permissions:['clipboard-read','clipboard-write'],viewport:{width:1280,height:950}});const page=await context.newPage(),errors=[];await page.addInitScript(()=>{try{localStorage.setItem('freddeazy.lang','zh-CN')}catch{}});page.on('pageerror',e=>errors.push(String(e)));
  await page.goto(base);await page.locator('#serviceStatus.online').waitFor();
  await page.locator('#settingsButton').click();await page.locator('#autoSave').uncheck();await page.locator('#closeSettings').click();
  await page.route('**/api/parse',route=>route.fulfill({json:{status:'ok',platform:'bilibili',platform_name:'B站',title:'恢复流程测试',original_url:'https://www.bilibili.com/video/fixture',formats:[{id:'720',quality:'720',label:'720P',direct_url:'https://public.example/v'}]}}));
  let serial=0,dropQueries=true;const jobs={};
  await page.route('**/api/jobs',route=>{const id=String(++serial);jobs[id]={ticks:0};return route.fulfill({status:202,json:{id,status:'running'}});});
  await page.route('**/api/jobs/*',route=>{
   const id=route.request().url().split('/').pop(),j=jobs[id];if(route.request().method()==='DELETE'){j.cancelled=true;return route.fulfill({json:{id,status:'cancelled'}});}
   j.ticks++;if(id==='4'&&dropQueries)return route.abort();if(id==='6')return route.fulfill({status:404,json:{detail:'任务不存在或已过期'}});
   let data={id,platform:'bilibili',status:'running',progress:{phase:id==='1'&&j.ticks===1?'waiting_resources':'switching_source',retry_in_seconds:2}};
   if(j.cancelled)data.status='cancelled';else if(id==='1'&&j.ticks>3)data={id,status:'error',error:'下载连接中断',error_info:{code:'network',phase:'downloading',message:'下载连接中断',action:'检查网络后重试'}};
   else if(['2','3','4'].includes(id))data={id,status:'ready',filename:'sample.mp4',bytes:8,download_url:'/api/file/'+(id==='2'?'expired':'valid')+'.mp4'};
   return route.fulfill({json:data});
  });
  await page.route('**/api/file/expired.mp4',route=>route.fulfill({status:404,json:{detail:{code:'file_expired',phase:'transfer',message:'文件已过期',action:'重新下载以生成文件'}}}));
  const media=path.join(out,'data','temp_downloads','valid.mp4');fs.mkdirSync(path.dirname(media),{recursive:true});fs.writeFileSync(media,'media-ok');
  await page.locator('#urlInput').fill('https://www.bilibili.com/video/fixture');await page.locator('#btnSubmit').click();await page.locator('#resultCard').waitFor();await page.locator('#btnDownload').click();
  const row=page.locator('.queue-item').first();await row.locator('.queue-status').filter({hasText:'等待临时存储资源'}).waitFor();checks.push('resource wait visible');await row.locator('.queue-status').filter({hasText:'切换备用线路'}).waitFor();checks.push('recovery phase visible');
  await row.locator('.queue-status').filter({hasText:'检查网络后重试'}).waitFor();await row.getByRole('button',{name:'复制诊断信息'}).click();const diagnostic=await page.evaluate(()=>navigator.clipboard.readText());assert.equal(JSON.parse(diagnostic).code,'network');assert(!diagnostic.includes('https://'));checks.push('safe diagnostic clipboard');
  await row.getByRole('button',{name:'重新下载'}).click();await row.getByRole('button',{name:'保存文件'}).waitFor();await row.getByRole('button',{name:'保存文件'}).click();await row.locator('.queue-status').filter({hasText:'文件已过期'}).waitFor();checks.push('expired file offers regeneration');
  await row.getByRole('button',{name:'重新下载'}).click();await row.getByRole('button',{name:'保存文件'}).waitFor();const download=page.waitForEvent('download');await row.getByRole('button',{name:'保存文件'}).click();await (await download).saveAs(path.join(out,'saved.mp4'));checks.push('browser save after retry');
  await page.locator('#btnDownload').click();const paused=page.locator('.queue-item').nth(1);await paused.getByRole('button',{name:'继续查询'}).waitFor({timeout:15000});dropQueries=false;await paused.getByRole('button',{name:'继续查询'}).click();await paused.getByRole('button',{name:'保存文件'}).waitFor();assert.equal(serial,4);checks.push('connection recovery queries same task');
  await page.locator('#btnDownload').click();const cancelled=page.locator('.queue-item').nth(2);await cancelled.locator('.queue-status').filter({hasText:'切换备用线路'}).waitFor();await cancelled.getByRole('button',{name:'取消'}).click();await cancelled.locator('.queue-status').filter({hasText:'已取消'}).waitFor();checks.push('cancel during recovery');
  await page.locator('#btnDownload').click();const expired=page.locator('.queue-item').nth(3);await expired.locator('.queue-status').filter({hasText:'任务记录已过期'}).waitFor();checks.push('expired task stops polling');
  await page.screenshot({path:path.join(out,'desktop.png'),fullPage:true});await page.setViewportSize({width:390,height:844});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));await page.screenshot({path:path.join(out,'mobile.png'),fullPage:true});checks.push('mobile no horizontal overflow');assert.deepEqual(errors,[]);checks.push('no script errors');
  fs.writeFileSync(path.join(out,'report.json'),JSON.stringify({passed:true,checks},null,2));console.log(JSON.stringify({passed:true,checks}));
 }finally{await browser?.close();server.kill();fs.writeFileSync(path.join(out,'server.log'),log);}
})().catch(e=>{console.error(e);process.exitCode=1;});
