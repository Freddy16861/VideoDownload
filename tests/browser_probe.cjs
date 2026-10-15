// Optional anonymous browser fallback. Every HTTP connection uses a checked,
// pinned IPv4 address; no daily browser profile or cookie extraction.
const { chromium } = require('../.backend-tools/node_modules/playwright-core');
const dns = require('node:dns').promises;
const http = require('node:http');
const https = require('node:https');
function publicIP(ip) {
  const a = ip.split('.').map(Number);
  return a.length === 4 && a.every(n=>n>=0&&n<=255) && ![0,10,127].includes(a[0]) && a[0]<224 &&
    !(a[0]===169&&a[1]===254) && !(a[0]===172&&a[1]>=16&&a[1]<=31) && !(a[0]===192&&a[1]===168) &&
    !(a[0]===100&&a[1]>=64&&a[1]<=127) && !(a[0]===198&&(a[1]===18||a[1]===19));
}
async function relay(request) {
  const u = new URL(request.url());
  if (!['http:','https:'].includes(u.protocol) || u.username || u.password || (u.port && !['80','443'].includes(u.port))) throw Error('forbidden URL');
  const addresses = await dns.lookup(u.hostname,{family:4,all:true});
  if (!addresses.length || addresses.some(a=>!publicIP(a.address))) throw Error('private target');
  const headers = await request.allHeaders();
  return new Promise((resolve,reject)=> {
    const client = u.protocol==='https:'?https:http;
    const req = client.request(u,{method:request.method(),headers,family:4,autoSelectFamily:false,
      lookup:(host,options,callback)=>callback(null,addresses[0].address,4)},res=> {
      let size=0;const chunks=[];
      res.on('data',chunk=> {size+=chunk.length;if(size>8*1024*1024){req.destroy(Error('resource too large'));return;}chunks.push(chunk);});
      res.on('end',()=>resolve({status:res.statusCode,headers:res.headers,body:Buffer.concat(chunks)}));
      res.on('error',reject);
    });
    req.setTimeout(10000,()=>req.destroy(Error('resource timeout')));
    req.on('error',reject);req.end(request.postDataBuffer()||undefined);
  });
}
(async()=> {
  const target = process.argv[2];
  const browser = await chromium.launch({executablePath:process.env.ORBIT_CHROME || 'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true,args:['--disable-background-networking','--disable-component-update']});
  try {
    const context = await browser.newContext({viewport:{width:1280,height:720},serviceWorkers:'block'});
    const page = await context.newPage();
    await page.routeWebSocket('**/*', socket=>socket.close());
    await page.route('**/*',async route=> {
      try {
        const req=route.request();
        if (['image','font','media'].includes(req.resourceType())) return await route.abort();
        const response=await relay(req);
        const headers={};
        for (const [key,value] of Object.entries(response.headers)) if (value!==undefined) headers[key]=Array.isArray(value)?value.join('\n'):String(value);
        await route.fulfill({status:response.status,headers,body:response.body});
      } catch(error) {console.error(new URL(route.request().url()).hostname + ': ' + String(error));await route.abort().catch(()=>{});}
    });
    const candidates=[];
    page.on('response',async response=> {
      if (/aweme.*detail|feed|note\/|photo/.test(response.url()) && /json/.test(response.headers()['content-type']||'')) {
        try {candidates.push(await response.json());} catch {}
      }
    });
    await page.goto(target,{waitUntil:'domcontentloaded',timeout:25000});
    await page.waitForTimeout(10000);
    const state=await page.evaluate(()=> ({router:window._ROUTER_DATA||null,xhs:window.__INITIAL_STATE__?.note?.noteDetailMap||null,apollo:window.__APOLLO_STATE__||null}));
    if (process.argv[3]) {
      // Diagnostic-only anonymous context; never use an existing browser profile.
      const fingerprint=await page.evaluate(()=>({user_agent:navigator.userAgent,browser_platform:navigator.platform,
        screen_width:screen.width,screen_height:screen.height}));
      const cookies=(await context.cookies()).filter(c=>c.domain==='douyin.com'||c.domain.endsWith('.douyin.com'));
      require('node:fs').writeFileSync(process.argv[3],JSON.stringify({fingerprint,cookies}),{mode:0o600});
      console.log(JSON.stringify({cookie_names:cookies.map(c=>c.name)}));
    } else console.log(JSON.stringify({url:page.url(),title:await page.title(),state,candidates}));
  } finally {await browser.close();}
})().catch(error=>{console.error(String(error));process.exitCode=1;});

