/* RHTP Core Jalali date input enhancement. DB/API values stay ISO Gregorian. */
(function () {
  'use strict';
  const digits = s => String(s).replace(/[۰-۹٠-٩]/g, c => '۰۱۲۳۴۵۶۷۸۹'.indexOf(c) >= 0 ? '۰۱۲۳۴۵۶۷۸۹'.indexOf(c) : '٠١٢٣٤٥٦٧٨٩'.indexOf(c));
  const pad = n => String(n).padStart(2, '0');
  function g2j(gy, gm, gd) {
    const md=[31,28,31,30,31,30,31,31,30,31,30,31];
    let y=gy-1600,m=gm-1,d=gd-1;
    let n=365*y+Math.floor((y+3)/4)-Math.floor((y+99)/100)+Math.floor((y+399)/400);
    for(let i=0;i<m;i++) n+=md[i];
    if(m>1 && ((gy%4===0&&gy%100!==0)||gy%400===0)) n++;
    n+=d; n-=79;
    const c=Math.floor(n/12053); n%=12053;
    let jy=979+33*c+4*Math.floor(n/1461); n%=1461;
    if(n>=366){jy+=Math.floor((n-1)/365);n=(n-1)%365;}
    let jm,jd;
    if(n<186){jm=1+Math.floor(n/31);jd=1+n%31;}
    else{jm=7+Math.floor((n-186)/30);jd=1+(n-186)%30;}
    return [jy,jm,jd];
  }
  function j2g(jy,jm,jd) {
    const y=jy-979;
    let n=365*y+Math.floor(y/33)*8+Math.floor(((y%33)+3)/4);
    n += jm<=7 ? (jm-1)*31 : 186+(jm-7)*30;
    n += jd-1+79;
    const dt=new Date(Date.UTC(1600,0,1)+n*86400000);
    return [dt.getUTCFullYear(),dt.getUTCMonth()+1,dt.getUTCDate()];
  }
  function parseJ(s) {
    const m=digits(s).trim().match(/^(\d{4})[\/-](\d{1,2})[\/-](\d{1,2})$/);
    if(!m) return null;
    const j=m.slice(1).map(Number); if(j[1]<1||j[1]>12||j[2]<1||j[2]>(j[1]<=6?31:j[1]<=11?30:30)) return null;
    const g=j2g(...j), back=g2j(...g);
    if(back.some((v,i)=>v!==j[i])) return null;
    return g.map(pad).join('-').replace(/^(\d{4})-(\d{2})-(\d{2})$/,'$1-$2-$3');
  }
  function isoToJ(s) {
    const m=String(s||'').match(/^(\d{4})-(\d{2})-(\d{2})(.*)$/); if(!m) return s||'';
    const j=g2j(+m[1],+m[2],+m[3]); return `${j[0]}/${pad(j[1])}/${pad(j[2])}${m[4]||''}`;
  }
  const monthNames=['فروردین','اردیبهشت','خرداد','تیر','مرداد','شهریور','مهر','آبان','آذر','دی','بهمن','اسفند'];
  function createPicker(input) {
    const pop=document.createElement('div'); pop.className='rhtp-jalali-picker'; pop.hidden=true;
    pop.innerHTML='<div class="rjp-head"><button type="button" data-step="-1" aria-label="ماه قبل">‹</button><strong></strong><button type="button" data-step="1" aria-label="ماه بعد">›</button></div><div class="rjp-week"><span>ش</span><span>ی</span><span>د</span><span>س</span><span>چ</span><span>پ</span><span>ج</span></div><div class="rjp-days"></div>';
    document.body.appendChild(pop);
    let viewYear=1403,viewMonth=1;
    function draw(){
      pop.querySelector('strong').textContent=monthNames[viewMonth-1]+' '+viewYear;
      const grid=pop.querySelector('.rjp-days'); grid.innerHTML='';
      const first=j2g(viewYear,viewMonth,1), dow=(new Date(Date.UTC(first[0],first[1]-1,first[2])).getUTCDay()+1)%7;
      for(let i=0;i<dow;i++){const blank=document.createElement('span');blank.className='rjp-empty';grid.appendChild(blank);}
      let max=31;
      if(viewMonth>6&&viewMonth<12) max=30;
      if(viewMonth===12){max=30; if(!parseJ(`${viewYear}/12/30`))max=29;}
      for(let d=1;d<=max;d++){
        const b=document.createElement('button');b.type='button';b.textContent=d;
        b.addEventListener('click',()=>{const time=(input.value.match(/[ T]\d{1,2}:\d{2}(?::\d{2})?/)||[''])[0];input.value=`${viewYear}/${pad(viewMonth)}/${pad(d)}${time}`;input.dispatchEvent(new Event('change',{bubbles:true}));pop.hidden=true;});grid.appendChild(b);
      }
    }
    pop.querySelectorAll('[data-step]').forEach(b=>b.addEventListener('click',()=>{viewMonth+=Number(b.dataset.step);if(viewMonth<1){viewMonth=12;viewYear--;}if(viewMonth>12){viewMonth=1;viewYear++;}draw();}));
    function open(){const m=digits(input.value).match(/(\d{4})\/(\d{2})\/(\d{2})/);if(m){viewYear=+m[1];viewMonth=+m[2];}else{const now=new Date(),j=g2j(now.getFullYear(),now.getMonth()+1,now.getDate());viewYear=j[0];viewMonth=j[1];}draw();const r=input.getBoundingClientRect();pop.style.top=(window.scrollY+r.bottom+5)+'px';pop.style.left=Math.max(8,Math.min(window.scrollX+r.left,window.scrollX+window.innerWidth-pop.offsetWidth-8))+'px';pop.hidden=false;}
    input.addEventListener('focus',open);input.addEventListener('click',open);
    document.addEventListener('mousedown',e=>{if(e.target!==input&&!pop.contains(e.target))pop.hidden=true;});
    return pop;
  }
  function enhance(input){
    if(input.dataset.jalaliReady) return;
    const originalType=input.type;
    if(originalType!=='date'&&originalType!=='datetime-local') return;
    input.dataset.jalaliReady='1';input.dataset.originalType=originalType;
    input.type='text';input.autocomplete='off';input.placeholder=originalType==='date'?'۱۴۰۵/۰۱/۰۱':'۱۴۰۵/۰۱/۰۱ ۱۲:۳۰';input.inputMode='numeric';input.classList.add('jalali-date-input');
    input.value=isoToJ(input.value);
    if(originalType==='datetime-local') input.placeholder='۱۴۰۵/۰۱/۰۱ ۱۲:۳۰';
    createPicker(input);
  }
  function convertForSubmit(form){
    form.querySelectorAll('[data-jalali-ready="1"]').forEach(input=>{
      const type=input.dataset.originalType, raw=digits(input.value).trim();
      if(!raw){input.value='';return;}
      if(type==='date'){const iso=parseJ(raw);if(iso)input.value=iso;}
      else {
        const m=raw.match(/^(\d{4}[\/-]\d{1,2}[\/-]\d{1,2})[ T](\d{1,2}:\d{2})(?::(\d{2}))?$/);
        if(m){const iso=parseJ(m[1]);if(iso)input.value=iso+'T'+m[2].padStart(5,'0')+(m[3]?':'+m[3]:'');}
      }
    });
  }
  document.addEventListener('DOMContentLoaded',()=>{
    document.querySelectorAll('input[type="date"],input[type="datetime-local"]').forEach(enhance);
    document.querySelectorAll('form').forEach(f=>f.addEventListener('submit',()=>convertForSubmit(f)));
  });
  window.RHTPJalali={gregorianToJalali:g2j,jalaliToGregorian:j2g,parseDate:parseJ};
})();
