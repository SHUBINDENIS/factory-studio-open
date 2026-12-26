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
const clock=s=>s?hhmm(new Date(s)):"";
const when=s=>{const d=new Date(s);return sameDay(d,new Date())?T("today, {0}",clock(s)):dayMonth(d)+", "+clock(s)};
// A sentence with controls inside: the order of words belongs to the translation.
const woven=(text,...nodes)=>T(text).split(/(\{\d\})/).map(x=>/^\{\d\}$/.test(x)?nodes[x[1]]:x);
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
  catch{throw Object.assign(Error(T("Studio does not answer. Check that it is running.")),{code:"OFFLINE"})}
  try{body=await res.json()}catch{throw Error(T("Studio sent an answer that cannot be read."))}
  if(!res.ok)throw Object.assign(Error(body.error||T("Studio returned an error.")),{code:body.code,id:body.id});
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
  const groups=[[T("Your turn"),all.filter(j=>j.status==="waiting")],[T("In progress"),all.filter(j=>j.status==="running")]];
  const used=new Set(groups.flatMap(g=>g[1]));
  groups.push([T("Recent"),all.filter(j=>!used.has(j)).slice(0,14)]);
  const row=j=>{const [tone,sign]=mark[j.outcome?.tone]||mark.neutral;
    return h("li",{},h("a",{class:"taskLink",href:taskHref(j),"aria-current":here==="#/task/"+j.id?"page":null,"data-key":j.id,title:j.title},h("b",{},j.title),h("small",{class:tone},h("span",{"aria-hidden":"true"},sign+" "),j.outcome?.label||"")))};
  part($("tasks"),[groups.map(([n,l])=>[n,l.map(j=>[j.id,j.title,j.outcome])]),here],()=>[
    groups.filter(([,l])=>l.length).map(([name,list])=>[h("h2",{},name),h("ul",{},list.map(row))]),
    all.length?h("a",{href:"#/all",class:"plain"},T("All tasks")):h("p",{class:"soft small"},T("Your tasks will appear here."))]);
  part($("crew"),data.agents.map(a=>[a.id,a.enabled,a.label,agentState(a)]),()=>[h("h2",{},T("Agents")),
    h("ul",{},data.agents.filter(a=>a.enabled).map(a=>{const s=agentState(a);return h("li",{title:s.full},h("span",{},a.label),h("span",{class:s.tone},s.word))})),
    h("div",{class:"railLinks"},h("a",{href:"#/agents"},T("Set up agents")),Object.entries(data.languages).filter(([code])=>code!==data.language).map(([code,name])=>
      link(name,act(async()=>{await api("language",{language:code});location.reload()}),{lang:code,"data-key":"language"})))]);
}

// ---------- new task ----------
const modeNames={auto:T("Auto: works on its own"),max:T("Max: thinks longer"),manual:T("Manual: asks at every step")};
function newPage(){
  page.replaceChildren(h("div",{class:"column"},h("h1",{},T("What needs to be done?")),h("div",{id:"compose"}),h("div",{id:"deal",class:"deal"}),h("div",{id:"down"}),h("div",{id:"problem","aria-live":"assertive"}),h("div",{id:"starts"})));
  paintNew();
  if(matchMedia("(min-width:821px)").matches)$("text")?.focus();
}
function paintNew(){
  const p=project();if(!p||!$("compose"))return;
  const verify=form.kind==="check",area=(id,label,placeholder,value,oninput)=>h("textarea",{id,"data-key":id,"aria-label":label,placeholder,oninput,onkeydown:e=>{
    if(e.key==="Enter"&&(e.metaKey||e.ctrlKey)&&!e.isComposing){e.preventDefault();$("send").click()}}},value);
  part($("compose"),[form.kind,p.id,data.profiles.map(x=>[x.id,x.name]),form.mode||p.mode],()=>{
    const kinds=h("fieldset",{class:"kinds"},h("legend",{class:"unseen"},T("Kind of task")),[["do",T("Do a task")],["check",T("Check existing work")]].map(([v,t])=>
      h("label",{},h("input",{type:"radio",name:"kind",value:v,checked:form.kind===v,"data-key":"kind-"+v,onchange:()=>{form.kind=v;kept.set("kind",v);paintNew()}}),t)));
    const text=v=>{form.text=v;kept.set("draft",v);ready()},given=v=>{form.given=v;kept.set("given",v);ready()};
    return h("div",{class:"compose"},kinds,
      verify?[area("text",T("Text to check"),T("Paste an answer from ChatGPT or Claude, or your own document. Another model will find the mistakes and Studio will return a corrected version."),form.given,e=>given(e.target.value)),
        area("ask",T("What to look at"),T("Anything to look at closely? You can leave this empty."),form.text,e=>text(e.target.value))]:
        area("text",T("Task"),p.folder?T("For example: fix the failing tests and explain the cause."):T("Describe the task in your own words. What should the result be?"),form.text,e=>text(e.target.value)),
      h("div",{class:"composeFoot"},
        h("label",{class:"pick"},verify?T("Project (files are not used)"):T("Project"),select([...data.profiles.map(x=>[x.id,x.name]),["+",T("Add a folder…")]],p.id,choose,{id:"project","data-key":"project"})),
        h("label",{class:"pick"},T("Mode"),select(Object.entries(modeNames),form.mode||p.mode,v=>{form.mode=v;paintNew()},{id:"mode","data-key":"mode"})),
        button(verify?T("Check"):T("Start"),act(send),true,{id:"send","data-key":"send"})));
  });
  part($("deal"),[p,verify,data.agents.map(a=>[a.id,a.label,a.enabled])],()=>{
    const models=data.agents.filter(a=>a.enabled).map(a=>[a.id,a.label]),set=(role,label)=>select(models.filter(([id])=>role!=="product"||!p.folder||data.agents.find(a=>a.id===id).edits!=="planned"),p.team[role],
      act(v=>save({team:{...p.team,[role]:v,...(role==="product"?{accept:v}:{})}})),{"aria-label":label,"data-key":role});
    const change=role=>{const s=set(role,role==="review"?T("Who checks"):T("Who does the work"));return s};
    return [h("p",{},verify?woven("{0} looks for mistakes, {1} corrects them.",change("review"),change("product")):[woven("{0} does the work, {1} checks it.",change("product"),change("review")),p.team.product===p.team.review&&T(" One model cannot replace an independent check.")]),
      h("p",{class:"soft"},verify?T("Models will see the pasted text."):whatModelsSee(p)," ",h("a",{href:"#/project/"+p.id},p.folder?T("Project settings"):T("Settings")))];
  });
  const down=data.agents.find(a=>["failed","limit"].includes(a.state)&&[p.team.product,p.team.review].includes(a.id)),spare=down&&["claude","codex"].map(id=>data.agents.find(a=>a.id===id)).find(a=>a&&a.id!==down.id&&a.enabled&&["answered","stale","retry","unchecked"].includes(a.state));
  part($("down"),[down&&[down.id,agentState(down)],spare?.id,p.id],()=>down?h("p",{class:"wait"},down.label+": "+agentState(down).full.replace(/^./,c=>c.toLowerCase())+" ",spare&&link(T("Use {0} instead",spare.label),act(()=>save({team:Object.fromEntries(Object.entries(p.team).map(([r,m])=>[r,m===down.id?spare.id:m]))})))):null);
  const starts=[!data.profiles.some(x=>x.id==="sample")&&!verify&&[T("See an example"),T("Two tests fail in a small project. Studio will find the cause, fix it and prove it."),act(sample)],
    !verify&&[T("Check an answer from another AI"),T("Paste the text and an independent model will look for mistakes in it."),()=>{form.kind="check";kept.set("kind","check");paintNew();$("text").focus()}],
    !data.profiles.some(x=>x.folder&&x.id!=="sample")&&[T("Connect a project folder"),T("Studio finds the tests itself. The work is done in a copy, only a checked edit reaches your folder."),()=>addFolder()]].filter(Boolean);
  part($("starts"),starts.map(s=>s[0]),()=>starts.length?h("ul",{class:"starts"},starts.map(([t,d,f])=>h("li",{},h("button",{type:"button",onclick:f},h("b",{},t),h("span",{},d))))):null);
  ready();
}
function ready(){
  const p=project(),need=form.kind==="check"?form.given:form.text;
  if($("send"))$("send").disabled=!need.trim()||!!p.problem;
  part($("problem"),p.problem||"",()=>p.problem?h("div",{class:"problem"},h("p",{},p.problem),h("a",{href:"#/project/"+p.id},T("Open settings"))):null);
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
    if(e.code==="DUPLICATE")return seen.delete($("problem")),part($("problem"),"twin",()=>h("div",{class:"problem"},h("p",{},T("Exactly the same task is already in progress.")),
      h("div",{class:"actions"},button(T("Open it"),()=>go("#/task/"+e.id)),link(T("Start another one anyway"),act(()=>launch({...body,allow_duplicate:true}))))));
    if(e.code==="PROJECT"){await load();paintNew()}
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
  const path=h("input",{id:"folderPath",class:"wide",placeholder:T("/Users/…/my-project"),"aria-label":T("Path to the folder")});
  const done=r=>{if(r.cancelled)return;Object.assign(data,r);dialogBox.close();newProject(r.folder,r.scan)};
  dialog(T("Project folder"),h("p",{},T("Any folder with code or texts will do, a Git project too. Studio works in a copy. Models never see files with secrets or anything listed in .gitignore.")),
    h("div",{class:"actions"},button(T("Choose in Finder"),act(async()=>done(await api("folder_pick"))),true)),
    h("details",{},h("summary",{},T("Paste a path")),h("form",{class:"actions",onsubmit:e=>{e.preventDefault();act(async()=>done(await api("folder_path",{path:path.value.trim()})))({})}},path,h("button",{class:"button"},T("Connect")))));
}
async function newProject(folder,scan){
  const found=data.profiles.find(p=>p.folder===folder);
  if(found){choose(found.id);toast(T("This folder is already connected."));return go("#/")}
  const base=data.profiles.find(p=>p.id==="default")||data.profiles[0],name=data.folders[folder];
  const canEdit=id=>data.agents.find(a=>a.id===id)?.edits!=="planned";
  const team=canEdit(base.team.product)?base.team:{...base.team,product:"codex",accept:"codex"};
  const taken=new Set(data.profiles.map(p=>p.name.toLowerCase()));
  let title=name.slice(0,56);for(let n=2;taken.has(title.toLowerCase());n++)title=name.slice(0,52)+" "+n;
  const r=await api("profile_save",{name:title,folder,team,mode:"auto",share:"files",files:["*"],new_files:true,write:false,checks:scan.checks,limits:{}});
  Object.assign(data,r);choose(r.saved);go("#/");
  dialog(T("Project “{0}” is connected",title),h("p",{},T("{0} read. ",count(scan.files,"{0} file|{0} files"))+(scan.checks.some(c=>c!=="syntax")?T("Tests were found, Studio will run them before and after every edit."):T("There are no tests, so only another model can check the result."))),
    scan.skipped_count?h("p",{class:"soft"},T("Left out: {0}.",scan.skipped.slice(0,6).join(", ")+(scan.skipped_count>6?T(" and {0} more",scan.skipped_count-6):""))):null,
    h("p",{},T("Models will receive the contents of the project files. Studio will show the changes and ask before writing to the folder.")),
    h("div",{class:"actions"},button(T("OK"),()=>{dialogBox.close();$("text")?.focus()},true),link(T("Change settings"),()=>{dialogBox.close();go("#/project/"+r.saved)})));
}
function projectPage(id){
  const p=data.profiles.find(x=>x.id===id);
  if(!p)return missing(T("There is no such project."));
  const state=structuredClone(p),models=data.agents.filter(a=>a.enabled).map(a=>[a.id,a.label]);
  const radio=(name,value,title,text,current,set)=>h("label",{class:"choice"},h("input",{type:"radio",name,checked:current===value,onchange:()=>set(value)}),h("b",{},title),h("span",{},text));
  const box=(title,text,checked,set)=>h("label",{class:"choice"},h("input",{type:"checkbox",checked,onchange:e=>set(e.target.checked)}),h("b",{},title),text&&h("span",{},text));
  const number=(key,title)=>h("label",{},title,h("input",{type:"number",min:data.limits[key].min,max:data.limits[key].max,value:String(state.limits[key]),oninput:e=>state.limits[key]=Number(e.target.value)}));
  const who=(role,title)=>h("label",{},title,select(models,state.team[role],v=>state.team[role]=v));
  const error=h("p",{class:"bad",role:"alert"});
  const git=state.github||{repo:"",branch:"",base:"main"};
  const body=h("form",{class:"form",onsubmit:async e=>{
    e.preventDefault();error.textContent="";
    try{await save({...state,github:git.repo.trim()?git:null},p.id);form.project=p.id;toast(T("Settings saved."));go("#/")}catch(err){error.textContent=err.message;error.scrollIntoView({block:"center"})}}},
    h("section",{},h("h2",{},T("Name")),h("input",{value:state.name,maxlength:"60",required:true,"aria-label":T("Project name"),oninput:e=>state.name=e.target.value}),state.folder&&h("p",{class:"soft"},T("Folder “{0}”",data.folders[state.folder]||T("unavailable")))),
    h("section",{},h("h2",{},T("Who does what")),h("div",{class:"cols"},who("product",T("Does the work")),who("review",T("Checks it")),who("accept",T("Decides")))),
    state.folder&&h("section",{},h("h2",{},T("What models see")),
      radio("share","files",T("Project files"),T("A complete check of the code. Files with secrets are always left out."),state.share,v=>state.share=v),
      radio("share","text",T("Only a description of the work"),T("The reviewing model sees the task, file names and test results."),state.share,v=>state.share=v),
      radio("share","none",T("Ask every time"),T("Studio shows the exact text before each transfer."),state.share,v=>state.share=v)),
    state.folder&&h("section",{},h("h2",{},T("Writing to the folder")),
      radio("write","0",T("Show the changes and ask"),T("Nothing reaches the folder without you."),state.write?"1":"0",()=>state.write=false),
      radio("write","1",T("Write as soon as the check is done"),T("The original files are kept, one button restores them."),state.write?"1":"0",()=>state.write=true)),
    state.folder&&h("section",{},h("h2",{},T("Checks")),h("p",{class:"soft"},T("Studio runs them itself before and after the edit, in a copy of the folder, without network or personal files.")),
      Object.entries(data.check_kinds).map(([k,t])=>box(t,"",state.checks.includes(k),on=>state.checks=on?[...state.checks,k]:state.checks.filter(c=>c!==k)))),
    h("details",{},h("summary",{},T("More settings")),h("div",{class:"form"},
      state.folder?h("section",{},h("h3",{},T("Scope of the edit")),h("label",{class:"field"},T("Files that may be changed, separated by commas. An asterisk means any"),h("input",{value:state.files.join(", "),onchange:e=>state.files=e.target.value.split(",").map(x=>x.trim()).filter(Boolean)})),
        box(T("Allow new files"),"",state.new_files,v=>state.new_files=v)):h("section",{},h("h3",{},T("Internet")),box(T("Search the public web"),T("Only for Codex and without a folder."),state.web,v=>state.web=v)),
      h("section",{},h("h3",{},T("Limits for one task")),h("div",{class:"cols"},number("calls",T("Model calls")),number("minutes",T("Minutes in total")),number("stage_minutes",T("Minutes for work on files")),number("rounds",T("Rounds of fixes")),
        h("label",{},T("Dollars, when the price is known"),h("input",{type:"number",min:"0.01",step:"any",value:state.limits.usd==null?"":String(state.limits.usd),placeholder:T("No limit"),oninput:e=>state.limits.usd=e.target.value===""?null:Number(e.target.value)})))),
      h("section",{},h("h3",{},T("If a model is unavailable")),h("p",{class:"soft"},T("Without an allowed replacement Studio stops and says why.")),h("div",{class:"cols"},data.agents.filter(a=>a.enabled).map(a=>h("label",{},T("Replace {0} with",a.label),select([["",T("Do not replace")],...models.filter(([m])=>m!==a.id)],state.substitutes[a.id]||"",v=>{if(v)state.substitutes[a.id]=v;else delete state.substitutes[a.id]}))))),
      h("section",{},h("h3",{},"GitHub"),h("p",{class:"soft"},T("Only the report, without source code, and only after a separate confirmation.")),h("div",{class:"cols"},[["repo",T("Repository"),T("owner/name")],["branch",T("Working branch"),"factory/reports"],["base",T("Create the branch from"),"main"]].map(([k,t,ph])=>h("label",{},t,h("input",{value:git[k]||"",placeholder:ph,oninput:e=>git[k]=e.target.value.trim()}))))))),
    error,
    h("div",{class:"actions"},h("button",{class:"button main"},T("Save")),h("a",{href:"#/"},T("Do not save")),p.id!=="default"&&link(T("Remove project"),act(async()=>{
      if(!confirm(T("Remove the project “{0}” from Studio? The folder and the history of tasks stay.",p.name)))return;
      Object.assign(data,await api("profile_delete",{id:p.id}));form.project=null;toast(T("The project was removed from Studio."));go("#/")}))));
  page.replaceChildren(h("div",{class:"column"},h("h1",{},p.name),body));
}

// ---------- task ----------
function stamp(j){
  const tests=testsLine(j.checks),day=fullDate(new Date(j.finished||j.updated));
  return `<svg viewBox="0 0 200 112" role="img" aria-label="${esc(T("Stamp: accepted, tests: {0}, {1}",tests.text,day))}"><defs><filter id="worn" x="-5%" y="-5%" width="110%" height="110%"><feTurbulence type="fractalNoise" baseFrequency=".55" numOctaves="2" seed="7" result="n"/><feDisplacementMap in="SourceGraphic" in2="n" scale="1.7"/></filter></defs>
  <g filter="url(#worn)"><rect x="4" y="4" width="192" height="104" rx="9" fill="none" stroke="currentColor" stroke-width="5"/><rect x="12" y="12" width="176" height="88" rx="5" fill="none" stroke="currentColor" stroke-width="1.6"/>
  <text x="100" y="54" text-anchor="middle" font-size="40">${esc(T("Accepted"))}</text><text x="100" y="76" text-anchor="middle" font-size="17">${esc(T("tests: {0}",tests.text))}</text><text x="100" y="93" text-anchor="middle" font-size="14">${esc(day)}</text></g></svg>`;
}
function taskPage(id){
  if(job?.id!==id)job=null;
  page.replaceChildren(h("div",{class:"taskHead"},h("div",{id:"head"})),h("div",{class:"taskGrid",id:"grid"},h("div",{},h("div",{id:"main"}),h("div",{id:"next"}),h("div",{id:"steps"})),h("section",{class:"route",id:"route","aria-label":T("Route sheet")})));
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
    !j.stop&&link(T("Stop"),act(async()=>{if(confirm(T("Stop the work? The project files will not change, the quota already used will not come back."))){job=await api("stop",{id:j.id});paintTask()}}))):
    [h("b",{class:tone},v.label),j.reason&&!done?h("span",{},". "+j.reason):""])]);
  const say=running?doing(data,j):v.label;if($("live").textContent!==say)$("live").textContent=say;
  part($("main"),[j.revision,j.changes&&Object.values(j.changes)],()=>h("article",{class:"sheet"},sheet(j,{running,waiting,done,last})));
  part($("next"),[j.id,done],()=>done?h("section",{class:"sheet next"},h("h2",{},T("What should be fixed or done next?")),h("textarea",{id:"fix","aria-label":T("Next instruction"),"data-key":"fix"}),
    h("div",{class:"actions"},button(T("Start"),act(async()=>{const text=$("fix").value.trim();if(!text)return $("fix").focus();const n=await api("follow",{id:j.id,fix:text});job=n;await load();n.id===j.id?(seen.delete($("next")),paintTask(),scrollTo({top:0})):go("#/task/"+n.id)}),true),
      h("span",{class:"soft"},T("Studio remembers this task and its result.")))):null);
  part($("steps"),[j.revision],()=>j.steps.length?h("section",{class:"sheet steps"},h("h2",{},T("Step by step")),j.steps.map((s,i)=>step(j,s,i))):null);
  const rows=route(data,j);
  part($("route"),rows,()=>[h("h2",{},T("Route sheet")),h("ol",{},rows.map(r=>{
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
  if(j.result&&!waiting)out.push(done?h("div",{html:markdown(j.result)}):h("section",{},h("h2",{},j.given&&!running?T("Your text, unchanged"):running?T("Version in progress"):T("Draft, not checked")),h("div",{html:markdown(j.result)})));
  else if(running)out.push(h("p",{class:"soft"},T("The result will appear here. You can close the tab, the work goes on.")));
  if(done||!running&&!waiting&&j.steps.some(s=>s.status==="done"))out.push(proofBlock(j));
  if(j.workspace_key&&Object.values(j.changes||{}).some(c=>c.before!==c.after)&&!waiting)out.push(changesBlock(j));
  if(done&&j.view.links.length)out.push(h("section",{},h("h2",{},T("Links from the answer")),h("p",{class:"soft"},T("Studio did not open them.")),h("ul",{},j.view.links.map(u=>h("li",{html:webLink(u,u)})))));
  if(j.notes.length)out.push(h("section",{},h("h2",{},T("Worth knowing")),h("ul",{},j.notes.map(n=>h("li",{},n)))));
  if(!running&&!waiting)out.push(after(j,done));
  return out;
}
function trouble(j){
  const v=j.view;
  const again=(text,extra,main)=>button(text,act(async()=>{job=await api("resume",{id:j.id,...extra});paintTask()}),main);
  return h("div",{class:"actions"},(v.spares||[]).slice(0,2).map((id,i)=>again(T("Continue with {0}",agentLabel(data,id)),{replace:id},i===0)),v.resumable&&button(v.code==="limit"?T("Add the same amount and continue"):v.spares?.length?T("Try again"):T("Continue from here"),act(async()=>{job=await api("resume",{id:j.id,...(v.code==="limit"?{extend:true}:{})});paintTask()}),!v.spares?.length),
    button(T("Start over"),()=>{form.text=j.given?"":j.task;form.given=j.given?j.steps[0].output:"";form.kind=j.given?"check":"do";kept.set("draft",form.text);kept.set("given",form.given);if(data.profiles.some(p=>p.id===j.profile.id))form.project=j.profile.id;go("#/")}),
    v.code==="denied"&&h("a",{href:"#/agents"},T("Check the agents")));
}
function permission(j,s){
  const who=agentLabel(data,s.model);
  if(s.status==="waiting_edit")return h("section",{class:"ask"},h("h2",{},T("Write the changes to “{0}”?",j.workspace_name)),
    s.shortened&&h("p",{class:"wait"},T("Only part of the changes is shown, the rest is too long.")),proofBlock(j,false),h("pre",{class:"diff",tabindex:"0"},diffLines(s.diff)),
    h("div",{class:"actions"},button(T("Write"),act(async()=>{job=await api("apply_edit",{id:j.id,ticket:s.patch_ticket});struck=job.view.code==="accepted_checked"?job.id:null;await load();paintTask()}),true),
      button(T("Do not write"),act(async()=>{job=await api("stop",{id:j.id});paintTask()}))));
  return h("section",{class:"ask"},h("h2",{},T("Send this to {0}?",who)),h("pre",{class:"wrap",tabindex:"0"},s.packet),
    h("div",{class:"actions"},button(T("Send"),act(async()=>{job=await api("approve",{id:j.id,ticket:s.ticket});paintTask()}),true),button(T("Stop the task"),act(async()=>{job=await api("stop",{id:j.id});paintTask()}))));
}
const diffLines=text=>String(text||"").split("\n").filter(l=>!/^(---|\+\+\+) /.test(l)).map(l=>h("span",{class:l[0]==="+"?"add":l[0]==="-"?"del":l.startsWith("@@")?"at":null},l||" "));
function changesBlock(j){
  const list=h("div",{class:"files"},h("p",{class:"soft"},T("Reading the changes…")));
  api("changes",{id:j.id}).then(r=>list.replaceChildren(...r.files.map((f,i)=>h("details",{"data-key":"file-"+f.path,open:r.files.length===1},h("summary",{},h("code",{},f.path)," ",f.status==="new"?T("new "):"",
    f.added?h("span",{class:"good"},"+"+f.added):null," ",f.removed?h("span",{class:"bad"},"−"+f.removed):null),h("pre",{class:"diff",tabindex:"0"},diffLines(f.diff)))))).catch(e=>list.replaceChildren(h("p",{class:"bad"},e.message)));
  return h("section",{},h("h2",{},T("Changes")),j.restored?h("p",{class:"soft"},T("Original files restored: {0}.",j.restored.files.length)+(j.restored.kept.length?T(" Left alone because you changed them later: {0}.",j.restored.kept.join(", ")):"")):null,list);
}
function ticks(label,c){
  if(!c||c.tone==="none"||!c.total||c.total>60)return null;
  return h("div",{class:"ticks","aria-hidden":"true"},h("span",{},label),Array.from({length:c.total},(_,i)=>h("i",{class:i<c.passed?"ok":null})));
}
function proofBlock(j,titled=true){
  const signs={good:"✓",bad:"×",none:"–",wait:"!"};
  const tests=()=>[ticks(T("before"),testsLine(j.checks_before)),ticks(T("now"),testsLine(j.checks)),
    j.checks.some(c=>c.detail)&&h("details",{"data-key":"tests"},h("summary",{},T("Test output")),
      j.checks.filter(c=>c.detail).map(c=>[h("p",{class:"soft"},T(c.label)),h("pre",{class:"wrap",tabindex:"0"},c.detail)]))];
  const answers={fixed:T("Addressed"),declined:T("Declined"),open:T("Unanswered")};
  const findings=()=>h("details",{"data-key":"findings"},h("summary",{},T("Findings and answers")),h("ul",{class:"notes"},
    j.findings.map(f=>h("li",{},h("p",{},f.problem),h("p",{class:f.action==="open"?"wait":"soft"},answers[f.action]+(f.why?": "+f.why:""))))));
  const row=r=>h("div",{},h("span",{class:r.tone,"aria-hidden":"true"},signs[r.tone]),h("dt",{},r.title),h("dd",{},r.text,r.checks&&tests(),r.findings&&findings()));
  return h("section",{},titled&&h("h2",{},j.status==="done"?T("Why you can trust this"):T("What was checked so far")),h("dl",{class:"proof"},proof(data,j).map(row)));
}
function after(j,done){
  const u=j.view.used,m=j.money,money=m&&u.calls?m.amount!=null?T(", the price is {0} USD",Number(m.amount.toPrecision(2))):m.known?T(", the price is known for {0} of them: {1} USD",m.known,Number(m.partial.toPrecision(2))):T(", the provider did not report the price"):"";
  return h("div",{class:"block"},h("div",{class:"actions"},
    j.result&&button(T("Copy the result"),async e=>{const b=e.currentTarget;try{await navigator.clipboard.writeText(j.result);b.textContent=T("Copied")}catch{toast(T("The browser did not allow access to the clipboard."))}}),
    j.workspace_key&&button(T("Open the folder"),act(()=>api("open_place",{id:j.id}))),
    j.view.can_restore&&button(T("Restore originals"),act(async()=>{if(confirm(T("Restore the original files? Anything you changed after the write stays."))){job=await api("restore",{id:j.id,confirmed:true});paintTask()}})),
        j.report&&link(T("Report"),act(()=>reportDialog(j))),done&&j.profile.github&&link(T("Send the report to GitHub"),act(()=>githubDialog(j))),
    link(T("Rename"),act(async()=>{const t=prompt(T("Task name"),j.title);if(t?.trim()){job=await api("rename",{id:j.id,title:t.trim()});await load();paintTask()}}))),
    (j.published||[]).map(p=>h("p",{class:"good"},T("Report on GitHub: "),h("span",{html:webLink(p.url,T("{0}, branch {1}",p.repo,p.branch))}))),
    h("p",{class:"soft small",style:"margin-top:14px"},T("Models were called {0} and worked for {1}{2}.",count(u.calls,"{0} time|{0} times"),spent(u.seconds),money)));
}
const spent=s=>s<60?count(Math.max(1,Math.round(s)),"{0} second|{0} seconds"):count(Math.round(s/60),"{0} minute|{0} minutes");
function modelLine(s){
  if(["studio","user"].includes(s.model)||!s.usage)return "";
  return s.model_confirmed?T("{0} answered.",s.model_confirmed):s.usage.model_requested?T("{0} was requested, the provider did not name the model that answered.",s.usage.model_requested):"";
}
function step(j,s,i){
  const who=agentLabel(data,s.model),name={product:s.model==="user"?T("text to check"):T("work"),review:T("looking for mistakes"),accept:T("decision"),apply:T("writing to the folder")}[s.role]||s.role;
  let json=null;try{json=["review","accept"].includes(s.role)&&s.output?JSON.parse(s.output.replace(/^```(?:json)?\s*|\s*```$/g,"")):null}catch{}
  const said=json?[json.summary||json.result,json.fix&&s.decision!=="PASS"&&T("**Sent back for fixes:** ")+json.fix].filter(x=>typeof x==="string").join("\n\n"):s.output;
  return h("details",{"data-key":"step-"+i},h("summary",{},h("b",{},who),", "+name+(s.round&&s.role!=="apply"?T(", attempt {0}",s.round+1):"")),h("div",{class:"body"},
    s.error&&h("p",{class:"bad"},s.error),s.overruled&&h("p",{class:"wait"},s.overruled),s.shortened&&h("p",{class:"wait"},T("The model received a shortened text, the whole of it did not fit.")),
    said?h("div",{html:markdown(said)}):!s.error&&h("p",{class:"soft"},T("No answer yet.")),
    s.finding_ids?.length&&h("ul",{class:"notes"},j.findings.filter(f=>s.finding_ids.includes(f.id)).map(f=>h("li",{},h("p",{},f.problem),f.quote&&h("p",{class:"soft"},T("“{0}”",f.quote)),f.fix&&h("p",{},T("How to fix: {0}",f.fix))))),
    modelLine(s)&&h("p",{class:"soft small",style:"margin-top:10px"},modelLine(s)),
    s.packet&&link(T("What exactly the model received"),()=>dialog(T("Sent to {0}",who),h("pre",{class:"wrap",tabindex:"0"},s.packet)))));
}
async function reportDialog(j){
  const r=await api("report",{id:j.id});
  dialog(T("Report"),!r.unchanged&&h("p",{class:"bad"},T("The report file changed after the task ended.")),h("p",{class:"soft"},T("It is stored on this computer and contains no source code.")),button(T("Show in Finder"),act(()=>api("open_report",{id:j.id}))),h("div",{html:markdown(r.text)}));
}
async function githubDialog(j){
  const p=await api("github_plan",{id:j.id});
  dialog(T("Send the report to GitHub?"),h("p",{},T("One file, {0}, goes to the repository {1}, branch {2}. Studio cannot undo this.",p.path,p.repo,p.branch)),p.warnings.length&&h("p",{class:"bad"},T("Check the text, it contains: {0}.",p.warnings.join(", "))),h("pre",{class:"wrap",tabindex:"0"},p.text),
    button(T("Send to {0}",p.repo),act(async()=>{job=await api("github_push",{id:j.id,ticket:p.ticket,confirmed:true});dialogBox.close();paintTask();toast(T("Report sent."))}),true));
}

// ---------- other pages ----------
const missing=text=>page.replaceChildren(h("div",{class:"column"},h("h1",{},text),h("p",{style:"margin-top:16px"},h("a",{href:"#/"},T("To a new task")))));
function allPage(){
  let find="",state="";
  const list=h("div",{}),paint=()=>{
    const rows=tasks().filter(j=>j.title.toLowerCase().includes(find.toLowerCase())&&(!state||(state==="done"?["done","reviewed","neutral"].includes(j.outcome?.tone):state==="stop"?["error","cancelled"].includes(j.outcome?.tone):j.outcome?.tone===state)));
    part(list,rows.map(j=>[j.id,j.title,j.outcome,j.updated]),()=>rows.length?h("ul",{class:"rows"},rows.map(j=>{const [tone,sign]=mark[j.outcome?.tone]||mark.neutral;return h("li",{},h("a",{href:taskHref(j)},h("b",{},j.title),h("span",{class:tone},sign+" "+(j.outcome?.label||"")),h("span",{class:"soft"},when(j.updated))))})):h("p",{class:"soft",style:"margin-top:20px"},T("Nothing found.")))};
  page.replaceChildren(h("h1",{},T("All tasks")),h("div",{class:"filters"},h("input",{type:"search",placeholder:T("Find a task"),"aria-label":T("Find a task"),oninput:e=>{find=e.target.value;paint()}}),
    select([["",T("All")],["waiting",T("Your turn")],["running",T("In progress")],["done",T("Completed")],["stop",T("Not completed")]],"",v=>{state=v;paint()},{"aria-label":T("State")})),list);
  allPage.paint=paint;paint();
}
function agentsPage(){
  const can={native:T("Writes code and texts, checks work."),proposal:T("Writes code and texts, checks work."),planned:T("Answers and checks work. Cannot edit files yet.")};
  const save=async body=>{Object.assign(data,await api("catalog_save",body));rail();agentsPage();toast(T("Saved."))};
  const result=h("div",{role:"status"});
  page.replaceChildren(h("div",{class:"column"},h("h1",{},T("Agents")),h("p",{style:"margin-top:14px"},T("Studio works through programs you are already signed in to. It never asks for keys. “Online” means that the agent answered within the last hour.")),
    h("div",{style:"margin-top:26px"},data.agents.map(a=>h("div",{class:"agent"},h("div",{},h("h2",{},a.label),h("p",{},can[a.edits]),
      h("p",{class:agentState(a).tone==="none"?"soft":agentState(a).tone},agentState(a).full),
      agentState(a).why&&h("p",{class:"soft"},a.failure),
      h("p",{class:"soft small"},T("Model {0}, {1}.",a.model,a.connection))),
      h("div",{class:"actions"},link(T("Change model"),act(async()=>{const m=prompt(T("The provider's name for the model"),a.model);if(m?.trim()&&m.trim()!==a.model)await save({model_id:a.id,model:m.trim()})})),
        link(a.enabled?T("Turn off"):T("Turn on"),act(()=>save({model_id:a.id,enabled:!a.enabled}))),a.custom&&link(T("Remove"),act(()=>save({model_id:a.id,remove:true}))))))),
    h("div",{class:"agent",style:"display:grid"},h("div",{},h("h2",{},T("Check the connections")),h("p",{class:"soft"},T("Looks for installed programs. Does not contact the network or the models.")),result),
      button(T("Check"),act(async()=>{result.textContent=T("Checking…");const r=await(await fetch("/api/check")).json();result.replaceChildren(...Object.entries(r.providers).map(([k,x])=>h("p",{class:x.ok?"good":"bad"},({codex:"Codex",claude:"Claude",antigravity:"Gemini"}[k])+": "+(x.ok?T("program found"):x.detail))))}))),
    h("details",{},h("summary",{},T("Add a model")),h("form",{class:"cols",onsubmit:e=>{e.preventDefault();const f=e.target.elements;act(()=>save({adapter:f.adapter.value,model:f.model.value.trim(),label:f.label.value.trim()}))({})}},
      h("label",{},T("Program"),h("select",{name:"adapter"},options([["codex","Codex"],["claude","Claude Code"],["antigravity","Antigravity"]],"codex"))),h("label",{},T("The provider's name for the model"),h("input",{name:"model",required:true})),h("label",{},T("Display name"),h("input",{name:"label",required:true,maxlength:"40"})),h("button",{class:"button"},T("Add"))))));
}

// ---------- navigation and refresh ----------
function show(){
  closeRail();dialogBox.open&&dialogBox.close();$("toast").hidden=true;
  document.title="Factory Studio";$("live").textContent="";
  const [,name="",id=""]=location.hash.split("/");
  ({"":newPage,task:()=>taskPage(id),all:allPage,project:()=>projectPage(id),agents:agentsPage}[name]||(()=>missing(T("There is no such page."))))();
  rail();scrollTo(0,0);
  if(name)page.focus({preventScroll:true});
}
// Reload at most once in 15 seconds: the draft is kept, and a page that stays wrong cannot loop.
function renew(why){
  if(Date.now()-Number(kept.get("reloaded-"+why)||0)<15000)return false;
  kept.set("reloaded-"+why,String(Date.now()));location.reload();
  return true;
}
async function load(){
  const fresh=await api("list");
  if(fresh.language!==words.code&&renew("language"))return;  // Changed in another tab: half of the texts come from the server.
  data=fresh;rail();
  if($("compose"))paintNew();
  if(!location.hash.split("/")[1]?.length)return;
  if(location.hash==="#/all")allPage.paint?.();
}
function tick(){
  const node=$("elapsed"),s=job?.steps.at(-1);
  if(!node||!s?.started)return;
  const n=Math.max(0,Math.round((Date.now()-new Date(s.started))/1000));
  node.textContent=n<60?T(" {0} s",n):T(" {0} min {1} s",Math.floor(n/60),n%60);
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
    // After a restart the page holds an old session token.
    if(e.code==="TOKEN"&&renew("token"))return;
    if(!offline){offline=true;toast(T("Studio does not answer. Your work is not lost, waiting for the connection."))}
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
  catch(e){page.replaceChildren(h("h1",{},T("Studio did not open")),h("p",{style:"margin-top:14px"},e.message))}
})();
