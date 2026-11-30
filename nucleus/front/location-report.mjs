export function unpack(table) {
  return table.rows.map(tuple => Object.fromEntries(table.fields.map((field,i)=>[field,tuple[i]])));
}

export function comparisonSeries({metrics,conversions,settings,topo,range},matchCounty) {
  const daysByCounty=new Map(), nationalUnassigned=new Map();
  const selected=new Set([...settings.conversionActions].map(id=>String(id).split('/').pop()));
  function county(row) {
    return row.fips || (topo && row.state && row.county ? matchCounty(topo,row.state,row.county) : null);
  }
  function at(fips,date) {
    if(!daysByCounty.has(fips))daysByCounty.set(fips,new Map());
    const series=daysByCounty.get(fips);
    if(!series.has(date))series.set(date,{cost:0,leads:0});
    return series.get(date);
  }
  const performanceDays=new Set();
  for(const row of metrics){
    performanceDays.add(row.date);
    const key=county(row);
    if(!key)continue;
    const values=at(key,row.date);
    values.cost+=Number(row.cost)||0;
    if(!selected.size)values.leads+=Number(row.conversions)||0;
  }
  for(const row of conversions){
    if(!selected.has(String(row.conversionActionId).split('/').pop()))continue;
    const key=county(row), leads=Number(row.conversions)||0;
    if(key)at(key,row.date).leads+=leads;
    else if(row.date>=range.start && row.date<=range.end)nationalUnassigned.set(row.date,(nationalUnassigned.get(row.date)||0)+leads);
  }
  return {daysByCounty,nationalUnassigned,performanceDays};
}

export function changeWindow(ctx,fips,date) {
  if(!fips)return null;
  const entries=ctx.daysByCounty.get(fips);
  function interval(first) {
    let cost=0,leads=0,days=0;
    const at=new Date(date+'T00:00:00Z');
    at.setUTCDate(at.getUTCDate()+first);
    for(let i=0;i<14;i++,at.setUTCDate(at.getUTCDate()+1)){
      const day=at.toISOString().slice(0,10);
      if(!ctx.performanceDays.has(day))continue;
      days++;
      const value=entries?.get(day);
      if(value){cost+=value.cost;leads+=value.leads;}
    }
    return {days,cost:days?cost:null,leads:days?leads:null,cpl:leads>0?cost/leads:null};
  }
  return {before:interval(-14),after:interval(0)};
}
