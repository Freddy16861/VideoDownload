const { chromium } = require('../.backend-tools/node_modules/playwright-core');
const { spawn } = require('child_process');
const fs = require('fs');
const net = require('net');
const assert = require('assert/strict');
const path = require('path');
(async () => {
 const socket=net.createServer(); await new Promise(r=>socket.listen(0,'127.0.0.1',r)); const port=socket.address().port;await new Promise(r=>socket.close(r));
 const base=`http://127.0.0.1:${port}`; const log=fs.openSync('validation_http/frontend-server.log','w');
 const server=spawn('python',['-m','uvicorn','app.main:app','--host','127.0.0.1','--port',String(port)],{cwd:path.resolve(__dirname,'..'),stdio:['ignore',log,log],windowsHide:true});
 let browser;const checks=[];
 try{
  for(let i=0;i<60;i++){try{if((await fetch(base+'/api/health')).ok)break;}catch{}await new Promise(r=>setTimeout(r,200));}
  browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
  const page=await browser.newPage({viewport:{width:1280,height:1000}});await page.addInitScript(()=>{try{localStorage.setItem('freddeazy.lang','zh-CN')}catch{}});const errors=[];page.on('pageerror',e=>errors.push(String(e)));
  await page.goto(base);await page.locator('#serviceStatus').filter({hasText:'服务已连接'}).waitFor();
  await page.screenshot({path:'validation_http/frontend-desktop.png',fullPage:true});
  await page.locator('#settingsButton').click();await page.locator('#autoSave').uncheck();await page.locator('#theme').selectOption('dark');await page.reload();assert(await page.locator('html').getAttribute('data-theme')==='dark');await page.locator('#settingsButton').click();assert(!await page.locator('#autoSave').isChecked());checks.push('preferences persisted');await page.locator('#theme').selectOption('light');await page.locator('#closeSettings').click();
  let posted=[],cancelled=0;const jobs={};let serial=0;
  await page.route('**/api/parse',route=>route.fulfill({json:{status:'ok',platform:'xiaohongshu',platform_name:'小红书',title:'测试视频 <安全文本>',author:'作者',original_url:JSON.parse(route.request().postData()).url,formats:[{id:'720',label:'720P 视频',quality:'720',direct_url:'https://public.example/video',width:1280,height:720}],gallery:[]}}));
  await page.route('**/api/jobs',route=>{const payload=JSON.parse(route.request().postData());posted.push(payload);const id=String(++serial);jobs[id]={ticks:0};return route.fulfill({status:202,json:{id,status:'running'}});});
  await page.route('**/api/jobs/*',route=>{const id=route.request().url().split('/').pop();if(route.request().method()==='DELETE'){cancelled++;jobs[id].cancelled=true;return route.fulfill({json:{id,status:'cancelled'}});}const j=jobs[id];j.ticks++;return route.fulfill({json:j.cancelled?{id,status:'cancelled'}:j.ticks>=3?{id,status:'ready',filename:'sample.mp4',bytes:2048,download_url:'/api/file/mock.mp4'}:{id,status:'running',progress:{phase:'downloading',percentage:50,downloaded_bytes:1024,total_bytes:2048}}});});
  await page.locator('#urlInput').fill('分享文字 https://www.xiaohongshu.com/explore/test?xsec_token=keep=');await page.locator('#btnSubmit').click();await page.locator('#resultCard').waitFor({state:'visible'});assert((await page.locator('#qualityHint').textContent()).includes('720P'));assert(await page.locator('#mediaTitle').textContent()==='测试视频 <安全文本>');checks.push('actual quality and safe text rendering');
  await page.locator('#filename').fill('我的自定义文件名');await page.locator('input[name=mode][value=audio]').check();assert.equal(await page.locator('#filename').inputValue(),'我的自定义文件名');checks.push('custom filename survives mode changes');await page.locator('#btnDownload').click();await page.locator('.queue-status').filter({hasText:'文件已就绪'}).waitFor();assert(posted[0].is_audio&&posted[0].quality==='audio');checks.push('audio job payload and readiness');
  await page.locator('input[name=mode][value=mute]').check();await page.locator('#btnDownload').click();await page.locator('.queue-item').nth(1).locator('button').filter({hasText:'取消'}).click();await page.locator('.queue-item').nth(1).locator('.queue-status').filter({hasText:'已取消'}).waitFor();assert(posted[1].mute);assert(cancelled>=1);checks.push('mute payload and cancellation');
  await page.locator('input[name=mode][value=video]').check();await page.locator('#urlInput').fill('https://www.xiaohongshu.com/explore/one?xsec_token=a=\nhttps://www.xiaohongshu.com/explore/two?xsec_token=b=');await page.locator('#btnSubmit').click();await page.waitForFunction(()=>[...document.querySelectorAll('.queue-status')].filter(e=>e.textContent.includes('文件已就绪')).length===3);checks.push('multiple links downloaded sequentially');
  await page.screenshot({path:'validation_http/frontend-tasks.png',fullPage:true});
  await page.setViewportSize({width:390,height:844});await page.screenshot({path:'validation_http/frontend-mobile.png',fullPage:true});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));checks.push('mobile layout has no horizontal overflow');assert.equal(errors.length,0);checks.push('no browser script errors');
  if(process.env.UI_ONLY==='1'){console.log(JSON.stringify({passed:true,checks}));return;}await page.unrouteAll({behavior:'wait'});await page.goto(base);await page.locator('#clearFinished').click();
  const url=JSON.parse(fs.readFileSync('validation_http/xhs-user-parse.json','utf8')).original_url;
  await page.locator('#urlInput').fill(url);await page.locator('#btnSubmit').click();await page.locator('#mediaTitle').filter({hasText:'Opus5.5'}).waitFor({timeout:30000});await page.locator('#btnDownload').click();await page.waitForFunction(()=>[...document.querySelectorAll('.queue-status')].some(e=>e.textContent.includes('文件已就绪')||e.closest('.failed')),{},{timeout:120000});assert((await page.locator('.queue-status').textContent()).includes('文件已就绪'),await page.locator('.queue-status').textContent());checks.push('real XHS browser parse -> managed job -> ready');
  const dl=page.waitForEvent('download');await page.locator('.queue-actions button').filter({hasText:'保存文件'}).click();const download=await dl;await download.saveAs('validation_http/frontend-xhs-video.mp4');assert.equal(await download.failure(),null);checks.push('real XHS browser save completed');await page.screenshot({path:'validation_http/frontend-xhs.png',fullPage:true});
  fs.writeFileSync('docs/reports/ACCEPTANCE_FRONTEND.json',JSON.stringify({passed:true,checks,screenshots:['frontend-desktop.png','frontend-tasks.png','frontend-mobile.png','frontend-xhs.png']},null,2));console.log(JSON.stringify({passed:true,checks}));
 }finally{await browser?.close();server.kill();fs.closeSync(log);}
})().catch(e=>{console.error(e);process.exitCode=1;});
