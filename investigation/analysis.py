"""Join supported observations conservatively. No numeric or factual claims from model prose."""

from pricing.compare import compare, seller_id, unusable
from product_identity import normalize

from .reasoning import advise
from .schema import Citation, Relationship, Result, key_for


def unique(rows):
    return list(dict.fromkeys(rows))


def seller_identity(site):
    if site:
        for side in ("destination", "storefront"):
            values = unique(f.value for f in site.findings if f.field == "seller" and f.side == side)
            if values:
                return values[0] if len(values) == 1 else None


def money(amount, currency):
    prefix = {"USD": "$", "EUR": "€", "GBP": "£"}.get(currency, currency + " ")
    digits = max(2, -amount.normalize().as_tuple().exponent) if amount % 1 else 0
    return prefix + format(amount, f",.{digits}f")


def price_sentence(base, m):
    direction = "below" if m.deviation_percent < 0 else "above"
    percent = format(abs(m.deviation_percent).normalize(), "f")
    return (
        f"The merchant lists {base.product.name} for {money(base.price, base.currency)}, "
        f"which is {percent}% {direction} the {money(m.median, base.currency)} median "
        f"from {m.sellers} comparable sellers."
    )


def relationships(a):
    site, prices, reviews = (a.outputs.get(k) for k in ("website", "pricing", "reviews"))
    findings = []

    def ids(lane, keys):
        return unique(key_for(a.run, lane, k) for k in keys if k)

    def add(
        code,
        title,
        basis,
        explanation,
        why,
        refs,
        question,
        counter=(),
        limit="Verify the terms in effect for the transaction. These observations do not establish causation.",
        support=(),
        opposition=(),
    ):
        if refs:
            findings.append(
                Relationship(
                    code=code,
                    citations=[
                        Citation(
                            evidence_id=key_for(a.run, "reviews", r.evidence_id),
                            review_id=r.review_id,
                            quote=r.body,
                            role=role,
                        )
                        for role, group in (("support", support), ("counter", opposition))
                        for r in group
                    ],
                    title=title,
                    basis=basis,
                    explanation=explanation,
                    relevance=why,
                    evidence_ids=unique(refs),
                    counterevidence=unique(counter),
                    limitation=limit,
                    question=question,
                )
            )

    def web(*fields):
        return (
            ids(
                "website",
                [f.evidence_id for f in site.findings if f.field in fields and f.side == "storefront"],
            )
            if site
            else []
        )

    rows = (
        [r for r in reviews.records if r.status == "included" and r.sample == "general"] if reviews else []
    )

    def refs(group):
        return ids("reviews", [r.evidence_id for r in group])

    def has(r, k):
        return any(f.category == k for f in r.findings)

    def reported(keys, states=("unknown", "unresolved")):
        return [r for r in rows if any(i.category in keys and i.status in states for i in r.incidents)]

    if site and site.comparison.outcome == "possible-conflict":
        add(
            "terms",
            "Different return terms at checkout",
            "potential-contradiction",
            "The storefront and checkout show different return terms for the same item.",
            "Customers may see different remedies before and after the handoff.",
            ids("website", site.comparison.evidence_ids),
            "Which terms were shown at purchase?",
        )
    if site and site.handoff == "different-seller":
        add(
            "seller",
            "Checkout names another seller",
            "open-question",
            "Storefront reviews cannot establish how the checkout seller performs.",
            "The entity handling disputes needs confirmation.",
            ids("website", [f.evidence_id for f in site.findings if f.field == "seller"]) + refs(rows[:1]),
            "Who is responsible for fulfillment and refunds?",
            support=rows[:1],
        )
        rows = []
    seller = seller_identity(site)
    aligned = seller and seller_id(seller) == seller_id(a.request.merchant_name)
    if not aligned:
        rows = []
    # Require explicit identity. Outside a dated, controlled scope the comparison
    # is a question, never an assertion that today's policy governed an order.
    if not a.replay:
        rows = [r for r in rows if r.posted and (reviews.created_at.date() - r.posted).days <= 180]
    if site and any(f.field == "uncertain_terms" for f in site.findings):
        rows = [r for r in rows if not any("refund" in i.category for i in r.incidents)]
    positive = [r for r in rows if has(r, "resolution") and "refund" in r.body.lower()]
    refund = reported({"missing-refund", "refund-refusal", "delayed-refund"}, ("unresolved",))
    policy = web("refund_time", "refunds_denied")
    if (
        site
        and any(f.field == "refund_time" for f in site.findings)
        and site.comparison.outcome == "unresolved"
    ):
        policy = []
    divergent = [
        (missing, credited)
        for missing in refund
        for credited in positive
        if missing.kind == credited.kind == "independent-directory"
        and missing.posted
        and credited.posted
        and abs((missing.posted - credited.posted).days) <= 90
        and reviews.evidence[missing.evidence_id].platform
        != reviews.evidence[credited.evidence_id].platform
    ]

    def unique_rows(group):
        return list({(r.evidence_id, r.review_id): r for r in group}.values())

    if divergent:
        add(
            "mixed-refunds",
            "Different refund experiences across directories",
            "customer-allegations",
            "One source reports an outstanding refund. Another reports a credit in the same period.",
            "Determine which transactions and policies each account concerns.",
            refs([pair[0] for pair in divergent]),
            "Can both accounts be reconciled with the refund ledger?",
            refs([pair[1] for pair in divergent]),
            "These accounts may describe different orders and do not contradict each other by themselves.",
            support=unique_rows([pair[0] for pair in divergent]),
            opposition=unique_rows([pair[1] for pair in divergent]),
        )
    if len(refund) >= 2 and policy:
        add(
            "refunds",
            "Repeated refund complaints",
            "customer-allegations",
            f"{len(refund)} customers report refunds still outstanding or refused. The storefront publishes refund terms.",
            "Compare actual refund processing with the published terms.",
            policy + refs(refund),
            "When were these orders eligible, approved and credited?",
            refs(positive),
            "Account dates do not establish eligibility, policy version or a missed deadline.",
            support=refund,
            opposition=positive,
        )
    elif positive and not divergent and site and site.comparison.outcome == "consistent" and policy:
        add(
            "resolutions",
            "Customers report receiving refunds",
            "positive-evidence",
            "Comparable return terms agree and the sample includes a reported refund.",
            "Reported remedies help put complaint counts in context.",
            policy + refs(positive),
            "Do records corroborate the reported credits?",
            refs(refund),
            support=positive,
            opposition=refund,
        )
    late = reported({"non-delivery", "late-delivery"})
    if late and web("shipping_time"):
        add(
            "delivery",
            "Delivery reports need shipment records",
            "customer-allegations",
            "Customer accounts describe delivery problems alongside a published shipping timeframe.",
            "Dispatch and delivery dates can differ.",
            web("shipping_time") + refs(late),
            "What do dispatch scans and delivery records show?",
            support=late,
        )
    recurring = reported({"recurring-charge", "cancellation"})
    terms = web("recurring_charge", "renewal")
    if terms and recurring:
        add(
            "billing",
            "Recurring billing and cancellation",
            "open-question",
            "Recurring terms were observed. "
            + (
                "Check the stated cancellation channel."
                if web("cancellation")
                else "The checked pages did not establish a cancellation procedure."
            ),
            "Review customer reports of continued billing.",
            terms + web("cancellation") + refs(recurring),
            "When did the customer cancel and when did billing stop?",
            support=recurring,
        )
    for index, item in enumerate(prices.products if prices else []):
        base = item.merchant
        if (
            not base.evidence_id
            or unusable(base)
            or seller_id(base.seller) != seller_id(a.request.merchant_name)
        ):
            continue
        accepted = [c.listing for c in item.candidates if c.status == "accepted"]
        proof = ids("pricing", [base.evidence_id])
        if item.metrics.review_price and all(m.evidence_id for m in accepted):
            checked = compare(base, [c.listing for c in item.candidates], prices.request.threshold_percent)
            if checked != item:
                raise ValueError("Inconsistent comparison")
            add(
                f"price-{index}",
                "Price outside the configured threshold",
                "observed-prices",
                price_sentence(base, item.metrics),
                "Check condition, purchase restrictions and stock.",
                proof + ids("pricing", [m.evidence_id for m in accepted]),
                "Does the quoted price require any additional commitment?",
                limit="Advertised item prices only. This small sample does not establish market value.",
            )
        differences = [
            c.listing
            for c in item.candidates
            if c.reason == "different-condition"
            and c.listing.evidence_id
            and c.listing.product.condition.lower() == "new"
        ]
        if differences and base.product.condition.lower() == "refurbished":
            add(
                f"condition-{index}",
                "Condition changes the comparison",
                "observed-prices",
                "The merchant lists a refurbished item. New offers were excluded.",
                "Condition may explain the apparent discount.",
                proof + ids("pricing", [m.evidence_id for m in differences]),
                "Are warranty and condition disclosures clear?",
            )
        linked = [
            r
            for r in rows
            if has(r, "misrepresentation")
            and normalize(base.product.name) in normalize(r.body)
            and base.product.model
            and normalize(base.product.model) in normalize(r.body)
        ]
        if linked:
            add(
                f"product-{index}",
                "Product description questioned",
                "customer-allegations",
                "A customer questions the description of the named item.",
                "Match the ordered variant and listing version before attribution.",
                proof + refs(linked),
                "Which variant did the customer receive?",
                support=linked,
            )
    return findings


async def synthesize(a):
    w, p, r = (a.outputs.get(k) for k in ("website", "pricing", "reviews"))
    findings = relationships(a)
    selection = None
    if findings:
        options = {
            f.code: dict(title=f.title, basis=f.basis, evidence_ids=f.evidence_ids) for f in findings
        }
        selection = await advise(
            a, "synthesis", dict(lead=list(options), question_for=list(options)), options
        )
        if selection:
            findings.sort(key=lambda f: f.code != selection.lead)
    questions = [f.question for f in findings]
    if selection:
        questions.insert(0, next(f.question for f in findings if f.code == selection.question_for))
    if selection and selection.connect_to:
        titles = {f.code: f.title for f in findings}
        questions.append(
            f"Unverified model question: Could “{titles[selection.lead]}” and “{titles[selection.connect_to]}” concern the same transactions? Check both sets of records."
        )
    if w:
        questions.extend(w.questions)
    if r:
        questions.extend(r.summary.questions)
    if any(v.state not in ("completed", "not-applicable") for v in a.run.progress.values()):
        questions.append("Which missing pages or listings can the operator supply?")
    if not questions:
        questions.append("Can the merchant provide current terms and transaction records?")
    coverage = {k: v.state for k, v in a.run.progress.items()}
    gaps = [f"{k}: {s.detail or s.state}" for k, s in a.run.progress.items() if s.state != "completed"]
    if a.replay:
        gaps.insert(
            0,
            "Synthetic offline documents. Specialist request modes describe processing, not network access.",
        )
    gaps.extend(
        [
            "Small samples. Allegations are unverified. No underwriting decision.",
            (
                "Only selected same-origin assets are eligible. Review dates alone cannot establish the applicable terms."
                if a.nav.public
                else "External scripts and assets are disabled. Review dates alone cannot establish the applicable terms."
            ),
        ]
    )
    executive = [f.explanation for f in findings[:3]]
    if r and r.reviews.written_count:
        n = r.reviews.written_count
        counts = r.summary.incident_counts
        executive.append(
            f"Written reviews sampled: {n}. Positive feedback: {r.summary.category_counts.get('positive', 0)}. Reported remedies: {r.summary.category_counts.get('resolution', 0)}."
        )
        if counts:
            breakdown = [
                f"{value} {label}"
                for state, label in (
                    ("resolved", "resolved"),
                    ("unresolved", "unresolved"),
                    ("unknown", "with unknown outcomes"),
                )
                if (value := counts.get(state))
            ]
            executive.append("Reported incidents: " + ", ".join(breakdown) + ".")
        executive.append("Customer accounts have not been independently verified.")
    if a.nav.public:
        for item in p.products if p else []:
            m = item.merchant
            if m.source == "browser" and m.evidence_id and m.price is not None and not m.issues:
                extra = " Unavailable at capture." if m.available is False else ""
                executive.append(
                    f"{m.product.name} listed at {m.price} {m.currency or '(currency unspecified)'} [{m.evidence_id}]."
                    + extra
                )
        if w:
            for category in (
                ("return_days", "return_cost", "returns_excerpt", "refund_time", "cancellation"),
                (
                    "shipping_time",
                    "recurring_charge",
                    "shipping_excerpt",
                    "subscription_excerpt",
                    "terms_excerpt",
                ),
            ):
                example = next(
                    (
                        f
                        for key in category
                        for f in w.findings
                        if f.side == "storefront" and f.field == key
                    ),
                    None,
                )
                if example:
                    excerpt = example.excerpt
                    if len(excerpt) > 210:
                        excerpt = excerpt[:210].rsplit(" ", 1)[0] + "…"
                    executive.append(f"Storefront [{example.evidence_id}] — “{excerpt}”")
        if r and any(x.status == "included" and x.kind == "testimonial" for x in r.records):
            executive.append(
                "The sample includes selected testimonials. It cannot establish the distribution of customer experience."
            )
    if not executive:
        executive.append("No supported cross-source conclusion.")
    missing = [k for k, s in coverage.items() if s not in ("completed", "not-applicable")]
    if missing:
        unknown = {
            "website": "the full seller and policy terms",
            "pricing": "a reliable comparison price for every item",
            "reviews": "the extent of customer experience",
            "seller": "the other seller's record",
            "images": "the content of supplied images",
        }
        executive.append("We could not establish " + " or ".join(unknown[k] for k in missing) + ".")
    executive.append(questions[0])
    basis = ["Operator-supplied name and storefront"]
    if a.nav.public:
        basis = ["Supplied URL. Merchant label may be inferred from its hostname."]
        if a.nav.name:
            basis.append("Storefront site name: " + a.nav.name)
    if w and seller_identity(w):
        basis.append("Seller named on observed pages")
    if r:
        basis.extend(", ".join(t.signals) for t in r.attempts if t.identity == "matched")
    return Result(
        environment="synthetic" if a.replay else "live",
        seller=seller_identity(w),
        checkout=a.checkout,
        identity_basis=unique(basis),
        executive_summary=" ".join(executive),
        coverage=coverage,
        limitations=gaps,
        questions=unique(questions),
        decisions=a.decisions,
        plan=a.plan,
        synthesis=selection,
        website=w,
        pricing=p,
        reviews=r,
        seller_reviews=a.outputs.get("seller"),
        approved_images=a.outputs.get("images"),
        relationships=findings,
        evidence=a.library,
        usage=a.usage,
    )
