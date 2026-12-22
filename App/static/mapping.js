(() => {
  const form=document.querySelector('#map');
  if(!form) return;
  const widths=JSON.parse(document.querySelector('#widths').textContent);
  function refresh(){
    let n=0;
    form.querySelectorAll('select[name^=role]').forEach(role=>{
      const vote=role.value==='vote';
      if(vote) n++;
      role.closest('tr').querySelectorAll('input').forEach(input=>input.hidden=!vote);
    });
    document.querySelector('#experimental').hidden=!(widths[form.elements.branch.value]||[]).includes(n);
  }
  refresh();
  form.addEventListener('change',refresh);
  form.addEventListener('submit',()=>form.querySelectorAll('button').forEach(btn=>btn.style.pointerEvents='none'));
})();
