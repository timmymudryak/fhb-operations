"""Read enrolled company Slack evidence for the full Leo lead census, including archived IDs."""
from collections import defaultdict
from collections.abc import Mapping
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener
from uuid import UUID

from daily_evidence import PACIFIC, atomic
from field_evidence import subject, words
import underwriting_slack as uw

LEO_LINK = re.compile(r"https://leo\.sm3marketing\.com/leads/([a-fA-F0-9-]{36})(?=[>/?#|\s]|$)", re.I)


KINDS = {"public":"channels", "private":"groups", "im":"im"}
CHANNEL_ID = re.compile(r"[CDG][A-Z0-9]{6,32}")
USER_ID = re.compile(r"U[A-Z0-9]{6,32}")
READ_METHODS = {"conversations.info", "conversations.history", "conversations.replies"}


def allowed_channels(readers):
    return set(readers) if isinstance(readers, Mapping) else {uw.CHANNEL}


def channel_reader(readers, channel):
    if isinstance(readers, Mapping):
        if channel not in readers or not isinstance(channel,str) or not CHANNEL_ID.fullmatch(channel):
            raise ValueError("Unenrolled company Slack conversation")
        return readers[channel]
    if channel != uw.CHANNEL:
        raise ValueError("Unenrolled company Slack conversation")
    return readers


def validate_extra(spec):
    if not isinstance(spec, dict):
        raise ValueError("Invalid Slack source enrollment")
    kind = spec.get("kind")
    cid = spec.get("channel", "")
    allowed = {"kind", "channel", "principal"} | ({"peer"} if kind == "im" else set())
    if (set(spec) != allowed or kind not in KINDS or not CHANNEL_ID.fullmatch(cid)
            or cid == uw.CHANNEL or not USER_ID.fullmatch(spec.get("principal", ""))):
        raise ValueError("Invalid Slack source enrollment")
    if kind == "im":
        if (not cid.startswith("D") or not USER_ID.fullmatch(spec.get("peer", ""))
                or spec["principal"] == spec["peer"]):
            raise ValueError("A direct conversation needs both distinct company member IDs")
    elif not cid.startswith(("C", "G")):
        raise ValueError("Expected a company channel ID")


def verified_grant(spec, auth, scopes, details):
    kind = spec["kind"]
    prefix = KINDS[kind]
    if (set(scopes) != {prefix + ":read", prefix + ":history"} or auth.get("team_id") != uw.WORKSPACE
            or auth.get("user_id") != spec["principal"] or details.get("id") != spec["channel"]
            or details.get("is_ext_shared") or details.get("is_org_shared") or details.get("is_mpim")
            or details.get("context_team_id", uw.WORKSPACE) != uw.WORKSPACE
            or set(details.get("shared_team_ids") or ()) - {uw.WORKSPACE}):
        raise ValueError("Slack source membership or grant differs from its enrollment")
    if kind == "im":
        if details.get("is_im") is not True or details.get("user") != spec["peer"]:
            raise ValueError("Direct conversation membership differs from its enrollment")
    elif (details.get("is_im") or details.get("is_member") is not True
          or details.get("is_private") is not (kind == "private")
          or not (details.get("is_channel") or details.get("is_group"))):
        raise ValueError("Company channel membership differs from its enrollment")


def extra_reader(spec, token, *, transport=None, sleep=time.sleep):
    validate_extra(spec)
    if not token.startswith(("xoxp-", "xoxb-")):
        raise ValueError("Expected a separately enrolled Slack read credential")
    transport = transport or build_opener(uw.SameOriginOnly())
    checked = False
    previous = {}
    def request(method, args):
        if method != "auth.test" and (method not in READ_METHODS or args.get("channel") != spec["channel"]):
            raise ValueError("Unexpected Slack conversation or read method")
        req = Request("https://slack.com/api/" + method + "?" + urlencode(args),
                      headers={"Authorization":"Bearer "+token})
        delay = 1.0 - (time.monotonic() - previous.get(method, 0))
        if delay > 0:
            sleep(delay)
        previous[method] = time.monotonic()
        try:
            with transport.open(req, timeout=35) as response:
                body = json.load(response)
                scopes = {v.strip() for v in response.headers.get("x-oauth-scopes","").split(",") if v.strip()}
                retry = response.headers.get("Retry-After","60")
        except HTTPError as error:
            status = error.code
            retry = (error.headers or {}).get("Retry-After","60")
            error.close()
            if status == 429:
                raise uw.RateLimited(int(retry) if retry.isdigit() else 60) from None
            raise RuntimeError("Enrolled Slack conversation read unavailable") from None
        if body.get("error") in ("ratelimited","rate_limited"):
            raise uw.RateLimited(int(retry) if retry.isdigit() else 60)
        if body.get("error") == "invalid_cursor":
            raise uw.InvalidCursor("Slack conversation cursor expired")
        if not body.get("ok"):
            raise RuntimeError("Enrolled Slack conversation read unavailable")
        return body, scopes
    def fetch(method, args):
        nonlocal checked
        if not checked or method == "auth.test":
            checked = False
            auth, scopes = request("auth.test", {})
            details, _ = request("conversations.info", {"channel":spec["channel"]})
            verified_grant(spec, auth, scopes, details["channel"])
            checked = True
            if method == "auth.test":
                return auth
        return request(method, args)[0]
    return fetch


def host_readers(cloud, *, keys=Path("/srv/fhb/keys")):
    readers = {uw.CHANNEL:uw.client(uw.key_from_file(uw.KEY),retry_budget=75,pace=1.0)}
    config = Path(cloud) / "portfolio-slack-enrollment.json"
    try:
        fd = os.open(config, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return readers
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077
                or info.st_size > 65536):
            raise ValueError("Slack enrollment must be a private, service-owned file")
        data = json.load(stream)
    if (not isinstance(data, dict) or set(data) != {"workspace","sources"}
            or data["workspace"] != uw.WORKSPACE or not isinstance(data["sources"], list)):
        raise ValueError("Unexpected company Slack enrollment")
    for spec in data["sources"]:
        validate_extra(spec)
        cid = spec["channel"]
        if cid in readers:
            raise ValueError("Repeated Slack source enrollment")
        readers[cid] = extra_reader(spec, uw.key_from_file(keys / ("slack-portfolio-read-" + cid)))
    return readers


def census(read):
    """Every page must have a terminal cursor. A moving or truncated traversal can retry."""
    leads = {}
    cursors = set()
    args = {"archived": "any", "limit": 100}
    pages = 0
    while True:
        page = read("leo_leads_list", dict(args))
        if not isinstance(page.get("leads"), list) or "next_cursor" not in page:
            raise ValueError("Incomplete all-lead census")
        pages += 1
        for row in page["leads"]:
            lid = str(UUID(row["id"]))
            if lid != row["id"] or lid in leads:
                raise ValueError("Duplicate or invalid lead identity in census")
            leads[lid] = row
        cursor = page["next_cursor"]
        if cursor in (None, ""):
            if page.get("has_more"):
                raise ValueError("Leo census ended before its last page")
            return leads, pages
        if not isinstance(cursor, str) or cursor in cursors or not page["leads"]:
            raise ValueError("Invalid Leo census cursor")
        cursors.add(cursor)
        args["cursor"] = cursor


def source_hash(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def page_rows(slack, parent, partial=None, scan_id=None, *, channel=uw.CHANNEL):
    ts = parent["ts"]
    marker = [uw.marker_for(parent), source_hash(parent.get("text", "")), scan_id]
    if parent.get("reply_count", 0):
        rows = uw.all_messages(slack, "conversations.replies", {"channel": channel, "ts": ts},
                               checkpoint=partial, marker=marker)
    else:
        rows = [parent]
    if not uw.thread_matches(rows, parent):
        raise uw.ThreadMismatch("Reply count, last reply, or parent identity changed")
    return [{k: row[k] for k in ("ts","user","text","subtype","edited","thread_ts") if k in row} for row in rows]


def verified_messages(slack, parent, cache, scan_id, *, channel=uw.CHANNEL):
    """Resume a failed read without trusting yesterday's replies (edits can preserve the latest timestamp)."""
    ts = parent["ts"]
    if not parent.get("reply_count"):
        return page_rows(slack, parent, channel=channel), False
    marker = [uw.marker_for(parent), source_hash(parent.get("text", "")), scan_id]
    full = cache / (ts + ".json.gz")
    partial = cache / (ts + ".partial.json")
    if full.exists():
        saved = json.loads(gzip.decompress(full.read_bytes()))
        if (saved.get("marker") == marker and saved.get("sha256") == source_hash(saved["rows"])
                and uw.thread_matches(saved["rows"], parent)):
            return saved["rows"], True
    rows = page_rows(slack, parent, partial, scan_id, channel=channel)
    atomic(full, {"marker": marker, "rows": rows, "sha256": source_hash(rows)}, compressed=True)
    reread = json.loads(gzip.decompress(full.read_bytes()))
    if reread["marker"] != marker or reread["rows"] != rows or reread["sha256"] != source_hash(rows):
        raise ValueError("Private Slack copy failed readback")
    partial.unlink(missing_ok=True)
    return rows, False


def seed_rows(directory):
    """Only load the host's previously reviewed, checksum-verified original identity mappings."""
    if directory is None or not (directory / "index.json").is_file():
        return {}, {}
    mapping = {}
    rejected = {}
    data = json.loads((directory / "index.json").read_bytes())
    if data.get("channel") != uw.CHANNEL:
        raise ValueError("Reviewed mapping is for a different Slack channel")
    by_thread = defaultdict(list)
    for lid, ids in data["by_lead"].items():
        for ts in ids:
            by_thread[ts].append(lid)
    for ts, ref in data["threads"].items():
        if ref.get("excluded"):
            rejected[ts] = ("Previously excluded thread", by_thread[ts])
            continue
        row = uw.archived(directory, ref, ts)
        if by_thread[ts] != [row["lead_id"]]:
            rejected[ts] = ("Historical cross-reference differs", by_thread[ts])
            continue
        mapping[ts] = {k: row.get(k) for k in ("lead_id","contact_id","phone","root_text","address")}
    return mapping, rejected


def address_key(text):
    # Some underwriting roots include the Google Maps country suffix.
    return words(re.sub(r",?\s+(?:USA|United States(?: of America)?)\s*$", "", text, flags=re.I))


def location_matches(profile, root):
    # An exact street/unit, city and state must occur together; a ZIP, when supplied, must agree.
    lead = profile["lead"]
    if not subject(profile, root):
        return False
    aliases = uw.address_aliases(lead)
    return address_key(root) in aliases


def check_binding(thread, profile):
    lid = thread["lead_id"]
    lead, contact = profile.get("lead") or {}, profile.get("contact") or {}
    valid_phones = {r["e164"] for r in profile.get("phones", []) if r.get("e164") and not r.get("bad_at")}
    ids = {i.lower() for row in thread["messages"] for i in LEO_LINK.findall(row.get("text", ""))}
    return (profile.get("lead_id") == lid == lead.get("id")
            and bool(thread.get("contact_id")) and thread["contact_id"] == lead.get("contact_id") == contact.get("id")
            and thread.get("phone") in valid_phones and (not ids or ids == {lid})
            and any(location_matches(profile, line) for line in root_locations(thread["root_text"], thread["channel"]))
            and words(thread.get("address")) == words(profile.get("property_address")))


def permalink(ts, channel=uw.CHANNEL):
    return "https://fasthomebuyer.slack.com/archives/" + channel + "/p" + ts.replace(".", "")


def fresh_parent(slack, ts, *, channel=uw.CHANNEL):
    if not uw.TS.fullmatch(ts):
        raise ValueError("Invalid Slack thread timestamp")
    data = slack("conversations.history", {"channel": channel, "oldest": ts, "latest": ts,
                                          "inclusive": "true", "limit": 1})
    if (len(data.get("messages", [])) != 1 or data["messages"][0].get("ts") != ts
            or data["messages"][0].get("thread_ts", ts) != ts):
        raise ValueError("The original underwriting parent was not visible")
    return data["messages"][0]


def refresh_thread(read, slack, thread, profile=None):
    """Reverify the complete live evidence just before use. Changed evidence requires a new assessment."""
    channel = thread.get("channel")
    reader = channel_reader(slack, channel)
    parent = fresh_parent(reader, thread["thread_ts"], channel=channel)
    rows = page_rows(reader, parent, channel=channel)
    if source_hash(rows) != source_hash(thread["messages"]) or parent.get("text") != thread["root_text"]:
        raise ValueError("Underwriting messages changed after the nightly source read")
    profile = profile if profile is not None else read("leo_lead_get", {"id":thread["lead_id"]})
    if not check_binding(thread, profile):
        raise ValueError("Live Leo identity differs from the evidence binding")
    return {**thread, "messages": rows}


def root_locations(root, channel):
    if channel == uw.CHANNEL:
        return [root]
    # Extra conversations need a full street/unit, city and state on a standalone line.
    # Never carry property context from an adjacent unthreaded DM message.
    return [re.sub(r"^(?:property(?: address)?|address|subject property):\s*","", line.strip(), flags=re.I)
            for line in root.splitlines() if line.strip()]


def read_channel(channel, slack, private_dir, now, day, seeds, rejected, roots, leads, profile_for):
    cache = private_dir / "threads"
    cache.mkdir(mode=0o700, exist_ok=True, parents=True)
    auth = slack("auth.test", {})
    if auth.get("team_id") != uw.WORKSPACE or (channel == uw.CHANNEL and not auth.get("bot_id")):
        raise ValueError("Unexpected Slack evidence reader identity")
    # Pin cutoff on retries of the same nightly read; complete pages can resume after rate limiting.
    cutoff_file = private_dir / "history-cutoff.json"
    cutoff = json.loads(cutoff_file.read_bytes()) if cutoff_file.is_file() else {}
    if cutoff.get("day") != day:
        cutoff = {"day":day, "latest":f"{now.timestamp():.6f}"}
        atomic(cutoff_file, cutoff)
    history_partial = private_dir / "history.partial.json"
    limited = bool(cutoff.get("slack_reported_history_limit"))
    def history_page(method, args):
        nonlocal limited
        page = slack(method, args)
        if page.get("is_limited") and not limited:
            limited = True
            cutoff["slack_reported_history_limit"] = True
            atomic(cutoff_file, cutoff)
        keep = ("ts","user","text","thread_ts","edited","subtype","reply_count","latest_reply")
        return {**page, "messages":[{k:m[k] for k in keep if k in m} for m in page["messages"]]}
    parents = uw.all_messages(history_page, "conversations.history", {"channel":channel,"latest":cutoff["latest"],
                              "inclusive":"true"}, checkpoint=history_partial, marker=cutoff["latest"])
    history_partial.unlink(missing_ok=True)
    if not parents and channel == uw.CHANNEL:
        raise ValueError("Underwriting history is unexpectedly empty")
    messages = cached = verified = unanchored = 0
    ready_ts = set()
    matched, holds = [], []
    blocked = set()
    related = {ts:{seed["lead_id"]} for ts, seed in seeds.items()}
    related.update({ts:set(ids) for ts, (_, ids) in rejected.items()})
    def hold(ts, reason):
        ids = sorted(lid for lid in related.get(ts, ()) if lid in leads)
        blocked.update(ids)
        holds.append({"channel":channel,"thread_ts":ts,"reason":reason,"lead_ids":ids})
    for parent in parents:
        ts = parent["ts"]
        if parent.get("thread_ts",ts)!=ts or parent.get("subtype") in ("channel_join","channel_leave","channel_topic","channel_purpose","channel_name"):
            continue
        rows, reused = verified_messages(slack, parent, cache, cutoff["latest"], channel=channel)
        ready_ts.add(ts)
        verified += 1
        messages += len(rows)
        cached += int(reused)
        root = rows[0].get("text","")
        locations = set(line for line in root_locations(root, channel) if roots.get(address_key(line)))
        options = {lid for line in locations for lid in roots[address_key(line)]}
        hints = {i.lower() for row in rows for i in LEO_LINK.findall(row.get("text",""))}
        related.setdefault(ts, set()).update(options | hints)
        if ts in rejected:
            hold(ts, rejected[ts][0])
            continue
        if channel != uw.CHANNEL and len(locations)!=1:
            # Count ordinary unthreaded conversation without persisting a separate
            # per-message exception for every unanchored exchange in private channels.
            if not options and not hints:
                unanchored += 1
                continue
            hold(ts,"Additional source lacks one exact property line in its original parent")
            continue
        location = next(iter(locations)) if locations else root
        if ts in seeds:
            seed = seeds[ts]
            if seed["root_text"] != root or seed["lead_id"] not in leads:
                hold(ts, "Previously bound property or lead changed")
                continue
            if options and (seed["lead_id"] not in options or len(options)>1 and hints!={seed["lead_id"]}):
                hold(ts, "Ambiguous current property match")
                continue
            binding = seed
        else:
            if (len(options)>1 and len(hints)!=1) or not (options or hints):
                hold(ts,"No unique street/unit and party match")
                continue
            if any(lid not in leads for lid in hints):
                hold(ts,"Referenced lead outside current census")
                continue
            # The original full root remains in the linker's searched text for its secondary identifiers.
            link_rows = [{**rows[0],"text":location}, *rows] if location != root else rows
            binding = uw.new_link(link_rows, {words(location):options}, {}, profile_for)
            if not binding:
                hold(ts,"Insufficient matching identity evidence")
                continue
        lid = binding["lead_id"]
        profile = profile_for("leo_lead_get", {"id":lid})
        thread = {**binding,"channel":channel,"thread_ts":ts,"messages":rows,"permalink":permalink(ts,channel),
                  "root_text":root}
        if not check_binding(thread,profile):
            hold(ts,"Source and current Leo identity differ")
            continue
        matched.append(thread)
    for ts in sorted((set(seeds)|set(rejected))-ready_ts):
        hold(ts,"Previously bound thread no longer visible")
    counts = {"channel":channel,"slack_reported_history_limit":limited,"oldest_visible_ts":min(ready_ts, default=None),
              "latest_visible_ts":max(ready_ts, default=None),"visible_history_rows":len(parents),"verified_threads":verified,
              "messages":messages,"same_day_cached_threads":cached,"unanchored_threads":unanchored,"history_cutoff":cutoff["latest"]}
    return counts, matched, holds, blocked, cutoff_file


def collect(read, slack, private_dir, *, now=None, seed_dir=None, business_date=None):
    """Return private per-deal evidence only after complete reads of every enrolled source."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("A dated source read needs a timezone")
    day = business_date or now.astimezone(PACIFIC).date().isoformat()
    if not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        raise ValueError("Invalid source business date")
    private_dir = Path(private_dir)
    # Index every current + archived record, keeping details only for plausible source matches.
    leads, pages = census(read)
    if not leads:
        raise ValueError("Leo lead inventory is unexpectedly empty")
    roots = defaultdict(set)
    for lid, row in leads.items():
        for address in uw.address_aliases(row):
            roots[address].add(lid)
    profiles = {}
    def profile_for(name, args):
        lid = args["id"]
        if lid not in profiles:
            try:
                p = read(name, args)
            except RuntimeError as exc:
                # An archived ID can still be listed when detail access returns 404.
                # Keep it in coverage and hold all its sources; other errors need a retry.
                if not (leads[lid].get("archivedAt") or leads[lid].get("archived_at")) or str(exc) != "Leo returned HTTP 404 for leo_lead_get.":
                    raise
                p = {}
            profiles[lid] = {k:p.get(k) for k in ("lead_id","property_address","property_street","property_postal_code","email")}
            profiles[lid]["phones"] = [{k:x.get(k) for k in ("e164","bad_at")} for x in p.get("phones") or []]
            profiles[lid]["contact"] = {k:(p.get("contact") or {}).get(k) for k in ("id","email")}
            profiles[lid]["lead"] = {k:(p.get("lead") or {}).get(k) for k in (
                "id","contact_id","property_line1","property_city","property_state","property_zip","property_unit")}
        return profiles[lid]
    if seed_dir is None and os.environ.get("FHB_CLOUD_SYSTEM"):
        seed_dir = uw.folder()
    reviewed = seed_rows(Path(seed_dir) if seed_dir is not None else None)
    matched, holds, cutoffs = [], [], []
    blocked = set()
    counts = {}
    channels = allowed_channels(slack)
    if uw.CHANNEL not in channels:
        raise ValueError("Missing default underwriting source")
    for channel in sorted(channels):
        fetch = channel_reader(slack, channel)
        # Keep prior #uw retry state compatible and all newly enrolled IDs isolated.
        directory = private_dir if channel == uw.CHANNEL else private_dir / channel
        seeds, rejected = reviewed if channel == uw.CHANNEL else ({}, {})
        stats, bound, held, frozen, cutoff = read_channel(channel,fetch,directory,now,day,
                                                          seeds,rejected,roots,leads,profile_for)
        counts[channel] = stats
        matched.extend(bound)
        holds.extend(held)
        cutoffs.append(cutoff)
        blocked.update(frozen)
    # Catch a new, removed or reattributed property before returning any candidates.
    latest, final_pages = census(read)
    def identity(rows):
        return {lid:(row.get("contactId"),row.get("archivedAt"),uw.address_aliases(row)) for lid,row in rows.items()}
    if identity(latest)!=identity(leads):
        raise RuntimeError("Leo property identities changed during the census; retry with saved Slack progress")
    archived = sum(bool(row.get("archivedAt") or row.get("archived_at")) for row in leads.values())
    eligible = []
    for thread in matched:
        if thread["lead_id"] in blocked:
            holds.append({"channel":thread["channel"],"thread_ts":thread["thread_ts"],"lead_ids":[thread["lead_id"]],
                          "reason":"Another source for this lead has unresolved identity"})
        else:
            eligible.append(thread)
    matched_leads = {t["lead_id"] for t in eligible}
    for cid, stats in counts.items():
        scoped = [t for t in eligible if t["channel"] == cid]
        stats.update(matched_threads=len(scoped),matched_leads=len({t["lead_id"] for t in scoped}),
                     held_threads=sum(h["channel"] == cid for h in holds))
    for cutoff_file in cutoffs:
        cutoff_file.unlink()
    fields = ("visible_history_rows","verified_threads","messages","same_day_cached_threads","unanchored_threads")
    totals = {field:sum(v[field] for v in counts.values()) for field in fields}
    return {"coverage":{"complete":True,"scope":"All current and archived Leo lead IDs; visible message text and replies in enrolled Slack conversations",
                        "channels":counts,"channel":uw.CHANNEL if len(counts)==1 else None,
                        "slack_reported_history_limit":any(v["slack_reported_history_limit"] for v in counts.values()),
                        "leads":len(leads),"archived_leads":archived,"pages":pages,"final_pages":final_pages,**totals,
                        "matched_threads":len(eligible),"matched_leads":len(matched_leads),"blocked_leads":len(blocked),
                        "leads_without_bound_thread":len(leads)-len(matched_leads),"held_threads":len(holds),
                        "identity_profiles_read":len(profiles)},
            "lead_ids":sorted(leads),"threads":eligible,"holds":holds,"write_blocked_lead_ids":sorted(blocked)}
