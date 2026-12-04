# Deploy

`docker-compose.yml` is byte-for-byte the compose file deployed to Phala (no comments, since
comments change the compose hash). The image is pinned by digest; CI updates the pin on every
push to main.

## Reproducing the image
The image is one static Go binary, CA certificates and the charter, on `scratch`. The build image
is pinned by digest, modules are pinned by `go.sum`, and every timestamp is set from the commit
time, so anyone can rebuild a commit and get the digest the compose file pins:

```
git checkout <commit>
export SOURCE_DATE_EPOCH=$(git log -1 --format=%ct)
docker buildx build --no-cache --provenance=false --sbom=false -f deploy/Dockerfile \
  --build-arg SERVICE_VERSION=$(git rev-parse HEAD) \
  --output type=oci,dest=image.tar,rewrite-timestamp=true .
mkdir image && tar -xf image.tar -C image && jq -r '.manifests[0].digest' image/index.json
```

CI builds every change twice from scratch and fails if the digests differ, and fails if the
pushed digest differs from the rebuilt one.

## Current deployment
- Phala workspace: coeternal-spirit
- Key provider: on-chain KMS on Base; app contract owned by 0x3C001df9765d2B8e7a99053D11141b4207101c32
- Instance: tdx.small (1 vCPU, 2 GB), 40 GB disk, dstack OS 0.6.5, event log v1
- App contract (DstackApp, Base): 0x3e3b98d2063fe0568e0ad99763e49527023dac72, deployed 2026-12-02 16:01:37 ET, tx 0x14c5157f72853fcfaa40d55f860099d56982f0bb51a72605ada669d28786aead
- Allowlisted device: c4691f9c88f44e05cbc45521678e72b99fcd54fa35d302f13e8f9fa9727f33a6
- Secrets (encrypted to the CVM): MODEL_API_KEY, TRIGGER_TOKEN

Changing anything in the compose file means a new compose hash, which the app contract owner must
approve on-chain before the CVM will get its keys.

The office no longer pushes to GitHub, so it holds no deploy key; the company-log repo mirrors it
instead (see that repo's `.github/workflows/mirror.yml`).
