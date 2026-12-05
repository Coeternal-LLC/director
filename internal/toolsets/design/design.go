// Package design gives the manager an image model for original T-shirt designs. Designs are stored by the office and referenced by id, so other toolsets (printify) can use them without passing image bytes through the model.
//
// Settings: DESIGN_API_KEY (required), DESIGN_MODEL, DESIGN_DAILY_LIMIT.
// Status: skeleton. The tools are declared so the manager and tests can see them; each call
// answers "not built yet" until its step in docs/toolsets/design.md is done.
package design

import (
	"fmt"

	"github.com/Coeternal-LLC/director-office/internal/tools"
)

func init() { tools.Register("design", New) }

type Toolset struct {
	env tools.Env
}

// New builds the toolset from settings; it is off until DESIGN_API_KEY is set.
func New(env tools.Env) (tools.Toolset, string, error) {
	if env("DESIGN_API_KEY") == "" {
		return nil, "DESIGN_API_KEY is not set", nil
	}
	return &Toolset{env: env}, "", nil
}

func (t *Toolset) Name() string   { return "design" }
func (t *Toolset) System() string { return "OpenRouter image model" }
func (t *Toolset) Host() string   { return "openrouter.ai" }

func (t *Toolset) Notes() string {
	return "Designs must be original. No logos, brand names, trademarks, existing characters, real people, or anyone else's art or lettering. Describe the design you want in plain words; you get back a design id to use with other tools."
}

func (t *Toolset) Specs() []tools.Spec {
	return []tools.Spec{
		{Name: "generate_design", Operation: "generate", Description: "Make one original design from a description. Returns a design id and its sha256.",
			Params:   map[string]any{"prompt": tools.String("What the design shows, in plain words"), "notes": tools.String("Optional: why this design, for the log")},
			Required: []string{"prompt"}},
		{Name: "list_designs", Operation: "read", Description: "Designs made so far, newest first: id, prompt, created time.",
			Params:   map[string]any{},
			Required: []string{}},
		{Name: "get_design", Operation: "read", Description: "One design's details and a link to view it.",
			Params:   map[string]any{"design_id": tools.String("Design id")},
			Required: []string{"design_id"}},
	}
}

func (t *Toolset) Run(c tools.Call) (tools.Result, error) {
	for _, s := range t.Specs() {
		if s.Name == c.Name {
			return tools.Result{}, fmt.Errorf("design: %s is not built yet", c.Name)
		}
	}
	return tools.Result{}, fmt.Errorf("no such tool %q", c.Name)
}
