# Deploy

`docker-compose.yml` is byte-for-byte the compose file deployed to Phala (no comments, since
comments change the compose hash). The image is pinned by digest.

Current deployment
- Phala workspace: coeternal-spirit
- Key provider: on-chain KMS on Base; app contract owned by 0x3C001df9765d2B8e7a99053D11141b4207101c32
- Instance: tdx.small (1 vCPU, 2 GB), 40 GB disk, dstack OS 0.6.5, event log v1
- Image: built from commit 43d358c
- App contract (DstackApp, Base): 0x3e3b98d2063fe0568e0ad99763e49527023dac72, deployed 2026-12-02 16:01:37 ET, tx 0x14c5157f72853fcfaa40d55f860099d56982f0bb51a72605ada669d28786aead
- Allowlisted compose hash: 0x4079b5882f5069c067b964977a714be524fa8bcc502fa6e80fea530c43dbea0d
- Allowlisted device: c4691f9c88f44e05cbc45521678e72b99fcd54fa35d302f13e8f9fa9727f33a6
- Secrets (encrypted to the CVM): MODEL_API_KEY, TRIGGER_TOKEN

Changing anything in the compose file means a new compose hash, which the app contract owner must
approve on-chain before the CVM will get its keys.
