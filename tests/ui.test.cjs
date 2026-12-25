'use strict';
// The words a user reads: each one must follow from a recorded fact.
const fs=require('node:fs');
const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const {count,agentState,testsLine,doing,route,proof,whatModelsSee}=require('../factory_studio/ui/words.js');
const data={agents:[{id:'codex',label:'Codex'},{id:'claude',label:'Claude'}]};
const unit=(status,a,b,detail='')=>({tool:'unittest',status,counts:a==null?null:[a,b],detail});
const base={workspace_key:'k',workspace_name:'Проект',status:'done',steps:[],findings:[],checks:[],checks_before:[],view:{code:'accepted_checked'}};

test('Russian plurals',()=>{
  assert.deepEqual([1,2,5,11,21,112].map(n=>count(n,'файл','файла','файлов')),['1 файл','2 файла','5 файлов','11 файлов','21 файл','112 файлов']);
});
test('test results are never better than what ran',()=>{
  assert.equal(testsLine([{tool:'syntax',status:'passed'}]),null);
  assert.deepEqual(testsLine([unit('failed',2,4)]),{text:'2 из 4',tone:'bad',passed:2,total:4});
  assert.equal(testsLine([unit('passed',4,4)]).tone,'good');
  assert.equal(testsLine([unit('unavailable',null,null,'Нет библиотеки pandas. Установи…\nвывод')]).tone,'none');
  assert.equal(testsLine([unit('no_tests')]).text,'тестов нет');
  assert.equal(testsLine([unit('timeout')]).tone,'bad');
});
test('an agent is on line only after a recent answer',()=>{
  const now=new Date('2026-12-25T05:30:00'),say=a=>agentState(a,now),ok='2026-12-25T05:00:00';
  assert.equal(say({state:'answered',answered_at:ok}).word,'на связи');
  assert.equal(say({state:'stale',answered_at:'2026-12-22T05:11:00'}).word,'ответ 22 дек.');
  assert.deepEqual([say({state:'limit',limit_until:'2026-12-27T00:58:00',answered_at:ok}).word,say({state:'limit',limit_until:'2026-12-25T09:00:00'}).word,say({state:'limit'}).word],['лимит до 27 дек.','лимит до 09:00','лимит']);
  assert.match(say({state:'limit',limit_until:'2026-12-27T00:58:00'}).full,/доступ вернётся 27 декабря в 00:58/);
  assert.equal(say({state:'failed',kind:'failed',failed_at:'2026-12-24T22:41:00'}).word,'сбой 24 дек.');
  assert.equal(say({state:'failed',kind:'denied',failed_at:ok}).word,'нет доступа');
  for(const state of ['off','missing','limit','retry','failed','stale','unchecked'])assert.notEqual(say({state,answered_at:ok,failed_at:ok}).tone,'good',state);
});
test('route sheet tells the story in order',()=>{
  const steps=[{role:'product',model:'codex',status:'done',round:0,files:[{path:'src/a.py'}],checks:[unit('failed',3,4)]},{role:'review',model:'claude',status:'done',finding_ids:['R1.1']},
    {role:'accept',model:'codex',status:'done',decision:'PASS',overruled:'тесты'},{role:'product',model:'codex',status:'running',round:1}];
  assert.deepEqual(route(data,{...base,status:'running',checks_before:[unit('failed',2,4)],steps}).map(r=>[r.who,r.text,r.tone]),[
    ['Studio','Тесты до правки: 2 из 4','bad'],['Codex','Правка готова: a.py',''],['Studio','Тесты: 3 из 4','bad'],['Claude','Найдено: 1 замечание','wait'],
    ['Codex','Согласие отклонено: нет доказательств','wait'],['Codex','Работает','now']]);
  assert.equal(doing(data,{...base,steps}),'Codex исправляет замечания');
  assert.equal(doing(data,{...base,steps,stop:true}),'Останавливаю');
});
test('proof names what was not checked',()=>{
  const steps=[{role:'product',model:'codex',status:'done'},{role:'review',model:'claude',status:'done'}];
  const none=proof(data,{...base,steps,view:{code:'accepted_review'}});
  assert.match(none[0].text,/тестов нет.*только на проверку моделью/);assert.equal(none[0].tone,'none');
  const self=proof(data,{...base,steps,view:{code:'accepted_checked',independent:false}}).find(r=>r.title==='Проверка');
  assert.equal(self.tone,'none');assert.match(self.text,/независимой проверки не было/);
  const cheat=proof(data,{...base,steps,checks:[unit('passed',4,4)],tests_rewritten:['test_a.py']});
  assert.match(cheat.find(r=>r.title==='Тесты изменены').text,/С прежними тестами код не проходит/);
  const open=proof(data,{...base,steps,findings:[{action:'open'},{action:'fixed'}]}).find(r=>r.title==='Проверка');
  assert.equal(open.tone,'bad');assert.match(open.text,/без ответа 1/);
});
test('the launch screen says what models see and when files are written',()=>{
  const p={folder:'k',files:['*'],share:'files',write:false};
  assert.match(whatModelsSee(p),/увидят файлы проекта.*покажет изменения и спросит/);
  assert.match(whatModelsSee({...p,share:'text',write:true}),/но не код.*запишется в папку сама/);
  assert.match(whatModelsSee({...p,share:'none'}),/спросит тебя/);
});
test('model text cannot become markup',()=>{
  const context=vm.createContext({URL});
  vm.runInContext(fs.readFileSync(__dirname+'/../factory_studio/ui/markdown.js','utf8')+';globalThis.out=markdown;globalThis.link=webLink',context);
  const html=context.out('<img src=x onerror=alert(1)>\n\n[x](javascript:alert(1)) **<b>**\n\n```\n<script>\n```');
  assert.doesNotMatch(html,/<img|<script|<b>|href="javascript/);
  assert.doesNotMatch(context.link('javascript:alert(1)','x'),/<a/);
});
test('pages build nodes and never paste server text as HTML',()=>{
  const main=fs.readFileSync(__dirname+'/../factory_studio/ui/main.js','utf8');
  const raw=[...main.matchAll(/\bhtml:([^,})]+)/g)].map(m=>m[1].trim());
  assert.ok(raw.length>4);
  for(const x of raw)assert.match(x,/^(markdown\(|webLink\(|stamp\(|"Отчёт в GitHub: "\+webLink\()/,x);
  assert.equal((main.match(/innerHTML/g)||[]).length,1);
});
