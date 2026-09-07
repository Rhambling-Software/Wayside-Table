<script>
(function(){
  var AUD = {{AUDIENCE_JSON}};
  var KEYS = {{KEYS_JSON}};
  var form = document.getElementById('fb');
  var status = document.getElementById('status');
  var saveBtn = document.getElementById('savebtn');
  var copyBtn = document.getElementById('copybtn');
  var db = null, docRef = null, dirty = false, timer = null;

  function rid(){
    try{
      var k = 'qb-feedback-id-' + AUD;
      var v = localStorage.getItem(k);
      if(!v){ v = Math.random().toString(36).slice(2,10) + Date.now().toString(36); localStorage.setItem(k, v); }
      return v;
    }catch(e){ return 'anon-' + Math.random().toString(36).slice(2,10); }
  }
  function collect(){
    var d = {audience: AUD, name: (form.name.value||'').trim(), ratings:{}, comments:{}, top:[], answers:{}, updatedAt: new Date().toISOString(), version: 2};
    KEYS.forEach(function(k){
      var r = form.querySelector('input[name="rate-'+k+'"]:checked');
      if(r) d.ratings[k] = Number(r.value);
      var c = form.querySelector('textarea[name="comment-'+k+'"]');
      if(c && c.value.trim()) d.comments[k] = c.value.trim();
    });
    form.querySelectorAll('input[name="top"]:checked').forEach(function(i){ d.top.push(i.value); });
    form.querySelectorAll('textarea[data-q]').forEach(function(t){ if(t.value.trim()) d.answers[t.getAttribute('data-q')] = t.value.trim(); });
    return d;
  }
  function fill(d){
    if(!d) return;
    if(d.name) form.name.value = d.name;
    KEYS.forEach(function(k){
      if(d.ratings && d.ratings[k] != null){ var r = form.querySelector('input[name="rate-'+k+'"][value="'+d.ratings[k]+'"]'); if(r) r.checked = true; }
      if(d.comments && d.comments[k]){ var c = form.querySelector('textarea[name="comment-'+k+'"]'); if(c) c.value = d.comments[k]; }
    });
    (d.top||[]).forEach(function(v){ var i = form.querySelector('input[name="top"][value="'+v+'"]'); if(i) i.checked = true; });
    Object.keys(d.answers||{}).forEach(function(q){ var t = form.querySelector('textarea[data-q="'+q+'"]'); if(t) t.value = d.answers[q]; });
    markChips();
  }
  function markChips(){
    KEYS.forEach(function(k){
      var a = document.querySelector('nav.chips a[data-k="'+k+'"]');
      if(!a) return;
      var r = form.querySelector('input[name="rate-'+k+'"]:checked');
      a.classList.toggle('done', !!r);
    });
  }
  function setStatus(t, cls){ status.textContent = t; status.className = 'status' + (cls ? ' ' + cls : ''); }
  function limitTops(){
    var checked = form.querySelectorAll('input[name="top"]:checked');
    form.querySelectorAll('input[name="top"]').forEach(function(i){ i.disabled = !i.checked && checked.length >= 2; });
  }
  async function save(explicit){
    var d = collect();
    if(!d.name){ if(explicit){ setStatus('Add your name at the bottom so the answers can be saved.', 'bad'); form.name.focus(); } return; }
    if(!db){ setStatus('Saving is unavailable here. Use "Copy my answers" and send them to Ryan.', 'bad'); copyBtn.hidden = false; return; }
    try{
      await docRef.set(d);
      dirty = false;
      var t = new Date();
      setStatus('Saved ' + t.toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'}) + ' as ' + d.name, 'ok');
    }catch(e){
      setStatus('Could not save (' + (e && e.code ? e.code : 'error') + '). Use "Copy my answers".', 'bad');
      copyBtn.hidden = false;
    }
  }
  function scheduleSave(){
    dirty = true; markChips(); limitTops();
    setStatus('Unsaved changes');
    clearTimeout(timer); timer = setTimeout(function(){ save(false); }, 1500);
  }
  form.addEventListener('input', scheduleSave);
  form.addEventListener('change', scheduleSave);
  saveBtn.addEventListener('click', function(){ save(true); });
  copyBtn.addEventListener('click', function(){
    var d = collect();
    var lines = ['Quest Board redesign feedback (' + AUD + ') — ' + (d.name||'(no name)')];
    KEYS.forEach(function(k){ if(d.ratings[k]!=null || d.comments[k]) lines.push(k + ': ' + (d.ratings[k]!=null ? d.ratings[k] + '/5' : '—') + (d.comments[k] ? ' · ' + d.comments[k] : '')); });
    if(d.top.length) lines.push('Top two: ' + d.top.join(', '));
    Object.keys(d.answers).forEach(function(q){ lines.push(q + ': ' + d.answers[q]); });
    var text = lines.join('\n');
    if(navigator.clipboard && navigator.clipboard.writeText){ navigator.clipboard.writeText(text).then(function(){ setStatus('Copied. Paste it to Ryan.', 'ok'); }, function(){ window.prompt('Copy this:', text); }); }
    else { window.prompt('Copy this:', text); }
  });
  window.addEventListener('beforeunload', function(e){ if(dirty){ e.preventDefault(); e.returnValue=''; } });

  (async function(){
    try{
      db = await claude.use('db');
    }catch(e){ db = null; }
    if(!db){ setStatus('Saving is unavailable in this view; "Copy my answers" works instead.', 'bad'); copyBtn.hidden = false; return; }
    docRef = db.doc('feedback/' + AUD + '-' + rid());
    try{
      var snap = await docRef.get();
      if(snap && snap.exists){ fill(snap.data()); setStatus('Loaded your earlier answers. Edit and they save again.', 'ok'); }
      else { setStatus('Ready. Answers save as you go once you have added your name.'); }
    }catch(e){ setStatus('Ready.'); }
  })();
  limitTops();
})();
</script>
