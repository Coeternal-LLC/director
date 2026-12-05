# Company records: private record and public log

Two layers, decided Dec 2026: a complete private record of every model input and output, encrypted and available to the state on request, and the public log derived from it, with nothing that identifies a customer.

## Where things stand on base
- Toolsets wrap customer details in `tools.Private`
- The log gets `{"withheld": "private"}` in their place; the model still sees them
- Logged model calls carry `request_body_public`, with `request_sha256` committing to the real body
- Nothing keeps the withheld values yet: they exist only in the model call and the moment the tool ran

## Steps
- Private record store
  - one file per entry seq, holding the full entry and its private values, on the CVM volume
  - encrypted at rest with a key derived in the TEE (`coeternal/company/private-record/v1`)
  - retained at least 2 years
- Commitments in the public log
  - each withheld value becomes `{"withheld": "private", "commitment": "<hmac>"}`
  - HMAC with a TEE derived key rather than a plain hash, so an address or email cannot be guessed and checked against the public log
  - each public entry that withheld anything carries `private_record_sha256`, the hash of its private record
- Close the leaks base leaves open
  - the manager's own tool arguments (`arguments_text`) and final answer can repeat a private value; replace any value seen in this task's private outputs before logging
  - board reviews keep reading the public log only
- Access
  - export: the private record for a range, encrypted to a set of recipient keys (the kill switch key holders, a receiver, the state on request)
  - an authenticated route, refused unless the request is itself logged
- Verification
  - `cmd/verify` checks commitments and record hashes when given a decrypted private record
  - the mirror and the public checks stay as they are
- Breach duties: Delaware's data breach law applies once customer data is kept; write down who is notified and how

## Open questions
- Recipient keys: who can open the record, and how keys are rotated when holders change
- Off box backup of the encrypted record, so a lost CVM volume does not lose it
- Whether the Director's own inputs and outputs need anything withheld (today they hold nothing private)
