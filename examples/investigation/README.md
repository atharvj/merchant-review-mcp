# Larkspur Demo Shop

Synthetic investigation · [Full JSON](run.json) · [Request](request.json)

The findings below come from fictional pages. Customer accounts are unverified.

## Different return terms at checkout

The storefront and checkout show different return terms for the same item.

- Storefront — “Return the new blue H20 within 30 days for a refund.”
- Destination — “The new blue H20 is final sale.”

[Return policy](web-03-1.png) · [Checkout](web-04-1.png)

Verify the terms in effect for the transaction. These observations do not establish causation.

**Follow up** — Which terms were shown at purchase?

## Repeated refund complaints

2 customers report refunds still outstanding or refused. The storefront publishes refund terms.

- Customer account (b930b514) — “The refund never arrived.”
- Customer account (c126c4f4) — “I never received my refund.”
- Reported remedy (0aaad3b5) — “I received my refund within two days.”

[Return policy](web-03-1.png) · [Customer reviews](review-01.png)

Account dates do not establish eligibility, policy version or a missed deadline.

**Follow up** — When were these orders eligible, approved and credited?

## Price outside the configured threshold

The merchant lists Blue H20 speaker for $64, which is 36% below the $100 median from 2 comparable sellers.


[Larkspur Demo Shop USD 64](price-01.png) · [Reed USD 98](price-02.png) · [Birch USD 102](price-03.png)

Advertised item prices only. This small sample does not establish market value.

**Follow up** — Does the quoted price require any additional commitment?
