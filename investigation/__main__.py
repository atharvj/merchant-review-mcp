"""Run a local merchant investigation. Originals stay in the ignored screenshots tree."""

import argparse
import asyncio
import os
from hashlib import sha256
from pathlib import Path

from pydantic import ValidationError

from pricing.compare import provenance

from .agent import Agent
from .schema import Request, UrlInput, replay


def save(run, images):
    d = Path("screenshots/master") / str(run.run_id)
    d.mkdir(parents=True, mode=0o700)
    for k, b in images.items():
        e = run.result.evidence[k]
        if sha256(b).hexdigest() != e.sha256:
            raise ValueError("Image mismatch")
        (d / (k + (".png" if e.mime == "image/png" else ".jpg"))).write_bytes(b)
    (d / "run.json").write_text(run.model_dump_json(indent=2) + "\n")
    return d


def summary(run):
    r = run.result
    lines = [f"{run.request.merchant_name}  |  {run.status}"]
    if r:
        lines += [r.executive_summary]
    for name, progress in run.progress.items():
        lines.extend(["", f"{name.title()} — {progress.state}"])
        if not r:
            lines.append(progress.detail or run.error or "No result")
            continue
        part = getattr(r, name, None)
        if name == "website" and part:
            for v in part.visits:
                code = f" {v.hops[-1].status}" if v.hops else ""
                lines.append(f"  {v.purpose}  {v.outcome}{code}  {v.final_url or v.target or ''}")
            seen = set()
            for f in part.findings:
                if f.excerpt not in seen and len(seen) < 7:
                    lines.append(f"  [{f.evidence_id}] {f.excerpt[:215]}")
                    seen.add(f.excerpt)
        elif name == "pricing" and part:
            for item in part.products:
                m = item.merchant
                quote = (
                    f"{m.price} {m.currency or '(currency unknown)'}"
                    if m.price is not None and m.source in ("browser", "api") and not m.issues
                    else "no unambiguous price"
                )
                lines.append(
                    f"  {m.product.name or 'Unidentified item'} — {quote} [{provenance(m)} · {m.evidence_id or m.provider_id or 'no evidence'}]"
                )
                if m.deal_link:
                    lines.append("  " + m.deal_link)
                if m.available is False:
                    lines.append("  Out of stock or unavailable. Excluded from baseline.")
                if m.issues or m.restrictions:
                    lines.append("  " + ", ".join(m.issues + m.restrictions))
                counts = item.metrics
                lines.append(
                    f"  {len(item.candidates)} leads, {counts.sellers} comparable sellers. "
                    + (
                        f"Median {counts.median} {m.currency}, deviation {counts.deviation_percent}%"
                        if counts.median is not None
                        else "Insufficient evidence for a median."
                    )
                )
                for c in item.candidates:
                    other = c.listing
                    delta = (
                        f", merchant minus seller {c.item_delta:+} {m.currency}"
                        if c.item_delta is not None
                        else ""
                    )
                    value = f"{other.price} {other.currency}" if other.price is not None else "no price"
                    lines.append(
                        f"  {c.status}  {c.reason}  {other.seller} {value}{delta} [{provenance(other)} · {other.evidence_id or other.provider_id or '-'}]"
                    )
                    lines.append(
                        f"    {other.final_url or other.url or other.deal_link or other.origin}"
                    )
                if item.api_only:
                    lines.append(
                        f"  Third-party quotes only. Median USD {item.api_only.median} across {len(item.api_only.sellers)} stores."
                    )
        elif name == "reviews" and part:
            lines.append(
                f"  {part.reviews.written_count if part.reviews.written_count is not None else 'No verified'} written accounts in scope. Customer claims are unverified."
            )
            for a in part.attempts:
                lines.append(f"  {a.via}  {a.status}  {a.kind}  {a.url or ''}")
                lines.extend("    " + s for s in a.signals if a.via == "web-search")
            for t in part.reviews.observations[:4]:
                lines.append("  [" + ", ".join(t.evidence_ids) + "] " + t.text)
        if part:
            lines.extend("  " + s for s in part.gaps[:3])
        elif progress.detail:
            lines.append("  " + progress.detail)
    if r:
        lines.extend(
            f"  {d}"
            for d in r.decisions
            if d.startswith(("Storefront", "Network", "JavaScript", "Chromium", "Discovery"))
        )
        if any("provider-http-429" in d or "provider-rate-limit" in d for d in r.decisions):
            lines.append(
                "Search rate limited. A free Tavily key can provide a separate quota. See investigation/README.md."
            )
        if r.acquisition:
            lines.append(f"Execution {r.acquisition.execution} | Evidence {r.acquisition.coverage}")
            for lead in r.acquisition.leads[:6]:
                lines.append(f"  {lead.classification} · {lead.scope} · {lead.source} · {lead.title}")
        lines.append(f"{r.usage.seconds:.1f}s | {r.usage.mode} | {len(r.evidence)} evidence files")
    return "\n".join("".join(c if c.isprintable() else " " for c in line) for line in lines)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--replay")
    group.add_argument("--live", metavar="REQUEST_JSON")
    group.add_argument("--url", help="Public merchant or product HTTPS URL")
    p.add_argument("--merchant")
    p.add_argument("--product-identifier")
    p.add_argument("--seller-identifier")
    p.add_argument("--maps-place-id")
    p.add_argument("--location")
    p.add_argument(
        "--business-type", choices=["unknown", "service", "retail", "subscription"], default="unknown"
    )
    for key in ("product", "competitor", "review"):
        p.add_argument("--" + key, action="append", default=[], metavar="HTTPS_URL")
    p.add_argument(
        "--no-search",
        action="store_true",
        help="Keep names and search terms off the free search service",
    )
    p.add_argument("--model", metavar="LOCAL_TAG", help="Installed Ollama model, loopback only")
    args = p.parse_args()
    if args.model:
        os.environ["INVESTIGATION_MODEL"] = args.model
    if args.url:
        try:
            req = UrlInput(
                url=args.url,
                maps_place_id=args.maps_place_id,
                product_identifier=args.product_identifier,
                seller_identifier=args.seller_identifier,
                merchant_name=args.merchant,
                location=args.location,
                business_type=args.business_type,
                product_urls=args.product,
                competitor_urls=args.competitor,
                review_urls=args.review,
                search=not args.no_search,
            ).expand()
        except ValidationError:
            p.error(
                "Use public HTTPS links, matching product hosts and supported selectors. Omit credentials and private parameters."
            )
        print(
            f"Investigating {req.storefront_url}  |  {'free public search' if req.search else 'search off'}",
            flush=True,
        )
        run, images = asyncio.run(Agent(req).investigate())
        directory = save(run, images)
        print(summary(run))
        print("Report and original evidence", directory.resolve())
        if run.status == "failed":
            raise SystemExit(1)
        return
    req = (
        replay(args.replay) if args.replay else Request.model_validate_json(Path(args.live).read_bytes())
    )
    if args.live and (req.mode != "live" or req.public_entry):
        p.error("Expected a live request")
    run, images = asyncio.run(Agent(req).investigate())
    print(run.status, run.result.executive_summary if run.result else run.error)
    print(save(run, images))
    if run.status == "failed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
