function canonical(value){if(value===null||typeof value!=="object")return JSON.stringify(value);if(Array.isArray(value))return "["+value.map(canonical).join(",")+"]";return "{"+Object.keys(value).sort().map(k=>JSON.stringify(k)+":"+canonical(value[k])).join(",")+"}";}

function structuralErrors(schema,value,path="$"){
  const errors=[]; const err=m=>errors.push(path+": "+m);
  const own=(o,k)=>Object.prototype.hasOwnProperty.call(o,k);
  const object=value!==null&&typeof value==="object"&&!Array.isArray(value);
  if(schema.type==="object"&&!object)err("object required");
  if(schema.type==="array"&&!Array.isArray(value))err("array required");
  if(schema.type==="string"&&typeof value!=="string")err("string required");
  if(schema.type==="integer"&&!Number.isSafeInteger(value))err("safe integer required");
  if(schema.const!==undefined&&value!==schema.const)err("const");
  if(schema.enum&&!schema.enum.includes(value))err("enum");
  if(typeof value==="string"){
    if(schema.pattern&&!new RegExp(schema.pattern).test(value))err("pattern");
    if(schema.minLength!==undefined&&value.length<schema.minLength)err("minLength");
    if(schema.format==="date-time"){
      const m=value.match(/^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.\d+)?(Z|[+-]\d\d:\d\d)$/);
      if(!m||!Number.isFinite(Date.parse(value)))err("date-time");
      else {const [y,mo,d,h,mi,s]=m.slice(1,7).map(Number);const days=mo>=1&&mo<=12?new Date(Date.UTC(y,mo,0)).getUTCDate():0;if(d<1||d>days||h>23||mi>59||s>59|| (m[7]!=="Z"&&(Number(m[7].slice(1,3))>23||Number(m[7].slice(4))>59)))err("date-time range");}
    }
  }
  if(typeof value==="number"&&schema.minimum!==undefined&&value<schema.minimum)err("minimum");
  if(object){
    for(const k of schema.required||[])if(!own(value,k))err("missing "+k);
    if(schema.additionalProperties===false)for(const k of Object.keys(value))if(!own(schema.properties||{},k))err("unexpected "+k);
    for(const [k,s] of Object.entries(schema.properties||{}))if(own(value,k))errors.push(...structuralErrors(s,value[k],path+"."+k));
  }
  if(Array.isArray(value)){
    if(schema.minItems!==undefined&&value.length<schema.minItems)err("minItems");
    if(schema.uniqueItems&&new Set(value.map(canonical)).size!==value.length)err("uniqueItems");
    if(schema.items)value.forEach((v,i)=>errors.push(...structuralErrors(schema.items,v,path+"["+i+"]")));
  }
  for(const rule of schema.allOf||[])if(!rule.if||structuralErrors(rule.if,value,path).length===0)errors.push(...structuralErrors(rule.then||rule,value,path));
  return errors;
}

function emptyLedger(){return {tasks:{},events:{}};}

function applyEvent(ledger,event,schema,checks){
  const ret=(status,reason,state=ledger)=>({status,reason,state});
  const own=(o,k)=>Object.prototype.hasOwnProperty.call(o,k);
  const errors=structuralErrors(schema,event);
  if(errors.length)return ret("REJECTED",errors.join("; "));
  if(event.policy_revision!=="GOV-001")return ret("REJECTED","policy version");
  if(!checks||typeof checks.authorize!=="function"||checks.authorize(event)!==true)return ret("REJECTED","authority unverified");
  const id=event.event_id, tId=event.task_id, p=event.payload, role=event.sender.role, type=event.type;
  if(own(ledger.events,id))return canonical(ledger.events[id])===canonical(event)?ret("DUPLICATE","already accepted"):ret("QUARANTINED","ID collision");
  if(event.supersedes)return ret("REJECTED","correction semantics not implemented in REV02");
  const gov=role==="GOV", toGov=event.recipients.includes("GOV");
  const task=own(ledger.tasks,tId)?ledger.tasks[tId]:null;
  for(const parent of event.causal_event_ids){if(!own(ledger.events,parent))return ret("PENDING","missing causal parent");if(ledger.events[parent].task_id!==tId)return ret("REJECTED","cross-task causal reference unsupported");}
  const state=JSON.parse(JSON.stringify(ledger)); let t=state.tasks[tId];
  const accepted=()=>{state.events[id]=JSON.parse(JSON.stringify(event));return ret("ACCEPTED","",state)};
  const reject=r=>ret("REJECTED",r);
  const actor=task&&task.assigned_role===role&&task.instance_id===event.sender.instance_id;
  const validEvidence=()=>Array.isArray(p.artifacts)&&p.artifacts.length>0&&typeof checks.evidence==="function"&&p.artifacts.every(a=>checks.evidence(a,event)===true);
  if(type==="TASK_REQUEST"){
    if(task||event.attempt!==0||event.expected_task_revision!==0||!toGov||!checks.registeredTask||checks.registeredTask(tId)!==true)return reject("invalid registered proposal");
    state.tasks[tId]={status:"PROPOSED",revision:1,attempt:0,assigned_role:null,instance_id:null,subject_sha:null,requests:{},results:{},required_reviews:[]};return accepted();
  }
  if(!task)return ret("PENDING","task not registered");
  if(event.attempt!==task.attempt)return reject("stale or wrong attempt");
  const informational=["ACK","QUESTION","RESPONSE","FINDING","PROGRESS"].includes(type);
  if(event.expected_task_revision>task.revision)return ret("PENDING","future revision");
  if(!informational&&event.expected_task_revision!==task.revision)return reject("stale task revision");
  if(type!=="TASK_ASSIGN"&&type!=="REASSIGN"&&!event.causal_event_ids.length)return reject("causal reference required");
  if(["CLOSED","CANCELLED"].includes(task.status)&&!["ACK","QUESTION","RESPONSE"].includes(type))return reject("terminal task");
  const mutate=(status)=>{t.status=status;t.revision++;return accepted()};
  if(type==="TASK_ASSIGN"){
    if(!gov||task.status!=="PROPOSED"||!["DEV","IBR","AUD","GOV"].includes(p.assigned_role)||!event.recipients.includes(p.assigned_role)||typeof checks.reviewPolicy!=="function")return reject("assignment authority/state");
    const required=checks.reviewPolicy(event);if(!Array.isArray(required)||!required.length||new Set(required).size!==required.length||required.some(r=>!["IBR","AUD"].includes(r)))return reject("explicit review policy required");
    t.assigned_role=p.assigned_role;t.instance_id=p.assigned_instance_id;t.attempt=1;t.baseline_sha=p.baseline_sha;t.target_branch=p.target_branch;t.write_scope=p.write_scope;t.required_reviews=[...required];return mutate("ASSIGNED");
  }
  if(type==="ACK"){
    const parent=ledger.events[p.ack_event_id];if(!parent||parent.task_id!==tId||parent.type==="ACK"||!parent.recipients.includes(role)||!event.recipients.includes(parent.sender.role)||!event.causal_event_ids.includes(p.ack_event_id))return reject("invalid ACK");return accepted();
  }
  if(type==="TASK_ACCEPT"){if(!actor||!toGov||task.status!=="ASSIGNED")return reject("accept authority/state");return mutate("IN_PROGRESS")}
  if(type==="PROGRESS"){if(!actor||!toGov||task.status!=="IN_PROGRESS"||!validEvidence())return reject("progress authority/state/evidence");return accepted()}
  if(type==="BLOCKED"){if((!actor&&!gov)||!toGov||!["ASSIGNED","IN_PROGRESS","SUBMITTED"].includes(task.status))return reject("block authority/state");t.prior_state=task.status;return mutate("BLOCKED")}
  if(type==="HANDOFF"){
    if(!actor||!toGov||task.status!=="IN_PROGRESS"||!validEvidence())return reject("handoff authority/state/evidence");
    const checkpoints=p.artifacts.filter(a=>a.kind==="checkpoint");if(checkpoints.length!==1||checkpoints[0].branch!==task.target_branch||!p.subject_sha||p.subject_sha!==checkpoints[0].commit_sha)return reject("one matching pinned checkpoint required");
    t.subject_sha=p.subject_sha;t.requests={};t.results={};return mutate("SUBMITTED");
  }
  if(type==="VERIFY_REQUEST"){
    const targets=event.recipients.filter(r=>["IBR","AUD"].includes(r));
    if(!gov||task.status!=="SUBMITTED"||p.subject_sha!==task.subject_sha||targets.length!==1||!task.required_reviews.includes(targets[0])||!p.assigned_instance_id||own(task.requests,targets[0])||targets[0]===task.assigned_role)return reject("verify request authority/state/subject/independence");
    t.requests[targets[0]]={id,instance:p.assigned_instance_id,spec:p.benchmark_spec_version};t.revision++;return accepted();
  }
  if(type==="VERIFY_RESULT"){
    const req=task.requests[role];
    if(!req||!toGov||task.status!=="SUBMITTED"||req.instance!==event.sender.instance_id||!event.causal_event_ids.includes(req.id)||p.subject_sha!==task.subject_sha||p.benchmark_spec_version!==req.spec||own(task.results,role)||!validEvidence())return reject("verify result authority/state/subject/spec/evidence");
    t.results[role]={id,result:p.result};t.revision++;return accepted();
  }
  if(type==="DECISION"){
    if(!gov)return reject("GOV only");
    if(task.status==="BLOCKED"){const prior=t.prior_state;delete t.prior_state;return mutate(prior)}
    if(task.status!=="SUBMITTED"||!task.required_reviews.every(r=>task.results[r]?.result==="PASS"))return reject("required independent PASS missing");
    return mutate("VERIFIED");
  }
  if(type==="CLOSE"){if(!gov||task.status!=="VERIFIED")return reject("close authority/state");return mutate("CLOSED")}
  if(type==="CANCEL"){if(!gov)return reject("GOV only");return mutate("CANCELLED")}
  if(type==="REASSIGN"){
    if(!gov||!["ASSIGNED","IN_PROGRESS","BLOCKED","SUBMITTED"].includes(task.status)||p.next_attempt!==task.attempt+1||p.assigned_role!==task.assigned_role||!event.recipients.includes(p.assigned_role)||p.target_branch===task.target_branch)return reject("reassign requires fresh isolated branch and same role");
    t.attempt=p.next_attempt;t.instance_id=p.assigned_instance_id;t.target_branch=p.target_branch;t.baseline_sha=p.baseline_sha;t.write_scope=p.write_scope;t.subject_sha=null;t.requests={};t.results={};delete t.prior_state;return mutate("ASSIGNED");
  }
  if(type==="FINDING"){if(!["AUD","IBR","DEV"].includes(role)||!toGov||!validEvidence())return reject("finding authority/evidence");return accepted()}
  if(type==="QUESTION"||type==="RESPONSE")return accepted();
  return reject("unsupported event");
}

function runTests(schema){
 const tasks="TCHP-20261214-001", repo="example/sandbox", a="a".repeat(40), b="b".repeat(40), c="c".repeat(40);
 const uuid=n=>"00000000-0000-4000-8000-"+String(n).padStart(12,"0");
 const actors={GOV:uuid(101),DEV:uuid(102),IBR:uuid(103),AUD:uuid(104)};
 const checks={authorize:e=>e.sender.instance_id===actors[e.sender.role]||e.sender.role==="DEV"&&e.sender.instance_id===uuid(105),registeredTask:id=>id===tasks,evidence:x=>x.repository===repo&&[b,c].includes(x.commit_sha),reviewPolicy:()=>["IBR","AUD"]};
 let sequence=0;
 const msg=(type,role,rev,attempt,payload,causal=[],recipients=["GOV"],instance=actors[role])=>({protocol_version:"0.1",policy_revision:"GOV-001",event_id:uuid(++sequence),task_id:tasks,type,sender:{role,instance_id:instance},recipients,created_at:"2026-12-14T09:00:00+09:00",causal_event_ids:causal,expected_task_revision:rev,attempt,payload:{summary:type,...payload}});
 const checkpoint={repository:repo,commit_sha:b,path:"checkpoint.json",branch:"dev-sandbox",kind:"checkpoint"};
 const report={repository:repo,commit_sha:c,path:"report.json",kind:"report"};
 const cases=[];
 const equal=(x,y)=>{if(canonical(x)!==canonical(y))throw Error("expected "+canonical(y)+" got "+canonical(x))};
 const test=(id,name,fn)=>{try{fn();cases.push({id,name,result:"PASS"})}catch(e){cases.push({id,name,result:"FAIL",detail:String(e)})}};
 const send=(s,e,status="ACCEPTED")=>{const r=applyEvent(s,e,schema,checks);if(r.status!==status)throw Error("expected "+status+" got "+r.status+": "+r.reason);if(status!=="ACCEPTED")equal(r.state,s);return r.state};
 const req=msg("TASK_REQUEST","DEV",0,0,{});
 const assign=msg("TASK_ASSIGN","GOV",1,0,{assigned_role:"DEV",assigned_instance_id:actors.DEV,target_branch:"dev-sandbox",baseline_sha:a,write_scope:["src/"],acceptance_criteria:["synthetic"]},[req.event_id],["DEV"]);
 const ack=msg("ACK","DEV",2,1,{ack_event_id:assign.event_id},[assign.event_id]);
 const accept=msg("TASK_ACCEPT","DEV",2,1,{},[assign.event_id]);
 const hand=msg("HANDOFF","DEV",3,1,{subject_sha:b,artifacts:[checkpoint]},[accept.event_id]);
 const v1=msg("VERIFY_REQUEST","GOV",4,1,{subject_sha:b,benchmark_spec_version:"spec-1",assigned_instance_id:actors.IBR},[hand.event_id],["IBR"]);
 const v2=msg("VERIFY_REQUEST","GOV",5,1,{subject_sha:b,benchmark_spec_version:"audit-1",assigned_instance_id:actors.AUD},[hand.event_id],["AUD"]);
 const r1=msg("VERIFY_RESULT","IBR",6,1,{subject_sha:b,benchmark_spec_version:"spec-1",result:"PASS",artifacts:[report]},[v1.event_id]);
 const r2=msg("VERIFY_RESULT","AUD",7,1,{subject_sha:b,benchmark_spec_version:"audit-1",result:"PASS",artifacts:[report]},[v2.event_id]);
 const verify=msg("DECISION","GOV",8,1,{reason:"reviews pass"},[r1.event_id,r2.event_id]);
 const close=msg("CLOSE","GOV",9,1,{reason:"complete"},[verify.event_id]);
 const events=[req,assign,ack,accept,hand,v1,v2,r1,r2,verify,close];
 const prefix=n=>events.slice(0,n).reduce((s,e)=>send(s,e),emptyLedger());
 test("R02-01","normal lifecycle with two independent reviews",()=>{const s=prefix(11);equal(s.tasks[tasks].status,"CLOSED");equal(s.tasks[tasks].revision,10);equal(Object.keys(s.events).length,11)});
 test("R02-02","ACK does not advance task",()=>equal(prefix(3).tasks[tasks].revision,2));
 test("R02-03","duplicate event is no-op",()=>{const s=prefix(4);send(s,accept,"DUPLICATE")});
 test("R02-04","same ID different payload quarantined",()=>send(prefix(4),{...accept,payload:{summary:"changed"}},"QUARANTINED"));
 test("R02-05","missing causal event pending",()=>send(prefix(2),hand,"PENDING"));
 test("R02-06","future revision pending",()=>send(prefix(2),{...accept,expected_task_revision:8},"PENDING"));
 test("R02-07","DEV cannot close",()=>send(prefix(10),{...close,sender:{role:"DEV",instance_id:actors.DEV}},"REJECTED"));
 test("R02-08","wrong candidate cannot certify",()=>send(prefix(7),{...r1,payload:{...r1.payload,subject_sha:a}},"REJECTED"));
 test("R02-09","unsupported protocol version",()=>send(emptyLedger(),{...req,protocol_version:"9.9"},"REJECTED"));
 test("R02-10","required field missing",()=>{const {event_id,...bad}=req;send(emptyLedger(),bad,"REJECTED")});
 test("R02-11","missing evidence cannot submit",()=>send(prefix(4),{...hand,payload:{...hand.payload,artifacts:[]}},"REJECTED"));
 test("R02-12","unverified evidence cannot submit",()=>send(prefix(4),{...hand,payload:{...hand.payload,artifacts:[{...checkpoint,repository:"unknown/repo"}]}},"REJECTED"));
 test("R02-13","FAIL cannot become VERIFIED",()=>{let s=send(prefix(7),{...r1,payload:{...r1.payload,result:"FAIL"}});s=send(s,r2);send(s,verify,"REJECTED")});
 test("R02-14","UNKNOWN cannot become VERIFIED",()=>{let s=send(prefix(7),{...r1,payload:{...r1.payload,result:"UNKNOWN"}});s=send(s,r2);send(s,verify,"REJECTED")});
 test("R02-15","missing independent review prevents verification",()=>send(prefix(8),{...verify,expected_task_revision:7,causal_event_ids:[r1.event_id]},"REJECTED"));
 test("R02-16","wrong reviewer instance rejected",()=>send(prefix(7),{...r1,sender:{role:"IBR",instance_id:uuid(999)}},"REJECTED"));
 test("R02-17","wrong specification rejected",()=>send(prefix(7),{...r1,payload:{...r1.payload,benchmark_spec_version:"other"}},"REJECTED"));
 test("R02-18","old attempt cannot submit after reassignment",()=>{const re=msg("REASSIGN","GOV",3,1,{reason:"takeover",next_attempt:2,assigned_role:"DEV",assigned_instance_id:uuid(105),target_branch:"dev-new",baseline_sha:a,write_scope:["src/"]},[accept.event_id],["DEV"]);const s=send(prefix(4),re);equal(s.tasks[tasks].attempt,2);send(s,hand,"REJECTED")});
 test("R02-19","same-branch takeover rejected",()=>{const re=msg("REASSIGN","GOV",3,1,{reason:"takeover",next_attempt:2,assigned_role:"DEV",assigned_instance_id:uuid(105),target_branch:"dev-sandbox",baseline_sha:a,write_scope:["src/"]},[accept.event_id],["DEV"]);send(prefix(4),re,"REJECTED")});
 test("R02-20","block and explicit unblock restore prior state",()=>{const block=msg("BLOCKED","DEV",3,1,{blocked_reason:"synthetic"},[accept.event_id]);const unblock=msg("DECISION","GOV",4,1,{reason:"resolved"},[block.event_id]);equal(send(send(prefix(4),block),unblock).tasks[tasks].status,"IN_PROGRESS")});
 test("R02-21","invalid timestamp rejected",()=>send(emptyLedger(),{...req,created_at:"2026-02-30T09:00:00+09:00"},"REJECTED"));
 test("R02-22","replay deterministic",()=>equal(prefix(11),prefix(11)));
 test("R02-23","unauthenticated event rejected",()=>send(emptyLedger(),{...req,sender:{role:"DEV",instance_id:uuid(999)}},"REJECTED"));
 test("R02-24","stale revision rejected",()=>send(prefix(4),{...hand,expected_task_revision:2},"REJECTED"));
 test("R02-25","direct assignment by DEV rejected",()=>send(prefix(1),{...assign,sender:{role:"DEV",instance_id:actors.DEV}},"REJECTED"));
 test("R02-26","no mutation on reject",()=>{const s=prefix(4), before=canonical(s);send(s,{...hand,payload:{...hand.payload,subject_sha:a}},"REJECTED");equal(canonical(s),before)});
 test("R02-27","terminal cancellation cannot submit",()=>{const cancel=msg("CANCEL","GOV",3,1,{reason:"cancel"},[accept.event_id]);send(send(prefix(4),cancel),hand,"REJECTED")});
 test("R02-28","NOT_EVALUATED cannot become VERIFIED",()=>{let s=send(prefix(7),{...r1,payload:{...r1.payload,result:"NOT_EVALUATED"}});s=send(s,r2);send(s,verify,"REJECTED")});
 return cases;
}

export { structuralErrors, emptyLedger, applyEvent, runTests };
