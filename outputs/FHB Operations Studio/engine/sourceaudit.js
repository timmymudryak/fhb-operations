const s = data.summary;
const production = data.production;
if (production) {
  title('Latest Base44 production comparison');
  line('Production capture through '+pt(production.captured)+'.');
  if (production.summary) {
    const p=production.summary;
    line(p.source_rows.toLocaleString('en-US')+' records across '+p.tables+' production tables. '+p.fields.toLocaleString('en-US')+' comparable fields checked '+pt(production.checked)+'.');
    line('Missing records: '+p.missing_rows+'. Additional independent records: '+p.additional_rows+'. Records with different field values: '+p.different_rows+'.');
    const changes=Object.entries(production.changes).sort(([a],[b])=>a.localeCompare(b));
    if(changes.length)table(['Source table','Reconciliation result'],changes.map(([entity,actions])=>[
      value(entity),Object.entries(actions).map(([name,n])=>value(name)+' '+n.toLocaleString('en-US')).join(' · ')
    ]));
    else line('The capture required no record changes.');
    const ads=production.ads;
    if(ads){
      title('Google Ads sender coverage');
      if(ads.state==='Recorded'){
        line('Source report for '+value(ads.report_date||'an unspecified date')+'. Last performance data date reported by the sender: '+value(ads.last_data_date||'unknown')+'.');
        const labels={countyPerformance:'County performance',countyConversions:'County conversions',targeting:'Targeting snapshot',conversionActions:'Conversion actions',geoTargets:'Geographic targets',changeEvents:'Account change events'};
        table(['Feed','Source result','Reported rows'],Object.entries(ads.queries).map(([name,q])=>[
          labels[name]||value(name),q.ok===true?'Succeeded':q.ok===false?'Failed':'Unconfirmed',
          q.ok===true&&Number.isInteger(q.rows)?q.rows.toLocaleString('en-US'):'Unknown'
        ]));
        const change=ads.queries.changeEvents;
        if(change?.reason)line(change.reason+' Verify a successful rerun for that reporting date before using the account change history.');
      } else line(value(ads.state)+'. The individual feed results are unknown.');
    }
  } else line('The accepted capture is awaiting a comparison against its archived source files.');
}
if(data.adsSourceScript){
  const a=data.adsSourceScript;
  title('Daily script in the Google Ads account');
  line('Verified '+value(a.observedOn)+'. Runs '+value(a.sourceSchedule)+'. Last observed run '+value(a.lastRunLabel)+'. Google reported “'+value(a.sourceResult)+'”.');
  line('Check the individual feed results and the receiving system’s stored receipts for that reporting date.');
}
if(data.adsDelivery){
  const d=data.adsDelivery,q=d.queue;
  title('Independent Google Ads deliveries');
  const completed=q.completed||0,pending=q.pending||0,failed=q.failed||0;
  line(completed+' stored deliveries · '+pending+' pending · '+failed+' rolled back · '+(d.partialDays||0)+' incomplete report batches.');
  if(!completed)line('The independent installation has no completed sender delivery.');
  if(d.lastCompleted)line('Last stored delivery '+pt(d.lastCompleted)+'.');
  if(d.latest)line('Latest independent reporting date '+value(d.latest.day)+'. County performance: '+value(({zero:'confirmed zero rows',data:'data received',unknown:'unknown'})[d.latest.performance]||'unknown')+'.');
  if(d.attention?.length)table(['Receipt','Status','Attempts','Received'],d.attention.map(r=>[value(r.receipt),value(r.state),String(r.attempts),pt(r.received)]));
}
if(data.geoPeriods){
  const p=data.geoPeriods;
  title('Locations report coverage');
  line('Periods end on '+value(p.through)+', the most recent date with saved performance rows. The dashboard also reads the preceding comparison period.');
  table(['Period','Start','Performance rows','Conversion rows','Targeting changes'],p.periods.map(r=>[r.days+' days',value(r.from),r.performance.toLocaleString('en-US'),r.conversions.toLocaleString('en-US'),r.changes.toLocaleString('en-US')]));
  if(p.url)line('[Open geographic coverage]('+p.url+')');
}
if(production)title('Original import baseline');
const matched = s.source_rows - s.missing_rows - s.different_rows;
line('**'+matched.toLocaleString('en-US')+' of '+s.source_rows.toLocaleString('en-US')+' original business records reconciled.** '+s.fields.toLocaleString('en-US')+' comparable fields across '+s.tables+' exported tables.');
line(s.missing_rows+' missing original records · '+s.additional_rows+' independent additions · '+s.different_rows+' records with changed fields, including '+s.different_rows_with_local_history+' with a recorded independent edit.');
line(s.verified_map_routes+' geography settings resolve to verified local maps. '+s.credential_fields_separated+' retired credential field(s) were separated from the restored business data.');
title('Sources and their dates');
table(['Source','What was verified','When'],[
 ['Base44 production table exports', s.tables+' tables; '+s.joined_accounts+' joined profiles and '+s.source_invitations+' source invitations',pt(data.imported)],
 ['Google Drive nightly backup',data.driveRows+' records across six knowledge tables',pt(data.driveAt)],
 ['Independent database',s.fields.toLocaleString('en-US')+' field comparisons; '+s.roster_fields+' source profile fields',pt(data.checked)],
 ['Original training bundle',data.trainingFiles+' files matched the original manifest',pt(data.lineageAt)]
]);
const markdown=data['drive-procedures'], formatted=data['formatted-procedures'];
if(Number.isInteger(data.driveUnlinked))line(data.driveUnlinked+' snippets with missing parent documents are retained in the production table backup and historical library. They do not appear in the Drive library export.');
if(markdown||formatted){
  title('Procedure copies');
  const sources=[];
  if(markdown)sources.push(['Drive procedure backups',(markdown.counts.exact||0)+' of '+markdown.files+' Markdown files matched the original procedure export byte for byte. '+markdown.extras.length+' additional filenames.',pt(markdown.checked)]);
  if(formatted)sources.push(['Linked formatted Google Docs',formatted.matched.toLocaleString('en-US')+' of '+formatted.spans.toLocaleString('en-US')+' source passages found across '+formatted.files+' archived Word copies. '+formatted.embedded_files+' embedded files retained.',pt(formatted.checked)]);
  table(['Procedure source','Content check','Checked'],sources);
  line('The wording check compares normalized text in each procedure, summary, script section and snippet. The archived Word files retain their formatting and embedded files.');
}
title('References that need context');
line('The source had '+s.unmatched_references+' references to missing parent records or joined profiles. They represent distinct references, and the same parent can appear more than once.');
table(['Source field','Points to','Unmatched / checked','Treatment'],data.relationships.map(r=>[
 value(r.entity+'.'+r.field),value(r.parent),r.unmatched+' / '+r.references,
 ({Snippet:'Read the historical fragments and their original titles in the Obsidian Nucleus library.',
 ChangeLog:'Keep the original audit history, including events for documents later removed.',
 CopyEvent:'Keep the original copy event and its historical document ID.',
 OnboardingProgress:'Keep the dated completion record with its original resource ID.',
 OnboardingAssignment:'Open the current setup procedure from the assignment. The original setup document was deleted.',
 CallReview:'Keep the review on its original source ID. Verify identity before attributing it to a joined staff member.'})[r.entity]||'Review the source relationship before assigning an owner or restoring content.'
]));
title('Table inventory');
table(['Export','Original rows','Independent rows','Missing','Changed'],data.tables.map(t=>[
 value(t.name),t.export_rows.toLocaleString('en-US'),t.independent_rows.toLocaleString('en-US'),String(t.missing_count),String(t.rows_with_field_differences)
]));
line('');line('[Open the private Nucleus recovery releases](https://github.com/timmymudryak/fhb-operations/releases) · [Open the source register](https://github.com/timmymudryak/fhb-operations/tree/main/sources)');
return finish('Nucleus source reconciliation',
  'Latest comparison '+pt(production?.checked||data.checked)+' · Report rendered '+pt(data.prepared)+'.');
