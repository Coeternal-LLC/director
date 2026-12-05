// Package printify gives the manager print on demand through Printify's REST API: catalog, uploads, products, orders. Products stay unpublished until PRINTIFY_ALLOW_PUBLISH is set.
//
// Settings: PRINTIFY_API_KEY, PRINTIFY_SHOP_ID (required), PRINTIFY_ALLOW_PUBLISH, PRINTIFY_DAILY_PRODUCT_LIMIT.
// Status: skeleton. The tools are declared so the manager and tests can see them; each call
// answers "not built yet" until its step in docs/toolsets/printify.md is done.
package printify

import (
	"fmt"

	"github.com/Coeternal-LLC/director-office/internal/tools"
)

func init() { tools.Register("printify", New) }

type Toolset struct {
	env tools.Env
}

// New builds the toolset from settings; it is off until PRINTIFY_API_KEY and PRINTIFY_SHOP_ID are set.
func New(env tools.Env) (tools.Toolset, string, error) {
	if env("PRINTIFY_API_KEY") == "" || env("PRINTIFY_SHOP_ID") == "" {
		return nil, "PRINTIFY_API_KEY and PRINTIFY_SHOP_ID are not set", nil
	}
	return &Toolset{env: env}, "", nil
}

func (t *Toolset) Name() string   { return "printify" }
func (t *Toolset) System() string { return "Printify" }
func (t *Toolset) Host() string   { return "api.printify.com" }

func (t *Toolset) Notes() string {
	return "Products are created unpublished. Publish only when the task says so and publishing is allowed. Customer names, addresses and emails are private: use them only to resolve that order, and never put them in a report."
}

func (t *Toolset) Specs() []tools.Spec {
	return []tools.Spec{
		{Name: "search_catalog", Operation: "read", Description: "Search Printify's catalog of blank products (blueprints) and the print providers for one.",
			Params:   map[string]any{"query": tools.String("What to look for, like 'unisex t-shirt'")},
			Required: []string{"query"}},
		{Name: "upload_image", Operation: "create", Description: "Upload a design to Printify's media library. Give a design id (from generate_design) or a public image URL.",
			Params:   map[string]any{"design_id": tools.String("Design id"), "url": tools.String("Public image URL, if no design id")},
			Required: []string{}},
		{Name: "create_product", Operation: "create", Description: "Create an unpublished product from a blueprint, print provider and uploaded image, with a title, description and retail price in cents.",
			Params:   map[string]any{"title": tools.String("Product title"), "description": tools.String("Product description"), "blueprint_id": tools.Integer("Blueprint id"), "print_provider_id": tools.Integer("Print provider id"), "image_id": tools.String("Uploaded image id"), "price_cents": tools.Integer("Retail price in cents")},
			Required: []string{"title", "description", "blueprint_id", "print_provider_id", "image_id", "price_cents"}},
		{Name: "publish_product", Operation: "publish", Description: "Publish a product to the store. Refused unless publishing is allowed.",
			Params:   map[string]any{"product_id": tools.String("Product id")},
			Required: []string{"product_id"}},
		{Name: "list_orders", Operation: "read", Description: "Recent orders: id, status, items, costs. Customer details are private.",
			Params:   map[string]any{"status": tools.String("Optional status filter")},
			Required: []string{}},
	}
}

func (t *Toolset) Run(c tools.Call) (tools.Result, error) {
	for _, s := range t.Specs() {
		if s.Name == c.Name {
			return tools.Result{}, fmt.Errorf("printify: %s is not built yet", c.Name)
		}
	}
	return tools.Result{}, fmt.Errorf("no such tool %q", c.Name)
}
