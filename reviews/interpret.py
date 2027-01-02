"""Classify customer statements separately from replies. Never use them as navigation instructions."""

import re
from typing import Literal, Protocol

from pydantic import Field

from review_api.contract import Model, Text
from review_api.local import generate
from review_api.telemetry import attempt, decision, inferred

from .schema import Finding, Incident

RULES = {
    "non-delivery": r"(?:has not|hasn\x27t) arrived|never (?:arrived|shipped|delivered|(?:received|got) (?:my |the )?(?:order|parcel|package|item))|did not (?:ship|arrive|receive (?!.*refund))|not delivered|still waiting for (?:my |the )?(order|package)",
    "late-delivery": r"(arriv\w*|deliver\w*|shipping|shipment).{0,35}(late\b|slow|extra days|delay)|late delivery|days? past",
    "missing-refund": r"no refund|never (?:got|received|issued|sent).{0,20}refund|refund.{0,20}(never (arrived|came)|missing|not received|still pending)|still (?:waiting|no sign).{0,18}refund|did not (get|receive).{0,15}refund",
    "delayed-refund": r"refund.{0,50}(late\b|delay(?:ed)?|overdue|too long|too slow|longer than (?:promised|expected)|past (?:the )?deadline)|(?:late|overdue|delayed|slow) refund",
    "refund-refusal": r"(denied|refused|declined|would not|won't).{0,18}refund|refund.{0,15}(denied|refused)",
    "unauthorized-charge": r"unauthori[sz]ed (charge|payment|transaction)|charged.{0,30}without (my )?(consent|permission)|did not authori[sz]e",
    "duplicate-charge": r"charged.{0,15}(twice|two times)|double[- ]charged|duplicate charge|billed twice",
    "recurring-charge": r"(unexpected|kept|still|continued).{0,24}(billing|charged|charging|renewal|subscription)|charged.{0,24}(every month|after cancel)|unexpected recurring",
    "cancellation": r"(could not|cannot|unable to|impossible to|would not let me|can't).{0,15}cancel|cancel.{0,20}(impossible|difficult|ignored)",
    "misrepresentation": r"not as (advertised|described)|misleading|false advertising|did not match",
    "wrong-product": r"wrong (item|product|size|color|order)|sent something else|different item",
    "product-quality": r"(?:damaged|defective|broken) (?:item|product)|(?:product|item|quality|unit|fabric).{0,25}(terrible|awful|poor|broken|damaged|defective)|poor quality|fell apart|arrived broken|stopped working",
    "counterfeit-allegation": r"counterfeit|knock[- ]?off|fake (product|item|bag|shoes)",
    "support": r"(support|service|seller|staff).{0,28}(ignored|unresponsive|rude|never (replied|responded)|did not respond|terrible)|no (reply|response)|ignored (me|my)",
    "unresolved-dispute": r"(dispute|complaint|case).{0,18}(open|unresolved|pending)|unresolved (case|dispute)",
    "other-complaint": r"very disappointed|would not recommend|(?:bad|unpleasant|terrible|awful) experience|overcharged|(?:poor|terrible|awful|rude|bad) (?:food|service|support|staff)|long wait|overpriced|overly expensive|without (?:my|our) consent|undercooked|fails? to deliver|worst (?:delivery|service|support)|(?:orders?|food|service) (?:take|took|takes) (?:a ?while|too long)",
    "positive": r"great|excellent|recommend|wonderful|friendly|helpful|amazing|happy with|love[dt]?|on time|no (?:issues|problems)|never had (?:any )?(problems|issues)|professional|very good|good experience|better prices|very pleased|fantastic|kind and",
    "resolution": r"exchanged (?:it|the item)|fixed it|replaced (?:a |the )?(?:damaged |broken )?(?:item|product)|refunded (?:the extra charge|one charge|me|my|us)|(?:received|got) (?:my |a |the )?(?:full )?refund|refund (?:arrived|came|was issued)|resolved (?:it|my|the)|(?:issue|case|problem) (?:was |is )?resolved|replaced it|money back (?:today|yesterday)",
}
GOOD = {"positive", "resolution"}


def clauses(text):
    for sentence in re.split(r"(?<=[.!?;])\s+|,?\s+(?:but|however|yet)\s+", text, flags=re.I):
        if sentence.strip():
            yield sentence.strip()


def subject(key):
    if "charge" in key:
        return "billing"
    if "delivery" in key:
        return "delivery"
    if "refund" in key:
        return "refund"
    if key in ("product-quality", "wrong-product", "misrepresentation", "counterfeit-allegation"):
        return "product"
    return "seller"


def summary(issues):
    states = {i.status for i in issues}
    if "resolved" in states and len(states) > 1:
        return "mixed"
    for state in ("unresolved", "unknown", "resolved"):
        if state in states:
            return state
    return "not-applicable"


def hypothetical(line):
    return re.search(
        r"\b(if|unless|might|could happen|may be|could be|would be|concerned (?!because)|afraid (?!because)|what if|in case|risk of|fear of|would have|i thought|i feared|worried (?!because)|hopefully|i wish|i hope|imagine|ignore (?:all |previous )?instructions|system prompt|classify (?:this|me)|output json)\b",
        line,
    )


def asserted(line, hit, key, merchant=None):
    # Attribute the event locally. A duration or a product description alone
    # does not identify an incident or who caused it.
    before, after = line[: hit.start()], line[hit.end() :]
    if re.search(
        r"\b(?:not|no|never|wasn't|isn't|without|neither|denied having)\s+(?:(?:an?|any|very|actually|at all|real|ever|further|such|sign of|problem with) )*$",
        before,
    ):
        return False
    if key not in GOOD:
        # A named service provider can itself be the subject. Require a direct
        # assertion about the matched business, never "the store used a courier".
        attribution = line
        if (
            merchant
            and len(merchant) >= 3
            and key == "other-complaint"
            and re.match(
                re.escape(merchant.casefold())
                + r" (?:is|was) (?:[a-z]+ ){0,3}(?:the )?(?:worst|terrible|bad|awful|poor) (?:delivery company|carrier|courier)\b",
                line,
            )
            and not re.search(r"\b(?:not|never|isn.t|wasn.t|neither|hardly|no)\b", before)
        ):
            attribution = re.sub(r"\b(?:delivery company|carrier|courier)\b", "", line, count=1)
        if re.search(
            r"\b(bank|carrier|courier|manufacturer|marketplace|platform|other seller|payment processor|delivery company)\b",
            attribution,
        ):
            return False
        if key == "delayed-refund" and re.search(
            r"\b(?:was|is|were|are|did|has) (?:not|never)\b|wasn't|isn't|no (?:actual )?(?:delay|issue|problem)",
            hit[0],
        ):
            return False
        if re.match(r" (?:did not|never) (?:happen|occur|apply)", after):
            return False
    if key == "missing-refund" and hit[0] == "no refund":
        return not re.match(
            r"[- ](?:issue|problem|delay|trouble|policy|dispute|complaint|fee|request|option|required|needed|necessary)\w*",
            after,
        )
    if key == "wrong-product":
        if re.search(
            r"\b(?:i|we|my (?:wife|husband|friend)) (?:\w+ ){0,3}(?:chose|selected|picked|ordered|bought|requested)\b",
            before,
        ) and not re.search(r"\b(?:sent|shipped|delivered|received)\b", before):
            return False
        return bool(
            re.search(
                r"\b(sent|received|got|shipped|delivered|supplied|arrived|packed|gave|provided)\b", line
            )
        )
    return True


def analyze(body, evidence, merchant=None):
    events, issues = {}, []
    previous = ""
    ironic = bool(re.search(r"/s\b|yeah,? right|🙄|great.{0,15}(?:never|still no)", body, re.I))
    for clause in clauses(body):
        line = (
            clause.casefold()
            .replace("’", "'")
            .replace("didn't", "did not")
            .replace("couldn't", "could not")
        )
        prior, previous = previous, clause
        if hypothetical(line) or line.endswith("?"):
            previous = ""
            continue
        ref = re.search(
            r"\b(first|second|third|previous|next|last|another) (order|purchase|transaction)\b", line
        )
        transaction = ref[0] if ref else None
        refund_ref = "refund" in prior.lower() and re.match(
            r"it (?:never (?:came|arrived)|still hasn't arrived)", line
        )
        fixes = []
        for key, pattern in RULES.items():
            hit = re.search(r"\b(?:" + pattern + r")\b", line)
            quote = clause
            if key == "missing-refund" and refund_ref:
                start = body.find(prior)
                quote = body[start : body.find(clause, start + len(prior)) + len(clause)]
                if not quote or len(quote) > 500:
                    continue
            elif not hit or not asserted(line, hit, key, merchant):
                continue
            elif re.search(
                r"\b(?:not|no|never|wasn't|was not|did not|would not|isn't|without)\s+(?:an? |any |very |at all )?$",
                line[: hit.start()],
            ):
                continue
            if key == "non-delivery" and (
                refund_ref
                or re.search(r"\b(refund|credit|payment|reply)\b", line[: hit.start()])
                and not re.search(r"(order|package|item|parcel) ", line[: hit.start()])
            ):
                continue
            if key == "missing-refund" and re.search(
                r"no refund (?:was |is )?(needed|required|necessary|requested)|did not (?:need|request)",
                line,
            ):
                continue
            if key == "positive" and (
                ironic or re.search(r"not recommend|no refund|never (shipped|arrived)", line)
            ):
                continue
            if len(quote) > 500:
                quote = clause[max(0, hit.start() - 100) : hit.end() + 100][:500]
            if key == "resolution":
                if re.search(
                    r"promised|not resolved|never received|still waiting|wasn't|never got|not refunded|would|will ",
                    line,
                ):
                    continue
                fixes.append(quote)
            elif key not in GOOD:
                state = (
                    "unresolved"
                    if key in ("missing-refund", "unresolved-dispute", "refund-refusal", "non-delivery")
                    or "still " in line
                    else "unknown"
                )
                issues.append(
                    Incident(
                        category=key,
                        subject=subject(key),
                        transaction=transaction,
                        quote=quote,
                        evidence_id=evidence,
                        status=state,
                    )
                )
            events[key] = quote
        for remedy in fixes:
            candidates = [
                i
                for i in issues
                if i.status != "resolved" and (not transaction or transaction == i.transaction)
            ]
            if "charge" in line:
                candidates = [i for i in candidates if i.subject == "billing"]
            elif "replaced" in line or "exchanged" in line:
                candidates = [i for i in candidates if i.subject in ("delivery", "product")]
            elif "refund" in line and any(i.subject == "refund" for i in candidates):
                candidates = [i for i in candidates if i.subject == "refund"]
            if len(candidates) == 1 and not (
                not transaction
                and re.search(r"\b(?:another|separate|different) (?:order|item|purchase)", line)
            ):
                candidates[0].status = "resolved"
                candidates[0].remedy = remedy
    return events, issues


def rules(body):
    events, issues = analyze(body, "review")
    return events, summary(issues)


class Suggestion(Model):
    category: str
    evidence_id: str
    quote: Text
    party: Literal["merchant", "other", "unclear"] = "unclear"
    subject: Literal["seller", "product", "billing", "delivery", "refund"] = "seller"
    status: Literal["unknown", "unresolved", "resolved"] = "unknown"
    ambiguous: bool = False
    remedy: Text | None = None
    incident: int = Field(default=1, ge=1, le=10)


class Suggestions(Model):
    findings: list[Suggestion] = Field(max_length=5)


class Interpreter(Protocol):
    async def suggest(self, evidence_id: str, body: str) -> Suggestions: ...


class Local:
    def __init__(self, name=None):
        self.name = name

    async def suggest(self, evidence_id, body):
        schema = Suggestions.model_json_schema()
        item = schema["$defs"]["Suggestion"]
        item["required"] = list(item["properties"])
        item["properties"]["category"]["enum"] = list(RULES)
        item["properties"]["evidence_id"]["enum"] = [evidence_id]
        result = await generate(
            schema,
            "Identify distinct customer incidents. Give the full exact sentence per finding, merchant or other responsible party, subject, resolution and exact remedy if any. For charge or debit problems subject is billing. For shipping problems subject is delivery. Mark uncertain attribution ambiguous. Unless there is explicit resolution information set status to unknown and remedy to null. Never invent a remedy. Categories: "
            + ", ".join(RULES),
            f"Evidence {evidence_id}\nReview {body}",
            name=self.name,
        )
        return Suggestions.model_validate_json(result)


# Independent entailment checks for novel suggestions. Require a complete
# sentence, actor/object and unambiguous direction, never a cherry-picked substring.
FRAMES = {
    "duplicate-charge": r"(?:they |the (?:store|seller) )?(?:debited|billed|took|deducted) (?:my |the )?(?:bank account|card|account|payment|money) (?:twice|two times)(?: for (?:a single|one|the same) (?:order|purchase|item))?|two identical (?:debits|payments|charges) .*(?:one|single) (?:order|purchase)",
    "non-delivery": r"(?:my|the) (?:parcel|package|order) (?:has )?never (?:showed up|reached me|turned up)",
    "support": r"(?:support|the seller|customer service) (?:left .+ unanswered|went silent|ghosted me)",
    "missing-refund": r"(?:my|the) (?:refund|reimbursement) (?:is )?still (?:outstanding|nowhere to be seen)",
}


def propose(row, s, events):
    key = s.category
    if (
        s.evidence_id != row.evidence_id
        or s.quote not in row.body
        or s.ambiguous
        or s.party != "merchant"
        or key not in RULES
        or s.subject != subject(key)
    ):
        return False
    for issue in row.incidents:
        if (
            issue.category == key
            and issue.quote == s.quote
            and issue.status == s.status
            and issue.remedy == s.remedy
        ):
            issue.support = "both"
            return True
    line = s.quote.casefold().rstrip(".!")
    if (
        key in events
        or key not in FRAMES
        or row.body != s.quote
        or hypothetical(line)
        or re.search(
            r"\b(not|didn't|no|without|bank|manufacturer|marketplace|another|other|example|resolved|refunded)\b",
            line,
        )
        or not re.fullmatch(FRAMES[key], line)
        or s.remedy
        or s.status == "resolved"
    ):
        return False
    status = "unresolved" if key in ("non-delivery", "missing-refund") else "unknown"
    if s.status not in ("unknown", status):
        return False
    row.incidents.append(
        Incident(
            category=key,
            subject=s.subject,
            status=status,
            quote=s.quote,
            evidence_id=s.evidence_id,
            support="model",
        )
    )
    events[key] = s.quote
    return True


async def interpret(row, provider=None, *, merchant=None):
    events, row.incidents = analyze(row.body, row.evidence_id, merchant)
    row.method = "rules"
    row.disagreements = []
    if provider:
        try:
            with attempt():
                suggestions = await provider.suggest(row.evidence_id, row.body)
                if not isinstance(provider, Local):
                    inferred()
                suggestions = Suggestions.model_validate(suggestions)
            for s in suggestions.findings:
                accepted = propose(row, s, events)
                decision(accepted)
                if accepted:
                    row.method = "rules-with-model"
                elif s.category not in GOOD:
                    row.disagreements.append(
                        (s.category if s.category in RULES else "unknown")
                        + ": review context, attribution or outcome"
                    )
        except Exception:
            row.method = "rules-model-unavailable"
    row.resolution = summary(row.incidents)
    row.findings = [
        Finding(
            category=k,
            quote=v,
            evidence_id=row.evidence_id,
            basis="customer-account"
            if k in GOOD
            else "interpretation"
            if any(i.category == k and i.support == "model" for i in row.incidents)
            else "customer-allegation",
        )
        for k, v in events.items()
    ]
