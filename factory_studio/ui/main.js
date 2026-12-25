"use strict";
// Pages are addressed by the hash, so reload, back and links keep working.
// #/  #/task/<id>  #/all  #/project/<id>  #/agents
const $=id=>document.getElementById(id);
const page=$("page"),dialogBox=$("dialog");
const meta=name=>document.querySelector(`meta[name="${name}"]`)?.content||"";
let data=null,job=null,polling=false,offline=false;
const kept={get(k){try{return sessionStorage.getItem(k)||""}catch{return ""}},set(k,v){try{sessionStorage.setItem(k,v)}catch{}}};
const form={text:kept.get("draft"),given:kept.get("given"),kind:kept.get("kind")||"do",project:null,mode:null};
try{form.project=localStorage.getItem("factory-project")}catch{}

function h(tag,props={},...kids){
  const node=document.createElement(tag);
  for(const [k,v] of Object.entries(props||{})){
    if(v==null||v===false)continue;
    if(k==="class")node.className=v;
    else if(k==="html")node.innerHTML=v;               // Only for the escaping Markdown renderer and own SVG.
    else if(k.startsWith("on"))node.addEventListener(k.slice(2),v);
    else if(k in node&&!["list","form"].includes(k)&&typeof v!=="string")node[k]=v;
    else node.setAttribute(k,v===true?"":v);
  }
  node.append(...kids.flat(3).filter(x=>x!=null&&x!==false&&x!==""));
  return node;
}
const button=(text,onclick,main=false,extra={})=>h("button",{type:"button",class:"button"+(main?" main":""),onclick,...extra},text);
const link=(text,onclick,extra={})=>h("button",{type:"button",class:"plain",onclick,...extra},text);
const options=(entries,value)=>entries.map(([v,t])=>h("option",{value:v,selected:v===value},t));
const select=(entries,value,onchange,extra={})=>h("select",{onchange:e=>onchange(e.target.value),...extra},options(entries,value));
const clock=s=>s?new Date(s).toLocaleTimeString("ru-RU",{hour:"2-digit",minute:"2-digit"}):"";
const when=s=>{const d=new Date(s),same=d.toDateString()===new Date().toDateString();return same?"сегодня, "+clock(s):d.toLocaleDateString("ru-RU",{day:"numeric",month:"long"})+", "+clock(s)};
const seen=new WeakMap();
// Rebuild a part of the page only when its facts changed: focus, scroll and open details survive polling.
function part(node,key,build){
  key=JSON.stringify(key);
  if(seen.get(node)===key)return;
  seen.set(node,key);
  const focus=node.contains(document.activeElement)?document.activeElement.dataset.key:null;
  const open=new Set([...node.querySelectorAll("details[open][data-key]")].map(d=>d.dataset.key));
  node.replaceChildren(...[build()].flat(3).filter(Boolean));
  node.querySelectorAll("details[data-key]").forEach(d=>{if(open.has(d.dataset.key))d.open=true});
  if(focus)node.querySelector(`[data-key="${CSS.escape(focus)}"]`)?.focus({preventScroll:true});
}
let toastTimer;
function toast(text){
  (dialogBox.open?dialogBox:document.body).append($("toast"));
  $("toast").textContent=text;$("toast").hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$("toast").hidden=true,6000);
}
const act=f=>async e=>{
  const b=e?.currentTarget;if(b?.disabled)return;
  if(b)b.disabled=true;
  try{await f(e)}catch(err){toast(err.message)}finally{if(b)b.disabled=false}
};
async function api(action,fields={}){
  let res,body;
  try{res=await fetch("/api",{method:"POST",headers:{"Content-Type":"application/json","X-Factory-Token":meta("factory-token")},body:JSON.stringify({action,...fields})})}
  catch{throw Object.assign(Error("Studio не отвечает. Проверь, что она запущена."),{code:"OFFLINE"})}
  try{body=await res.json()}catch{throw Error("Studio прислала непонятный ответ.")}
  if(!res.ok)throw Object.assign(Error(body.error||"Studio вернула ошибку."),{code:body.code,id:body.id});
  return body;
}
function dialog(title,...body){
  $("dialogTitle").textContent=title;$("dialogBody").replaceChildren(...body.flat(3).filter(Boolean));
  if(!dialogBox.open)dialogBox.showModal();
  dialogBox.scrollTop=0;$("dialogTitle").focus();
}
const project=()=>data.profiles.find(p=>p.id===form.project)||data.profiles.find(p=>p.id==="default")||data.profiles[0];
const go=hash=>{if(location.hash===hash)show();else location.hash=hash};

// ---------- rail ----------
const mark={done:["good","✓"],reviewed:["good","✓"],neutral:["none","•"],running:["now","…"],waiting:["wait","!"],error:["bad","×"],cancelled:["none","–"]};
const tasks=()=>data.jobs;
const taskHref=j=>"#/task/"+j.id;
function rail(){
  const all=tasks(),here=location.hash;
  const groups=[["Ждут тебя",all.filter(j=>j.status==="waiting")],["В работе",all.filter(j=>j.status==="running")]];
  const used=new Set(groups.flatMap(g=>g[1]));
  groups.push(["Недавние",all.filter(j=>!used.has(j)).slice(0,14)]);
  const row=j=>{const [tone,sign]=mark[j.outcome?.tone]||mark.neutral;
    return h("li",{},h("a",{class:"taskLink",href:taskHref(j),"aria-current":here==="#/task/"+j.id?"page":null,"data-key":j.id,title:j.title},h("b",{},j.title),h("small",{class:tone},h("span",{"aria-hidden":"true"},sign+" "),j.outcome?.label||"")))};
  part($("tasks"),[groups.map(([n,l])=>[n,l.map(j=>[j.id,j.title,j.outcome])]),here],()=>[
    groups.filter(([,l])=>l.length).map(([name,list])=>[h("h2",{},name),h("ul",{},list.map(row))]),
    all.length?h("a",{href:"#/all",class:"plain"},"Все задачи"):h("p",{class:"soft small"},"Здесь появятся твои задачи.")]);
  part($("crew"),data.agents.map(a=>[a.id,a.enabled,a.label,agentState(a)]),()=>[h("h2",{},"Агенты"),
    h("ul",{},data.agents.filter(a=>a.enabled).map(a=>{const s=agentState(a);return h("li",{title:s.full},h("span",{},a.label),h("span",{class:s.tone},s.word))})),
    h("div",{class:"railLinks"},h("a",{href:"#/agents"},"Настроить агентов"))]);
}

// ---------- new task ----------
const modeNames={auto:"Auto: делает сам",max:"Max: думает дольше",manual:"Manual: спрашивает на каждом шаге"};
function newPage(){
  page.replaceChildren(h("div",{class:"column"},h("h1",{},"Что сделать?"),h("div",{id:"compose"}),h("div",{id:"deal",class:"deal"}),h("div",{id:"down"}),h("div",{id:"problem","aria-live":"assertive"}),h("div",{id:"starts"})));
  paintNew();
  if(matchMedia("(min-width:821px)").matches)$("text")?.focus();
}
function paintNew(){
  const p=project();if(!p||!$("compose"))return;
  const verify=form.kind==="check",area=(id,label,placeholder,value,oninput)=>h("textarea",{id,"data-key":id,"aria-label":label,placeholder,oninput,onkeydown:e=>{
    if(e.key==="Enter"&&(e.metaKey||e.ctrlKey)&&!e.isComposing){e.preventDefault();$("send").click()}}},value);
  part($("compose"),[form.kind,p.id,data.profiles.map(x=>[x.id,x.name]),form.mode||p.mode],()=>{
    const kinds=h("fieldset",{class:"kinds"},h("legend",{class:"unseen"},"Вид задачи"),[["do","Сделать"],["check","Проверить готовое"]].map(([v,t])=>
      h("label",{},h("input",{type:"radio",name:"kind",value:v,checked:form.kind===v,"data-key":"kind-"+v,onchange:()=>{form.kind=v;kept.set("kind",v);paintNew()}}),t)));
    const text=v=>{form.text=v;kept.set("draft",v);ready()},given=v=>{form.given=v;kept.set("given",v);ready()};
    return h("div",{class:"compose"},kinds,
      verify?[area("text","Текст для проверки","Вставь ответ ChatGPT, Claude или свой документ. Другая модель найдёт ошибки, а Studio вернёт исправленный вариант.",form.given,e=>given(e.target.value)),
        area("ask","На что обратить внимание","На что обратить внимание? Можно оставить пустым.",form.text,e=>text(e.target.value))]:
        area("text","Задача",p.folder?"Например: почини падающие тесты и объясни причину.":"Опиши задачу своими словами. Что должно получиться в итоге?",form.text,e=>text(e.target.value)),
      h("div",{class:"composeFoot"},
        h("label",{class:"pick"},verify?"Проект (файлы не нужны)":"Проект",select([...data.profiles.map(x=>[x.id,x.name]),["+","Добавить папку…"]],p.id,choose,{id:"project","data-key":"project"})),
        h("label",{class:"pick"},"Режим",select(Object.entries(modeNames),form.mode||p.mode,v=>{form.mode=v;paintNew()},{id:"mode","data-key":"mode"})),
        button(verify?"Проверить":"Поручить",act(send),true,{id:"send","data-key":"send"})));
  });
  part($("deal"),[p,verify,data.agents.map(a=>[a.id,a.label,a.enabled])],()=>{
    const models=data.agents.filter(a=>a.enabled).map(a=>[a.id,a.label]),set=(role,label)=>select(models.filter(([id])=>role!=="product"||!p.folder||data.agents.find(a=>a.id===id).edits!=="planned"),p.team[role],
      act(v=>save({team:{...p.team,[role]:v,...(role==="product"?{accept:v}:{})}})),{"aria-label":label,"data-key":role});
    const change=role=>{const s=set(role,role==="review"?"Кто проверяет":"Кто делает");return s};
    return [h("p",{},verify?["Ошибки ищет ",change("review"),", исправляет ",change("product"),"."]:["Делает ",change("product"),", проверяет ",change("review"),". ",p.team.product===p.team.review&&"Одна модель не заменит независимую проверку. "]),
      h("p",{class:"soft"},verify?"Модели увидят вставленный текст.":whatModelsSee(p,null)," ",h("a",{href:"#/project/"+p.id},p.folder?"Настройки проекта":"Настройки"))];
  });
  const down=data.agents.find(a=>["failed","limit"].includes(a.state)&&[p.team.product,p.team.review].includes(a.id)),spare=down&&["claude","codex"].map(id=>data.agents.find(a=>a.id===id)).find(a=>a&&a.id!==down.id&&a.enabled&&["answered","stale","retry","unchecked"].includes(a.state));
  part($("down"),[down&&[down.id,agentState(down)],spare?.id,p.id],()=>down?h("p",{class:"wait"},down.label+": "+agentState(down).full.replace(/^./,c=>c.toLowerCase())+" ",spare&&link("Поручить "+spare.label,act(()=>save({team:Object.fromEntries(Object.entries(p.team).map(([r,m])=>[r,m===down.id?spare.id:m]))})))):null);
  const starts=[!data.profiles.some(x=>x.id==="sample")&&!verify&&["Посмотреть на примере","В маленьком проекте падают два теста. Studio найдёт причину, исправит и докажет.",act(sample)],
    !verify&&["Проверить ответ другого ИИ","Вставь текст, и независимая модель найдёт в нём ошибки.",()=>{form.kind="check";kept.set("kind","check");paintNew();$("text").focus()}],
    !data.profiles.some(x=>x.folder&&x.id!=="sample")&&["Подключить папку проекта","Studio сама найдёт тесты. Работа идёт в копии, в папку попадёт только проверенная правка.",()=>addFolder()]].filter(Boolean);
  part($("starts"),starts.map(s=>s[0]),()=>starts.length?h("ul",{class:"starts"},starts.map(([t,d,f])=>h("li",{},h("button",{type:"button",onclick:f},h("b",{},t),h("span",{},d))))):null);
  ready();
}
function ready(){
  const p=project(),need=form.kind==="check"?form.given:form.text;
  if($("send"))$("send").disabled=!need.trim()||!!p.problem;
  part($("problem"),p.problem||"",()=>p.problem?h("div",{class:"problem"},h("p",{},p.problem),h("a",{href:"#/project/"+p.id},"Открыть настройки")):null);
}
function choose(id){
  if(id==="+"){paintNew();$("project").value=project().id;return addFolder()}
  form.project=id;form.mode=null;
  try{localStorage.setItem("factory-project",id)}catch{}
  paintNew();
}
async function save(changes,id=project().id){
  const current=data.profiles.find(p=>p.id===id);
  const r=await api("profile_save",{...current,...changes,id});
  Object.assign(data,r);paintNew();rail();
  return r;
}
async function sample(){
  const r=await api("sample");
  Object.assign(data,r);form.kind="do";form.text=r.task;kept.set("draft",r.task);
  seen.delete($("compose"));choose("sample");
  $("send").focus();
}
async function send(){
  const p=project(),verify=form.kind==="check",body={profile_id:p.id,profile_digest:p.digest,mode:form.mode||p.mode,confirmed:true,task:form.text.trim(),...(verify?{given:form.given.trim()}:{})};
  try{await launch(body)}
  catch(e){
    if(e.code==="DUPLICATE")return seen.delete($("problem")),part($("problem"),"twin",()=>h("div",{class:"problem"},h("p",{},"Точно такая же задача уже в работе."),
      h("div",{class:"actions"},button("Открыть её",()=>go("#/task/"+e.id)),link("Всё равно поручить ещё раз",act(()=>launch({...body,allow_duplicate:true}))))));
    if(/Профиль изменился/.test(e.message)){await load();paintNew()}
    throw e;
  }
}
// The key makes a repeated click or a lost answer return the same task instead of starting a second one.
async function launch(body){
  const print=JSON.stringify(body);
  let saved={};try{saved=JSON.parse(kept.get("pending")||"{}")}catch{}
  const key=saved.print===print?saved.key:[...crypto.getRandomValues(new Uint8Array(16))].map(b=>b.toString(16).padStart(2,"0")).join("");
  kept.set("pending",JSON.stringify({print,key}));
  const started=await api("launch",{...body,request_id:key});
  for(const k of ["pending","draft","given"])kept.set(k,"");
  form.text=form.given="";job=started;
  await load();go("#/task/"+started.id);
}

// ---------- folders and projects ----------
function addFolder(){
  const path=h("input",{id:"folderPath",class:"wide",placeholder:"/Users/…/мой-проект","aria-label":"Путь к папке"});
  const done=r=>{if(r.cancelled)return;Object.assign(data,r);dialogBox.close();newProject(r.folder,r.scan)};
  dialog("Папка проекта",h("p",{},"Подойдёт любая папка с кодом или текстами, в том числе Git-проект. Studio работает в копии. Файлы с секретами и всё из .gitignore модели не увидят."),
    h("div",{class:"actions"},button("Выбрать в Finder",act(async()=>done(await api("folder_pick"))),true)),
    h("details",{},h("summary",{},"Вставить путь"),h("form",{class:"actions",onsubmit:e=>{e.preventDefault();act(async()=>done(await api("folder_path",{path:path.value.trim()})))({})}},path,h("button",{class:"button"},"Подключить"))));
}
async function newProject(folder,scan){
  const found=data.profiles.find(p=>p.folder===folder);
  if(found){choose(found.id);toast("Эта папка уже подключена.");return go("#/")}
  const base=data.profiles.find(p=>p.id==="default")||data.profiles[0],name=data.folders[folder];
  const canEdit=id=>data.agents.find(a=>a.id===id)?.edits!=="planned";
  const team=canEdit(base.team.product)?base.team:{...base.team,product:"codex",accept:"codex"};
  const taken=new Set(data.profiles.map(p=>p.name.toLowerCase()));
  let title=name.slice(0,56);for(let n=2;taken.has(title.toLowerCase());n++)title=name.slice(0,52)+" "+n;
  const r=await api("profile_save",{name:title,folder,team,mode:"auto",share:"files",files:["*"],new_files:true,write:false,checks:scan.checks,limits:{}});
  Object.assign(data,r);choose(r.saved);go("#/");
  dialog("Проект «"+title+"» подключён",h("p",{},`Прочитано: ${count(scan.files,"файл","файла","файлов")}. `+(scan.checks.some(c=>c!=="syntax")?"Тесты найдены, Studio будет запускать их до и после каждой правки.":"Тестов нет, поэтому результат сможет проверить только другая модель.")),
    scan.skipped_count?h("p",{class:"soft"},`Не войдут в работу: ${scan.skipped.slice(0,6).join(", ")}${scan.skipped_count>6?" и ещё "+(scan.skipped_count-6):""}.`):null,
    h("p",{},"Модели получат содержимое файлов проекта. Перед записью в папку Studio покажет изменения и спросит."),
    h("div",{class:"actions"},button("Хорошо",()=>{dialogBox.close();$("text")?.focus()},true),link("Изменить настройки",()=>{dialogBox.close();go("#/project/"+r.saved)})));
}
function projectPage(id){
  const p=data.profiles.find(x=>x.id===id);
  if(!p)return missing("Такого проекта нет.");
  const state=structuredClone(p),models=data.agents.filter(a=>a.enabled).map(a=>[a.id,a.label]);
  const radio=(name,value,title,text,current,set)=>h("label",{class:"choice"},h("input",{type:"radio",name,checked:current===value,onchange:()=>set(value)}),h("b",{},title),h("span",{},text));
  const box=(title,text,checked,set)=>h("label",{class:"choice"},h("input",{type:"checkbox",checked,onchange:e=>set(e.target.checked)}),h("b",{},title),text&&h("span",{},text));
  const number=(key,title)=>h("label",{},title,h("input",{type:"number",min:data.limits[key].min,max:data.limits[key].max,value:String(state.limits[key]),oninput:e=>state.limits[key]=Number(e.target.value)}));
  const who=(role,title)=>h("label",{},title,select(models,state.team[role],v=>state.team[role]=v));
  const error=h("p",{class:"bad",role:"alert"});
  const git=state.github||{repo:"",branch:"",base:"main"};
  const body=h("form",{class:"form",onsubmit:async e=>{
    e.preventDefault();error.textContent="";
    try{await save({...state,github:git.repo.trim()?git:null},p.id);form.project=p.id;toast("Настройки сохранены.");go("#/")}catch(err){error.textContent=err.message;error.scrollIntoView({block:"center"})}}},
    h("section",{},h("h2",{},"Название"),h("input",{value:state.name,maxlength:"60",required:true,"aria-label":"Название проекта",oninput:e=>state.name=e.target.value}),state.folder&&h("p",{class:"soft"},"Папка «"+(data.folders[state.folder]||"недоступна")+"»")),
    h("section",{},h("h2",{},"Кто работает"),h("div",{class:"cols"},who("product","Делает"),who("review","Проверяет"),who("accept","Принимает решение"))),
    state.folder&&h("section",{},h("h2",{},"Что видят модели"),
      radio("share","files","Файлы проекта","Полноценная проверка кода. Файлы с секретами исключены всегда.",state.share,v=>state.share=v),
      radio("share","text","Только описание работы","Проверяющая модель видит задачу, имена файлов и итоги тестов.",state.share,v=>state.share=v),
      radio("share","none","Спрашивать каждый раз","Перед каждой передачей Studio покажет точный текст.",state.share,v=>state.share=v)),
    state.folder&&h("section",{},h("h2",{},"Запись в папку"),
      radio("write","0","Показать изменения и спросить","Ничего не попадёт в папку без тебя.",state.write?"1":"0",()=>state.write=false),
      radio("write","1","Записать сразу после проверки","Исходные файлы сохраняются, вернуть их можно одной кнопкой.",state.write?"1":"0",()=>state.write=true)),
    state.folder&&h("section",{},h("h2",{},"Проверки"),h("p",{class:"soft"},"Studio запускает их сама, до и после правки, в копии папки без сети и личных файлов."),
      Object.entries(data.check_kinds).map(([k,t])=>box(t,"",state.checks.includes(k),on=>state.checks=on?[...state.checks,k]:state.checks.filter(c=>c!==k)))),
    h("details",{},h("summary",{},"Дополнительно"),h("div",{class:"form"},
      state.folder?h("section",{},h("h3",{},"Рамки правки"),h("label",{class:"field"},"Какие файлы можно менять, через запятую. Звёздочка: любые",h("input",{value:state.files.join(", "),onchange:e=>state.files=e.target.value.split(",").map(x=>x.trim()).filter(Boolean)})),
        box("Разрешить новые файлы","",state.new_files,v=>state.new_files=v)):h("section",{},h("h3",{},"Интернет"),box("Искать в открытом вебе","Только для Codex и без папки.",state.web,v=>state.web=v)),
      h("section",{},h("h3",{},"Пределы одной задачи"),h("div",{class:"cols"},number("calls","Вызовов моделей"),number("minutes","Минут всего"),number("stage_minutes","Минут на работу с файлами"),number("rounds","Возвратов на исправление"),
        h("label",{},"Долларов, если цена известна",h("input",{type:"number",min:"0.01",step:"any",value:state.limits.usd==null?"":String(state.limits.usd),placeholder:"Без предела",oninput:e=>state.limits.usd=e.target.value===""?null:Number(e.target.value)})))),
      h("section",{},h("h3",{},"Если модель недоступна"),h("p",{class:"soft"},"Без разрешённой замены Studio остановится и скажет почему."),h("div",{class:"cols"},data.agents.filter(a=>a.enabled).map(a=>h("label",{},a.label+" заменить на",select([["","Не заменять"],...models.filter(([m])=>m!==a.id)],state.substitutes[a.id]||"",v=>{if(v)state.substitutes[a.id]=v;else delete state.substitutes[a.id]}))))),
      h("section",{},h("h3",{},"GitHub"),h("p",{class:"soft"},"Только отчёт без исходного кода и только после отдельного подтверждения."),h("div",{class:"cols"},[["repo","Репозиторий","владелец/имя"],["branch","Рабочая ветка","factory/reports"],["base","Создать ветку от","main"]].map(([k,t,ph])=>h("label",{},t,h("input",{value:git[k]||"",placeholder:ph,oninput:e=>git[k]=e.target.value.trim()}))))))),
    error,
    h("div",{class:"actions"},h("button",{class:"button main"},"Сохранить"),h("a",{href:"#/"},"Не сохранять"),p.id!=="default"&&link("Удалить проект",act(async()=>{
      if(!confirm(`Удалить проект «${p.name}» из Studio? Папка и история задач останутся.`))return;
      Object.assign(data,await api("profile_delete",{id:p.id}));form.project=null;toast("Проект удалён из Studio.");go("#/")}))));
  page.replaceChildren(h("div",{class:"column"},h("h1",{},p.name),body));
}

// ---------- task ----------
function stamp(j){
  const tests=testsLine(j.checks),day=new Date(j.finished||j.updated).toLocaleDateString("ru-RU");
  return `<svg viewBox="0 0 200 112" role="img" aria-label="Штамп: принято, тесты ${esc(tests.text)}, ${esc(day)}"><defs><filter id="worn" x="-5%" y="-5%" width="110%" height="110%"><feTurbulence type="fractalNoise" baseFrequency=".55" numOctaves="2" seed="7" result="n"/><feDisplacementMap in="SourceGraphic" in2="n" scale="1.7"/></filter></defs>
  <g filter="url(#worn)"><rect x="4" y="4" width="192" height="104" rx="9" fill="none" stroke="currentColor" stroke-width="5"/><rect x="12" y="12" width="176" height="88" rx="5" fill="none" stroke="currentColor" stroke-width="1.6"/>
  <text x="100" y="54" text-anchor="middle" font-size="40">Принято</text><text x="100" y="76" text-anchor="middle" font-size="17">тесты ${esc(tests.text)}</text><text x="100" y="93" text-anchor="middle" font-size="14">${esc(day)}</text></g></svg>`;
}
function taskPage(id){
  if(job?.id!==id)job=null;
  page.replaceChildren(h("div",{class:"taskHead"},h("div",{id:"head"})),h("div",{class:"taskGrid",id:"grid"},h("div",{},h("div",{id:"main"}),h("div",{id:"next"}),h("div",{id:"steps"})),h("section",{class:"route",id:"route","aria-label":"Маршрутный лист"})));
  if(job)paintTask();
  api("detail",{id}).then(j=>{if(location.hash==="#/task/"+id){job=j;paintTask()}}).catch(e=>location.hash==="#/task/"+id&&missing(e.message));
}
let struck=null;
function paintTask(){
  const j=job,v=j.view,running=j.status==="running",waiting=j.status==="waiting",done=j.status==="done",last=j.steps.at(-1);
  if(!$("head"))return;
  document.title=j.title+" – Factory Studio";$("grid").classList.toggle("live",running||waiting);
  const [tone]=mark[v.tone]||mark.neutral;
  part($("head"),[j.title,v.code,j.reason,running&&doing(data,j),j.stop],()=>[h("h1",{},j.title),h("p",{class:"verdict"},running?h("span",{class:"working"},h("i",{class:"belt","aria-hidden":"true"}),h("span",{},h("b",{},doing(data,j)),h("span",{class:"soft",id:"elapsed"})),
    !j.stop&&link("Остановить",act(async()=>{if(confirm("Остановить работу? Файлы проекта не изменятся, потраченная квота не вернётся.")){job=await api("stop",{id:j.id});paintTask()}}))):
    [h("b",{class:tone},v.label),j.reason&&!done?h("span",{},". "+j.reason):""])]);
  const say=running?doing(data,j):v.label;if($("live").textContent!==say)$("live").textContent=say;
  part($("main"),[j.revision,j.changes&&Object.values(j.changes)],()=>h("article",{class:"sheet"},sheet(j,{running,waiting,done,last})));
  part($("next"),[j.id,done],()=>done?h("section",{class:"sheet next"},h("h2",{},"Что поправить или сделать дальше?"),h("textarea",{id:"fix","aria-label":"Следующее поручение","data-key":"fix"}),
    h("div",{class:"actions"},button("Поручить",act(async()=>{const text=$("fix").value.trim();if(!text)return $("fix").focus();const n=await api("follow",{id:j.id,fix:text});job=n;await load();n.id===j.id?(seen.delete($("next")),paintTask(),scrollTo({top:0})):go("#/task/"+n.id)}),true),
      h("span",{class:"soft"},"Studio помнит эту задачу и её итог."))):null);
  part($("steps"),[j.revision],()=>j.steps.length?h("section",{class:"sheet steps"},h("h2",{},"Подробно по шагам"),j.steps.map((s,i)=>step(j,s,i))):null);
  const rows=route(data,j);
  part($("route"),rows,()=>[h("h2",{},"Маршрутный лист"),h("ol",{},rows.map(r=>{
    const inner=[h("b",{},r.who,h("time",{},clock(r.at))),h("span",{class:r.tone==="wait"||r.tone==="bad"?r.tone:""},r.text)];
    return h("li",{class:r.tone||null},r.index==null?inner:h("button",{type:"button",onclick:()=>openStep(r.index),"data-key":"r"+r.index+r.text},inner))}))]);
  tick();
}
function openStep(i){
  const d=page.querySelector(`[data-key="step-${i}"]`);if(!d)return;
  d.open=true;d.scrollIntoView({block:"start",behavior:matchMedia("(prefers-reduced-motion:reduce)").matches?"auto":"smooth"});d.querySelector("summary").focus({preventScroll:true});
}
function sheet(j,{running,waiting,done,last}){
  const out=[];
  if(j.view.code==="accepted_checked"){
    const fresh=struck===j.id;struck=null;
    out.push(h("div",{class:"stampBox"+(fresh?" struck":""),html:stamp(j)}));
  }
  if(waiting)out.push(permission(j,last));
  else if(!running&&!done)out.push(trouble(j));
  if(j.result&&!waiting)out.push(done?h("div",{html:markdown(j.result)}):h("section",{},h("h2",{},j.given&&!running?"Твой текст, без изменений":running?"Промежуточный вариант":"Черновик, не проверен"),h("div",{html:markdown(j.result)})));
  else if(running)out.push(h("p",{class:"soft"},"Результат появится здесь. Вкладку можно закрыть, работа продолжится."));
  if(done||!running&&!waiting&&j.steps.some(s=>s.status==="done"))out.push(proofBlock(j));
  if(j.workspace_key&&Object.values(j.changes||{}).some(c=>c.before!==c.after)&&!waiting)out.push(changesBlock(j));
  if(done&&j.view.links.length)out.push(h("section",{},h("h2",{},"Ссылки из ответа"),h("p",{class:"soft"},"Studio их не открывала."),h("ul",{},j.view.links.map(u=>h("li",{html:webLink(u,u)})))));
  if(j.notes.length)out.push(h("section",{},h("h2",{},"Стоит знать"),h("ul",{},j.notes.map(n=>h("li",{},n)))));
  if(!running&&!waiting)out.push(after(j,done));
  return out;
}
function trouble(j){
  const v=j.view;
  const again=(text,extra,main)=>button(text,act(async()=>{job=await api("resume",{id:j.id,...extra});paintTask()}),main);
  return h("div",{class:"actions"},(v.spares||[]).slice(0,2).map((id,i)=>again("Продолжить с "+agentLabel(data,id),{replace:id},i===0)),v.resumable&&button(v.code==="limit"?"Добавить столько же и продолжить":v.spares?.length?"Попробовать ещё раз":"Продолжить с этого места",act(async()=>{job=await api("resume",{id:j.id,...(v.code==="limit"?{extend:true}:{})});paintTask()}),!v.spares?.length),
    button("Поставить задачу заново",()=>{form.text=j.given?"":j.task;form.given=j.given?j.steps[0].output:"";form.kind=j.given?"check":"do";kept.set("draft",form.text);kept.set("given",form.given);if(data.profiles.some(p=>p.id===j.profile.id))form.project=j.profile.id;go("#/")}),
    v.code==="denied"&&h("a",{href:"#/agents"},"Проверить агентов"));
}
function permission(j,s){
  const who=agentLabel(data,s.model);
  if(s.status==="waiting_edit")return h("section",{class:"ask"},h("h2",{},"Записать изменения в папку «"+j.workspace_name+"»?"),
    s.shortened&&h("p",{class:"wait"},"Показана часть изменений, остальное слишком длинное."),proofBlock(j,false),h("pre",{class:"diff",tabindex:"0"},diffLines(s.diff)),
    h("div",{class:"actions"},button("Записать",act(async()=>{job=await api("apply_edit",{id:j.id,ticket:s.patch_ticket});struck=job.view.code==="accepted_checked"?job.id:null;await load();paintTask()}),true),
      button("Не записывать",act(async()=>{job=await api("stop",{id:j.id});paintTask()}))));
  return h("section",{class:"ask"},h("h2",{},"Отправить это в "+who+"?"),h("pre",{class:"wrap",tabindex:"0"},s.packet),
    h("div",{class:"actions"},button("Отправить",act(async()=>{job=await api("approve",{id:j.id,ticket:s.ticket});paintTask()}),true),button("Остановить задачу",act(async()=>{job=await api("stop",{id:j.id});paintTask()}))));
}
const diffLines=text=>String(text||"").split("\n").filter(l=>!/^(---|\+\+\+) /.test(l)).map(l=>h("span",{class:l[0]==="+"?"add":l[0]==="-"?"del":l.startsWith("@@")?"at":null},l||" "));
function changesBlock(j){
  const list=h("div",{class:"files"},h("p",{class:"soft"},"Читаю изменения…"));
  api("changes",{id:j.id}).then(r=>list.replaceChildren(...r.files.map((f,i)=>h("details",{"data-key":"file-"+f.path,open:r.files.length===1},h("summary",{},h("code",{},f.path)," ",f.status==="new"?"новый ":"",
    f.added?h("span",{class:"good"},"+"+f.added):null," ",f.removed?h("span",{class:"bad"},"−"+f.removed):null),h("pre",{class:"diff",tabindex:"0"},diffLines(f.diff)))))).catch(e=>list.replaceChildren(h("p",{class:"bad"},e.message)));
  return h("section",{},h("h2",{},"Изменения"),j.restored?h("p",{class:"soft"},`Исходные файлы возвращены: ${j.restored.files.length}.`+(j.restored.kept.length?" Не тронуты, потому что ты менял их позже: "+j.restored.kept.join(", ")+".":"")):null,list);
}
function ticks(label,c){
  if(!c||c.tone==="none"||!c.total||c.total>60)return null;
  return h("div",{class:"ticks","aria-hidden":"true"},h("span",{},label),Array.from({length:c.total},(_,i)=>h("i",{class:i<c.passed?"ok":null})));
}
function proofBlock(j,titled=true){
  const signs={good:"✓",bad:"×",none:"–",wait:"!"};
  const tests=()=>[ticks("было",testsLine(j.checks_before)),ticks("стало",testsLine(j.checks)),
    j.checks.some(c=>c.detail)&&h("details",{"data-key":"tests"},h("summary",{},"Вывод тестов"),
      j.checks.filter(c=>c.detail).map(c=>[h("p",{class:"soft"},c.label),h("pre",{class:"wrap",tabindex:"0"},c.detail)]))];
  const answers={fixed:"Учтено",declined:"Отклонено",open:"Без ответа"};
  const findings=()=>h("details",{"data-key":"findings"},h("summary",{},"Замечания и ответы"),h("ul",{class:"notes"},
    j.findings.map(f=>h("li",{},h("p",{},f.problem),h("p",{class:f.action==="open"?"wait":"soft"},answers[f.action]+(f.why?": "+f.why:""))))));
  const row=r=>h("div",{},h("span",{class:r.tone,"aria-hidden":"true"},signs[r.tone]),h("dt",{},r.title),h("dd",{},r.text,r.checks&&tests(),r.findings&&findings()));
  return h("section",{},titled&&h("h2",{},j.status==="done"?"Почему этому можно верить":"Что успели проверить"),h("dl",{class:"proof"},proof(data,j).map(row)));
}
function after(j,done){
  const u=j.view.used,m=j.money,money=m&&u.calls?m.amount!=null?`, ${Number(m.amount.toPrecision(2))} USD`:m.known?`, из них известна цена ${m.known}: ${Number(m.partial.toPrecision(2))} USD`:", цену провайдер не назвал":"";
  return h("div",{class:"block"},h("div",{class:"actions"},
    j.result&&button("Скопировать результат",async e=>{const b=e.currentTarget;try{await navigator.clipboard.writeText(j.result);b.textContent="Скопировано"}catch{toast("Браузер не дал доступ к буферу обмена.")}}),
    j.workspace_key&&button("Открыть папку",act(()=>api("open_place",{id:j.id}))),
    j.view.can_restore&&button("Вернуть как было",act(async()=>{if(confirm("Вернуть исходные файлы? То, что ты менял после записи, останется.")){job=await api("restore",{id:j.id,confirmed:true});paintTask()}})),
        j.report&&link("Отчёт",act(()=>reportDialog(j))),done&&j.profile.github&&link("Отправить отчёт в GitHub",act(()=>githubDialog(j))),
    link("Переименовать",act(async()=>{const t=prompt("Название задачи",j.title);if(t?.trim()){job=await api("rename",{id:j.id,title:t.trim()});await load();paintTask()}}))),
    (j.published||[]).map(p=>h("p",{class:"good",html:"Отчёт в GitHub: "+webLink(p.url,p.repo+", ветка "+p.branch)})),
    h("p",{class:"soft small",style:"margin-top:14px"},`Модели вызваны ${count(u.calls,"раз","раза","раз")}, их работа заняла ${spent(u.seconds)}${money}.`));
}
const spent=s=>s<60?count(Math.max(1,Math.round(s)),"секунду","секунды","секунд"):count(Math.round(s/60),"минуту","минуты","минут");
function modelLine(s){
  if(["studio","user"].includes(s.model)||!s.usage)return "";
  return s.model_confirmed?"Ответила модель "+s.model_confirmed+".":s.usage.model_requested?`Запрошена ${s.usage.model_requested}, имя ответившей модели провайдер не сообщил.`:"";
}
function step(j,s,i){
  const who=agentLabel(data,s.model),name={product:s.model==="user"?"текст на проверку":"работа",review:"поиск ошибок",accept:"решение",apply:"запись в папку"}[s.role]||s.role;
  let json=null;try{json=["review","accept"].includes(s.role)&&s.output?JSON.parse(s.output.replace(/^```(?:json)?\s*|\s*```$/g,"")):null}catch{}
  const said=json?[json.summary||json.result,json.fix&&s.decision!=="PASS"&&"**Вернуть на исправление:** "+json.fix].filter(x=>typeof x==="string").join("\n\n"):s.output;
  return h("details",{"data-key":"step-"+i},h("summary",{},h("b",{},who),", "+name+(s.round&&s.role!=="apply"?", попытка "+(s.round+1):"")),h("div",{class:"body"},
    s.error&&h("p",{class:"bad"},s.error),s.overruled&&h("p",{class:"wait"},s.overruled),s.shortened&&h("p",{class:"wait"},"Модель получила сокращённый текст: целиком он не поместился."),
    said?h("div",{html:markdown(said)}):!s.error&&h("p",{class:"soft"},"Ответа пока нет."),
    s.finding_ids?.length&&h("ul",{class:"notes"},j.findings.filter(f=>s.finding_ids.includes(f.id)).map(f=>h("li",{},h("p",{},f.problem),f.quote&&h("p",{class:"soft"},"«"+f.quote+"»"),f.fix&&h("p",{},"Как исправить: "+f.fix)))),
    modelLine(s)&&h("p",{class:"soft small",style:"margin-top:10px"},modelLine(s)),
    s.packet&&link("Что именно получила модель",()=>dialog("Пакет для "+who,h("pre",{class:"wrap",tabindex:"0"},s.packet)))));
}
async function reportDialog(j){
  const r=await api("report",{id:j.id});
  dialog("Отчёт",!r.unchanged&&h("p",{class:"bad"},"Файл отчёта изменился после завершения задачи."),h("p",{class:"soft"},"Лежит на этом компьютере, исходного кода в нём нет."),button("Показать в Finder",act(()=>api("open_report",{id:j.id}))),h("div",{html:markdown(r.text)}));
}
async function githubDialog(j){
  const p=await api("github_plan",{id:j.id});
  dialog("Отправить отчёт в GitHub?",h("p",{},`Один файл ${p.path} уйдёт в репозиторий ${p.repo}, ветка ${p.branch}. Отменить отправку из Studio нельзя.`),p.warnings.length&&h("p",{class:"bad"},"Проверь текст, в нём найдено: "+p.warnings.join(", ")+"."),h("pre",{class:"wrap",tabindex:"0"},p.text),
    button("Отправить в "+p.repo,act(async()=>{job=await api("github_push",{id:j.id,ticket:p.ticket,confirmed:true});dialogBox.close();paintTask();toast("Отчёт отправлен.")}),true));
}

// ---------- other pages ----------
const missing=text=>page.replaceChildren(h("div",{class:"column"},h("h1",{},text),h("p",{style:"margin-top:16px"},h("a",{href:"#/"},"К новой задаче"))));
function allPage(){
  let find="",state="";
  const list=h("div",{}),paint=()=>{
    const rows=tasks().filter(j=>j.title.toLowerCase().includes(find.toLowerCase())&&(!state||(state==="done"?["done","reviewed","neutral"].includes(j.outcome?.tone):state==="stop"?["error","cancelled"].includes(j.outcome?.tone):j.outcome?.tone===state)));
    part(list,rows.map(j=>[j.id,j.title,j.outcome,j.updated]),()=>rows.length?h("ul",{class:"rows"},rows.map(j=>{const [tone,sign]=mark[j.outcome?.tone]||mark.neutral;return h("li",{},h("a",{href:taskHref(j)},h("b",{},j.title),h("span",{class:tone},sign+" "+(j.outcome?.label||"")),h("span",{class:"soft"},when(j.updated))))})):h("p",{class:"soft",style:"margin-top:20px"},"Ничего не нашлось."))};
  page.replaceChildren(h("h1",{},"Все задачи"),h("div",{class:"filters"},h("input",{type:"search",placeholder:"Найти задачу","aria-label":"Найти задачу",oninput:e=>{find=e.target.value;paint()}}),
    select([["","Все"],["waiting","Ждут тебя"],["running","В работе"],["done","Готовые"],["stop","Остановленные"]],"",v=>{state=v;paint()},{"aria-label":"Состояние"})),list);
  allPage.paint=paint;paint();
}
function agentsPage(){
  const can={native:"Пишет код и тексты, проверяет.",proposal:"Пишет код и тексты, проверяет.",planned:"Отвечает и проверяет. Править файлы пока не умеет."};
  const save=async body=>{Object.assign(data,await api("catalog_save",body));rail();agentsPage();toast("Сохранено.")};
  const result=h("div",{role:"status"});
  page.replaceChildren(h("div",{class:"column"},h("h1",{},"Агенты"),h("p",{style:"margin-top:14px"},"Studio работает через программы, в которые ты уже вошёл. Ключи она не спрашивает. «На связи» значит, что агент ответил в течение последнего часа."),
    h("div",{style:"margin-top:26px"},data.agents.map(a=>h("div",{class:"agent"},h("div",{},h("h2",{},a.label),h("p",{},can[a.edits]),
      h("p",{class:agentState(a).tone==="none"?"soft":agentState(a).tone},agentState(a).full),
      agentState(a).why&&h("p",{class:"soft"},a.failure),
      h("p",{class:"soft small"},"Модель "+a.model+", "+a.connection+".")),
      h("div",{class:"actions"},link("Сменить модель",act(async()=>{const m=prompt("Имя модели у провайдера",a.model);if(m?.trim()&&m.trim()!==a.model)await save({model_id:a.id,model:m.trim()})})),
        link(a.enabled?"Выключить":"Включить",act(()=>save({model_id:a.id,enabled:!a.enabled}))),a.custom&&link("Удалить",act(()=>save({model_id:a.id,remove:true}))))))),
    h("div",{class:"agent",style:"display:grid"},h("div",{},h("h2",{},"Проверить подключения"),h("p",{class:"soft"},"Ищет установленные программы. К сети и моделям не обращается."),result),
      button("Проверить",act(async()=>{result.textContent="Проверяю…";const r=await(await fetch("/api/check")).json();result.replaceChildren(...Object.entries(r.providers).map(([k,x])=>h("p",{class:x.ok?"good":"bad"},({codex:"Codex",claude:"Claude",antigravity:"Gemini"}[k])+": "+(x.ok?"программа найдена":x.detail))))}))),
    h("details",{},h("summary",{},"Добавить модель"),h("form",{class:"cols",onsubmit:e=>{e.preventDefault();const f=e.target.elements;act(()=>save({adapter:f.adapter.value,model:f.model.value.trim(),label:f.label.value.trim()}))({})}},
      h("label",{},"Программа",h("select",{name:"adapter"},options([["codex","Codex"],["claude","Claude Code"],["antigravity","Antigravity"]],"codex"))),h("label",{},"Имя модели у провайдера",h("input",{name:"model",required:true})),h("label",{},"Как называть",h("input",{name:"label",required:true,maxlength:"40"})),h("button",{class:"button"},"Добавить")))));
}

// ---------- navigation and refresh ----------
function show(){
  closeRail();dialogBox.open&&dialogBox.close();$("toast").hidden=true;
  document.title="Factory Studio";$("live").textContent="";
  const [,name="",id=""]=location.hash.split("/");
  ({"":newPage,task:()=>taskPage(id),all:allPage,project:()=>projectPage(id),agents:agentsPage}[name]||(()=>missing("Такой страницы нет.")))();
  rail();scrollTo(0,0);
  if(name)page.focus({preventScroll:true});
}
async function load(){
  data=await api("list");rail();
  if($("compose"))paintNew();
  if(!location.hash.split("/")[1]?.length)return;
  if(location.hash==="#/all")allPage.paint?.();
}
function tick(){
  const node=$("elapsed"),s=job?.steps.at(-1);
  if(!node||!s?.started)return;
  const n=Math.max(0,Math.round((Date.now()-new Date(s.started))/1000));
  node.textContent=n<60?` ${n} с`:` ${Math.floor(n/60)} мин ${n%60} с`;
}
async function sync(){
  if(document.hidden||polling)return;
  polling=true;
  try{
    await load();offline=false;
    if(job&&location.hash==="#/task/"+job.id){
      const row=data.jobs.find(j=>j.id===job.id);
      if(row&&row.revision>job.revision){
        const was=job.status,fresh=await api("detail",{id:job.id});
        if(fresh.id===job?.id){job=fresh;if(was==="running"&&fresh.view.code==="accepted_checked")struck=fresh.id;paintTask()}
      }
    }
  }catch(e){
    // After a restart the page holds an old session token: reload once, the draft is kept.
    if(e.code==="TOKEN"&&Date.now()-Number(kept.get("reloaded")||0)>15000){kept.set("reloaded",String(Date.now()));location.reload()}
    else if(!offline){offline=true;toast("Studio не отвечает. Работа не потеряна, жду связи.")}
  }finally{polling=false}
}
function closeRail(){$("rail").classList.remove("open");$("openRail").setAttribute("aria-expanded","false");$("stage").inert=false}
$("openRail").onclick=()=>{$("rail").classList.add("open");$("openRail").setAttribute("aria-expanded","true");$("stage").inert=true;$("closeRail").focus()};
$("closeRail").onclick=()=>{closeRail();$("openRail").focus()};
$("rail").addEventListener("click",e=>{if(e.target.closest("a"))closeRail()});
$("newTask").addEventListener("click",()=>{if(!location.hash||location.hash==="#/")newPage()});
$("dialogClose").onclick=()=>dialogBox.close();
document.addEventListener("keydown",e=>{if(e.key==="Escape"&&!dialogBox.open)closeRail()});
addEventListener("hashchange",show);
(async()=>{
  try{data=await api("list");show();setInterval(sync,1500);setInterval(tick,1000)}
  catch(e){page.replaceChildren(h("h1",{},"Studio не открылась"),h("p",{style:"margin-top:14px"},e.message))}
})();
