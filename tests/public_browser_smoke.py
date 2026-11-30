"""Real browser/HTTP exercise using a generated fixture, never platform accounts."""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
OUTPUT=ROOT/'.local-server/public-validation'
OUTPUT.mkdir(parents=True,exist_ok=True)

SERVER=r'''
import os,secrets,shutil,time
from pathlib import Path
os.environ.update(FREDDEAZY_MODE='server',FREDDEAZY_PUBLIC='1',ORBIT_API_KEY=secrets.token_hex(32),FREDDEAZY_MIN_FREE_BYTES='0',FREDDEAZY_SECURE_COOKIE='0')
from app.main import app
from app.extractors.base import ParsedResult,StreamFormat
from app.services import download_manager as dm
import app.main as main
async def parse(url):
    return ParsedResult(platform='generic',platform_name='Fixture',title='Public download fixture',original_url=url,formats=[StreamFormat(id='720',label='720P',quality='720',width=1280,height=720,direct_url=url)])
def worker(url,output_path,*args):
    time.sleep(.05)
    result=output_path.replace('%(ext)s','mp4')
    shutil.copyfile(Path(os.environ['FREDDEAZY_DATA_DIR'])/'fixture.mp4',result)
    return result
main.route_and_parse=parse
main.is_safe_url=lambda _:True
dm._run_worker=worker
import uvicorn
uvicorn.run(app,host='127.0.0.1',port=int(os.environ['SMOKE_PORT']),access_log=False)
'''


def main():
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',0));port=listener.getsockname()[1]
    base=f'http://127.0.0.1:{port}'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=green:s=160x90:r=10:d=1',
                    '-c:v','mpeg4','-y',str(OUTPUT/'fixture.mp4')],check=True)
    env={**os.environ,'FREDDEAZY_DATA_DIR':str(OUTPUT),'SMOKE_PORT':str(port)}
    with (OUTPUT/'server.log').open('w',encoding='utf-8') as log:
        server=subprocess.Popen([sys.executable,'-c',SERVER],cwd=ROOT,env=env,stdout=log,stderr=log,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        try:
            for _ in range(100):
                if server.poll() is not None:raise RuntimeError('Preview server exited')
                try:
                    with urllib.request.urlopen(base+'/api/health',timeout=1):break
                except OSError:time.sleep(.1)
            with sync_playwright() as p:
                browser=p.chromium.launch(channel='chrome',headless=True)
                try:
                    context=browser.new_context(viewport={'width':1440,'height':1000},accept_downloads=True)
                    page=context.new_page();errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
                    page.add_init_script("localStorage.setItem('freddeazy.lang','zh-CN')")
                    page.goto(base)
                    page.locator('#publicPolicy').wait_for(state='visible')
                    assert '1 GB' in page.locator('#publicPolicy').inner_text()
                    assert not page.locator('#logoutButton').is_visible()
                    page.screenshot(path=str(OUTPUT/'desktop-light.png'),full_page=True)
                    page.locator('#settingsButton').click();page.locator('#autoSave').uncheck()
                    page.locator('#theme').select_option('dark');page.locator('#closeSettings').click()
                    page.screenshot(path=str(OUTPUT/'desktop-dark.png'),full_page=True)
                    page.locator('#urlInput').fill('https://example.com/public-fixture')
                    page.locator('#btnSubmit').click();page.locator('#resultCard').wait_for(state='visible')
                    with page.expect_response(lambda response:response.url.endswith('/api/jobs') and response.status==202) as response:
                        page.locator('#btnDownload').click()
                    job_id=response.value.json()['id']
                    for _ in range(60):
                        job=context.request.get(base+'/api/jobs/'+job_id).json()
                        if job['status']=='ready':break
                        time.sleep(.1)
                    assert job['status']=='ready',job
                    page.wait_for_function("[...document.querySelectorAll('.queue-status')].some(e=>e.textContent.includes('文件已就绪'))")
                    with page.expect_download() as saved:
                        page.locator('.queue-actions button').filter(has_text='保存文件').click()
                    assert saved.value.failure() is None
                    media=context.request.get(base+job['download_url'])
                    assert media.status==200
                    assert media.body()==(OUTPUT/'fixture.mp4').read_bytes()
                    stranger=browser.new_context();stranger.request.get(base+'/')
                    assert stranger.request.get(base+'/api/jobs/'+job_id).status==404
                    assert stranger.request.delete(base+'/api/jobs/'+job_id).status==404
                    assert stranger.request.get(base+job['download_url']).status==404
                    assert stranger.request.get(base+'/api/diagnostics/recent').status==403
                    stranger.close()
                    page.set_viewport_size({'width':400,'height':844})
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    page.screenshot(path=str(OUTPUT/'mobile-dark.png'),full_page=True)
                    page.locator('#settingsButton').click();page.locator('#theme').select_option('light');page.locator('#closeSettings').click()
                    page.screenshot(path=str(OUTPUT/'mobile-light.png'),full_page=True)
                    assert not errors,errors
                    result={'passed':True,'fixture':'generated 1-second MPEG4','checks':['anonymous page','public policy and hidden logout','parse -> queue -> ready -> browser save and exact HTTP file bytes','foreign session read/cancel/file denied','admin diagnostics denied','light/dark desktop/mobile','no horizontal overflow','no browser exceptions']}
                    (OUTPUT/'result.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
                    print(json.dumps(result))
                finally:browser.close()
        finally:
            server.terminate();server.wait(timeout=15)


if __name__=='__main__':main()
