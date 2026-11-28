import {HttpError} from './data.mjs';

const countFields = ['dials', 'connects', 'offers_made', 'contracts_signed'];
const editablePart = ['part_title','recording_date','notes','status','file_uri','file_name','file_format','file_size','duration_seconds'];

function localDay(date) {
  return [date.getFullYear(), String(date.getMonth()+1).padStart(2,'0'), String(date.getDate()).padStart(2,'0')].join('-');
}

export function saveDailyEntry(store, actor, input, now=new Date()) {
  const id = input.user_id || actor.id;
  if (id !== actor.id && actor.role !== 'admin') throw new HttpError(403,'You can only enter your own numbers.');
  const owner = id === actor.id ? actor : store.raw('User',id);
  if (!owner || owner.status_pending_deletion) throw new HttpError(400,'Choose a joined, active team member.');
  const day = input.entry_date;
  const calendar = new Date(day+'T00:00:00Z');
  if (typeof day !== 'string' || !/^\d{4}-\d\d-\d\d$/.test(day) || !Number.isFinite(calendar.valueOf()) || calendar.toISOString().slice(0,10)!==day) {
    throw new HttpError(400,'Choose a valid reporting date.');
  }
  const cutoff = new Date(now);
  cutoff.setDate(now.getDate()-7);
  if (actor.role !== 'admin' && (day < localDay(cutoff) || day > localDay(now))) throw new HttpError(403,'You can only edit entries from the last 7 days.');
  const values={};
  for (const field of [...countFields,'talk_time_minutes']) {
    const raw=input[field] ?? 0;
    const value=Number(raw);
    if (!['number','string'].includes(typeof raw) || !Number.isFinite(value) || value<0 || (field!=='talk_time_minutes' && !Number.isSafeInteger(value))) {
      throw new HttpError(422,'Enter a valid nonnegative '+(field==='talk_time_minutes'?'duration':'count')+' for '+field.replaceAll('_',' ')+'.');
    }
    values[field]=value;
  }
  const entries=store.entity('DailyEntry',actor,true);
  const sameDay=entries.filter({user_id:id,entry_date:day},'id',2);
  if (sameDay.length>1) throw new HttpError(409,'Two entries already exist for this person and day. Reconcile them before editing.');
  const payload={user_id:id,user_name:owner.full_name||owner.email,entry_date:day,notes:input.notes||'',...values};
  return {entry:sameDay.length?entries.update(sameDay[0].id,payload):entries.create(payload)};
}

function subset(data, permitted) {
  if (!data || typeof data!=='object' || Array.isArray(data)) throw new HttpError(400,'Expected recording fields.');
  for (const name of Object.keys(data)) {
    if (!permitted.includes(name)) throw new HttpError(400,'This field belongs to a different recording operation.');
  }
}

function mediaFields(store, data) {
  if (data.file_uri===undefined) {
    if (['file_format','file_size','file_name'].some(key=>data[key]!==undefined)) throw new HttpError(400,'Choose the upload when replacing audio details.');
    return;
  }
  const media=store.db.prepare('SELECT filename,byte_count FROM media WHERE uri=?').get(data.file_uri);
  if (!media || (data.file_size!=null && data.file_size!==media.byte_count)) throw new HttpError(409,'The selected upload does not match the saved audio.');
  data.file_name=media.filename;
  data.file_size=media.byte_count;
}

export function checkEdit(name, input, actor, store) {
  if(name==='logCopyEvent'){
    store.entity('Document',actor).get(input.document_id);
    if(input.snippet_id){
      const item=store.entity('Snippet',actor).get(input.snippet_id);
      if(item.document_id!==input.document_id)throw new HttpError(400,'Choose a snippet on this procedure.');
    }
  }
  if (name==='saveDocument' && ['admin','editor'].includes(actor.role)){
    if (!Array.isArray(input.snippets??[]) || !Array.isArray(input.removedSnippetIds??[])) throw new HttpError(400,'Invalid snippet list.');
    const kept=new Set((input.snippets??[]).filter(row=>row?.id).map(row=>row.id));
    if (kept.size!==(input.snippets??[]).filter(row=>row?.id).length) throw new HttpError(400,'A snippet appears more than once.');
    const removed=new Set();
    for (const id of input.removedSnippetIds??[]) {
      const row=typeof id==='string'?store.raw('Snippet',id):null;
      if (typeof id!=='string' || removed.has(id) || kept.has(id) || (row && (!input.id || row.document_id!==input.id))) {
        throw new HttpError(400,'Choose snippets from the procedure being edited.');
      }
      removed.add(id);
    }
  }
  if (!['manageCallGroup','manageRecordedCall'].includes(name)) return;
  if (actor.role!=='admin' && !store.entity('RepOnboarding',actor,true).filter({manager_id:actor.id},'id',1).length) return;
  if (name==='manageRecordedCall') {
    if (input.data && ['create','update'].includes(input.action)) {
      mediaFields(store,input.data);
      if(input.action==='create'&&input.data.title&&input.data.file_uri){
        if(!input.data.lead_id){
          const group=store.entity('RecordedCallLead',actor,true).create({title:input.data.title,
            status:input.data.status||'Draft',department:input.data.department||'Acquisitions',rep_name:input.data.rep_name||''});
          input.data.lead_id=group.id;
        }
        const group=store.raw('RecordedCallLead',input.data.lead_id);
        if(!group||group.status==='Archived')throw new HttpError(409,'Choose an active recording group.');
        const latest=store.entity('RecordedCall',actor,true).filter({lead_id:group.id},'-part_order',1);
        input.data.part_order=latest.length?Number(latest[0].part_order??-1)+1:0;
        input.data.part_title=input.data.part_title||input.data.call_type||input.data.title;
        input.data.department=group.department||'Acquisitions';
      }
      if (input.data.lead_id && !store.raw('RecordedCallLead',input.data.lead_id)) throw new HttpError(404,'The recording group is unavailable.');
      if (input.action==='update' && 'lead_id' in input.data && store.raw('RecordedCall',input.recordingId)?.lead_id!==input.data.lead_id) throw new HttpError(400,'Use the original recording group.');
    }
    return;
  }
  if (input.action==='add_part') {
    const lead=store.raw('RecordedCallLead',input.lead_id);
    if (!lead || lead.status==='Archived') throw new HttpError(409,'Choose an active recording group.');
    if (input.part) input.part.department=lead.department||'Acquisitions';
  }
  if (['create_group','add_part'].includes(input.action) && input.part) mediaFields(store,input.part);
  if (input.action==='update_part') {
    subset(input.data,editablePart);
    mediaFields(store,input.data);
  }
  if (input.action==='update_lead') subset(input.data,['title','rep_name','status']);
  if (input.action==='reorder_parts') {
    const rows=input.part_orders;
    if (!Array.isArray(rows) || !rows.length) throw new HttpError(400,'Choose the parts to reorder.');
    const group=store.raw('RecordedCall',rows[0]?.part_id)?.lead_id;
    if (!group) throw new HttpError(409,'The recording group changed. Refresh its list.');
    const records=store.db.prepare("SELECT id FROM records WHERE entity='RecordedCall' AND json_extract(body,'$.lead_id')=? AND coalesce(json_extract(body,'$.status'),'')!='Archived'").all(group);
    const remaining=new Set(records.map(r=>r.id)),positions=new Set();
    for (const {part_id,part_order} of rows) {
      if (!remaining.delete(part_id) || !Number.isSafeInteger(part_order) || part_order<0 || part_order>=rows.length || positions.has(part_order)) throw new HttpError(409,'The recording parts changed. Refresh this group before reordering.');
      positions.add(part_order);
    }
    if (remaining.size) throw new HttpError(409,'The recording group has new parts. Refresh its list.');
  }
}
