const s = data.summary;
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
return finish('Nucleus source reconciliation','Audit completed '+pt(data.checked)+' · Report rendered '+pt(data.prepared)+'.');
