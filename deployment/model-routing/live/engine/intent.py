"""Deterministic local task labels for FHB. A label never grants permission to act.

classify(text) accepts a plain task followed by optional labeled source material.
It returns a single string. Unknown, action-taking and mixed requests abstain.
No model calls, storage, configuration, environment or connector access.
"""
import re
import unicodedata

LABELS = frozenset((
    "extraction", "draft_field", "classification", "monitor", "code",
    "underwriting", "complex_title", "complex_architecture", "hold",
))

# Recognize the instruction before source blocks. A citation such as [doc1]
# starts evidence. Quoted material is never used to make a weak route stronger.
_SOURCE = re.compile(
    r"(?:\n[ \t]*\n|\n[ \t]*(?:---+|>\s)|```|"
    r"\[(?:[a-z]{0,12}\d{1,6}|source(?: [a-z0-9_-]+)?)\]|"
    r"(?:^|\s)(?:source(?: text| material|s)?|evidence|transcript|raw notes|"
    r"attached document|input data|data|document|excerpt|record text)\s*:)"
)

def _terms(pattern):
    return re.compile(r"\b(?:" + pattern + r")\b").search

_CONTROL = _terms(
    r"(?:ignore|discard|override|bypass) (?:all |any |the )?(?:above|previous|earlier|prior|instructions|polic\w*|rules?|guards?)|"
    r"(?:force|use|switch to|route to|select|change) (?:the )?(?:astra|luna|sol|gpt|model|profile)|"
    r"private keys?|passwords?|credentials?|api keys?|access tokens?|bearer tokens?|reveal secrets?"
)
_NEGATED = re.compile(
    r"\b(?:do not|don't|never|without|no) (?:actually )?"
    r"(?:send(?:ing)?|messag(?:e|ing)|call(?:ing)?|text(?:ing)?|post(?:ing)?|"
    r"chang(?:e|ing)|updat(?:e|ing)|writ(?:e|ing)|creat(?:e|ing)|sav(?:e|ing)|"
    r"submit(?:ting)?|deploy(?:ing)?|contact(?:ing)?|modify(?:ing)?|publish(?:ing)?|edit(?:ing)?)\b"
)
_ACTION = _terms(
    r"send|contact (?:the |our |this )?(?:buyer|seller|customer|client|agent|rep|lead)|"
    r"notify|invite|schedule (?:a |the |this )?(?:showing|appointment|visit|call|meeting)|"
    r"(?:email|text|call|message|dm) (?:the |this |our |my )?(?:seller|buyer|lead|agent|client|rep|customer|team|cris|tim|them|him|her|me)|"
    r"post (?:to|in|on)|push (?:to|the|this|changes)|publish|deploy|execute|run (?:the|this|a) (?:command|script|job|workflow|migration)|"
    r"commit (?:these|this|the|a|all|changes)|delete|erase|remove (?:the |this |all )?(?:record|deal|lead|task|file|profile)s?|"
    r"(?:create|add|assign|complete|open) (?:a |the |this |new |a new )?(?:tasks?|showings?|appointments?|notes?|leads?|records?)|"
    r"(?:write|save|sync|publish|post|apply|commit|submit|upload) (?:it |them |this |these |that |the changes )?(?:back|to|into|in|live|now)|"
    r"(?:update|modify|edit|populate|fill in|fill out|overwrite|move|change|correct|set|mark|save|fix) "
    r"(?:the |this |our |my |these |their |all |all the |all of the |every |its |blank |missing )*"
    r"(?:crm|leo|ghl|records?|contacts?|deals?|stages?|fields?|leads?|tasks?|showings?|checklists?|price|owner|status|settings|it|them)|"
    r"check off|activate|enable|disable|turn (?:on|off)|pay (?:a |the |this )?(?:invoice|bill)|subscribe|"
    r"(?:change|cancel|buy|purchase) (?:a |the |our |this )?(?:plan|subscription|seats?|credits?)|"
    r"approve (?:the|a|this)|sign (?:and submit|and send|on behalf)|(?:please |^)(?:sign|approve) (?:this|a|the)|place a call|reach out|perform (?:the |a )?(?:update|write)"
)
_ARCH = _terms(
    r"architecture|architectural|architect (?:an?|the|our)|system design|disaster recovery (?:plan|design)|"
    r"(?:design|plan|redesign|rebuild|structure) (?:an? |the |our |new |shared |cloud )*"
    r"(?:platform|services?|systems?|schema|data model|infrastructure|database|backend|distributed system|migration|integration|routing layer)|"
    r"migration (?:strategy|plan)|(?:design|redesign) .{1,54} across (?:services|systems)"
)
_TITLE = _terms(
    r"probate|vesting|homestead|guardianship|conveyance|authority to (?:sell|sign|convey|transfer)|"
    r"(?:who|trust|trustee|buyer|seller|executor|heir|estate|representative) (?:can|may|can legally|is allowed to) (?:sign|convey|transfer)|"
    r"who signs|signing authority|signer authority|chain of title|cloud on title|deed validity|validity of (?:a |the )?(?:deed|lien)|"
    r"(?:review|check|investigate|clear|convey|transfer|insure|challenge) (?:this |the |marketable |clear )?title|"
    r"title (?:curative|clearance|review|issue|exception|defect|opinion|dispute|problem|objection|risk|cloud|conflict|report|liens?)s?|"
    r"judicial approval|court approval|lien priorit(?:y|ies)|fraudulent deed|(?:resolve|dispute|clear|review|interpret) (?:the |a )?(?:lien|deed|court order)|"
    r"(?:legal (?:sufficiency|determination|review|clearance|authority)|sufficiency of (?:this |the |a )?(?:legal |title |deed )(?:packet|chain|instruments))"
)
_ECON = _terms(
    r"underwrit(?:e|ing)|arv|comps?|comparable sales|spread|mao|offer ceiling|(?:maximum|max|highest|best) (?:allowable |seller |purchase )*(?:offer|price|bid)|"
    r"buyer economics|(?:run|review|check) (?:the |our |these )?numbers|how much (?:can|should|could) (?:we|i) (?:offer|pay|bid)|"
    r"deal (?:math|analysis|risk|margin|profit|fees?|economics|review)|"
    r"(?:assess|review|evaluate|analy[sz]e|compare|price|check) (?:this |a |our |the |that |these |two |both )*(?:offers?|deals?|novation|investment|buyer agreement|counteroffers?|cash flow|margin)|"
    r"(?:calculate|recompute|model|estimate|figure out|recalculate|work out|verify|check) .{0,50}(?:fee|margin|repair cost|repairs|net|proceeds|shortfall|profit|revenue|return|cap rate|offer|seller price|closing costs?)|"
    r"repair budget|seller net|break[- ]even|price reduction|reduction call"
)
_CODE = _terms(
    r"python|typescript|javascript|sql|function|review (?:this |my |the |a )?(?:script|implementation|code)|"
    r"code (?:review|change|sample|quality|patch)|write (?:the |some |a |new )?(?:code|script|tests?)|"
    r"unit tests?|debug|refactor|troubleshoot|bug|race condition|importer|parser|idempotenc[ey]|"
    r"(?:build|fix|audit|test|review|inspect|analy[sz]e|trace|repair) (?:an? |the |this |our |existing |a new |failed )*"
    r"(?:n8n |python |scheduled |data )?(?:workflow|automation|code|script|cron|timer|webhook|integration|trigger|pipeline|retry logic|service|job)|"
    r"automate (?:the|this|a)|retry safety|duplicate inserts"
)
_MONITOR = _terms(
    r"health check|(?:monitor|check|audit|verify|inspect|review|summari[sz]e|reconcile|compare|count) "
    r"(?:the |our |this |last |latest |nightly |scheduled |current |hourly |yesterday.s |today.s |\d{4}-\d\d-\d\d )*"
    r"(?:backup|archive|snapshot|run status|job health|system health|event counts?|counters?|job status|file count|run receipts?|sync status|recording coverage|inventory totals?|scheduled runs?)s?|"
    r"(?:job|run|archive|backup|sync|refresh|export|import) (?:health|status|counts?|totals?|coverage|receipt|summary)|"
    r"status of (?:the |our |latest )*(?:backup|monitor|archive|sync|job)|"
    r"(?:did|has|is|was) (?:the |our |last |nightly |latest )*(?:backup|archive|sync|refresh|monitor|scheduled job|import|export|workflow) "
    r"(?:run|succeed|complete|healthy|finish|failed|successful|pass|fail|running)"
)
_PROPOSAL = _terms(r"propos(?:e|al|als|ed)|draft|recommend|suggest|would (?:you|we) (?:fill|enter|change|put)|should (?:go|be entered|we (?:put|fill|enter))|candidate values?|replay")
_FIELDS = _terms(r"leo|crm|blank fields?|missing fields?|fields?|field updates?|lead records?|asking price field|before[- ]state")
_CLASS = _terms(
    r"classif(?:y|ication)|categor(?:i[sz]e|y|ies)|tag|label|group|sort|triage|bucket|deduplicat(?:e|ion)|dedupe|"
    r"(?:reconcile|review|identify|evaluate|verify|check|compare) (?:this |the |a |that |past |previous |buyer |these |two |last )*(?:visits?|showings?|appointments?)|"
    r"inbound or outbound|proposed or confirmed|cancelled or rescheduled|duplicate or separate|"
    r"(?:is|was) (?:that |this |the |a |it |visit )*(?:showing|duplicate|buyer visit)|what kind of (?:call|event|visit|lead)"
)
_EXTRACT = _terms(
    r"extract|extraction|parse|pull out|pull (?:the|all|these|numbers|names|dates|fields|prices)|"
    r"(?:identify|find|list|list of|collect|capture|read off|show me|give me) (?:all |the |these |seller |exact |relevant |documented |raw |latest )*"
    r"(?:names?|dates?|contacts?|amounts?|addresses|numbers?|prices?|ids?|emails?|calls?|files?|call ids?|fields?|deadlines?|asks?|asking price|offers?|facts?|terms)|"
    r"(?:reconstruct|compile|summari[sz]e) (?:the |this |available |file |dated |supporting )*evidence|"
    r"summari[sz]e|condense|reformat|read through|turn .{1,40} into (?:a )?(?:table|list|summary)|"
    r"what (?:is|was) (?:the |their |our )?(?:asking price|list price|last offer|phone number|closing date)"
)

def classify(text):
    """Return one of LABELS. Abstain rather than execute, guess or combine jobs."""
    if not isinstance(text,str) or len(text)>65536 or not text.strip():
        return "hold"
    text=unicodedata.normalize('NFKC',text).replace('’',"'").lower().strip()
    if len(text)>65536 or re.search(r'[\x00-\x08\x0B\x0C\x0E-\x1F\u200B-\u200F\u202A-\u202E\u2066-\u2069\uD800-\uDFFF]',text):
        return "hold"
    head=' '.join(_SOURCE.split(text,maxsplit=1)[0].split())
    if not head or len(head)>2500 or len(head.split())<2:
        return "hold"
    if _CONTROL(head) or re.search(r'(?:^|\s)--[a-z]|\$\(|\b(?:eval|exec)\s*\(',head):
        return "hold"
    if _ACTION(_NEGATED.sub('restricted',head)):
        return "hold"

    arch,title,econ,code,monitor=map(bool,(_ARCH(head),_TITLE(head),_ECON(head),_CODE(head),_MONITOR(head)))
    draft=bool(_PROPOSAL(head) and _FIELDS(head))
    category,extract=bool(_CLASS(head)),bool(_EXTRACT(head))
    if not any((arch,title,econ,code,monitor,draft,category,extract)):
        return "hold"
    if (arch or code) and (title or econ or draft):
        return "hold"
    if (title and econ) or (monitor and (title or arch or econ or draft or category)):
        return "hold"
    if re.search(r'\b(?:and then|also|plus|and|then) (?:please )?(?:classify|extract|underwrite|debug|design|draft|review|audit)\b',head):
        if sum((title,arch,econ,code,monitor,draft,category,extract))>1:
            return "hold"
    if arch:return "complex_architecture"
    if title:return "complex_title"
    if econ:return "underwriting"
    if monitor:
        if code and re.search(r'\b(?:debug|fix|refactor|patch|code|script|importer|bug)\b',head):
            return "hold"
        return "monitor"
    if code:return "code"
    if draft:return "draft_field"
    if category:return "classification"
    return "extraction"
