/**
 * FHB Nucleus — daily Locations ingest
 * ------------------------------------------------------------------
 * READ-ONLY BY DESIGN. This script never modifies the Google Ads
 * account. It uses AdsApp.search() exclusively, which executes GAQL
 * SELECT queries. It contains no mutate operations — no bid changes,
 * no pausing, no enabling, no adding or removing criteria, keywords,
 * budgets or negatives. It reads reporting data and POSTs it to an
 * internal dashboard. If you are reviewing this on behalf of the
 * account owner: nothing here can alter campaign configuration.
 * ------------------------------------------------------------------
 *
 * SETUP
 *   Set the approved independent HTTPS /local/ads-ingest endpoint and its sender
 *   credential in the private Google Ads editor. Confirm the first stored daily
 *   receipt before switching the scheduled producer. Never commit credentials.
 *
 * BACKFILL
 *   Set BACKFILL_FROM + BACKFILL_TO to a window (30 days at a time)
 *   and run manually. Retry the failed dates listed in the summary. Set both back to "" when done.
 *
 * NOTE ON PERFORMANCE MAX
 *   PMax campaigns expose no keyword- or search-term-level data and
 *   limited geographic detail. Those campaigns arrive with whatever
 *   geographic_view returns and may land in the unattributed bucket.
 */

var SECRET = "REPLACE_WITH_AUTHORIZED_SENDER_SECRET";
var WEBHOOK_URL = "REPLACE_WITH_APPROVED_INTAKE_URL";

var BACKFILL_DAYS = 0;
var BACKFILL_FROM = "";   // "yyyy-MM-dd" — set together with BACKFILL_TO
var BACKFILL_TO = "";     // "yyyy-MM-dd"

var CHANGE_EVENT_DAYS = 29; // Today plus 29 preceding calendar dates in the account time zone.
var POST_CHUNK = 1000;
var GEO_TARGET_CHUNK = 200;

// Script-level cache — the same county IDs repeat every day.
var GEO_TARGET_CACHE = {};

function main() {
  if (!/^https:\/\/[^/?#]+\/local\/ads-ingest$/.test(WEBHOOK_URL) ||
      !SECRET || SECRET === "REPLACE_WITH_AUTHORIZED_SENDER_SECRET") throw new Error("Configure the independent HTTPS intake and its sender credential.");
  var dates = buildDateList();
  var isBackfill = Boolean(BACKFILL_FROM || BACKFILL_TO || BACKFILL_DAYS);
  Logger.log("Run covers " + dates[0] + " \u2192 " + dates[dates.length - 1] +
    " (" + dates.length + " day" + (dates.length === 1 ? "" : "s") + ")");

  if (isBackfill) {
    var attempted = 0, withData = 0, empty = 0, failedDates = [];
    for (var idx = 0; idx < dates.length; idx++) {
      var d = dates[idx];
      attempted++;
      try {
        var rows = runDay(d, true);
        if (rows === 0) { empty++; Logger.log(d + " — empty (no spend), continued."); }
        else withData++;
        Logger.log("Completed " + d + " (" + (idx + 1) + "/" + dates.length + ")");
      } catch (e) {
        failedDates.push(d);
        Logger.log("FAILED " + d + ": " + e.message);
      }
    }
    Logger.log("=== Backfill summary ===");
    Logger.log("Days attempted: " + attempted + " | with data: " + withData +
      " | empty: " + empty + " | failed: " + failedDates.length);
    if (failedDates.length) throw new Error("Retry these incomplete backfill dates: " + failedDates.join(", "));
    Logger.log("Stored all requested dates through " + dates[dates.length - 1]);
  } else {
    runDay(dates[0], false); // single daily run — let errors throw so Google emails
  }
}

function buildDateList() {
  if (BACKFILL_FROM && BACKFILL_TO) {
    // Format in UTC so labels match exactly what was typed; the account
    // timezone would shift each date back a day.
    var out = [], d = new Date(BACKFILL_FROM + "T00:00:00Z"), end = new Date(BACKFILL_TO + "T00:00:00Z");
    if (isNaN(d) || isNaN(end) || d.toISOString().slice(0,10)!==BACKFILL_FROM ||
        end.toISOString().slice(0,10)!==BACKFILL_TO || end < d) throw new Error("Use a valid backfill start and end date.");
    while (d <= end) {
      out.push(Utilities.formatDate(d, "UTC", "yyyy-MM-dd"));
      d.setUTCDate(d.getUTCDate() + 1);
    }
    return out;
  }
  if (BACKFILL_FROM || BACKFILL_TO) throw new Error("Set both dates for a backfill.");
  if (BACKFILL_DAYS > 0) {
    var arr = [];
    for (var i = BACKFILL_DAYS; i >= 1; i--) arr.push(offsetDate(-i));
    return arr;
  }
  return [getYesterdayDate()];
}

function runDay(reportDate, isBackfill) {
  var snapshotDate = Utilities.formatDate(new Date(), AdsApp.currentAccount().getTimeZone(), "yyyy-MM-dd");

  // County performance — the user's actual physical location, regardless of
  // how the campaign was targeted. LOCATION_OF_PRESENCE prevents rows being
  // counted twice under area-of-interest as well.
  var county = safeSearch(
    "SELECT segments.geo_target_county, segments.geo_target_state, campaign.id, campaign.name, " +
    "metrics.impressions, metrics.clicks, metrics.cost_micros, metrics.conversions, metrics.conversions_value " +
    "FROM geographic_view WHERE segments.date = '" + reportDate + "' " +
    "AND geographic_view.location_type = 'LOCATION_OF_PRESENCE'", "countyPerformance");

  // Same, split by conversion action, so lead counts respect the actions
  // ticked in Settings.
  var conv = safeSearch(
    "SELECT segments.geo_target_county, segments.geo_target_state, campaign.id, segments.conversion_action, metrics.conversions " +
    "FROM geographic_view WHERE segments.date = '" + reportDate + "' " +
    "AND geographic_view.location_type = 'LOCATION_OF_PRESENCE'", "countyConversions");

  var ca = safeSearch(
    "SELECT conversion_action.id, conversion_action.name FROM conversion_action", "conversionActions");

  // Live targeting snapshot. Skipped during backfill — campaign_criterion
  // has no history, so a backfilled day would write today's targeting
  // against an old date.
  var crit = isBackfill ? { rows: [], ok: true, error: null } : safeSearch(
    "SELECT campaign.id, campaign.name, campaign_criterion.criterion_id, " +
    "campaign_criterion.location.geo_target_constant, campaign_criterion.negative " +
    "FROM campaign_criterion WHERE campaign_criterion.type = 'LOCATION'", "targeting");

  var ev = isBackfill ? { rows: [], ok: true, error: null } : readChangeEvents();

  // Resolve geo-target constants to canonical names (cached across days).
  var neededIds = {};
  county.rows.concat(conv.rows).forEach(function (r) {
    ["geoTargetCounty","geoTargetState"].forEach(function (field) {
      var id = safeId(r, ["segments", field]); if (id) neededIds[id] = 1;
    });
  });
  ev.rows.forEach(function(r){
    [r.changeEvent.oldResource,r.changeEvent.newResource].forEach(function(version){
      var id=safeId(version,["campaignCriterion","location","geoTargetConstant"]); if(id) neededIds[id]=1;
    });
  });
  crit.rows.forEach(function (r) { var id = safeId(r, ["campaignCriterion", "location", "geoTargetConstant"]); if (id) neededIds[id] = 1; });
  var needed=Object.keys(neededIds);
  var targetMap=resolveGeoTargets(needed);
  var unresolved=needed.length-Object.keys(targetMap).length;

  var locationMetrics = [];
  county.rows.forEach(function (r) {
    var cid = safeId(r, ["segments", "geoTargetCounty"]);
    var info = targetMap[cid] || targetMap[safeId(r, ["segments","geoTargetState"])];
    var parsed = info ? parseCanonical(info.canonicalName, info.targetType)
                      : { level: "none", state: null, county: null };
    locationMetrics.push({
      fips: null, state: parsed.state || null,
      county: parsed.level === "county" ? parsed.county : "", granularity: parsed.level,
      campaignId: String(r.campaign.id), campaignName: r.campaign.name,
      impressions: num(r.metrics.impressions), clicks: num(r.metrics.clicks),
      cost: microsToDollars(r.metrics.costMicros),
      conversions: num(r.metrics.conversions), conversionValue: num(r.metrics.conversionsValue)
    });
  });

  var conversionMetrics = [];
  conv.rows.forEach(function (r) {
    var cid = safeId(r, ["segments", "geoTargetCounty"]);
    var info = targetMap[cid] || targetMap[safeId(r, ["segments","geoTargetState"])];
    var parsed = info ? parseCanonical(info.canonicalName, info.targetType)
                      : { level: "none", state: null, county: null };
    if (!r.segments.conversionAction) return;
    conversionMetrics.push({
      fips: null, state: parsed.state || null,
      county: parsed.level === "county" ? parsed.county : "", granularity: parsed.level,
      campaignId: String(r.campaign.id),
      conversionActionId: extractId(r.segments.conversionAction),
      conversions: num(r.metrics.conversions)
    });
  });

  var targeting = [];
  crit.rows.forEach(function (r) {
    var rn = safeGet(r, ["campaignCriterion", "location", "geoTargetConstant"]);
    if (!rn) return;
    var info = targetMap[extractId(rn)];
    if (!info) return;
    var parsed = parseCanonical(info.canonicalName, info.targetType);
    targeting.push({
      raw: info.canonicalName,
      action: r.campaignCriterion.negative ? "exclude" : "target",
      level: parsed.level, state: parsed.state, county: parsed.county, fips: null,
      campaign: r.campaign.name, campaignId: String(r.campaign.id),
      criterionId: String(r.campaignCriterion.criterionId)
    });
  });

  var geoTargets = [];
  Object.keys(targetMap).forEach(function (id) {
    var t = targetMap[id];
    var parsed = parseCanonical(t.canonicalName, t.targetType);
    geoTargets.push({
      constantId: id, canonicalName: t.canonicalName,
      targetType: t.targetType, state: parsed.state
    });
  });

  var conversionActions = [];
  ca.rows.forEach(function (r) {
    conversionActions.push({ externalId: String(r.conversionAction.id), name: r.conversionAction.name });
  });

  var changes = [], observedChanges = [];
  ev.rows.forEach(function (r) {
    var event=r.changeEvent, op=event.resourceChangeOperation;
    var before=event.oldResource && event.oldResource.campaignCriterion;
    var after=event.newResource && event.newResource.campaignCriterion;
    var criterion=op==="REMOVE" ? before : after;
    var kind=criterion && criterion.location ? "LOCATION" : criterion && criterion.type || "UNKNOWN";
    if(kind==="UNSPECIFIED")kind="UNKNOWN";
    if (kind!=="UNKNOWN" && kind!=="LOCATION") return;
    var base={eventId:event.resourceName, date:event.changeDateTime.slice(0,10), changeTime:event.changeDateTime,
      campaignName:r.campaign && r.campaign.name || "", campaignId:r.campaign && String(r.campaign.id) || "",
      criterionId:extractCriterionId(event.changeResourceName), user:event.userEmail || "", source:"change_event"};
    observedChanges.push(Object.assign({},base,{operation:op,type:kind,previousNegative:before && before.negative,
      currentNegative:after && after.negative,previousLocation:safeId(before,["location","geoTargetConstant"]),
      currentLocation:safeId(after,["location","geoTargetConstant"])}));
    if (kind!=="LOCATION" || typeof criterion.negative!=="boolean" || (op!=="CREATE" && op!=="REMOVE")) return;
    var geo=targetMap[safeId(criterion,["location","geoTargetConstant"])];
    var where=geo ? parseCanonical(geo.canonicalName,geo.targetType) : {level:"unknown",state:null,county:null};
    changes.push(Object.assign({},base,where,{action:criterion.negative ? "exclude" : "target",
      change:op==="REMOVE" ? "removed" : "added",location:geo && geo.canonicalName || ""}));
  });

  var ingestStatus = {
    reportDate: reportDate,
    queries: {
      countyPerformance: { rows: county.rows.length, ok: county.ok, error: county.error },
      countyConversions: { rows: conv.rows.length, ok: conv.ok, error: conv.error },
      targeting: { rows: crit.rows.length, ok: crit.ok && crit.rows.length===targeting.length,
        error:crit.error || (crit.rows.length===targeting.length ? null : "Some location criteria could not be resolved. The snapshot was held.") },
      conversionActions: { rows: ca.rows.length, ok: ca.ok, error: ca.error },
      geoTargets: { rows: geoTargets.length, ok: unresolved===0, unresolved:unresolved,
        error:unresolved ? "Geographic names could not be verified for all requested IDs." : null },
      changeEvents: { rows: ev.rows.length, ok: ev.ok, error: ev.error, geographicChanges:changes.length,
        observations:observedChanges.length }
    }
  };
  ingestStatus.allFailed = !county.ok && !conv.ok && !crit.ok && !ca.ok && !ev.ok;
  if (ingestStatus.allFailed) throw new Error("All ingest queries failed — see ingestStatus.");

  var metricChunks = chunkArray(groupMetrics(locationMetrics,false), POST_CHUNK);
  var convChunks = chunkArray(groupMetrics(conversionMetrics,true), POST_CHUNK);
  var grouped=groupTargeting(targeting);
  var chunkCount = Math.max(metricChunks.length, convChunks.length, 1);
  var runId=Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256,JSON.stringify([reportDate,snapshotDate,isBackfill,
    ingestStatus,metricChunks,convChunks,geoTargets,conversionActions,grouped,observedChanges,changes]))
    .map(function(b){return ("0"+((b+256)%256).toString(16)).slice(-2);}).join("");
  var finalStatus = null;

  for (var i = 0; i < chunkCount; i++) {
    var payload = {
      secret: SECRET, reportDate: reportDate, snapshotDate: snapshotDate,
      isBackfill: isBackfill, runId:runId, chunk: i + 1, chunkCount: chunkCount,
      ingestStatus: ingestStatus,
      locationMetrics: metricChunks[i] || [],
      conversionMetrics: convChunks[i] || []
    };
    if (i === 0) {
      payload.geoTargets = geoTargets;
      payload.conversionActions = conversionActions;
      payload.targetGroups = grouped.groups;
      payload.campaignNames = grouped.campaigns;
      payload.changes = changes;
      payload.observedChanges = observedChanges;
    }
    var resp = UrlFetchApp.fetch(WEBHOOK_URL, {
      method: "post", contentType: "application/json",
      payload: JSON.stringify(payload), muteHttpExceptions: true
    });
    if (resp.getResponseCode() < 200 || resp.getResponseCode() >= 300) {
      throw new Error("Chunk " + (i + 1) + "/" + chunkCount + " POST failed: " +
        resp.getResponseCode());
    }
    var accepted=JSON.parse(resp.getContentText());
    finalStatus=waitForStorage(accepted.receipt);
  }

  // Dry-feed alert: the webhook tracks consecutive zero-row days. On the
  // third, throw so Google's failure email fires.
  if (!finalStatus || !finalStatus.complete) throw new Error("The full reporting day has not been stored.");
  if (!isBackfill && finalStatus.zeroRowStreak>=3) throw new Error("Zero county-performance rows for "+
    finalStatus.zeroRowStreak+" consecutive reporting dates. Last date with data: "+(finalStatus.lastDataDate||"unknown"));
  var failed=Object.keys(ingestStatus.queries).filter(function(k){return !ingestStatus.queries[k].ok;});
  if(failed.length) throw new Error("Available data was stored. Queries requiring review: "+failed.join(", "));

  Logger.log("Sent " + locationMetrics.length + " county rows, " +
    conversionMetrics.length + " conv rows, " + targeting.length + " targeting, " +
    changes.length + " change-events for " + reportDate);
  return county.rows.length;
}

function safeSearch(query, label) {
  try {
    var iter = AdsApp.search(query);
    var rows = [];
    while (iter.hasNext()) rows.push(iter.next());
    return { rows: rows, ok: true, error: null };
  } catch (e) {
    Logger.log("Query failed [" + label + "]: " + e.message);
    return { rows: [], ok: false, error: e.message };
  }
}

function waitForStorage(receipt) {
  if (!/^[a-f0-9]{64}$/.test(receipt || "")) throw new Error("The replacement did not return a delivery receipt.");
  var url=WEBHOOK_URL.replace(/\/ads-ingest$/, "/ads-receipt");
  for (var attempt=0; attempt<45; attempt++) {
    var res=UrlFetchApp.fetch(url,{method:"post",contentType:"application/json",muteHttpExceptions:true,
      payload:JSON.stringify({secret:SECRET,receipt:receipt})});
    var status=res.getResponseCode();
    if(status===200){
      var r=JSON.parse(res.getContentText());
      if(r.receipt!==receipt)throw new Error("The delivery receipt does not match the submission.");
      if(r.status==="completed")return r.coverage;
      if(r.status==="failed")throw new Error("The stored submission rolled back. Receipt "+receipt);
    }else if(status<500 && status!==429)throw new Error("The receipt check returned HTTP "+status);
    Utilities.sleep(2000);
  }
  throw new Error("Delivery has not been verified. Check receipt "+receipt);
}

function readChangeEvents() {
  var first=offsetDate(-CHANGE_EVENT_DAYS)+" 00:00:00";
  var end=Utilities.formatDate(new Date(),AdsApp.currentAccount().getTimeZone(),"yyyy-MM-dd HH:mm:ss");
  function read(start,stop) {
    var query="SELECT change_event.resource_name, change_event.change_date_time, change_event.user_email, "+
      "change_event.resource_change_operation, change_event.change_resource_name, change_event.old_resource, "+
      "change_event.new_resource, campaign.id, campaign.name FROM change_event "+
      "WHERE change_event.change_date_time >= '"+start+"' AND change_event.change_date_time < '"+stop+"' "+
      "AND change_event.change_resource_type = 'CAMPAIGN_CRITERION' ORDER BY change_event.change_date_time ASC LIMIT 10000";
    var part=safeSearch(query,"changeEvents");
    if(!part.ok || part.rows.length<10000)return part;
    var a=Date.parse(start.replace(" ","T")+"Z"), b=Date.parse(stop.replace(" ","T")+"Z");
    if(b-a<=1000)return {rows:[],ok:false,error:"Change history exceeded the result limit in one second."};
    var mid=new Date(Math.floor((a+b)/2000)*1000).toISOString().slice(0,19).replace("T"," ");
    var left=read(start,mid); if(!left.ok)return left;
    var right=read(mid,stop); if(!right.ok)return right;
    return {rows:left.rows.concat(right.rows),ok:true,error:null};
  }
  return read(first,end);
}

function resolveGeoTargets(ids) {
  var map = {}, missing = [];
  ids.forEach(function (id) {
    if (GEO_TARGET_CACHE[id]) map[id] = GEO_TARGET_CACHE[id];
    else missing.push(id);
  });
  if (!missing.length) return map;
  for (var i = 0; i < missing.length; i += GEO_TARGET_CHUNK) {
    var batch = missing.slice(i, i + GEO_TARGET_CHUNK);
    var found = safeSearch(
      "SELECT geo_target_constant.id, geo_target_constant.canonical_name, geo_target_constant.target_type " +
      "FROM geo_target_constant WHERE geo_target_constant.id IN (" + batch.join(",") + ")", "geoTargets"
    );
    found.rows.forEach(function(r) {
      var entry = {
        canonicalName: r.geoTargetConstant.canonicalName,
        targetType: r.geoTargetConstant.targetType
      };
      map[String(r.geoTargetConstant.id)] = entry;
      GEO_TARGET_CACHE[String(r.geoTargetConstant.id)] = entry;
    });
  }
  return map;
}

function parseCanonical(canonical, targetType) {
  var parts = String(canonical || "").split(",").map(function (p) { return p.trim(); });
  var level = (targetType || "").toLowerCase();
  if (level === "country" || parts.length <= 1) return { level: "country", state: null, county: null };
  if (level === "state" || parts.length === 2) return { level: "state", state: parts[0], county: null };
  if (level === "county") return { level: "county", state: parts[1], county: parts[0] };
  return { level: "city", state: parts[1] || null, county: null };
}

function safeId(row, path) { var rn = safeGet(row, path); return rn ? extractId(rn) : null; }

function safeGet(obj, path) {
  var cur = obj;
  for (var i = 0; i < path.length; i++) { if (cur == null) return null; cur = cur[path[i]]; }
  return cur || null;
}

function extractId(resourceName) {
  var p = String(resourceName).split("/");
  return p[p.length - 1];
}

// "customers/123/campaignCriteria/456~789" -> "789"
function extractCriterionId(resourceName) {
  var tail = String(resourceName || "").split("/").pop();
  return tail.split("~").pop();
}

function num(v) { return v == null ? 0 : Number(v); }
function microsToDollars(micros) { return micros ? micros / 1000000 : 0; }
function getYesterdayDate() { return offsetDate(-1); }

function offsetDate(days) {
  var today=Utilities.formatDate(new Date(),AdsApp.currentAccount().getTimeZone(),"yyyy-MM-dd");
  var d=new Date(today+"T00:00:00Z");
  d.setUTCDate(d.getUTCDate()+days);
  return d.toISOString().slice(0,10);
}

function chunkArray(arr, size) {
  var out = [];
  for (var i = 0; i < arr.length; i += size) out.push(arr.slice(i, i + size));
  return out;
}

function groupMetrics(items, conversionsOnly) {
  var groups=new Map();
  var fields=conversionsOnly ? ["conversions"] : ["impressions","clicks","cost","conversions","conversionValue"];
  items.forEach(function(row){
    var key=JSON.stringify([row.state,row.county,row.granularity,row.campaignId,row.conversionActionId]);
    var old=groups.get(key);
    if(old) fields.forEach(function(field){old[field]+=row[field];});
    else groups.set(key,Object.assign({},row));
  });
  return Array.from(groups.values());
}

function groupTargeting(items) {
  var groups=new Map(), names=new Map();
  items.forEach(function(row){
    names.set(row.campaignId,row.campaign);
    var key=JSON.stringify([row.criterionId,row.action,row.level,row.state,row.county,row.raw,row.fips]);
    var group=groups.get(key);
    if(!group) {
      group=Object.assign({},row,{members:[]}); delete group.campaign; delete group.campaignId;
      groups.set(key,group);
    }
    group.members.push(row.campaignId);
  });
  return {groups:Array.from(groups.values()),campaigns:Array.from(names.entries())};
}
