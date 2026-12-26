'use strict';
// The words a user reads: each one must follow from a recorded fact.
const fs=require('node:fs');
const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const {words,T,count,agentState,testsLine,doing,route,proof,whatModelsSee,fullDate}=require('../factory_studio/ui/words.js');
const russian=require('../factory_studio/ui/ru.json');
function inRussian(check){Object.assign(words,{code:'ru',table:russian});try{check()}finally{Object.assign(words,{code:'en',table:{}})}}
const data={agents:[{id:'codex',label:'Codex'},{id:'claude',label:'Claude'}]};
const unit=(status,a,b,detail='')=>({tool:'unittest',status,counts:a==null?null:[a,b],detail});
const base={workspace_key:'k',workspace_name:'Project',status:'done',steps:[],findings:[],checks:[],checks_before:[],view:{code:'accepted_checked'}};

test('plurals in both languages',()=>{
  const say=()=>[0,1,2,5,11,21,112].map(n=>count(n,'{0} file|{0} files'));
  assert.deepEqual(say(),['0 files','1 file','2 files','5 files','11 files','21 files','112 files']);
  inRussian(()=>assert.deepEqual(say(),['0 файлов','1 файл','2 файла','5 файлов','11 файлов','21 файл','112 файлов']));
});
test('Russian page uses Russian words, dates and word order',()=>inRussian(()=>{
  const now=new Date('2026-12-25T05:30:00'),say=a=>agentState(a,now);
  assert.equal(say({state:'limit',limit_until:'2026-12-27T00:58:00'}).full,'Лимит закончился, доступ вернётся 27 декабря в 00:58.');
  assert.equal(say({state:'stale',answered_at:'2026-12-22T05:11:00'}).word,'ответ 22 дек.');
  assert.equal(testsLine([unit('failed',2,4)]).text,'2 из 4');
  assert.equal(fullDate(now),'25.12.2026');
  assert.equal(T('{0} is looking for mistakes','$& {1}'),'$& {1} ищет ошибки');
}));
test('test results are never better than what ran',()=>{
  assert.equal(testsLine([{tool:'syntax',status:'passed'}]),null);
  assert.deepEqual(testsLine([unit('failed',2,4)]),{text:'2 of 4',tone:'bad',passed:2,total:4});
  assert.equal(testsLine([unit('passed',4,4)]).tone,'good');
  assert.equal(testsLine([unit('unavailable',null,null,'The library pandas is missing. Install…\noutput')]).tone,'none');
  assert.equal(testsLine([unit('no_tests')]).text,'no tests');
  assert.equal(testsLine([unit('timeout')]).tone,'bad');
});
test('an agent is on line only after a recent answer',()=>{
  const now=new Date('2026-12-25T05:30:00'),say=a=>agentState(a,now),ok='2026-12-25T05:00:00';
  assert.equal(say({state:'answered',answered_at:ok}).word,'online');
  assert.equal(say({state:'stale',answered_at:'2026-12-22T05:11:00'}).word,'answered 22 Dec');
  assert.deepEqual([say({state:'limit',limit_until:'2026-12-27T00:58:00',answered_at:ok}).word,say({state:'limit',limit_until:'2026-12-25T09:00:00'}).word,say({state:'limit'}).word],['limit until 27 Dec','limit until 09:00','limit']);
  assert.match(say({state:'limit',limit_until:'2026-12-27T00:58:00'}).full,/access returns on 27 December at 00:58/);
  assert.equal(say({state:'failed',kind:'failed',failed_at:'2026-12-24T22:41:00'}).word,'failed 24 Dec');
  assert.equal(say({state:'failed',kind:'denied',failed_at:ok}).word,'no access');
  for(const state of ['off','missing','limit','retry','failed','stale','unchecked'])assert.notEqual(say({state,answered_at:ok,failed_at:ok}).tone,'good',state);
});
test('route sheet tells the story in order',()=>{
  const steps=[{role:'product',model:'codex',status:'done',round:0,files:[{path:'src/a.py'}],checks:[unit('failed',3,4)]},{role:'review',model:'claude',status:'done',finding_ids:['R1.1']},
    {role:'accept',model:'codex',status:'done',decision:'PASS',overruled:'tests'},{role:'product',model:'codex',status:'running',round:1}];
  assert.deepEqual(route(data,{...base,status:'running',checks_before:[unit('failed',2,4)],steps}).map(r=>[r.who,r.text,r.tone]),[
    ['Studio','Tests before the edit: 2 of 4','bad'],['Codex','Edit is ready: a.py',''],['Studio','Tests: 3 of 4','bad'],['Claude','Reported 1 finding','wait'],
    ['Codex','Approval rejected: no proof','wait'],['Codex','Working','now']]);
  assert.equal(doing(data,{...base,steps}),'Codex is fixing the findings');
  assert.equal(doing(data,{...base,steps,stop:true}),'Stopping');
});
test('proof names what was not checked',()=>{
  const steps=[{role:'product',model:'codex',status:'done'},{role:'review',model:'claude',status:'done'}];
  const none=proof(data,{...base,steps,view:{code:'accepted_review'}});
  assert.match(none[0].text,/no tests.*only on a check by a model/);assert.equal(none[0].tone,'none');
  const self=proof(data,{...base,steps,view:{code:'accepted_checked',independent:false}}).find(r=>r.kind==='review');
  assert.equal(self.tone,'none');assert.match(self.text,/there was no independent check/);
  const cheat=proof(data,{...base,steps,checks:[unit('passed',4,4)],tests_rewritten:['test_a.py']});
  assert.match(cheat.find(r=>r.kind==='rewritten').text,/fails the original tests/);
  const open=proof(data,{...base,steps,findings:[{action:'open'},{action:'fixed'}]}).find(r=>r.kind==='review');
  assert.equal(open.tone,'bad');assert.match(open.text,/1 unanswered/);
});
test('the launch screen says what models see and when files are written',()=>{
  const p={folder:'k',files:['*'],share:'files',write:false};
  assert.match(whatModelsSee(p),/see the project files.*show the changes and ask/);
  assert.match(whatModelsSee({...p,share:'text',write:true}),/but not the code.*written to the folder automatically/);
  assert.match(whatModelsSee({...p,share:'none'}),/will ask you/);
});
test('model text cannot become markup',()=>{
  const context=vm.createContext({URL,T});
  vm.runInContext(fs.readFileSync(__dirname+'/../factory_studio/ui/markdown.js','utf8')+';globalThis.out=markdown;globalThis.link=webLink',context);
  const html=context.out('<img src=x onerror=alert(1)>\n\n[x](javascript:alert(1)) **<b>**\n\n```\n<script>\n```');
  assert.doesNotMatch(html,/<img|<script|<b>|href="javascript/);
  assert.doesNotMatch(context.link('javascript:alert(1)','x'),/<a/);
});
test('pages build nodes and never paste server text as HTML',()=>{
  const main=fs.readFileSync(__dirname+'/../factory_studio/ui/main.js','utf8');
  const raw=[...main.matchAll(/\bhtml:([^,})]+)/g)].map(m=>m[1].trim());
  assert.ok(raw.length>4);
  for(const x of raw)assert.match(x,/^(markdown\(|webLink\(|stamp\()/,x);
  assert.equal((main.match(/innerHTML/g)||[]).length,1);
});
