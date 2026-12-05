package office

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"

	"github.com/Coeternal-LLC/director-office/internal/entry"
	"github.com/Coeternal-LLC/director-office/internal/increase"
	"github.com/Coeternal-LLC/director-office/internal/model"
)

// fakeBank is an Increase sandbox with two accounts.
type fakeBank struct {
	mu        sync.Mutex
	balances  map[string]int64
	transfers []map[string]any
	idem      map[string]bool
}

func (b *fakeBank) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	b.mu.Lock()
	defer b.mu.Unlock()
	if r.Header.Get("Authorization") != "Bearer sandbox-key" {
		http.Error(w, `{"title":"unauthorized"}`, 401)
		return
	}
	switch {
	case r.Method == "GET" && r.URL.Path == "/accounts":
		json.NewEncoder(w).Encode(map[string]any{"data": []any{
			map[string]any{"id": "account_ops", "name": "Operating", "status": "open", "secret_field": "x"},
			map[string]any{"id": "account_res", "name": "Reserve", "status": "open"}}, "next_cursor": nil})
	case r.Method == "GET" && strings.HasSuffix(r.URL.Path, "/balance"):
		id := strings.Split(r.URL.Path, "/")[2]
		json.NewEncoder(w).Encode(map[string]any{"account_id": id, "current_balance": b.balances[id], "available_balance": b.balances[id]})
	case r.Method == "POST" && r.URL.Path == "/account_transfers":
		var req map[string]any
		json.NewDecoder(r.Body).Decode(&req)
		key := r.Header.Get("Idempotency-Key")
		if !b.idem[key] {
			b.idem[key] = true
			amt := int64(req["amount"].(float64))
			b.balances[req["account_id"].(string)] -= amt
			b.balances[req["destination_account_id"].(string)] += amt
			b.transfers = append(b.transfers, req)
		}
		json.NewEncoder(w).Encode(map[string]any{"id": "account_transfer_1", "status": "complete", "amount": req["amount"],
			"account_id": req["account_id"], "destination_account_id": req["destination_account_id"]})
	default:
		http.NotFound(w, r)
	}
}

// scriptedModel answers each chat call with the next scripted message.
func scriptedModel(t *testing.T, script []map[string]any) (*model.Client, *[]map[string]any) {
	var mu sync.Mutex
	var seen []map[string]any
	i := 0
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		defer mu.Unlock()
		var body map[string]any
		json.NewDecoder(r.Body).Decode(&body)
		seen = append(seen, body)
		msg := script[i]
		i++
		json.NewEncoder(w).Encode(map[string]any{"id": "gen-" + string(rune('a'+i)),
			"choices": []any{map[string]any{"message": msg}}})
	}))
	t.Cleanup(srv.Close)
	return model.NewEndpoint(model.Endpoint{BaseURL: srv.URL, APIKey: "k", Model: "test/manager",
		Params: map[string]any{"temperature": 0.2}}, nil), &seen
}

func toolCall(id, name, args string) map[string]any {
	return map[string]any{"id": id, "type": "function", "function": map[string]any{"name": name, "arguments": args}}
}

func newManagerOffice(t *testing.T, script []map[string]any) (*Office, *fakeBank, *[]map[string]any) {
	o, _ := newOffice(t, signer(t))
	bank := &fakeBank{balances: map[string]int64{"account_ops": 50000, "account_res": 0}, idem: map[string]bool{}}
	bs := httptest.NewServer(bank)
	t.Cleanup(bs.Close)
	bc, err := increase.New(bs.URL, "sandbox-key", nil)
	if err != nil {
		t.Fatal(err)
	}
	brief := filepath.Join(t.TempDir(), "MANAGER_BRIEF.md")
	os.WriteFile(brief, []byte("Do the task."), 0o644)
	mc, seen := scriptedModel(t, script)
	o.Manager = &Manager{Model: mc, Bank: bc, BriefPath: brief, MaxSteps: 5, TransferLimitCents: 10000}
	return o, bank, seen
}

func TestManagerTaskAndReview(t *testing.T) {
	o, bank, seen := newManagerOffice(t, []map[string]any{
		{"role": "assistant", "content": nil, "tool_calls": []any{
			toolCall("c1", "list_accounts", `{}`),
			toolCall("c2", "get_balance", `{"account_id":"account_ops"}`)}},
		{"role": "assistant", "content": nil, "tool_calls": []any{
			toolCall("c3", "transfer", `{"from_account_id":"account_ops","to_account_id":"account_res","amount_cents":20000,"description":"too much"}`)}},
		{"role": "assistant", "content": nil, "tool_calls": []any{
			toolCall("c4", "transfer", `{"from_account_id":"account_ops","to_account_id":"account_res","amount_cents":5000,"description":"reserve"}`)}},
		{"role": "assistant", "content": "Moved $50.00 to Reserve."},
	})
	intent, result, err := o.ManagerTask("rachel", "Move $50 to the reserve account.", map[string]any{})
	if err != nil {
		t.Fatal(err)
	}
	if result["outcome"] != "success" || result["output"].(map[string]any)["answer"] != "Moved $50.00 to Reserve." {
		t.Fatalf("result %v", result["output"])
	}
	// Over the cap: refused, logged as a failure, never sent to the bank.
	if len(bank.transfers) != 1 || bank.balances["account_res"] != 5000 {
		t.Fatalf("bank transfers %v balances %v", bank.transfers, bank.balances)
	}
	all := o.Store.All()
	var actions []string
	for _, e := range all {
		actions = append(actions, entry.Str(e["kind"])+" "+entry.Str(e["action"])+" "+entry.Str(e["outcome"]))
	}
	want := []string{"intent manager task pending",
		"intent manager tool: list_accounts pending", "result manager tool: list_accounts success",
		"intent manager tool: get_balance pending", "result manager tool: get_balance success",
		"intent manager tool: transfer pending", "result manager tool: transfer failure",
		"intent manager tool: transfer pending", "result manager tool: transfer success",
		"result manager task success"}
	if strings.Join(actions, "\n") != strings.Join(want, "\n") {
		t.Fatalf("entries:\n%s", strings.Join(actions, "\n"))
	}
	// Only the bank fields the client picks reach the log.
	if strings.Contains(entry.Str(all[2]["output"].(map[string]any)["result"].([]any)[0].(map[string]any)["secret_field"]), "x") {
		t.Error("unpicked bank field logged")
	}
	if intent["input"].(map[string]any)["caller"] != "rachel" || all[1]["model_call"] == nil || all[3]["model_call"] != nil {
		t.Error("intent caller or model_call placement wrong")
	}
	if all[8]["amount"] != "50.00 USD (sandbox)" {
		t.Errorf("transfer amount %v", all[8]["amount"])
	}
	// The model was sent the tools and saw the tool results.
	if len(*seen) != 4 || (*seen)[0]["tools"] == nil || len((*seen)[3]["messages"].([]any)) != 9 {
		t.Errorf("model calls %d", len(*seen))
	}
	if p := entry.VerifyChain(all, false); len(p) > 0 {
		t.Fatal(p)
	}

	// Board review: the Director sees the manager's entries and files an act.
	dir := o.Model.(*fakeModel)
	dir.acts = []map[string]any{{"content": "", "reasoning_content": "fine work", "tool_calls": []any{
		toolCall("d1", "retain_manager", `{"reasons":"Stayed under the cap after one refusal.","cited_seqs":[6,8]}`)}}}
	_, r, why, err := o.Review("claude")
	if err != nil || why != "" {
		t.Fatal(err, why)
	}
	ri := o.Store.All()[int(r["refers_to"].(map[string]any)["seq"].(float64))]
	in := ri["input"].(map[string]any)
	ctx := in["request"].(map[string]any)["context"].(map[string]any)
	if rv := ctx["review_of"].(map[string]any); rv["from_seq"] != float64(0) || rv["to_seq"] != float64(9) {
		t.Errorf("review_of %v", rv)
	}
	if len(ctx["manager_activity"].([]any)) != 10 {
		t.Errorf("activity %d", len(ctx["manager_activity"].([]any)))
	}
	if ctx["manager"].(map[string]any)["model"] != "test/manager" {
		t.Errorf("reviewed manager %v", ctx["manager"])
	}
	// The form is in the intent (so in its hash) and was sent to the model with tool_choice required.
	form := in["decision_form"].(map[string]any)
	if form["name"] != ReviewForm || len(form["tools"].([]any)) != 3 || form["tool_choice"] != "required" {
		t.Errorf("decision_form %v", form)
	}
	if len(dir.extras) != 1 || dir.extras[0]["tool_choice"] != "required" {
		t.Errorf("model extras %v", dir.extras)
	}
	if d := DecisionOf(r); d["status"] != "valid" || d["act"] != "retain_manager" || d["format"] != DecisionFormat {
		t.Errorf("decision %v", d)
	}
	if o.Dismissal() != -1 {
		t.Error("retained manager reads as dismissed")
	}
	if _, _, why, _ := o.Review("claude"); why == "" {
		t.Error("second review with no new activity should skip")
	}
	if p := entry.VerifyChain(o.Store.All(), false); len(p) > 0 {
		t.Fatal(p)
	}
}

// newReviewedOffice has one finished manager task (seqs 0 and 1) ready for review.
func newReviewedOffice(t *testing.T) (*Office, *fakeModel) {
	o, _, _ := newManagerOffice(t, []map[string]any{{"role": "assistant", "content": "Nothing to do."},
		{"role": "assistant", "content": "Still nothing."}, {"role": "assistant", "content": "Again."}})
	if _, _, err := o.ManagerTask("rachel", "Check in.", map[string]any{}); err != nil {
		t.Fatal(err)
	}
	return o, o.Model.(*fakeModel)
}

func act(name, args string) map[string]any {
	return map[string]any{"content": "", "tool_calls": []any{toolCall("d", name, args)}}
}

func TestReplaceDismissesUntilANewManager(t *testing.T) {
	o, dir := newReviewedOffice(t)
	dir.acts = []map[string]any{act("replace_manager", `{"reasons":"Did nothing useful.","cited_seqs":[1]}`)}
	_, r, _, err := o.Review("claude")
	if err != nil || ValidAct(r) != "replace_manager" {
		t.Fatal(err, DecisionOf(r))
	}
	seq, _ := entry.Int(r["seq"])
	if o.Dismissal() != seq {
		t.Fatalf("dismissal %d, want %d", o.Dismissal(), seq)
	}
	before := o.Store.Len()
	_, _, err = o.ManagerTask("rachel", "Keep going.", map[string]any{})
	if d, ok := err.(ErrDismissed); !ok || d.Seq != seq {
		t.Fatalf("dismissed manager took a task: %v", err)
	}
	if o.Store.Len() != before {
		t.Error("a refused task was logged")
	}
	// Appointing a different manager model ends the dismissal.
	m := o.Manager.Model
	o.Manager.Model = model.NewEndpoint(model.Endpoint{BaseURL: "http://127.0.0.1:1", Model: "test/other"}, nil)
	if o.Dismissal() != -1 {
		t.Error("new manager still dismissed")
	}
	o.Manager.Model = m
	if o.Dismissal() != seq {
		t.Error("old manager reinstated by appointing another")
	}
}

func TestDeferredAndInvalidReviewsChangeNothing(t *testing.T) {
	o, dir := newReviewedOffice(t)
	dir.acts = []map[string]any{
		act("defer_review", `{"needs":"The bank statement.","reasons":"Can't tell yet."}`),
		act("retain_manager", `{"reasons":"ok","cited_seqs":[0,99]}`),                // cites outside the range
		act("approve_transfer", `{"amount":1}`),                                      // not an act of this form
		act("replace_manager", `{"reasons":"","cited_seqs":[1]}`),                    // empty reasons
		{"content": "DECISION: replace", "reasoning_content": "should use the tool"}, // no act filed
	}
	want := []string{"valid defer_review", "invalid retain_manager", "invalid approve_transfer",
		"invalid replace_manager", "missing "}
	for i, w := range want {
		_, r, why, err := o.Review("claude")
		if err != nil || why != "" {
			t.Fatal(i, err, why)
		}
		d := DecisionOf(r)
		if got := entry.Str(d["status"]) + " " + entry.Str(d["act"]); got != w {
			t.Errorf("review %d: %s, problems %v", i, got, d["problems"])
		}
		// None of them closes the range: each review covers seqs 0 and 1 again.
		ri := o.Store.All()[int(r["refers_to"].(map[string]any)["seq"].(float64))]
		rv := ri["input"].(map[string]any)["request"].(map[string]any)["context"].(map[string]any)["review_of"].(map[string]any)
		if rv["from_seq"] != float64(0) {
			t.Errorf("review %d starts at %v", i, rv["from_seq"])
		}
	}
	if o.Dismissal() != -1 {
		t.Error("an invalid replace dismissed the manager")
	}
	if _, _, err := o.ManagerTask("rachel", "Still here?", map[string]any{}); err != nil {
		t.Fatal(err)
	}
}

func TestFormReadsOnlyOneAct(t *testing.T) {
	f := reviewForm(map[int]bool{3: true})
	resp := map[string]any{"choices": []any{map[string]any{"message": map[string]any{"tool_calls": []any{
		toolCall("a", "retain_manager", `{"reasons":"x","cited_seqs":[3]}`),
		toolCall("b", "replace_manager", `{"reasons":"y","cited_seqs":[3]}`)}}}}}
	if d := f.Read(resp); d["status"] != "invalid" || d["act"] != "retain_manager" {
		t.Errorf("two acts: %v", d)
	}
	resp = map[string]any{"choices": []any{map[string]any{"message": map[string]any{"tool_calls": []any{
		toolCall("a", "retain_manager", `{"reasons":"x","cited_seqs":[3],"bonus":true}`)}}}}}
	if d := f.Read(resp); d["status"] != "invalid" {
		t.Errorf("unknown argument accepted: %v", d)
	}
}

func TestIncreaseSandboxOnly(t *testing.T) {
	if _, err := increase.New("https://api.increase.com", "k", nil); err == nil {
		t.Fatal("production Increase accepted")
	}
}
