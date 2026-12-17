// Renders real LAB report responses in the existing lightweight Frappe DOM harness.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const input=JSON.parse(fs.readFileSync(0,'utf8'));
const root=path.join(__dirname,'../is_production/production');
const script=fs.readFileSync(path.join(root,'page/weather_planning_report/weather_planning_report.js'),'utf8');
const fmt=n=>Number(n).toLocaleString('en-ZA',{maximumFractionDigits:2});
const date=d=>new Date(d+'T12:00:00Z').toLocaleDateString('en-ZA',{day:'numeric',month:'short',timeZone:'UTC'});
(async()=>{
 for(const sample of input){
  const fields={},nodes=[];
  const $=()=>{const n={html(s){this.value=s;return this},text(s){this.value=s;return this},appendTo(){return this},
   on(e,selector,fn){this[selector]=fn;return this},attr(){return this},removeAttr(){return this},find(){return {trigger(){}}}};nodes.push(n);return n};
  const page={add_field(df){return fields[df.fieldname]={df,get_value(){return this.value},set_value(v){this.value=v},$wrapper:{toggle(){}}}},set_secondary_action(){}};
  const frappe={pages:{'weather-planning-report':{}},ui:{make_app_page:()=>page},user:{has_role:()=>true},defaults:{get_user_default:()=>null},call:async()=>({message:sample.report})};
  vm.runInNewContext(script,{frappe,$,__:x=>x,document:{getElementById:()=>true}});
  frappe.pages['weather-planning-report'].on_page_load({});fields.site.value=sample.report.site;
  await fields.site.df.change();const body=nodes[1];
  assert.ok(body.value.includes(fmt(sample.forecastTotal)+' mm'));
  assert.ok(body.value.includes(sample.report.forecast_saved_at));
  for(const r of sample.report.forecast) assert.ok(body.value.includes(date(r.date)));
  body['[data-expand]']({currentTarget:{dataset:{expand:'0'}}});assert.match(body.value,/Hourly rainfall/);
  body['[data-tab]']({currentTarget:{dataset:{tab:'History'}}});
  assert.ok(body.value.includes(fmt(sample.historyTotal)+' mm'));
  assert.ok(body.value.includes('30 of 30 requested days have readings; 0 have no saved reading'));
  for(const r of sample.report.history) assert.ok(body.value.includes(date(r.date)));
  body['[data-tab]']({currentTarget:{dataset:{tab:'Seasonality'}}});
  assert.match(body.value,/Archive too short or incomplete/);
  assert.doesNotMatch(body.value,/figures in this view are simulated/);
  console.log(sample.report.site+': saved forecast/history dates and totals rendered correctly (DOM stub).');
 }
 let refresh,preview;
 vm.runInNewContext(fs.readFileSync(path.join(root,'doctype/weather_forecast_snapshot/weather_forecast_snapshot.js'),'utf8'),{
  frappe:{ui:{form:{on(name,handlers){refresh=handlers.refresh}}},utils:{escape_html:s=>s.replaceAll('<','&lt;')},format:fmt}});
 refresh({doc:{forecast_data:JSON.stringify([{date:'2026-12-17',rain:0,chance:0},{date:'<unsafe>',rain:null,chance:null}])},
  fields_dict:{daily_preview:{$wrapper:{html(s){preview=s}}}}});
 assert.match(preview,/<td>0<\/td><td>0<\/td>/);assert.match(preview,/&lt;unsafe>/);assert.doesNotMatch(preview,/<unsafe>/);
 console.log('Snapshot form preview: zero/missing values and escaping passed (DOM stub).');
})().catch(e=>{console.error(e);process.exitCode=1});
