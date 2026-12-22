(() => {
 const links=document.querySelectorAll('.result-tabs a');
 function show(){
 const tab=Array.from(links).find(x=>x.hash===location.hash)||links[0];
 for(const link of links){
   if(link===tab) link.setAttribute('aria-current','page');else link.removeAttribute('aria-current');
 }
 for(const panel of document.querySelectorAll('[data-panel]'))panel.hidden=panel.dataset.panel!==tab.hash.slice(1);
 if(tab.hash==='#overview' && window.Plotly){
   document.querySelectorAll('.js-plotly-plot').forEach(el=>Plotly.Plots.resize(el));
 }
 }
 show();window.addEventListener('hashchange',()=>{show();window.scrollTo(0,0)});
 const inspect=document.getElementById('inspect');
 function section(name,value){
 const box=document.createElement('details'),head=document.createElement('summary');
 head.textContent=name+(Array.isArray(value)?' · '+value.length:'');
 box.append(head);
 box.addEventListener('toggle',()=>{
   if(!box.open){box.querySelector('pre')?.remove();return}
   const pre=document.createElement('pre');
   pre.textContent=JSON.stringify(value,null,2);box.append(pre)
 });
 return box;
 }
 inspect.addEventListener('click',async()=>{
   const area=document.getElementById('raw');
   inspect.disabled=true;area.textContent='Проверяем целостность…';
   try{
    const response=await fetch(document.getElementById('raw-link').href);
    if(!response.ok)throw Error();
    const {snapshot,phases,...meta}=await response.json();
    area.replaceChildren(section('Метаданные и контрольные суммы',meta),section('Версия входных данных',snapshot));
    for(const [phase,fields] of Object.entries(phases)){
     const h=document.createElement('h3');h.textContent=phase;area.append(h);
     for(const [key,value] of Object.entries(fields))area.append(section(key,value));
    }
    inspect.hidden=true
   }catch{area.textContent='Данные недоступны. Обновите страницу и проверьте доступ к результату.';inspect.disabled=false}
 });
})();
