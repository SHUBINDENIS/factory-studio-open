"use strict";
// Turns run facts into plain sentences. No DOM here, so every phrase can be tested.
// English is written in the code, other languages are looked up by the English phrase.
const words={code:"en",table:{}};
if(typeof LANGUAGE!=="undefined")Object.assign(words,LANGUAGE);
const T=(text,...args)=>{const found=words.table[text]??text;return args.length?found.replace(/\{(\d)\}/g,(_,i)=>args[i]):found};
// "{0} file|{0} files": English has two forms, Russian three.
function count(n,forms){
  const list=T(forms).split("|"),a=Math.abs(n)%100,b=a%10;
  const form=words.code==="ru"?(a>10&&a<20?2:b===1?0:b>1&&b<5?1:2):n===1?0:1;
  return list[form].replace("{0}",n);
}
const agentLabel=(data,id)=>id==="studio"?"Studio":id==="user"?T("You"):data.agents?.find(a=>a.id===id)?.label||id;
const fileList=files=>{const names=files.map(f=>f.path.split("/").at(-1));return names.slice(0,2).join(", ")+(names.length>2?T(" and {0} more",names.length-2):"")};

// One line about tests from Studio's own runs: {text, tone, passed, total}.
function testsLine(checks){
  const rows=(checks||[]).filter(c=>c.tool!=="syntax");
  if(!rows.length)return null;
  const known=rows.filter(c=>c.counts);
  if(known.length){
    const passed=known.reduce((s,c)=>s+c.counts[0],0),total=known.reduce((s,c)=>s+c.counts[1],0);
    const bad=rows.some(c=>["failed","timeout"].includes(c.status));
    return {text:T("{0} of {1}",passed,total),tone:bad?"bad":"good",passed,total};
  }
  if(rows.some(c=>c.status==="failed"))return {text:T("not passed"),tone:"bad"};
  if(rows.some(c=>c.status==="timeout"))return {text:T("did not finish in time"),tone:"bad"};
  if(rows.some(c=>c.status==="passed"))return {text:T("all passed"),tone:"good"};
  const why=rows.find(c=>c.status==="unavailable");
  return {text:why?why.detail.split("\n")[0]:T("no tests"),tone:"none"};
}
const locale=()=>words.code==="ru"?"ru-RU":"en-GB";
const sameDay=(a,b)=>a.toDateString()===b.toDateString();
const hhmm=d=>d.toLocaleTimeString(locale(),{hour:"2-digit",minute:"2-digit"});
const dayMonth=(d,month="long")=>d.toLocaleDateString(locale(),{day:"numeric",month});
const fullDate=d=>d.toLocaleDateString(locale(),words.code==="ru"?{}:{day:"numeric",month:"short",year:"numeric"});
const near=(d,now)=>sameDay(d,now)?hhmm(d):dayMonth(d,"short");
const exact=(d,now)=>sameDay(d,now)?T("today at {0}",hhmm(d)):T("on {0} at {1}",dayMonth(d),hhmm(d));
// The short word stands next to the agent, the full sentence explains it. Both state only what was recorded.
function agentState(a,now=new Date()){
  const at=k=>a[k]?new Date(a[k]):null,ok=at("answered_at"),bad=at("failed_at"),until=at("limit_until");
  const before=ok?T(" The last answer came {0}.",exact(ok,now)):"";
  switch(a.state){
    case "off":return {tone:"none",word:T("off"),full:T("Turned off.")};
    case "missing":return {tone:"bad",word:T("not installed"),full:T("The program is not installed.")};
    case "limit":return {tone:"bad",word:until?T("limit until {0}",near(until,now)):T("limit"),full:(until?T("The plan's limit is used up, access returns {0}.",exact(until,now)):T("The plan's limit is used up, the provider gave no date."))+before};
    case "retry":return {tone:"none",word:T("limit is over"),full:T("The limit should have been renewed by now. Studio will find out with the next task.")+before};
    case "failed":return a.kind==="denied"?{tone:"bad",word:T("no access"),full:T("No access, the last attempt was {0}.",exact(bad,now))+before,why:a.failure}:
      {tone:"bad",word:T("failed {0}",near(bad,now)),full:T("The last call failed {0}.",exact(bad,now))+before,why:a.failure};
    case "answered":return {tone:"good",word:T("online"),full:T("Online.")+before};
    case "stale":return {tone:"none",word:T("answered {0}",near(ok,now)),full:before.trim()+T(" Studio has not called it since.")};
    default:return {tone:"none",word:"",full:T("Has not answered yet.")};
  }
}
function doing(data,job){
  const s=job.steps.at(-1),who=s&&agentLabel(data,s.model);
  if(job.stop)return T("Stopping");
  if(!s||["done","error"].includes(s.status))return job.workspace_key&&!job.steps.length?T("Copying the folder and running the tests"):T("Handing over to the next agent");
  if(s.status==="checking")return T("Studio is running the tests");
  if(s.role==="product")return s.round?T("{0} is fixing the findings",who):job.workspace_key?T("{0} is working on the files",who):T("{0} is preparing an answer",who);
  if(s.role==="review")return T("{0} is looking for mistakes",who);
  if(s.role==="accept")return T("{0} is going through the findings and deciding",who);
  return T("Studio is writing the files");
}
// The route sheet: who did what, in order. index points to the step with the full text.
function route(data,job){
  const rows=[],add=(who,text,tone,index,at)=>rows.push({who,text,tone,index,at});
  const before=testsLine(job.checks_before);
  if(before&&job.workspace_key)add("Studio",T("Tests before the edit: {0}",before.text),before.tone==="good"?"":before.tone,null,job.steps[0]?.started);
  job.steps.forEach((s,i)=>{
    const who=agentLabel(data,s.model),at=s.ended||s.started;
    if(["running","checking","applying_edit","approved"].includes(s.status)){
      if(s.status==="checking")add(who,T("Edit is ready: {0}",fileList(s.files||[])),"",i,at);
      return add(s.status==="checking"?"Studio":who,{product:s.status==="checking"?T("Running the tests"):T("Working"),review:T("Looking for mistakes"),accept:T("Deciding"),apply:T("Writing the files")}[s.role],"now",i);
    }
    if(["waiting","waiting_edit"].includes(s.status))return add(who,s.status==="waiting_edit"?T("Waiting for permission to write the files"):T("Waiting for permission to send"),"wait",i);
    if(s.status!=="done")return add(who,s.status==="cancelled"?T("Stopped"):s.status==="interrupted"?T("Interrupted by a restart"):s.failure==="format"?T("Answer in the wrong format, trying again"):T("Failed"),"bad",i,at);
    if(s.role==="product"){
      if(s.model==="user")return add(who,T("Text handed over for checking"),"",i,at);
      add(who,s.files?s.files.length?T("Edit is ready: {0}",fileList(s.files)):T("No files changed"):s.round?T("Answer corrected"):T("Answer is ready"),"",i,at);
      const tests=testsLine(s.checks);
      if(tests)add("Studio",T("Tests: {0}",tests.text),tests.tone==="none"?"":tests.tone,i,at);
    }else if(s.role==="review"){
      const n=s.finding_ids?.length;
      add(who,s.unstructured?T("Findings as plain text"):n?T("Reported {0}",count(n,"{0} finding|{0} findings")):T("No mistakes found"),n?"wait":"good",i,at);
    }else if(s.role==="accept")add(who,s.overruled?T("Approval rejected: no proof"):s.decision==="PASS"?T("Accepted"):T("Sent back for fixes"),s.decision==="PASS"&&!s.overruled?"good":"wait",i,at);
    else add("Studio",T("Written to “{0}”",job.workspace_name),"good",i,at);
  });
  return rows;
}
// Why the result can be trusted, and what was not checked. Only facts that Studio has recorded.
function proof(data,job){
  const rows=[],add=(kind,tone,title,text,extra)=>rows.push({kind,tone,title,text,...extra});
  const last=role=>[...job.steps].reverse().find(s=>s.role===role&&s.status==="done");
  if(job.workspace_key){
    const now=testsLine(job.checks),was=testsLine(job.checks_before),only=T(" The decision rests only on a check by a model.");
    if(now&&now.tone!=="none")add("tests",now.tone,T("Tests"),was&&was.tone!=="none"?T("{0} before, {1} now",was.text,now.text):now.text[0].toUpperCase()+now.text.slice(1),{checks:true});
    else add("tests","none",T("Tests"),(now?now.text+".":T("The project has no tests."))+only,{checks:!!job.checks?.length});
    if(job.tests_rewritten)add("rewritten","bad",T("Tests changed"),T("The model rewrote {0}. The code fails the original tests.",job.tests_rewritten.join(", ")));
  }
  const review=last("review"),product=last("product");
  if(review){
    const who=agentLabel(data,review.model),n=job.findings.length,open=job.findings.filter(f=>f.action==="open").length;
    const same=job.view.independent===false;
    add("review",open?"bad":same?"none":"good",T("Review"),(n?`${who}: ${count(n,"{0} finding|{0} findings")}, ${open?T("{0} unanswered",open):T("all answered")}.`:T("{0} found no mistakes that change the result.",who))
      +(same?T(" One model did the work and checked it, there was no independent check."):""),{findings:n>0});
  }else if(product&&job.status!=="running")add("review","none",T("Review"),T("The work did not get as far as a check."));
  if(job.applied)add("files","good",T("Original files"),T("Kept. You can restore everything as it was."));
  else if(job.workspace_key&&!["running","waiting"].includes(job.status))add("files","none",T("Folder"),T("The project files were not changed."));
  return rows;
}
function whatModelsSee(profile){
  if(!profile.folder)return T("Models will see the task and each other's answers.");
  const files=profile.files[0]==="*"?T("the project files"):T("only {0}",profile.files.join(", "));
  return {files:T("Models will see {0}.",files),text:T("The reviewing model will see the task, file names and test results, but not the code."),none:T("Studio will ask you before anything goes to another model.")}[profile.share]
    +(profile.write?T(" A finished edit is written to the folder automatically, the original files are kept."):T(" Studio will show the changes and ask before writing to the folder."));
}
if(typeof module!=="undefined")module.exports={words,T,count,agentState,testsLine,doing,route,proof,whatModelsSee,fullDate};
