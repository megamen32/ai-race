'use strict';
(() => {
  const tocDetails=document.getElementById('toc-details');
  if(tocDetails){const narrow=matchMedia('(max-width:760px)');const sync=()=>{tocDetails.open=!narrow.matches;};sync();narrow.addEventListener('change',sync);}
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
