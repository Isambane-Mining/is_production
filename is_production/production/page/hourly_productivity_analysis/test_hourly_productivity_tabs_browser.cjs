// Portable local UI integration: synthetic data and Frappe UI boundary doubles only.
// HPS_PLAYWRIGHT may point to playwright-core. HPS_BROWSER_EXECUTABLE is optional.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require(process.env.HPS_PLAYWRIGHT || 'playwright-core');
const keys=['green','amber','red','bright_red','grey'];
const rows=['2026-09-30','2026-10-01'].map((date,rowIndex)=>{
  const cells=Array.from({length:24},(_,index)=>{
    const start=new Date(date+'T06:00:00Z');start.setUTCHours(start.getUTCHours()+index);
    const end=new Date(start.getTime()+3600000);
    const category=index===18?'red':keys[index%5];
    const actual={green:240,amber:200,red:150,bright_red:0,grey:0}[category];
    const rainfall_date=start.toISOString().slice(0,10);
    const rainfall_mm={'2026-09-30':0.1,'2026-10-01':0}[rainfall_date] ?? null;
    return {rainfall_date,rainfall_mm,start:start.toISOString().slice(0,19).replace('T',' '),end:end.toISOString().slice(0,19).replace('T',' '),
      label:start.toISOString().slice(11,16)+'–'+end.toISOString().slice(11,16),category,
      available:index===18?null:2.5,utilised:index===18?null:2,actual_bcm:actual,target_bcm:220,achievement:actual/220*100,excavator_available:index===18?null:1.5,
      availability_verified:index!==18,completed:true,has_record:index!==3,record_status:index===3?'missing':'recorded',non_working_minutes:category==='grey'?60:0};
  });
  Object.assign(cells[0],{category:'bright_red',actual_bcm:0,achievement:0,non_working_minutes:30,
    segments:[{start_percent:0,end_percent:50,category:'grey'},{start_percent:50,end_percent:100,category:'bright_red'}]});
  return {date,rainfall_mm:rowIndex?0:0.1,day:rowIndex?'Thu':'Wed',month:rowIndex?'October 2026':'September 2026',month_key:date.slice(0,7),plan_name:'SYNTHETIC',cells,
    load_times:{Day:[{excavator:'EX1',first_load_time:'06:10',last_load_time:'17:55'}],
      Night:[{excavator:'EX1',first_load_time:'18:10',last_load_time:'05:50'}]}};
});
const counts=Object.fromEntries(keys.map(key=>[key,0]));
for(const cell of rows.flatMap(row=>row.cells)) {
  if(cell.segments)for(const segment of cell.segments)counts[segment.category]+=(segment.end_percent-segment.start_percent)/100;
  else counts[cell.category]++;
}
const fixture={site:'Synthetic Koppie',from_date:'2026-09-30',to_date:'2026-10-01',rows,
  hours:rows[0].cells.map(cell=>cell.label),warnings:[],pie:{total_hours:48,
    categories:Object.fromEntries(keys.map(key=>[key,{hours:counts[key],percent:counts[key]/48*100}]))}};
const hours = Array.from({length:12}, (_, index) => {
  const target = index === 0 ? 110 : index === 11 ? 330 : 440;
  const actual = index % 2 ? 0 : target;
  return {label:`${String(6 + index).padStart(2,'0')}:00`, record_status:index % 2 ? 'missing' : 'recorded',
    actual_bcm:actual, target_bcm:target, achievement:actual / target * 100,
    available:2.5, utilised:2, difference:.5, excavator_available:1.5, excavator_utilised:1,
    excavator_unavailable:.5, excavator_pbm_count:1, unpaired_available:0, unpaired_utilised:0,
    unpaired_unavailable:0, presentation_colour:actual ? 'green' : 'red',
    presentation_segments:[{start_percent:0,end_percent:100,category:actual ? 'green' : 'red'}]};
});
Object.assign(hours[2], {fatigue_minutes:30,presentation_segments:[
  {start_percent:0,end_percent:50,category:'blue'}, {start_percent:50,end_percent:100,category:'green'}]});
Object.assign(hours[3], {non_working_minutes:60,presentation_colour:'grey',
  presentation_segments:[{start_percent:0,end_percent:100,category:'grey'}]});
Object.assign(hours[5], {fatigue_minutes:30,presentation_segments:[
  {start_percent:0,end_percent:50,category:'blue'}, {start_percent:50,end_percent:100,category:'red'}]});
Object.assign(hours[6], {fatigue_minutes:60,presentation_colour:'blue',
  presentation_segments:[{start_percent:0,end_percent:100,category:'blue'}]});
Object.assign(hours[7], {fatigue_minutes:30,non_working_minutes:30,presentation_colour:'blue',presentation_segments:[
  {start_percent:0,end_percent:50,category:'blue'}, {start_percent:50,end_percent:100,category:'grey'}]});
Object.assign(hours[10], {record_status:'pending',presentation_colour:'red',
  presentation_segments:[{start_percent:0,end_percent:100,category:'red'}]});
const target = hours.reduce((total,hour)=>total + hour.target_bcm,0);
const actual = hours.reduce((total,hour)=>total + hour.actual_bcm,0);
const summaryFixture = {plan_name:'Synthetic LAB preview',production_excavator_count:2,warnings:[
  "MPP specifies 9.0 working hours for 2026-06-16 Day, without clock times. Only configured fatigue is shaded; the shorter shift's timing is unknown.",
  'Unpaired MPP excavators are production/spare unknown: the original MPP stores empty production assignments in browser localStorage, not on these rows. They are not labelled as confirmed spares.',
  'ADT fleet uses current Asset site assignments; historical transfers are not reconstructed.'],hours,
  pie:{target,achieved:actual,availability_estimate:352,remaining:target - actual - 352},
  summary:{actual_bcm:actual,target_bcm:target,achievement:actual / target * 100,
    completed_actual_bcm:actual,completed_target_bcm:target,average_available:2.5,adts_utilised:2,missing_hours:6},
  excavators:[{excavator:'EX1',first_load_time:'06:15',last_load_time:'17:45'},
    {excavator:'EX2',first_load_time:null,last_load_time:null}],
  production_excavators:[{label:'EX1',actual_bcm:1200},{label:'EX2',actual_bcm:actual-1200}],
  unpaired_excavators:[{label:'EX3',actual_bcm:0,classification:'Production/spare unknown'}],
  unplanned_excavators:[{label:'Unassigned',actual_bcm:0}],details:[]};


const luminance=rgb=>rgb.map(channel=>channel/255).map(value=>value<=.04045?value/12.92:((value+.055)/1.055)**2.4)
  .reduce((total,value,index)=>total+value*[.2126,.7152,.0722][index],0);
const contrast=(foreground,background)=>{
  const values=[luminance(foreground),luminance(background)].sort((a,b)=>b-a);
  return (values[0]+.05)/(values[1]+.05);
};

(async()=>{
  const browser=await chromium.launch({headless:true,...(process.env.HPS_BROWSER_EXECUTABLE?{executablePath:process.env.HPS_BROWSER_EXECUTABLE}:{})});
  try{
    const page=await browser.newPage({viewport:{width:1280,height:1000},locale:'en-US',hasTouch:true});
    page.setDefaultTimeout(5000);
    const errors=[];page.on('pageerror',error=>errors.push(error.message));
    await page.setContent('<html><head><base href="https://lab.test/"></head><body style="margin:0;padding:12px;font-family:Arial"><main></main></body></html>');
    await page.evaluate(data=>{
      // Small jQuery-shaped DOM boundary; the report/controller under test are unmodified.
      const wrap=nodes=>{
        const list=Array.from(nodes);const api={length:list.length};list.forEach((node,index)=>{api[index]=node;});
        api.find=selector=>wrap(list.flatMap(node=>Array.from(node.querySelectorAll(selector))));
        api.html=value=>{if(value===undefined)return list[0]?.innerHTML;list.forEach(node=>{node.innerHTML=value;});return api;};
        api.attr=(name,value)=>{if(value===undefined)return list[0]?.getAttribute(name);list.forEach(node=>node.setAttribute(name,value));return api;};
        api.replaceWith=html=>{list.forEach(node=>{node.insertAdjacentHTML('beforebegin',html);node.remove();});return api;};
        api.append=value=>{
          const children = value && typeof value.length === 'number'
            ? Array.from(value).filter(node => node instanceof Node)
            : [value];
          list.forEach(parent=>children.forEach(child=>parent.append(child)));
          return api;
        };
        api.empty=()=>api.html('');
        api.text=value=>{if(value===undefined)return list[0]?.textContent;list.forEach(node=>{node.textContent=value;});return api;};
        api.val=value=>{if(value===undefined)return list[0]?.value;list.forEach(node=>{node.value=value;});return api;};
        api.removeAttr=name=>{list.forEach(node=>node.removeAttribute(name));return api;};
        api.on=(events,selector,callback)=>{
          if(typeof selector==='function'){callback=selector;selector=null;}
for(const eventName of events.split(' '))for(const node of list)node.addEventListener(eventName,event=>{
          const target=selector?event.target.closest(selector):node;if(!target||!node.contains(target))return;
          callback({type:event.type,currentTarget:target,relatedTarget:event.relatedTarget,originalEvent:event,key:event.key,preventDefault:()=>event.preventDefault()});
        });return api;};
        return api;
      };
      window.$ = selector => {
        if (typeof selector === 'string' && selector.trim().startsWith('<')) {
          const template = document.createElement('template');
          template.innerHTML = selector.trim();
          return wrap(template.content.childNodes);
        }
        return wrap(document.querySelectorAll(selector));
      };

      window.fixture=data;window.calls=[];window.wrapper={};window.appPages=0;
      window.frappe={pages:{'hourly-productivity-analysis':{},'hourly-productivity-summary':{}},ui:{
        make_app_page:()=>{appPages++;return {main:wrap([document.querySelector('main')])};},
        form:{make_control:({parent,df})=>{
          const label=document.createElement('label');label.textContent=df.label;
          const input=document.createElement('input');input.style.cssText='width:100%;box-sizing:border-box;height:36px';
          label.append(input);parent[0].append(label);
          return {get_value:()=>input.value,set_value:async value=>{input.value=value;await df.onchange();}};
        }}},
        msgprint: message => {window.lastDialog=message;},
        call: async request => {
          calls.push(request);
          let message;

          if (request.method.endsWith('get_defaults')) {
            message = {
              from_date:data.from_date,
              to_date:data.to_date,
              date:data.from_date,
              shift:'Day'
            };
          } else if (request.method.endsWith('get_summary')) {
            const {date,shift}=request.args;
            message = {...window.summaryFixture,rainfall_mm:0.1,
              hours:window.summaryFixture.hours.map((hour,index)=>{
                const time=new Date(date+'T00:00:00Z');
                time.setUTCHours((shift==='Day'?6:18)+index);
                const start=time.toISOString().slice(0,19).replace('T',' ');
                const rainfall_date=start.slice(0,10);
                return {...hour,start,rainfall_date,rainfall_mm:rainfall_date===date?0.1:0};
              })};
          } else if (
            request.method.endsWith('get_machine_analysis') &&
            request.args?.machine_scope !== 'all'
          ) {
            message = {
              rows: [],
              configuration_error: {
                title: `${request.args.machine_scope} fleet unverified`,
                message: 'The synthetic fixture does not define historical MPP machine assignments.'
              }
            };
          } else {
            message = data;
          }

          return {message};
        }};
    },fixture);
    await page.evaluate(data=>{window.summaryFixture=data;},summaryFixture);
    let assetLoads=0;
    await page.route('**/assets/is_production/js/hourly_productivity_summary_view.js*',route=>{
      assetLoads++;return route.fulfill({contentType:'application/javascript',body:fs.readFileSync(path.resolve(__dirname,'../../../public/js/hourly_productivity_summary_view.js'),'utf8')});
    });
    await page.addStyleTag({path:path.join(__dirname,'../../../public/css/dashboards.css')});
    await page.addScriptTag({path:path.join(__dirname,'hourly_productivity_analysis.js')});
    await page.evaluate(()=>frappe.pages['hourly-productivity-analysis'].on_page_load(wrapper));
    await page.waitForFunction(()=>!wrapper.hourlyProductivityAnalysis.initializing);
    await page.evaluate(()=>wrapper.hourlyProductivityAnalysis.site.set_value('Synthetic Koppie'));
    assert.equal(await page.evaluate(()=>appPages),1);
    await page.waitForFunction(()=>wrapper.hourlyProductivitySummary && !wrapper.hourlyProductivitySummary.initializing);
    assert.equal(assetLoads,1);
    assert.equal(await page.locator('[role=tab][aria-selected=true]').innerText(),'Current Productivity Analysis');
    await page.locator('#hpt-summary-tab').click();
    await page.waitForFunction(()=>wrapper.hourlyProductivitySummary && !wrapper.hourlyProductivitySummary.initializing);
    assert.equal(assetLoads,1);
    await page.evaluate(async()=>{
      await wrapper.hourlyProductivitySummary.site.set_value('Summary Site');
      await wrapper.hourlyProductivitySummary.shift.set_value('Night');
      await wrapper.hourlyProductivitySummary.date.set_value('2026-10-01');
    });
    assert.equal(await page.locator('.hps-kpi').count(),4);
    assert.equal(await page.locator('.hps-desktop-hours tbody tr').nth(10).evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(255, 255, 255)');
    assert.equal(await page.evaluate(()=>appPages),1);
    let callsBefore=await page.evaluate(()=>calls.length);
    await page.locator('#hpt-analysis-tab').click();
    await page.waitForFunction(() => wrapper.hourlyProductivityAnalysis.site.get_value() === 'Summary Site');
    await page.waitForSelector('.hpa-analysis-matrix');
    assert.equal(await page.locator('.hpa-analysis-matrix .hpa-cell[data-hpa-hour]').count(),48);
    assert.equal(await page.locator('.hpa-analysis-matrix .hpa-rain-mark').count(),1);
    assert.equal(await page.locator('.hpa-analysis-matrix .hpa-sticky-month').count(),0);
    await page.locator('.hpa-analysis-matrix .hpa-rain-mark').press('Enter');
    assert.match((await page.evaluate(()=>lastDialog)).message,/Rainfall for 2026-09-30.*0\.1 mm/);
    await page.setViewportSize({width:390,height:900});
    await page.locator('.hpa-mobile-date').selectOption('0');
    await page.locator('.hpa-mobile .hpa-rain-mark').click();
    assert.match((await page.evaluate(()=>lastDialog)).message,/Rainfall for 2026-09-30.*0\.1 mm/);
    await page.locator('.hpa-mobile-date').selectOption('1');
    assert.equal(await page.locator('.hpa-mobile .hpa-rain-mark').count(),0);
    await page.locator('.hpa-mobile-cell[data-hpa-hour="18"]').click();
    const detail=await page.locator('.hpa-mobile-detail').innerText();
    assert.doesNotMatch(detail,/Rainfall|No rainfall data/i);
    assert.match(detail,/Actual Production/);
    await page.locator('#hpt-summary-tab').click();
    assert.ok(await page.locator('.hps-mobile-hours').isVisible());
    await page.waitForFunction(()=>document.querySelectorAll('.hps-day-hour').length===24);
    assert.equal(await page.locator('.hps-day-hour[data-hps-shift=Day][data-hps-hour="10"]').evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(255, 255, 255)');
    callsBefore=await page.evaluate(()=>calls.length);
    await page.locator('.hps-day-hour[data-hps-shift=Night]').last().click();
    const summaryDetail=await page.locator('.hps-day-detail').innerText();

    await page.locator('#hpt-summary-tab').press('ArrowRight');
    assert.equal(await page.locator('.hpa-mobile-date').inputValue(),'1');
    assert.equal(await page.locator('.hpa-mobile-detail').innerText(),detail);
    await page.locator('#hpt-analysis-tab').press('Home');
    assert.equal(await page.locator('.hps-day-detail').innerText(),summaryDetail);
    assert.deepEqual(await page.evaluate(()=>({site:wrapper.hourlyProductivitySummary.site.get_value(),shift:wrapper.hourlyProductivitySummary.shift.get_value()})),{site:'Summary Site',shift:'Night'});
    assert.equal(await page.evaluate(()=>wrapper.hourlyProductivityAnalysis.site.get_value()),'Summary Site');
    assert.equal(await page.evaluate(()=>calls.length),callsBefore);
    assert.equal(assetLoads,1);
    assert.equal(await page.evaluate(()=>appPages),1);
    assert.deepEqual(await page.locator('[role=tab]').allTextContents(),
      ['Current Productivity Analysis','Hourly Productivity Analysis','ADT Avail','ADT Util','Excavator Avail']);
    await page.locator('#hpt-summary-tab').press('End');
    assert.equal(await page.locator('[role=tab][aria-selected=true]').innerText(),'Excavator Avail');

    // Return to ADT Util before testing the machine component.
    await page.locator('#hpt-machines-tab').click();
    await page.waitForFunction(()=>wrapper.hourlyProductivityMachines);

    await page.evaluate(()=>wrapper.hourlyProductivityMachines.site.set_value('Synthetic Koppie'));
    await page.waitForSelector('.hpt-machines-panel .hm-matrix td.hm-hour-cell');
    assert.equal(await page.locator('.hpt-machines-panel .hm-matrix td.hm-hour-cell').count(),48);
    assert.equal(await page.locator('.hpt-machines-panel .hm-matrix td.hm-hour-cell').first().innerText(),'2 / 2.5');
    assert.notEqual(await page.locator('.hpt-machines-panel .hm-avail').first().evaluate(el=>getComputedStyle(el).color),'rgb(255, 255, 255)');
    assert.equal(await page.locator('.hpt-machines-panel .hm-matrix td.hm-hour-cell').nth(3).innerText(),'—');
    assert.equal(await page.locator('.hpt-machines-panel .hm-matrix td.hm-hour-cell').nth(18).innerText(),'—');
    assert.equal(await page.locator('.hpt-machines-panel .hm-note').count(), 0);
    assert.equal(await page.locator('.hpa-month-divider').last().count(), 1);
    assert.equal(await page.locator('.hpt-machines-panel .hm-chart .hm-legend').count(), 1);
    assert.equal(await page.locator('.hpt-machines-panel .hm-matrix').count(), 1);
    const machineCalls=await page.evaluate(()=>calls.length);
    await page.locator('.hpt-machines-panel .hm-scope').selectOption('production');
    await page.waitForFunction(() =>
      document.querySelector('.hpt-machines-panel .hm-status')?.textContent.includes('unverified')
    );
    assert.equal(await page.locator('.hpt-machines-panel .hm-matrix td.hm-hour-cell').count(),0);
    assert.equal(await page.evaluate(()=>calls.length),machineCalls + 1);
    assert.equal(await page.evaluate(()=>calls.at(-1).args.machine_scope),'production');

    await page.locator('.hpt-machines-panel .hm-scope').selectOption('spare');
    await page.waitForFunction(() =>
      document.querySelector('.hpt-machines-panel .hm-status')?.textContent.includes('unverified')
    );
    assert.equal(await page.locator('.hpt-machines-panel .hm-matrix td.hm-hour-cell').count(),0);
    assert.equal(await page.evaluate(()=>calls.length),machineCalls + 2);
    assert.equal(await page.evaluate(()=>calls.at(-1).args.machine_scope),'spare');
    await page.locator('.hpt-machines-panel .hm-scope').selectOption('all');
    await page.waitForSelector('.hpt-machines-panel .hm-matrix td.hm-hour-cell');
    await page.evaluate(async()=>{
      const original=frappe.call;
      const pending=[];
      frappe.call=()=>new Promise(resolve=>pending.push(resolve));

      try {
        const old=wrapper.hourlyProductivityMachines.refresh();
        const select=document.querySelector('.hpt-machines-panel .hm-scope');
        select.value='spare';
        select.dispatchEvent(new Event('change'));

        if(pending.length !== 2) {
          throw new Error(`Expected two concurrent requests, received ${pending.length}`);
        }

        // Newer request completes first with an unverified spare fleet.
        pending[1]({message:{
          rows:[],
          configuration_error:{
            title:'spare fleet unverified',
            message:'Synthetic spare fleet unavailable.'
          }
        }});

        // Older response arrives afterwards and must be ignored.
        pending[0]({message:fixture});

        await old;
      } finally {
        frappe.call=original;
      }
    });

    await page.waitForFunction(() =>
      document.querySelector('.hpt-machines-panel .hm-status')
        ?.textContent.includes('unverified')
    );
    assert.equal(await page.locator('.hpt-machines-panel .hm-matrix td.hm-hour-cell').count(),0);
    await page.locator('.hpt-machines-panel .hm-scope').selectOption('all');
    await page.waitForSelector('.hpt-machines-panel .hm-matrix td.hm-hour-cell');
    await page.evaluate(async()=>{
      const original=frappe.call;
      frappe.call=async()=>{throw new Error('Denied source');};
      await wrapper.hourlyProductivityMachines.refresh();
      frappe.call=original;
    });
    assert.equal(await page.locator('.hpt-machines-panel .hm-matrix td.hm-hour-cell').count(),0);
    assert.ok((await page.locator('.hpt-machines-panel .hm-status').innerText()).includes('permissions'));
    await page.locator('#hpt-machines-tab').press('ArrowLeft');
    assert.equal(await page.locator('[role=tab][aria-selected=true]').innerText(),'ADT Avail');
    await page.locator('#hpt-analysis-tab').press('Home');
    await page.evaluate(()=>wrapper.hourlyProductivityMachines.refresh());
    for(const width of [320,390,768,1440]){
      await page.setViewportSize({width,height:1000});
      for(const name of ['summary','analysis','machines']) {
        await page.evaluate(name=>wrapper.hourlyProductivityTabs.activate(name),name);
        assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),`${name} at ${width}px`);
      }
    }
    await page.screenshot({path:'/tmp/tabs-machines-check.png',fullPage:true});
    await page.locator('#hpt-summary-tab').click();
    await page.setViewportSize({width:1440,height:1000});
    await page.screenshot({path:'/tmp/tabs-summary-check.png',fullPage:true});
    await page.locator('#hpt-analysis-tab').click();
    await page.screenshot({path:'/tmp/tabs-analysis-check.png',fullPage:true});
    // Linked site/range and independent options on all five tabs.
    await page.evaluate(async () => {
      await wrapper.hourlyProductivityTabs.activate('analysis');
      const analysis = wrapper.hourlyProductivityAnalysis;
      await analysis.site.set_value('Shared Site');
      await analysis.from_date.set_value('2026-09-28');
      await analysis.to_date.set_value('2026-10-02');
      await wrapper.hourlyProductivityTabs.activate('availability');
    });
    await page.locator('.hm-scope').selectOption('production');
    await page.evaluate(() => wrapper.hourlyProductivityTabs.activate('machines'));
    await page.locator('.hm-scope').selectOption('spare');
    await page.evaluate(() => wrapper.hourlyProductivityTabs.activate('availability'));
    assert.equal(await page.locator('.hm-scope').inputValue(),'production');
    await page.evaluate(() => wrapper.hourlyProductivityTabs.activate('machines'));
    assert.equal(await page.locator('.hm-scope').inputValue(),'spare');
    await page.evaluate(() => wrapper.hourlyProductivityTabs.activate('excavator'));
    assert.deepEqual(await page.evaluate(() => {
      const ex = wrapper.hourlyProductivityExcavators;
      return [ex.site.get_value(),ex.from_date.get_value(),ex.to_date.get_value()];
    }),['Shared Site','2026-09-28','2026-10-02']);
    await page.evaluate(() => wrapper.hourlyProductivityTabs.activate('summary'));
    assert.equal(await page.evaluate(() => wrapper.hourlyProductivitySummary.date.get_value()),'2026-10-02');
    assert.equal(await page.evaluate(() => wrapper.hourlyProductivitySummary.shift.get_value()),'Night');

    const downloads = [];
    await page.route('**/api/method/**', async route => {
      downloads.push(new URL(route.request().url()));
      await route.fulfill({status:204,body:''});
    });
    for (const [tab,button,method] of [
      ['summary','.hps-export','export_current_productivity_excel'],
      ['analysis','.hpa-export','export_excel'],
      ['availability','.hm-export','export_machine_excel'],
      ['machines','.hm-export','export_machine_excel'],
      ['excavator','.he-export','export_excavator_availability_excel']
    ]) {
      await page.evaluate(tab => wrapper.hourlyProductivityTabs.activate(tab),tab);
      const [request] = await Promise.all([
        page.waitForRequest(req=>new URL(req.url()).pathname.endsWith('.'+method)),
        page.locator(button).click()
      ]);
      const args=new URL(request.url()).searchParams;
      assert.equal(args.get('site'),'Shared Site', tab);
      if (tab === 'summary') {
        assert.equal(args.get('date'),'2026-10-02');
        assert.equal(args.get('shift'),'Night');
      } else {
        assert.equal(args.get('from_date'),'2026-09-28',tab);
        assert.equal(args.get('to_date'),'2026-10-02',tab);
      }
      if (tab === 'availability') {
        assert.equal(args.get('view_mode'),'availability');
        assert.equal(args.get('machine_scope'),'production');
      }
      if (tab === 'machines') {
        assert.equal(args.get('view_mode'),'utilisation');
        assert.equal(args.get('machine_scope'),'spare');
      }
    }
    for (const [tab,table,cell,popup] of [
      ['availability','.hm-matrix','[data-hm-hour="18"]','.hm-machine-card'],
      ['machines','.hm-matrix','[data-hm-hour="18"]','.hm-machine-card'],
      ['excavator','#hpt-excavator-panel .hm-matrix','[data-he-hour="18"]','.he-popup']
    ]) {
      await page.evaluate(tab=>wrapper.hourlyProductivityTabs.activate(tab),tab);
      if(tab!=='excavator') await page.locator('.hm-scope').selectOption('all');
      const matrix=page.locator(table).filter({visible:true});
      await matrix.locator(cell).first().waitFor();
      assert.equal(await matrix.locator('.hpa-rain-mark').count(),1,tab);
      await matrix.locator('.hpa-rain-mark').press('Space');
      assert.match((await page.evaluate(()=>lastDialog)).message,/Rainfall for 2026-09-30.*0\.1 mm/,tab);
      await matrix.locator(cell).first().click();
      assert.doesNotMatch(await page.locator(popup).innerText(),/Rainfall|No rainfall data/i,tab);
      await page.locator(popup+' button').first().click();
    }
    // Existing standalone Summary still builds only one Frappe page.
    await page.addScriptTag({path:path.resolve(__dirname,'../hourly_productivity_summary/hourly_productivity_summary.js')});
    await page.evaluate(()=>{window.standalone={};frappe.pages['hourly-productivity-summary'].on_page_load(standalone);});
    await page.waitForFunction(()=>standalone.hourlyProductivitySummary && !standalone.hourlyProductivitySummary.initializing);
    assert.equal(await page.evaluate(()=>appPages),2);
    assert.equal(assetLoads,1);
    assert.equal(await page.locator('.hps-filters').count(),1);
    assert.deepEqual(errors,[]);
    console.log('PASS: three ordered tabs/current default, pending white, source ADT counts/blue/purple, unknown/pending suppressed, classified scopes blocked, stale/errors cleared, independent filters/results, keyboard navigation, five tabs responsive, keyboard and touch date rainfall, hourly details separate, standalone Summary');
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
