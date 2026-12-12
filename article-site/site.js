'use strict';
(() => {
  const ru = (n, digits=2) => n.toLocaleString('ru-RU', {minimumFractionDigits:digits, maximumFractionDigits:digits});
  const signed = (n, digits=2) => `${n >= 0 ? '+' : '−'}${ru(Math.abs(n), digits)}`;
  const tocDetails=document.getElementById('toc-details');
  if(tocDetails){const narrow=matchMedia('(max-width:760px)');const sync=()=>{tocDetails.open=!narrow.matches;};sync();narrow.addEventListener('change',sync);}
  const bottleneck=document.getElementById('bottleneck-figure');
  if(bottleneck){
    const sliders=[...bottleneck.querySelectorAll('input[type=range]')];
    const update=()=>{const values=sliders.map(x=>Number(x.value));sliders.forEach(x=>{bottleneck.querySelector(`[data-capacity="${x.dataset.resource}"]`).textContent=x.value;});const count=Math.min(...values);bottleneck.querySelector('[data-running]').textContent=String(count);const noun=count===1?'дата-центр':count>=2&&count<=4?'дата-центра':'дата-центров';bottleneck.querySelector('[data-running-label]').textContent=`${noun} можно запустить`;};
    sliders.forEach(s=>s.addEventListener('input',update));update();
  }
  const control = document.getElementById('control-figure');
  if(control){
    const buttons=[...control.querySelectorAll('[data-control-state]')];
    const update=(after)=>{
      const shares=after?[4,4,2]:[5,3,2];
      [...control.querySelectorAll('.control-piece')].forEach((el,i)=>{el.style.width=`${shares[i]*10}%`;el.querySelector('span').textContent=String(shares[i]);});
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
      const lambda=Number(slider.value), gain=.45083-.51927*lambda;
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
      const gain=Number(b.dataset.ruleGain),h=Number(b.dataset.horizon),c=Number(b.dataset.cost);
      rules.querySelector('[data-rule-output]').textContent=gain===0?'0%':`${signed(gain,(gain===2.065||gain===.015)?3:2)}%`;
      let note=`Оценка проекта: ${h} лет. Цена изменения: ${c}% бюджета. `;
      if(h===12&&c===0)note+='На 4096 новых траекториях: интервал 1,93–2,20%.';
      else if(h===24&&c===0)note+='Разница неотличима от шума расчёта.';
      else if(gain===0)note+='Лучшим выбрано постоянное правило.';
      else if(h===6&&c>0)note+='Расход меняет поведение участников. Это не доказательство пользы лишних затрат.';
      else note+='Условное общее правило сравнивается с лучшим постоянным.';
      rules.querySelector('[data-rule-note]').textContent=note;
    };
    buttons.forEach(b=>b.addEventListener('click',()=>update(b)));
    update(buttons.find(b=>b.dataset.horizon==='12'&&b.dataset.cost==='0'));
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
  if('IntersectionObserver' in window){
    const visible=new Set();
    const observer=new IntersectionObserver(entries=>{
      entries.forEach(e=>e.isIntersecting?visible.add(e.target):visible.delete(e.target));
      const target=headings.find(h=>visible.has(h));
      if(target)tocLinks.forEach(a=>a.classList.toggle('active',a.hash===`#${target.id}`));
    },{rootMargin:'-70px 0px -65% 0px',threshold:0});
    headings.forEach(h=>observer.observe(h));
  }
  const progress=document.querySelector('.read-progress');
  let queued=false;
  const updateScroll=()=>{const max=document.documentElement.scrollHeight-window.innerHeight;progress.style.width=`${max>0?Math.min(100,window.scrollY/max*100):0}%`;queued=false;};
  window.addEventListener('scroll',()=>{if(!queued){queued=true;requestAnimationFrame(updateScroll);}},{passive:true});updateScroll();
})();
