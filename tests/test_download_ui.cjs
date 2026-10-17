const test=require('node:test');const assert=require('node:assert/strict');
const ui=require('../app/static/reliability.js');
test('recovery states tell users what is happening',()=>{
 for(const phase of ['retrying','switching_source','refreshing'])assert.match(ui.progress({phase,retry_in_seconds:5}),/5 秒/);
 assert.match(ui.progress({phase:'validating'}),/检查文件/);
});
test('error messages include an action and support old servers',()=>{
 assert.equal(ui.message('旧版错误'),'旧版错误');
 assert.equal(ui.message({message:'连接中断',action:'重试'}),'连接中断。重试');
});
test('diagnostics cannot copy URLs, cookies, signed query or raw errors',()=>{
 const text=ui.diagnostic({url:'https://secret?token=secret',error:'Cookie: secret',headers:{Cookie:'secret'},jobId:'job',mode:'video',quality:'720',errorInfo:{code:'network',phase:'downloading',message:'secret'}},{revision:'abc',dirty:false},'test');
 assert.doesNotMatch(text,/secret|Cookie|https/);assert.equal(JSON.parse(text).revision,'abc');
});

test('resource admission wait is visible',()=>assert.match(ui.progress({phase:'waiting_resources'}),/等待临时存储资源/));
