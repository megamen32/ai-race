'use strict';
(() => {
  const chartData = JSON.parse(document.getElementById('article-chart-data').textContent);
  const ru = (n, digits=2) => n.toLocaleString('ru-RU', {minimumFractionDigits:digits, maximumFractionDigits:digits});
  const signed = (n, digits=2) => `${n >= 0 ? '+' : '−'}${ru(Math.abs(n), digits)}`;
  const tocDetails=document.getElementById('toc-details');
  if(tocDetails){const narrow=matchMedia('(max-width:760px)');const sync=()=>{tocDetails.open=!narrow.matches;};sync();narrow.addEventListener('change',sync);}
  const bottleneck=document.getElementById('bottleneck-figure');
  if(bottleneck){
    const sliders=[...bottleneck.querySelectorAll('input[type=range]')];
    const update=()=>{const values=sliders.map(x=>Number(x.value));sliders.forEach(x=>{bottleneck.querySelector(`[data-capacity="${x.dataset.resource}"]`).textContent=x.value;});const count=Math.min(...values);bottleneck.querySelector('[data-running]').textContent=String(count);bottleneck.querySelectorAll('[data-capacity-lane]').forEach(lane=>{const amount=Number(bottleneck.querySelector('[data-resource="'+lane.dataset.capacityLane+'"]').value);lane.querySelectorAll('i').forEach((el,i)=>{el.classList.toggle('filled',i<amount);el.classList.toggle('active-output',i<count);});});const noun=count===1?'дата-центр':count>=2&&count<=4?'дата-центра':'дата-центров';bottleneck.querySelector('[data-running-label]').textContent=`${noun} можно запустить`;};
    sliders.forEach(s=>s.addEventListener('input',update));update();
  }
  const control = document.getElementById('control-figure');
  if(control){
    const buttons=[...control.querySelectorAll('[data-control-state]')];
    const update=(after)=>{
      const shares=after?[4,4,2]:[5,3,2];
      [...control.querySelectorAll('.control-piece')].forEach((el,i)=>{el.style.width=`${shares[i]*10}%`;el.querySelector('span').textContent=String(shares[i]);});
      const withoutA=shares[1]+shares[2];control.querySelector('[data-coalition-support]').textContent=`${withoutA} из 6 нужных голосов`;control.querySelector('[data-coalition-fill]').style.width=`${withoutA*10}%`;control.querySelector('[data-coalition-status]').textContent=withoutA>=6?'Без А хватает голосов. А теряет возможность единолично блокировать.':'Без А не хватает голосов. А может единолично блокировать.';
      control.querySelector('[data-control-index]').textContent=ru(shares.reduce((s,n)=>s+(n/10)**2,0));
      control.querySelector('[data-control-description]').textContent=after?'После проекта: А = 4, Б = 4, В = 2 единицы контроля.':'До проекта: А = 5, Б = 3, В = 2 единицы контроля.';
      buttons.forEach(b=>b.setAttribute('aria-pressed',String((b.dataset.controlState==='after')===after)));
    };
    buttons.forEach(b=>b.addEventListener('click',()=>update(b.dataset.controlState==='after')));
    update(false);
  }
  const veto=document.getElementById('veto-figure');
  if(veto){
    const slider=veto.querySelector('input');
    const update=()=>{
      const lambda=Number(slider.value), gain=chartData.veto.intercept+chartData.veto.slope*lambda;
      veto.querySelector('[data-lambda]').textContent=ru(lambda);
      const out=veto.querySelector('[data-gain]'); out.textContent=signed(gain,3);out.classList.toggle('negative',gain<0);out.classList.toggle('positive',gain>=0);
      const circle=veto.querySelector('[data-veto-point]'); circle.setAttribute('cx',String(55+lambda/2*530));circle.setAttribute('cy',String(24+(.5-gain)/1.2*200));circle.style.fill=gain<0?'var(--red)':'var(--green)';
      veto.querySelector('[data-decision]').textContent=gain<0?'При этой цене влияния решающий участник выбирает отказ.':'При этой цене влияния проект даёт решающему участнику неотрицательный выигрыш.';
    };
    slider.addEventListener('input',update);update();
  }
  const rules=document.getElementById('rules-figure');
  if(rules){
    const buttons=[...rules.querySelectorAll('[data-rule-gain]')];
    const update=(b)=>{
      buttons.forEach(x=>x.setAttribute('aria-pressed',String(x===b)));
      const cell=chartData.cells.find(cell=>cell.horizon===Number(b.dataset.horizon)&&cell.fee*100===Number(b.dataset.cost));
      rules.querySelector('[data-rule-output]').textContent=cell.label;
      rules.querySelector('[data-rule-note]').textContent=cell.note;
    };
    buttons.forEach(b=>b.addEventListener('click',()=>update(b)));
    update(buttons.find(b=>Number(b.dataset.horizon)===chartData.defaultHorizon&&Number(b.dataset.cost)===chartData.defaultFee*100));
  }
  const countries=document.getElementById('countries-figure');
  if(countries){
    const buttons=[...countries.querySelectorAll('[data-country-mode]')];
    const update=(mode)=>{
      const growth=mode==='growth';
      countries.querySelectorAll('[data-country-value]').forEach(el=>{const x=Number(el.dataset.countryValue);el.textContent=growth?`${signed((x-1)*100,1)}%`:`×${ru(x,3)}`;});
      buttons.forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.countryMode===mode)));
      countries.querySelector('[data-country-caption]').textContent=growth?'Подписи показывают прирост к старту. Длина полос остаётся в долях начального ВВП.':'Начальный ВВП каждой страны принят за 1. Пунктир отмечает стартовый уровень.';
    };
    buttons.forEach(b=>b.addEventListener('click',()=>update(b.dataset.countryMode)));update('multiple');
  }
  const headings=[...document.querySelectorAll('.article h2[id]')];
  const tocLinks=[...document.querySelectorAll('.toc a')];
  const syncNavigation=()=>{
    const offset=matchMedia('(max-width:760px)').matches?100:170;
    const target=[...headings].reverse().find(h=>h.getBoundingClientRect().top<=offset)??headings[0];
    if(target)tocLinks.forEach(a=>{const active=a.hash===`#${target.id}`;a.classList.toggle('active',active);if(active)a.setAttribute('aria-current','location');else a.removeAttribute('aria-current');});
  };
  tocLinks.forEach(a=>a.addEventListener('click',()=>{if(matchMedia('(max-width:760px)').matches&&tocDetails)tocDetails.open=false;}));
  const progress=document.querySelector('.read-progress');
  let queued=false;
  const updateScroll=()=>{syncNavigation();const max=document.documentElement.scrollHeight-window.innerHeight;progress.style.width=`${max>0?Math.min(100,window.scrollY/max*100):0}%`;queued=false;};
  window.addEventListener('scroll',()=>{if(!queued){queued=true;requestAnimationFrame(updateScroll);}},{passive:true});updateScroll();
})();
