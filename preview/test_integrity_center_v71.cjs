// Run: node preview/test_integrity_center_v71.cjs
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),assert=require('node:assert/strict');
const {randomUUID}=require('node:crypto'),map=new Map();
const sandbox={URL,crypto:{randomUUID},localStorage:{getItem:k=>map.get(k)||null,setItem:(k,v)=>map.set(k,v)},navigator:{locks:{request:async(k,fn)=>fn()}}};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'hrpm-demo-v7.js'),'utf8'),sandbox);
async function main(){
 const api=sandbox.HRPMDemo,route='/api/video-schedule/integrity-audit',read=()=>api.request('admin','模拟管理员',route);
 await api.state();const before=JSON.stringify(await api.state()),r=await read();
 assert.ok(r.read_only&&r.total===r.issues.length&&r.total===Object.values(r.counts).reduce((a,b)=>a+b,0));
 assert.equal(JSON.stringify(await api.state()),before);
 await assert.rejects(api.request('staff',api.fixtureEmployee,route));
 assert.ok(r.issues.filter(x=>x.code==='unassigned_project').every(x=>x.employee&&x.date));
 const raw=JSON.parse(map.get(api.key)),p=raw.data.months['2026-07'].projects.find(p=>p.project_no==='DEMO-V7-001');
 p.costs.push({id:'test_orphan',link_id:'nonexistent',date:'2026-07-15',staff_name:api.fixtureEmployee,source:'排期自动',amount:123});
 map.set(api.key,JSON.stringify(raw));const broken=await read();
 assert.ok(broken.issues.some(x=>x.code==='orphan_or_mismatched_cost'&&x.link_id==='nonexistent'));
 assert.ok(broken.issues.some(x=>x.code==='missing_or_duplicate_link'&&x.link_id==='nonexistent'));
 console.log('PASS: six integrity audit scenarios');
}
main().catch(e=>{console.error(e);process.exitCode=1});
