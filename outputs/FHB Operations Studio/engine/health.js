line('Use this page when a dashboard number looks surprising or two records disagree.');
line('Leo source mode for this refresh: **'+value(data.sourceMode)+'**.');
table(['Source','Data as of','What the workflow verified'],[
 ['Leo open tasks',pt(data.captured),data.tasks.length+' unique open task IDs'],
 ['Leo transaction desk',pt(data.captured),data.deals.length+' unique deal IDs'],
 ['Detailed owner review',pt(data.reviewAt),'Dated case decisions matched by Leo deal ID'],
 ['Finance foundation',value(data.finance.period.join(' to ')),value(data.finance.basis)],
 ['QuickBooks',value(data.finance.qboThrough),'Saved posting cutoff'],
 ['Advertising',value(data.marketing.scopeDate),'Campaign amounts reconciled to each native delivery window within source rounding'],
 ['Vault handoffs',pt(data.prepared),data.intake.length+' intake notes, including labeled examples']
]);
title('Foundation coverage gaps');
table(['Area','Coverage','Evidence needed'],data.gaps.map(x=>[value(x.topic),value(x.coverage),value(x.next_evidence)]));
line('[[Data corrections and source changes]] · [[Where to find the original]]');
return finish('Source coverage and freshness','Inputs were assembled '+pt(data.prepared)+'. Rerunning a report keeps each source’s original capture time.');
