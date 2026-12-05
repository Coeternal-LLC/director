package printify

import (
	"testing"

	"github.com/Coeternal-LLC/director-office/internal/tools"
)

func TestOffUntilConfigured(t *testing.T) {
	if ts, why, err := New(func(string) string { return "" }); ts != nil || why == "" || err != nil {
		t.Fatalf("should be off: %v %q %v", ts, why, err)
	}
	ts, _, err := New(func(string) string { return "set" })
	if err != nil || ts == nil || ts.Name() != "printify" || len(ts.Specs()) == 0 {
		t.Fatalf("should be on: %v %v", ts, err)
	}
	if _, err := ts.Run(tools.Call{Name: "no_such_tool"}); err == nil {
		t.Fatal("unknown tool accepted")
	}
}
