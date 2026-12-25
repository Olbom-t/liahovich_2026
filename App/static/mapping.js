(() => {
  const form=document.querySelector('#map');
  if(!form) return;
  const widths=JSON.parse(document.querySelector('#widths').textContent);
  function refresh(){
    const kind = form.elements.kind.value;
    const restricted = ['governor','legislature'].includes(kind);
    document.querySelector('#route-help').textContent=restricted
      ? 'Доступны аудит и сохранение одной секции. Запуск на новых кампаниях пока закрыт.'
      : 'Разные секции, туры и округа импортируйте отдельно. ' +
         (kind==='president' ? 'Процедура I · 12.0-D' : kind==='duma' ? 'Процедура II · дерево Хеллингера и G3' : '');
    form.querySelector('[value=analyze]').hidden=restricted;
    form.querySelectorAll('select[name^=role]').forEach(role=>{
      const vote=role.value==='vote';

      role.closest('tr').querySelectorAll('input').forEach(input=>input.hidden=!vote);
    });
    const fields = form.querySelectorAll('select[name^=role]');
    const roles = Array.from(fields, x=>x.value);
    for(const [id,show] of [['trusted',roles.includes('total')],['anonymous',!roles.includes('id')],['calculated',!roles.includes('total')]]){
      const label=document.getElementById(id);
      label.classList.toggle('d-none',!show);
      label.classList.toggle('d-block',show);
      const box=label.querySelector('input');
      if(box) box.required=show;
    }
    const ids=[], votes=[], skipped=[];
    roles.forEach((role,i)=>{
      const index=fields[i].name.slice(4);
      const n=Number(index)+1;
      if(role==='id') ids.push(n);
      if(role==='skip') skipped.push(n);
      if(role==='vote') votes.push([form.elements['order'+index].value,form.elements['name'+index].value || 'Столбец '+n]);
    });
    const sequence=votes.sort((a,b)=>Number(a[0])-Number(b[0])).map(([i,label])=>(i||'?')+'. '+label);
    document.getElementById('selection').textContent='УИК · '+(ids.length?'столбец '+ids.join(', '):'внутренний номер строки')+
      ' · Пропущено столбцов '+skipped.length+' · Позиций с голосами '+votes.length+
      (sequence.length?' · '+sequence.join(' → '):' · Выберите роли в таблице ниже.');
    document.querySelector('#experimental').hidden=!(widths[kind]||[]).includes(Number(form.elements.expected.value));
  }
  form.elements.kind.addEventListener('change',()=>{
    const kind = form.elements.kind.value;
    form.elements.section.value=kind ? (['president','governor'].includes(kind) ? 'candidate':'list'):'';
  });
  refresh();
  form.addEventListener('change',refresh);
  form.addEventListener('submit',()=>form.querySelectorAll('button').forEach(btn=>btn.style.pointerEvents='none'));
})();
