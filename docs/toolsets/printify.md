# Toolset: printify

Print on demand through Printify's REST API, selling through its Pop Up Store first.

## Before building
- Word opens the Printify account in Spirit's name and makes an API token with the narrowest scopes that cover these tools
- Funding: Printify balance topped up by Word; the toolset never handles card details

## Steps
- Client
  - `api.printify.com` only, refused in code otherwise; token from `PRINTIFY_API_KEY`, shop from `PRINTIFY_SHOP_ID`
  - pick only the fields the manager needs from each response, as the bank client does
- `search_catalog`: blueprints and print providers, cached for the day
- `upload_image`: by public URL; by design id once feature/design is merged (until then, design ids are refused with a clear error)
- `create_product`: unpublished; price floor above cost; daily cap in code (`PRINTIFY_DAILY_PRODUCT_LIMIT`, default 5); idempotency key in the product's external id
- `publish_product`: refused unless `PRINTIFY_ALLOW_PUBLISH=yes`
- `list_orders`: ids, status, items, costs; names, addresses and emails wrapped in `tools.Private`
- Tests with a fake Printify

## Open questions
- Pop Up Store or own storefront first
- Whether the Director must approve each publication, or a daily cap is enough
- Sales tax on Pop Up Store orders
