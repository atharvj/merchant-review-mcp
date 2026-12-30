#!/bin/sh
# A fresh anonymous volume belongs exclusively to this synthetic check.
set -eu
container=$(docker run -d --network none --cpus 2 --memory 3g --shm-size 512m -v /state -e PORT=8087 "${1:-review-m6:local}")
cleanup() {
    docker stop -t 12 "$container" >/dev/null
    docker rm -v "$container" >/dev/null
}
trap cleanup EXIT
ready() {
    for i in $(seq 1 45); do
        if docker exec "$container" python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8087/readyz',timeout=2)" 2>/dev/null; then return; fi
        sleep 1
    done
    docker logs --tail 25 "$container"
    exit 1
}
ready
docker exec "$container" python -c 'import os,asyncio; from reviews.evaluate import image_case; assert os.getuid()!=0; r,i=asyncio.run(image_case(True)); assert r.summary.category_counts=={"missing-refund":1} and i; print("OCR passed")'
out=$(docker exec "$container" python -m scripts.smoke --port 8087)
printf '%s\n' "$out"
rid=$(printf '%s\n' "$out" | tail -1)
docker restart -t 12 "$container" >/dev/null
ready
docker exec "$container" python -m scripts.smoke --port 8087 --resume "$rid"
