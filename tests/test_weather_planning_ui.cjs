const fs=require('node:fs'), vm=require('node:vm'), assert=require('node:assert/strict');
const {join}=require('node:path');
const source=fs.readFileSync(join(__dirname,'../is_production/production/page/weather_planning_report/weather_planning_report.js'),'utf8');
const fixture={site:'Klipfontein',demo:true,forecast_source:'demo',today:'2026-12-16',start:'2026-12-01',end:'2026-12-16',rate:850,
  forecast:[{date:'2026-12-17',rain:4,lost:1,plan:18,work:17,bcm:14450,chance:40,hourly:[4,...Array(23).fill(0)]}],
  history:[{date:'2026-12-16',rain:4,lost:1,bcm:850}],
  seasonality:{years:[2021,2022,2023,2024,2025],rows:[{date:'2026-12-01',kind:'MTD',actual:4,baseline:3,days:16},{date:'2027-01-01',kind:'Estimate',actual:null,estimate:130,baseline:130}]}};
const nodes=[], requests=[], fields={};
let dateError, isAdmin=true, action, route, forecastMode='demo';
const jquery=()=>{const n={html(v){this.value=v;return this},text(v){this.value=v;return this},appendTo(){return this},on(ev,s,fn){this[s]=fn;return this},
 attr(){return this},removeAttr(){return this},find(){return {trigger(){},text(v){dateError=v}}}};
 nodes.push(n);return n;};
const page={add_field(df){const f={df,get_value(){return this.value},set_value(v){this.value=v},$wrapper:{toggle(show){f.visible=show}}};fields[df.fieldname]=f;return f},
 set_secondary_action(label,click){action={label,click}}};
const frappe={pages:{'weather-planning-report':{}},ui:{make_app_page:()=>page},user:{has_role:()=>isAdmin},
 set_route(...parts){route=parts}, defaults:{get_user_default:()=>null},
 call:async ({args})=>{requests.push(args);return {message:{...fixture,start:args.start??fixture.start,end:args.end??fixture.end,
   forecast_source:forecastMode,forecast:['open_meteo','visual_crossing'].includes(forecastMode)?[{...fixture.forecast[0],plan:null,lost:null,work:null,bcm:null,chance:null}]:forecastMode==='unavailable'?[]:fixture.forecast}};}};
vm.runInNewContext(source,{frappe,$:jquery,__:x=>x,document:{getElementById:()=>true}});
(async()=>{
 frappe.pages['weather-planning-report'].on_page_load({});
 fields.site.set_value('Klipfontein');
 await fields.site.df.change();
 const body=nodes[1];
 assert.equal(fields.start_date.df.fieldtype,'Date');
 assert.equal(fields.end_date.df.fieldtype,'Date');
 assert.equal(fields.start_date.visible,false);
 assert.equal(action.label,'Weather Planning Settings');
 action.click();
 assert.deepEqual(route,['Form','Weather Planning Settings']);
 assert.match(body.value,/Daily production outlook/);
 const click=(selector,dataset)=>body[selector]({currentTarget:{dataset}});
 click('[data-expand]',{expand:'0'}); assert.match(body.value,/Hourly rainfall/);
 click('[data-expand]',{expand:'0'}); assert.doesNotMatch(body.value,/Hourly rainfall/);
 click('[data-days]',{days:'14'});
 await Promise.resolve();
 assert.equal(requests.at(-1).days,14);
 click('[data-tab]',{tab:'History'});
 assert.equal(fields.start_date.visible,true);
 assert.match(body.value,/1 Dec 2026 to 16 Dec 2026/);
 const count=requests.length;
 const range=(start,end)=>{fields.start_date.set_value(start);fields.end_date.set_value(end);return fields.apply_dates.df.click()};
 range('2026-12-16','2026-12-15'); assert.match(dateError,/on or before/);
 range('2026-12-15','2026-12-17'); assert.match(dateError,/future/);
 range('2025-01-01','2026-12-16'); assert.match(dateError,/366 days/);
 assert.equal(requests.length,count);
 await range('2026-12-15','2026-12-15');
 assert.equal(requests.at(-1).start,'2026-12-15');
 assert.match(body.value,/15 Dec 2026 to 15 Dec 2026/);
 click('[data-tab]',{tab:'Seasonality'});
 assert.equal(fields.start_date.visible,false);
 assert.match(body.value,/first 16 calendar days/);
 click('[data-tab]',{tab:'Forecast'});
 forecastMode='open_meteo';
 await fields.site.df.change();
 assert.match(body.value,/Open-Meteo/);
 assert.doesNotMatch(body.value,/Demo planned BCM|0%/);
 forecastMode='visual_crossing';
 await fields.site.df.change();
 assert.match(body.value,/Weather data provided by <a[^>]+>Visual Crossing Weather/);
 forecastMode='unavailable';
 await fields.site.df.change();
 assert.match(body.value,/provider is currently unavailable/);
 assert.doesNotMatch(body.value,/Daily production outlook/);
 isAdmin=false;
 action=null;
 frappe.pages['weather-planning-report'].on_page_load({});
 assert.equal(action,null);
 console.log('Native date controls, admin-only settings link, demo/live/unavailable UI and other tabs passed (DOM stub).');
})().catch(e=>{console.error(e);process.exitCode=1});
