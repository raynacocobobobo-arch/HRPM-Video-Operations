// Run: node preview/test_transfer_v71.cjs
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),assert=require('node:assert/strict');
const {randomUUID}=require('node:crypto'),map=new Map();
const sandbox={URL,crypto:{randomUUID},localStorage:{getItem:k=>map.get(k)||null,setItem:(k,v)=>map.set(k,v)},navigator:{locks:{request:async(k,fn)=>fn()}}};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'hrpm-demo-v7.js'),'utf8'),sandbox);
async function main(){
 const api=sandbox.HRPMDemo,month='2026-07',src=api.fixtureEmployee,day=api.today;
 const get=()=>api.request('admin',src,'/api/video-schedule/data'),post=b=>api.request('admin',src,'/api/video-schedule/staff-transfer',{method:'POST',body:JSON.stringify(b)});
 let data=await get(),m=data.months[month],a=m.staff.find(s=>s.name===src).assignments.find(a=>a.link_id==='demo_link_01'),dst=m.staff.find(s=>s.name!==src&&!s.suspended&&data.staff_profiles[s.name]?.day_rate).name;
 const body={month,source:src,target:dst,old_date:day,new_date:'2026-07-17',link_id:a.link_id,expected:a};
 await api.request('staff',src,'/api/video-schedule/task-confirm',{method:'POST',body:JSON.stringify({task_id:a.task_id,revision:a.task_revision})});
 await post(body);data=await get();m=data.months[month];const p=m.projects.find(p=>p.project_no==='DEMO-V7-001'),moved=m.staff.find(s=>s.name===dst).assignments.find(x=>x.link_id===a.link_id);
 assert.ok(!m.staff.find(s=>s.name===src).assignments.some(x=>x.link_id===a.link_id));
 assert.ok(moved.date==='2026-07-17'&&moved.task_id===a.task_id&&moved.task_revision===a.task_revision+1&&!moved.confirmed_at);
 assert.equal(p.timeline.find(x=>x.link_id===a.link_id).staff,dst);
 assert.equal(p.costs.filter(c=>c.staff_name===src&&c.date===day).reduce((n,c)=>n+c.amount,0),1000);
 const before=JSON.stringify(await api.state());await assert.rejects(post(body));assert.equal(JSON.stringify(await api.state()),before);
 console.log('PASS: five transfer scenarios');
}
main().catch(e=>{console.error(e);process.exitCode=1});
