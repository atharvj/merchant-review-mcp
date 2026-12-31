# Local Docker and private Cloud Run

## Local Docker

Start Docker and run these commands from the repository root. Docker installs Python and the same `requirements.txt` used by the local demo and CI. Rebuild the image whenever that file changes. The image includes Chromium, its Linux libraries, Tesseract with English data and Liberation fonts. System package versions follow Debian updates.

```sh
docker build -t review-m6:local .
sh scripts/docker-smoke.sh
docker run --rm --name review-local -p 127.0.0.1:8080:8080 --cpus 2 --memory 3g --shm-size 512m -v review-state:/state review-m6:local
```

The smoke test creates a temporary offline container, exercises synthetic OCR, starts a complete investigation through MCP, verifies HTTP, restarts and checks the originals again. It removes only its own test container and anonymous volume. The last command runs the interactive server. Leave it running. From another terminal run `docker exec review-local python -m scripts.smoke --port 8080` or connect to `http://127.0.0.1:8080/mcp`. Stop with `docker stop -t 12 review-local`. Reusing the named volume restores history. Use separate volumes per trusted operator. Back up privately. Originals for v2 live inside SQLite. Standalone tools and logs are ephemeral. Keep operator inputs outside the image and mount approved files read-only at `/app/approved_review_images` if required.

The default command enables all specialists. Keep `--public-web` on a private loopback development machine. It rejects a public bind, a configured public hostname or Cloud Run. The container smoke test uses restricted replay. Live v2 requires explicitly adding `--live` to the full command. Review [destination permissions](../investigation/README.md#live-configuration) before enabling any network access. Legacy tools retain their own rules. Use `--network none` for isolated synthetic tests. The process runs under UID 10001 with tini and drains or cancels work on SIGTERM. No automatic model download.

## Future private cloud design

**Deployment gate** — the current image is a working single-process backend. Do not use its local SQLite store or its in-process job runner as a durable Cloud Run service. No resources were created. These commands describe a future dedicated staging project and may incur charges.

The [container contract](https://docs.cloud.google.com/run/docs/container-contract) requires `0.0.0.0` and the supplied `PORT`. The image sets `MCP_BIND_HOST=0.0.0.0` and defaults to port 8080. The local Python entry point defaults to 127.0.0.1 and port 8010. `MCP_PUBLIC_HOST` accepts one exact service hostname. Keep IAM enforced. Put an authenticated server between browser users and the API. Use a separate service or workspace per trust boundary and check authorization on every read, image and cancellation.

Before production, implement the following adapters behind the storage and execution boundaries and test them in staging.

1. Replace the local store with a Firestore index of workspace, run, request digest, status, lease, progress, expiry and object generations. Keep large reports and original screenshots in a private Cloud Storage bucket, keyed by workspace/run/checksum. Use create-only preconditions, verify digests and commit the manifest last. Scope idempotency and authorization to the workspace. Transactions must handle duplicate delivery, cancellation and expired leases. Check expiry on read. Sweep orphaned objects.
2. Persist a queued record and enqueue an authenticated [Cloud Task](https://docs.cloud.google.com/run/docs/triggering/using-tasks) before returning 202. Use a stable task name per run and reconcile unsent records. A separate private worker accepts only a run ID, claims it atomically, calls the existing agent and responds after persistence. Acknowledge terminal duplicates. Honor cancellation and stop on blocked access. Use a 270s dispatch deadline and 300s worker timeout for the 210s agent budget. Do not rely on CPU after the HTTP response. The queue adds operational complexity but allows scale-to-zero and survives instance replacement.
3. Route standalone synchronous tools separately with their existing bounds. Gate tenant data on server identity. Leave `INVESTIGATION_MODEL`, `WEBSITE_LOCAL_MODEL` and external search unset. Mac loopback Ollama is unavailable here. Authorize a separate private provider before enabling inference. Use [Secret Manager](https://docs.cloud.google.com/run/docs/configuring/secrets) for any required future credentials.
4. Add integration tests for duplicate tasks, two API instances, worker death mid-upload, cancellation races, expired records, cross-tenant denials and object corruption. Validate the IAM ingress Host and [health probes](https://docs.cloud.google.com/run/docs/configuring/healthchecks) before traffic. Use TCP startup probes initially. For HTTP probes set an explicit permitted Host on `/readyz` and `/healthz`. Never relax Host validation for probes.

## Future staging commands

Use a dedicated empty project after budget and security approval. Use a deployer with Artifact Registry writer, Cloud Run deployment permission and act-as on the runtime identities. Have a separate administrator provision infrastructure and IAM. The deployer and runtime identities should have no service account keys. Replace placeholders first. Commands assume Bash, Google Cloud CLI and Docker Buildx.

```bash
set -eu
P='<project-id>'
R='<region>'
B='<globally-unique-private-bucket>'
CALLER='serviceAccount:<trusted-backend-service-account-email>'
REPO=review-images
Q=review-jobs
API=review-api
WORKER=review-worker
IMG="$R-docker.pkg.dev/$P/$REPO/backend:$(git rev-parse HEAD)"
g() { gcloud --project="$P" "$@"; }
g services enable run.googleapis.com artifactregistry.googleapis.com cloudtasks.googleapis.com firestore.googleapis.com storage.googleapis.com secretmanager.googleapis.com iam.googleapis.com logging.googleapis.com monitoring.googleapis.com
g artifacts repositories create "$REPO" --location="$R" --repository-format=docker
g auth configure-docker "$R-docker.pkg.dev"
docker buildx build --platform linux/amd64 -t "$IMG" --push .
for name in review-api review-worker review-dispatch; do
  g iam service-accounts create "$name"
done
A="review-api@$P.iam.gserviceaccount.com"
W="review-worker@$P.iam.gserviceaccount.com"
D="review-dispatch@$P.iam.gserviceaccount.com"
g firestore databases create --database='(default)' --location="$R" --type=firestore-native
g storage buckets create "gs://$B" --location="$R" --uniform-bucket-level-access --public-access-prevention
g tasks queues create "$Q" --location="$R" --max-concurrent-dispatches=1 --max-dispatches-per-second=1 --max-attempts=2
g tasks queues add-iam-policy-binding "$Q" --location="$R" --member="serviceAccount:$A" --role=roles/cloudtasks.enqueuer
g iam service-accounts add-iam-policy-binding "$D" --member="serviceAccount:$A" --role=roles/iam.serviceAccountUser
for sa in "$A" "$W"; do
  g projects add-iam-policy-binding "$P" --member="serviceAccount:$sa" --role=roles/datastore.user
done
g storage buckets add-iam-policy-binding "gs://$B" --member="serviceAccount:$A" --role=roles/storage.objectViewer
g storage buckets add-iam-policy-binding "gs://$B" --member="serviceAccount:$W" --role=roles/storage.objectCreator
g storage buckets add-iam-policy-binding "gs://$B" --member="serviceAccount:$W" --role=roles/storage.objectViewer
```

Use a dedicated database/project because datastore.user permits broad database writes. Grant object removal only to a separate authorized cleanup identity. Keep the Cloud Tasks service agent’s standard role for token generation. Configure [OIDC](https://docs.cloud.google.com/run/docs/authenticating/service-to-service) on each task with `D` as the identity and the worker root URL as audience. The target path must be fixed server-side.

**Only after the adapters exist** use the following proposed environment contract. `REVIEW_ROLE` and `REVIEW_BACKEND` below are future adapter settings. The current image does not implement a cloud worker. Deploy new private services only. Do not target an existing production name.

```bash
: "${ADAPTERS_TESTED:?Stop until the cloud adapters are implemented and tested}"
deploy_private() {
  local name="$1" role="$2" sa="$3" extra="$4" url
  g run deploy "$name" --region="$R" --image="$IMG" --service-account="$sa" \
    --no-allow-unauthenticated --ingress=all --port=8080 --concurrency=1 \
    --cpu=2 --memory=4Gi --min-instances=0 --max-instances=2 --timeout=300s \
    --startup-probe=tcpSocket.port=8080,periodSeconds=5,failureThreshold=12 \
    --set-env-vars="REVIEW_ROLE=$role,REVIEW_BACKEND=firestore,REVIEW_BUCKET=$B,REVIEW_QUEUE=$Q,REVIEW_REGION=$R$extra"
  url=$(g run services describe "$name" --region="$R" --format='value(status.url)')
  g run services update "$name" --region="$R" --update-env-vars="MCP_PUBLIC_HOST=${url#https://}"
}
deploy_private "$WORKER" worker "$W" ""
WORK_URL=$(g run services describe "$WORKER" --region="$R" --format='value(status.url)')
g run services add-iam-policy-binding "$WORKER" --region="$R" --member="serviceAccount:$D" --role=roles/run.invoker
deploy_private "$API" api "$A" ",REVIEW_WORKER_URL=$WORK_URL,REVIEW_DISPATCH_SA=$D"
g run services add-iam-policy-binding "$API" --region="$R" --member="$CALLER" --role=roles/run.invoker
URL=$(g run services describe "$API" --region="$R" --format='value(status.url)')
g run services get-iam-policy "$API" --region="$R"
curl -s -o /dev/null -w '%{http_code}\n' "$URL/readyz"
g auth print-identity-token --impersonate-service-account="${CALLER#serviceAccount:}" --audiences="$URL" | awk '{print "Authorization: Bearer "$0}' | curl -fsS -H @- "$URL/readyz"
g run services logs read "$API" --region="$R" --limit=20
```

IAM-private with routable ingress allows authenticated callers outside a VPC. Require an unauthenticated denial and an authenticated 200. For network-private access use internal ingress and an approved internal caller path. Token testing requires scoped impersonation permission. Restrict logs to run IDs, timing, error classes and counts. Alert on queue age, stalled jobs, errors, memory and budget. Keep request bodies, query terms, evidence and headers out of logs.

Example optional secret binding, retention and [rollback](https://docs.cloud.google.com/run/docs/rollouts-rollbacks-traffic-migration) commands follow. Review the retention policy first. These examples assume a dedicated evidence bucket and 30 days of approved retention. [TTL](https://cloud.google.com/firestore/docs/ttl) and [lifecycle rules](https://cloud.google.com/storage/docs/lifecycle) are asynchronous. Account for soft deletion, backups and legal holds.

```bash
g secrets add-iam-policy-binding '<secret>' --member="serviceAccount:$W" --role=roles/secretmanager.secretAccessor
g run services update "$WORKER" --region="$R" --update-secrets='/secrets/provider/key=<secret>:<version>'
g firestore fields ttls update expiresAt --collection-group=runs --enable-ttl
printf '%s\n' '{"rule":[{"action":{"type":"Delete"},"condition":{"age":30}}]}' > lifecycle.json
g storage buckets update "gs://$B" --lifecycle-file=lifecycle.json
g tasks queues pause "$Q" --location="$R"
g run services update-traffic "$API" --region="$R" --to-revisions='<previous-api-revision>=100'
g run services update-traffic "$WORKER" --region="$R" --to-revisions='<previous-worker-revision>=100'
g tasks queues resume "$Q" --location="$R"
```

Preserve schema compatibility across revisions. [Cloud Run costs](https://cloud.google.com/run/pricing) depend on CPU, memory, requests and region. Storage, database operations, task delivery, registry, egress, logs and secrets can also incur charges. Limits and alerts do not guarantee zero spend. For a **disposable, dedicated** staging project, export approved evidence first, verify the project ID and obtain deletion approval before running `gcloud projects delete '<disposable-staging-project-id>'`. Never use that cleanup command on a shared project.
