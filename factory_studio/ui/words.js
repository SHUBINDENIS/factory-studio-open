"use strict";
// Turns run facts into plain sentences. No DOM here, so every phrase can be tested.
const plural=(n,one,few,many)=>{const a=Math.abs(n)%100,b=a%10;return a>10&&a<20?many:b===1?one:b>1&&b<5?few:many};
const count=(n,...forms)=>n+" "+plural(n,...forms);
const agentLabel=(data,id)=>id==="studio"?"Studio":id==="user"?"Ты":data.agents?.find(a=>a.id===id)?.label||id;
const fileList=files=>{const names=files.map(f=>f.path.split("/").at(-1));return names.slice(0,2).join(", ")+(names.length>2?" и ещё "+(names.length-2):"")};

// One line about tests from Studio's own runs: {text, tone, passed, total}.
function testsLine(checks){
  const rows=(checks||[]).filter(c=>c.tool!=="syntax");
  if(!rows.length)return null;
  const known=rows.filter(c=>c.counts);
  if(known.length){
    const passed=known.reduce((s,c)=>s+c.counts[0],0),total=known.reduce((s,c)=>s+c.counts[1],0);
    const bad=rows.some(c=>["failed","timeout"].includes(c.status));
    return {text:`${passed} из ${total}`,tone:bad?"bad":"good",passed,total};
  }
  if(rows.some(c=>c.status==="failed"))return {text:"не прошли",tone:"bad"};
  if(rows.some(c=>c.status==="timeout"))return {text:"не закончились вовремя",tone:"bad"};
  if(rows.some(c=>c.status==="passed"))return {text:"прошли",tone:"good"};
  const why=rows.find(c=>c.status==="unavailable");
  return {text:why?why.detail.split("\n")[0]:"тестов нет",tone:"none"};
}
const sameDay=(a,b)=>a.toDateString()===b.toDateString();
const hhmm=d=>d.toLocaleTimeString("ru-RU",{hour:"2-digit",minute:"2-digit"});
const near=(d,now)=>sameDay(d,now)?hhmm(d):d.toLocaleDateString("ru-RU",{day:"numeric",month:"short"});
const exact=(d,now)=>(sameDay(d,now)?"сегодня":d.toLocaleDateString("ru-RU",{day:"numeric",month:"long"}))+" в "+hhmm(d);
// The short word stands next to the agent, the full sentence explains it. Both state only what was recorded.
function agentState(a,now=new Date()){
  const at=k=>a[k]?new Date(a[k]):null,ok=at("answered_at"),bad=at("failed_at"),until=at("limit_until");
  const before=ok?` Последний ответ ${exact(ok,now)}.`:"";
  switch(a.state){
    case "off":return {tone:"none",word:"выключен",full:"Выключен."};
    case "missing":return {tone:"bad",word:"не установлен",full:"Программа не установлена."};
    case "limit":return {tone:"bad",word:until?"лимит до "+near(until,now):"лимит",full:(until?`Лимит закончился, доступ вернётся ${exact(until,now)}.`:"Лимит закончился, срок провайдер не назвал.")+before};
    case "retry":return {tone:"none",word:"лимит прошёл",full:"Лимит по сроку уже должен был обновиться. Studio проверит это при следующей задаче."+before};
    case "failed":return a.kind==="denied"?{tone:"bad",word:"нет доступа",full:`Нет доступа, последняя попытка ${exact(bad,now)}.`+before,why:a.failure}:
      {tone:"bad",word:"сбой "+near(bad,now),full:`Последний вызов не удался ${exact(bad,now)}.`+before,why:a.failure};
    case "answered":return {tone:"good",word:"на связи",full:`На связи.${before}`};
    case "stale":return {tone:"none",word:"ответ "+near(ok,now),full:before.trim()+" С тех пор Studio его не вызывала."};
    default:return {tone:"none",word:"",full:"Ещё не отвечал."};
  }
}
function doing(data,job){
  const s=job.steps.at(-1),who=s&&agentLabel(data,s.model);
  if(job.stop)return "Останавливаю";
  if(!s||["done","error"].includes(s.status))return job.workspace_key&&!job.steps.length?"Готовлю копию папки и запускаю тесты":"Передаю следующему";
  if(s.status==="checking")return "Studio запускает тесты";
  if(s.role==="product")return who+(s.round?" исправляет замечания":job.workspace_key?" работает с файлами":" готовит ответ");
  if(s.role==="review")return who+" ищет ошибки";
  if(s.role==="accept")return who+" сверяет замечания и принимает решение";
  return "Studio записывает файлы";
}
// The route sheet: who did what, in order. index points to the step with the full text.
function route(data,job){
  const rows=[],add=(who,text,tone,index,at)=>rows.push({who,text,tone,index,at});
  const before=testsLine(job.checks_before);
  if(before&&job.workspace_key)add("Studio","Тесты до правки: "+before.text,before.tone==="good"?"":before.tone,null,job.steps[0]?.started);
  job.steps.forEach((s,i)=>{
    const who=agentLabel(data,s.model),at=s.ended||s.started;
    if(["running","checking","applying_edit","approved"].includes(s.status)){
      if(s.status==="checking")add(who,"Правка готова: "+fileList(s.files||[]),"",i,at);
      return add(s.status==="checking"?"Studio":who,{product:s.status==="checking"?"Запускает тесты":"Работает",review:"Ищет ошибки",accept:"Принимает решение",apply:"Записывает файлы"}[s.role],"now",i);
    }
    if(["waiting","waiting_edit"].includes(s.status))return add(who,s.status==="waiting_edit"?"Ждёт разрешения записать файлы":"Ждёт разрешения на отправку","wait",i);
    if(s.status!=="done")return add(who,s.status==="cancelled"?"Остановлено":s.status==="interrupted"?"Прервано перезапуском":s.failure==="format"?"Ответ не по формату, повтор":"Не получилось","bad",i,at);
    if(s.role==="product"){
      if(s.model==="user")return add(who,"Текст передан на проверку","",i,at);
      add(who,s.files?s.files.length?"Правка готова: "+fileList(s.files):"Файлы не изменены":s.round?"Ответ исправлен":"Ответ готов","",i,at);
      const tests=testsLine(s.checks);
      if(tests)add("Studio","Тесты: "+tests.text,tests.tone==="none"?"":tests.tone,i,at);
    }else if(s.role==="review"){
      const n=s.finding_ids?.length;
      add(who,s.unstructured?"Замечания текстом":n?"Найдено: "+count(n,"замечание","замечания","замечаний"):"Ошибок не найдено",n?"wait":"good",i,at);
    }else if(s.role==="accept")add(who,s.overruled?"Согласие отклонено: нет доказательств":s.decision==="PASS"?"Принято":"Возвращено на исправление",s.decision==="PASS"&&!s.overruled?"good":"wait",i,at);
    else add("Studio","Записано в папку «"+job.workspace_name+"»","good",i,at);
  });
  return rows;
}
// Why the result can be trusted, and what was not checked. Only facts that Studio has recorded.
function proof(data,job){
  const rows=[],add=(tone,title,text,extra)=>rows.push({tone,title,text,...extra});
  const last=role=>[...job.steps].reverse().find(s=>s.role===role&&s.status==="done");
  if(job.workspace_key){
    const now=testsLine(job.checks),was=testsLine(job.checks_before);
    if(now&&now.tone!=="none")add(now.tone,"Тесты",was&&was.tone!=="none"?`Было ${was.text}, стало ${now.text}`:now.text[0].toUpperCase()+now.text.slice(1),{checks:true});
    else add("none","Тесты",now?now.text+". Решение опирается только на проверку моделью.":"В проекте тестов нет. Решение опирается только на проверку моделью.",{checks:!!job.checks?.length});
    if(job.tests_rewritten)add("bad","Тесты изменены",`Исполнитель переписал ${job.tests_rewritten.join(", ")}. С прежними тестами код не проходит.`);
  }
  const review=last("review"),product=last("product");
  if(review){
    const who=agentLabel(data,review.model),n=job.findings.length,open=job.findings.filter(f=>f.action==="open").length;
    const same=job.view.independent===false;
    add(open?"bad":same?"none":"good","Проверка",(n?`${who}: ${count(n,"замечание","замечания","замечаний")}, ${open?"без ответа "+open:"на все есть ответ"}.`:`${who}: ошибок, меняющих результат, не найдено.`)
      +(same?" Делала и проверяла одна модель, независимой проверки не было.":""),{findings:n>0});
  }else if(product&&job.status!=="running")add("none","Проверка","До проверки дело не дошло.");
  if(job.applied)add("good","Исходные файлы","Сохранены. Можно вернуть всё как было.");
  else if(job.workspace_key&&!["running","waiting"].includes(job.status))add("none","Папка","Файлы проекта не изменены.");
  return rows;
}
function whatModelsSee(profile,scan){
  if(!profile.folder)return "Модели увидят текст задачи и ответы друг друга.";
  const files=profile.files[0]==="*"?(scan?"файлы проекта, "+count(scan.text,"штука","штуки","штук"):"файлы проекта"):"только "+profile.files.join(", ");
  return {files:"Модели увидят "+files+".",text:"Проверяющая модель увидит задачу, имена файлов и итоги тестов, но не код.",none:"Перед каждой передачей другой модели Studio спросит тебя."}[profile.share]
    +(profile.write?" Готовая правка запишется в папку сама, исходные файлы сохранятся.":" Перед записью в папку Studio покажет изменения и спросит.");
}
if(typeof module!=="undefined")module.exports={plural,count,agentState,testsLine,doing,route,proof,whatModelsSee};
