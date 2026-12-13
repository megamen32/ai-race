#!/usr/bin/env python3
"""Exercise the actual page in an isolated headless Chrome, without network."""
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest

ROOT=Path(__file__).resolve().parents[1]
CHROME=shutil.which('google-chrome') or shutil.which('chromium') or shutil.which('chromium-browser')
HARNESS=r"""
<script>
(function(){
  function check(condition,message){if(!condition)throw Error(message)}
  function change(id,value){const e=document.getElementById(id);e.value=value;e.dispatchEvent(new Event('change'))}
  function run(){
    if(!document.querySelector('#rule-cards .coal-rule'))return;
    try{
      check(document.querySelectorAll('#rule-cards .coal-rule').length===3,'three rules');
      change('objective','catastrophe');change('metric','catastrophe');
      check(document.querySelector('#risk-note').textContent.includes('Уилсона'),'risk interval');
      const riskDifferences=Object.values(active.objectives.catastrophe.H_minus);
      if(riskDifferences.some(ci=>ci.estimate===0&&ci.lower===0&&ci.upper===0)){
        check(document.querySelector('#intervals').textContent.includes('наблюдаемая разность'),'zero risk difference is descriptive');
        check(document.querySelector('#intervals').textContent.includes('равенство вероятностей не установлено'),'degenerate risk interval is not equality proof');
        check(!document.querySelector('#intervals').textContent.includes('0 [0; 0] п. п.'),'no unqualified zero-width probability interval');
      }
      check(document.querySelectorAll('#regime-chart .coal-bar').length===3,'three risk bars');
      check(![...document.querySelectorAll('#map button:not(:disabled)')].some(b=>!b.textContent.trim()),'risk map values');
      check(!document.querySelector('#regime-chart').textContent.includes('NaN'),'finite values');
      change('objective','p5');change('metric','p5_gdp');
      const map=document.querySelector('#map button:not(:disabled)');check(map,'clickable map');map.click();
      check(document.querySelector('#selection').textContent.includes('траекторий'),'case selected');
      if(document.querySelector('#turn-chart svg')){
        change('turn-count','10');
        check(document.querySelectorAll('#turn-chart polyline').length===3,'turn curves');
      }
      if(document.querySelector('#turn-crossings table')){
        check(document.querySelectorAll('#turn-crossings table tr').length===5,'four paired turn schedules');
        check(document.querySelector('#turn-crossings').textContent.includes('34'),'simultaneous course family');
      }
      if(document.querySelector('#purge-map button')){
        change('purge-m','4');
        check(document.querySelectorAll('#purge-map button').length===9,'purge cost grid');
        document.querySelector('#purge-map button').click();
        check(document.querySelector('#purge-detail').textContent.includes('без поправки'),'purge inference scope');
      }
      if(!document.getElementById('ablation').disabled){
        check(document.querySelectorAll('#ablation-chart .coal-bar').length===6,'ablation comparison');
      }
      if(!document.getElementById('duel-objective').disabled){
        check(document.querySelectorAll('#duel-matrix td').length===9,'duel 3×3 matrix');
        change('duel-objective','race');
        check(document.querySelector('#duel-notes').textContent.includes('отклонений'),'duel deviations');
      }
      if(!document.getElementById('country-case').disabled){
        change('compensation','false');
        check(document.querySelectorAll('#country-chart .coal-bar').length===2,'country comparison');
        check(document.querySelector('#country-compensation').textContent.includes('включено'),'explicit compensation effect');
        change('country-metric','mean_W');
        check(document.querySelector('#country-interval').textContent.includes('с поправкой'),'country interval');
        check(document.querySelector('#country-interval').textContent.includes('п. п.'),'probability differences in percentage points');
        change('country-metric','mean_capture');
        check(document.querySelector('#country-interval').textContent.includes('se=0'),'country capture scope');
      }
      if(!document.getElementById('bridge-window').disabled){
        change('bridge-window','6');change('bridge-focus','false');
        check(document.querySelectorAll('#bridge-chart .coal-bar').length===3,'three transferred execution rules');
        check(document.querySelector('#bridge-intervals').textContent.includes('Уилсона'),'bridge uncertainty');
      }
      check(document.documentElement.scrollWidth<=document.documentElement.clientWidth+2,'horizontal overflow');
      document.body.setAttribute('data-coalition-test','PASS');
    }catch(e){document.body.setAttribute('data-coalition-test','FAIL '+e.message)}
  }
  const timer=setInterval(()=>{run();if(document.body.hasAttribute('data-coalition-test'))clearInterval(timer)},100)
})();
</script>
"""
class Quiet(SimpleHTTPRequestHandler):
    def log_message(self,*_): pass

@unittest.skipUnless(CHROME,'Chrome not installed')
class CoalitionBrowserTests(unittest.TestCase):
    def test_desktop_and_mobile(self):
        src=ROOT/'v10-site'
        if not (src/'coalition/data.json').exists():
            self.skipTest('Generated revised-model snapshot absent')
        with tempfile.TemporaryDirectory(prefix='ai-race-ui-') as name:
            tmp=Path(name)
            shutil.copytree(src,tmp/'site')
            page=tmp/'site/coalition/index.html'
            page.write_text(page.read_text().replace('</body>',HARNESS+'</body>'))
            server=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=str(tmp/'site')))
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                for size in ('1280,900','390,844'):
                    with self.subTest(size=size):
                        args=[CHROME,'--headless=new','--disable-gpu','--disable-dev-shm-usage',
                              '--no-first-run','--no-default-browser-check','--no-sandbox',
                              '--disable-background-networking','--disable-extensions',
                              '--window-size='+size,'--user-data-dir='+str(tmp/('profile-'+size)),
                              '--virtual-time-budget=7000','--dump-dom',
                              f'http://127.0.0.1:{server.server_port}/coalition/']
                        result=subprocess.run(args,capture_output=True,text=True,timeout=40)
                        self.assertEqual(result.returncode,0,result.stderr[-2000:])
                        self.assertIn('data-coalition-test="PASS"',result.stdout,
                                      result.stdout[result.stdout.find('data-coalition-test='):][:500] or result.stderr[-1500:])
            finally: server.shutdown();server.server_close();thread.join(timeout=3)
if __name__=='__main__':unittest.main()
