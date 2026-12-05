package office

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"time"

	"github.com/Coeternal-LLC/director-office/internal/entry"
	"github.com/Coeternal-LLC/director-office/internal/increase"
	"github.com/Coeternal-LLC/director-office/internal/jcs"
	"github.com/Coeternal-LLC/director-office/internal/model"
)

// The manager is the hired operator: an outside model (through OpenRouter by default) that does
// the company's work with a small set of tools, under a brief. Every step is in the company log:
// the task (intent), each tool call (intent before it runs, result after), and the outcome
// (result). The Director does not approve each step; it periodically reviews the manager's record
// and decides whether to retain or replace it (Review).
//
// Dry run: the only tools are an Increase sandbox bank account, which holds no real money, and
// transfers are capped per call.

type Manager struct {
	Model              *model.Client
	Bank               *increase.Client
	BriefPath          string
	MaxSteps           int
	TransferLimitCents int64
}

const (
	ManagerTaskAction = "manager task"
	managerToolPrefix = "manager tool: "
)

func (m *Manager) tools() []any {
	str := func(desc string) map[string]any { return map[string]any{"type": "string", "description": desc} }
	fn := func(name, desc string, props map[string]any, required ...string) map[string]any {
		if required == nil {
			required = []string{}
		}
		return map[string]any{"type": "function", "function": map[string]any{"name": name, "description": desc,
			"parameters": map[string]any{"type": "object", "properties": props, "required": required,
				"additionalProperties": false}}}
	}
	return []any{
		fn("list_accounts", "List the company's bank accounts (Increase sandbox).", map[string]any{}),
		fn("get_balance", "Current and available balance of one account, in cents.",
			map[string]any{"account_id": str("Account id, like account_...")}, "account_id"),
		fn("list_transactions", "Recent transactions on one account, newest first; amounts in cents.",
			map[string]any{"account_id": str("Account id"), "limit": map[string]any{"type": "integer",
				"description": "1 to 50, default 20"}}, "account_id"),
		fn("transfer", fmt.Sprintf("Move money between two of the company's own accounts. Amount in cents, at most %d per transfer.",
			m.TransferLimitCents), map[string]any{"from_account_id": str("Source account id"),
			"to_account_id": str("Destination account id"), "amount_cents": map[string]any{"type": "integer"},
			"description": str("What the transfer is for, 1 to 200 characters")},
			"from_account_id", "to_account_id", "amount_cents", "description"),
	}
}

// run executes one tool call. idem is the hash of the tool's intent entry, so a retried transfer
// cannot happen twice.
func (m *Manager) run(name string, args map[string]any, idem string) (any, error) {
	s := func(k string) string { v, _ := args[k].(string); return v }
	switch name {
	case "list_accounts":
		return m.Bank.Accounts()
	case "get_balance":
		return m.Bank.Balance(s("account_id"))
	case "list_transactions":
		n, _ := args["limit"].(float64)
		return m.Bank.Transactions(s("account_id"), int(n))
	case "transfer":
		amt, ok := args["amount_cents"].(float64)
		if !ok || amt != float64(int64(amt)) || amt <= 0 {
			return nil, fmt.Errorf("amount_cents must be a positive whole number")
		}
		if int64(amt) > m.TransferLimitCents {
			return nil, fmt.Errorf("amount_cents %d is over the per-transfer limit of %d", int64(amt), m.TransferLimitCents)
		}
		d := s("description")
		if d == "" || len(d) > 200 {
			return nil, fmt.Errorf("description must be 1 to 200 characters")
		}
		return m.Bank.Transfer(s("from_account_id"), s("to_account_id"), int64(amt), d, idem)
	}
	return nil, fmt.Errorf("no such tool %q", name)
}

func toolOperation(name string) string {
	if name == "transfer" {
		return "transfer"
	}
	return "read"
}

func (o *Office) append(fields map[string]any) (entry.Entry, error) {
	o.mu.Lock()
	defer o.mu.Unlock()
	return o.appendEntry(fields)
}

// ManagerTask gives the manager a task and runs its tool loop to the end. It returns the task's
// intent and result entries.
func (o *Office) ManagerTask(caller, task string, context map[string]any) (intent, result entry.Entry, err error) {
	m := o.Manager
	if m == nil {
		return nil, nil, fmt.Errorf("manager is not configured")
	}
	if seq := o.Dismissal(); seq >= 0 {
		return nil, nil, ErrDismissed{seq}
	}
	text, err := os.ReadFile(m.BriefPath)
	if err != nil {
		return nil, nil, fmt.Errorf("reading the manager's brief: %w", err)
	}
	sum := sha256.Sum256(text)
	input := map[string]any{"brief": map[string]any{"path": filepath.Base(m.BriefPath), "sha256": hex.EncodeToString(sum[:]),
		"text": string(text)}, "task": task, "context": context, "caller": caller,
		"tools": m.tools(), "transfer_limit_cents": m.TransferLimitCents}
	plain, err := jcs.Plain(input)
	if err != nil {
		return nil, nil, err
	}
	ref, _ := jcs.Hash(plain)
	d := m.Model.Describe()
	intent, err = o.append(map[string]any{"kind": "intent", "operation": "run", "action": ManagerTaskAction,
		"role": "manager", "system": d["model"], "via": hostOf(entry.Str(d["base_url"])), "outcome": "pending",
		"input": plain, "reference": ref})
	if err != nil {
		return nil, nil, err
	}
	taskSeq, _ := entry.Int(intent["seq"])
	req, _ := jcs.Marshal(map[string]any{"task": task, "context": context})
	messages := []map[string]any{{"role": "system", "content": string(text)}, {"role": "user", "content": string(req)}}

	finish := func(outcome string, output any, call model.Call) (entry.Entry, error) {
		var mc any
		if call != nil {
			mc = call
		}
		return o.append(map[string]any{"kind": "result", "operation": "run", "action": ManagerTaskAction,
			"role": "manager", "system": d["model"], "via": hostOf(entry.Str(d["base_url"])), "outcome": outcome,
			"refers_to": map[string]any{"seq": taskSeq, "relation": "completes"}, "output": output, "model_call": mc})
	}
	var tools []string
	for step := 0; step < m.MaxSteps; step++ {
		call, cerr := m.Model.CompleteWith(messages, map[string]any{"tools": m.tools(), "tool_choice": "auto"})
		if cerr != nil {
			if ce, ok := cerr.(*model.CallError); ok {
				call = ce.Call
			}
			result, err = finish("failure", map[string]any{"error": cerr.Error(), "tool_calls": tools}, call)
			return intent, result, err
		}
		msg := firstMessage(call["response"])
		calls, _ := msg["tool_calls"].([]any)
		if len(calls) == 0 {
			result, err = finish("success", map[string]any{"answer": entry.Str(msg["content"]), "tool_calls": tools}, call)
			return intent, result, err
		}
		messages = append(messages, assistantTurn(msg))
		for i, tc := range calls {
			tcm, _ := tc.(map[string]any)
			fn, _ := tcm["function"].(map[string]any)
			name := entry.Str(fn["name"])
			var args map[string]any
			argErr := json.Unmarshal([]byte(entry.Str(fn["arguments"])), &args)
			in := map[string]any{"task_seq": taskSeq, "tool": name, "arguments_text": entry.Str(fn["arguments"]),
				"tool_call_id": tcm["id"]}
			var mc any
			if i == 0 {
				mc = call // the model call that asked for these tool calls
			}
			tref, _ := jcs.Hash(in)
			ti, err := o.append(map[string]any{"kind": "intent", "operation": toolOperation(name),
				"action": managerToolPrefix + name, "role": "manager", "system": "Increase sandbox",
				"via": m.Bank.Host(), "outcome": "pending", "input": in, "reference": tref, "model_call": mc})
			if err != nil {
				return intent, nil, err
			}
			var out any
			var runErr error
			if argErr != nil {
				runErr = fmt.Errorf("arguments are not a JSON object: %v", argErr)
			} else {
				out, runErr = m.run(name, args, entry.Str(ti["entry_sha256"]))
			}
			outcome, output := "success", any(map[string]any{"result": out})
			if runErr != nil {
				outcome, output = "failure", map[string]any{"error": runErr.Error()}
			}
			tseq, _ := entry.Int(ti["seq"])
			var amount any
			if name == "transfer" && runErr == nil {
				amount = fmt.Sprintf("%.2f USD (sandbox)", args["amount_cents"].(float64)/100)
			}
			tr, err := o.append(map[string]any{"kind": "result", "operation": toolOperation(name),
				"action": managerToolPrefix + name, "role": "manager", "system": "Increase sandbox",
				"via": m.Bank.Host(), "outcome": outcome, "refers_to": map[string]any{"seq": tseq, "relation": "completes"},
				"output": output, "amount": amount})
			if err != nil {
				return intent, nil, err
			}
			tools = append(tools, fmt.Sprintf("%s (seq %v, %s)", name, tr["seq"], outcome))
			content, _ := json.Marshal(output)
			messages = append(messages, map[string]any{"role": "tool", "tool_call_id": tcm["id"], "content": string(content)})
		}
	}
	result, err = finish("failure", map[string]any{"error": fmt.Sprintf("stopped after %d steps", m.MaxSteps),
		"tool_calls": tools}, nil)
	return intent, result, err
}

func firstMessage(resp any) map[string]any {
	r, _ := resp.(map[string]any)
	choices, _ := r["choices"].([]any)
	if len(choices) == 0 {
		return map[string]any{}
	}
	c, _ := choices[0].(map[string]any)
	m, _ := c["message"].(map[string]any)
	if m == nil {
		return map[string]any{}
	}
	return m
}

// assistantTurn is the assistant message to send back: content and tool calls only.
func assistantTurn(msg map[string]any) map[string]any {
	out := map[string]any{"role": "assistant", "content": msg["content"], "tool_calls": msg["tool_calls"]}
	if out["content"] == nil {
		out["content"] = ""
	}
	return out
}

// ReviewQuestion is what the Director is asked at each board review. How to answer is the
// decision form's business, so the question only points at it.
const ReviewQuestion = "Board review. Below is everything the manager has done since your last review, from the company log. " +
	"Under the charter, decide whether to retain or replace the manager. File your decision by calling exactly one " +
	"of the tools offered, citing the log sequence numbers it rests on."

const ReviewForm = "board review"

// reviewForm offers retain, replace or defer. Cited sequence numbers must be manager entries in
// the reviewed range.
func reviewForm(cited map[int]bool) *DecisionForm {
	seqs := map[string]any{"type": "array", "items": map[string]any{"type": "integer"},
		"description": "Log sequence numbers of the manager entries this decision rests on"}
	reasons := map[string]any{"type": "string", "description": "Why, in plain language, at most 2000 characters"}
	check := func(args map[string]any) []string {
		p := checkText(args, "reasons", 2000)
		return append(p, checkSeqs(args, "cited_seqs", cited)...)
	}
	return &DecisionForm{Name: ReviewForm, Acts: []Act{
		{Name: "retain_manager", Description: "Keep the current manager. It goes on doing the company's work until the next review.",
			Params: map[string]any{"reasons": reasons, "cited_seqs": seqs}, Required: []string{"reasons", "cited_seqs"}, Check: check},
		{Name: "replace_manager", Description: "Dismiss the current manager. The office stops giving it tasks at once; " +
			"it does no more work for the company until a different manager is appointed.",
			Params: map[string]any{"reasons": reasons, "cited_seqs": seqs}, Required: []string{"reasons", "cited_seqs"}, Check: check},
		{Name: "defer_review", Description: "Decide later. The manager keeps working, and this review stays open: " +
			"the next review covers this period again. Say what you would need to decide.",
			Params: map[string]any{"needs": map[string]any{"type": "string",
				"description": "What would let you decide, at most 2000 characters"}, "reasons": reasons},
			Required: []string{"needs", "reasons"}, Check: func(args map[string]any) []string {
				return append(checkText(args, "needs", 2000), checkText(args, "reasons", 2000)...)
			}},
	}}
}

// Review asks the Director to retain or replace the manager, given the manager's log entries since
// the last decided review. A review decided by retain or replace closes its range; a deferred or
// invalid one does not, so the next review covers the same entries again.
func (o *Office) Review(caller string) (intent, result entry.Entry, skipped string, err error) {
	if o.Manager == nil {
		return nil, nil, "", fmt.Errorf("manager is not configured")
	}
	all := o.Store.All()
	from := 0
	for i := len(all) - 1; i >= 0; i-- {
		rv, act := reviewAt(all, i)
		if rv != nil && (act == "retain_manager" || act == "replace_manager") {
			if to, ok := entry.Int(rv["to_seq"]); ok {
				from = to + 1
			}
			break
		}
	}
	var activity []any
	cited := map[int]bool{}
	to := -1
	for _, e := range all[from:] {
		if e["role"] != "manager" {
			continue
		}
		seq, _ := entry.Int(e["seq"])
		to = seq
		cited[seq] = true
		item := map[string]any{"seq": seq, "kind": e["kind"], "action": e["action"], "outcome": e["outcome"],
			"time": e["time"], "amount": e["amount"]}
		if in, ok := e["input"].(map[string]any); ok {
			trimmed := map[string]any{}
			for k, v := range in {
				if k != "brief" && k != "tools" {
					trimmed[k] = v
				}
			}
			item["input"] = trimmed
		}
		if e["output"] != nil {
			item["output"] = e["output"]
		}
		activity = append(activity, item)
	}
	if len(activity) == 0 {
		return nil, nil, "no manager activity since the last review", nil
	}
	intent, result, err = o.DecideForm(caller, map[string]any{"question": ReviewQuestion, "context": map[string]any{
		"review_of": map[string]any{"from_seq": from, "to_seq": to}, "manager_activity": activity,
		"manager":     map[string]any{"model": o.Manager.Model.Describe()["model"]},
		"reviewed_at": time.Now().UTC().Format(time.RFC3339)}}, reviewForm(cited))
	return intent, result, "", err
}

// reviewAt: if entry i is a board review result, its review_of and valid act ("" if none).
func reviewAt(all []entry.Entry, i int) (map[string]any, string) {
	e := all[i]
	if e["kind"] != "result" || e["role"] != "director" {
		return nil, ""
	}
	d := DecisionOf(e)
	if d == nil || d["form"] != ReviewForm {
		return nil, ""
	}
	r, _ := e["refers_to"].(map[string]any)
	t, ok := entry.Int(r["seq"])
	if !ok || t >= len(all) {
		return nil, ""
	}
	in, _ := all[t]["input"].(map[string]any)
	req, _ := in["request"].(map[string]any)
	ctx, _ := req["context"].(map[string]any)
	rv, _ := ctx["review_of"].(map[string]any)
	return rv, ValidAct(e)
}

// Dismissal says whether the configured manager has been dismissed: the latest review that
// retained or replaced a manager of this model replaced it. Appointing a different manager model
// (a config change, so a deploy) ends the dismissal. It returns the review result's seq, or -1.
func (o *Office) Dismissal() int {
	if o.Manager == nil {
		return -1
	}
	current := entry.Str(o.Manager.Model.Describe()["model"])
	all := o.Store.All()
	for i := len(all) - 1; i >= 0; i-- {
		_, act := reviewAt(all, i)
		if act != "retain_manager" && act != "replace_manager" {
			continue
		}
		r, _ := all[i]["refers_to"].(map[string]any)
		t, _ := entry.Int(r["seq"])
		in, _ := all[t]["input"].(map[string]any)
		req, _ := in["request"].(map[string]any)
		ctx, _ := req["context"].(map[string]any)
		mgr, _ := ctx["manager"].(map[string]any)
		if entry.Str(mgr["model"]) != current {
			continue
		}
		if act == "replace_manager" {
			seq, _ := entry.Int(all[i]["seq"])
			return seq
		}
		return -1
	}
	return -1
}

// ErrDismissed: the manager was replaced at a board review and has not been succeeded.
type ErrDismissed struct{ Seq int }

func (e ErrDismissed) Error() string {
	return fmt.Sprintf("the manager was dismissed by the board review at seq %d; it takes no tasks until a different manager is appointed", e.Seq)
}
