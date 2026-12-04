// Command director-office is the always-on service that houses Coeternal's Director: it receives
// requests, calls the Director model, and writes the company log.
//
//	POST /decide         bearer token of a named caller; {"question": "...", "context": {...}}
//	GET  /health         liveness and entry count
//	GET  /identity       TEE app identity and the company log signing keys
//	GET  /entries        the log as JSONL; ?from=<seq>&limit=<n>
//	GET  /entries/latest the newest entry
//
// The office never pushes anywhere. The public company-log repo is a mirror that pulls from
// /entries and checks every entry before committing it.
package main

import (
	"crypto/sha256"
	"crypto/subtle"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"log"
	"net/http"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/Coeternal-LLC/director-office/internal/config"
	"github.com/Coeternal-LLC/director-office/internal/dstack"
	"github.com/Coeternal-LLC/director-office/internal/jcs"
	"github.com/Coeternal-LLC/director-office/internal/model"
	"github.com/Coeternal-LLC/director-office/internal/office"
	"github.com/Coeternal-LLC/director-office/internal/signing"
	"github.com/Coeternal-LLC/director-office/internal/store"
)

// Key derivation domain for the Ed25519 entry signing key. Changing it changes the key.
const entrySigningDomain = "coeternal/company/entry-signing/v1"

type server struct {
	cfg        config.Config
	office     *office.Office
	model      *model.Client
	app        map[string]any
	keys       []signing.Key
	startupErr string // set when the office cannot sign inside a TEE; /decide is refused
	attestErr  string
}

func appInfo(dc *dstack.Client) map[string]any {
	if !dc.Available() {
		return map[string]any{"in_tee": false}
	}
	info, err := dc.Info()
	if err != nil {
		return map[string]any{"in_tee": true, "error": err.Error()}
	}
	out := map[string]any{"in_tee": true}
	for _, k := range []string{"app_id", "instance_id", "app_name", "compose_hash", "device_id", "key_provider_info", "os_image_hash"} {
		if v, ok := info[k]; ok {
			out[k] = v
		}
	}
	return out
}

// evidence is what the startup attestation records: the signing keys, the app identity, and a
// TEE attestation whose report data is sha256 of the canonical signing key list, binding the
// keys to this measured workload.
func evidence(dc *dstack.Client, keys []signing.Key, app map[string]any) map[string]any {
	out := map[string]any{"signing_keys": keys, "app": app, "quote": nil, "quote_report_data": nil}
	if !dc.Available() || len(keys) == 0 {
		return out
	}
	canon, err := jcs.Marshal(keys)
	if err != nil {
		out["quote_error"] = err.Error()
		return out
	}
	rd := sha256.Sum256(canon)
	out["quote_report_data"] = hex.EncodeToString(rd[:])
	q, err := dc.Attest(rd[:])
	if err != nil {
		out["quote_error"] = err.Error()
		return out
	}
	out["quote"], out["quote_format"] = q, "dstack.attest.v1"
	return out
}

func newServer(cfg config.Config) (*server, error) {
	st, err := store.Open(cfg.DataDir)
	if err != nil {
		return nil, fmt.Errorf("opening company log: %w", err)
	}
	dc := dstack.New(cfg.DstackSocket)
	s := &server{cfg: cfg, model: model.New(cfg, nil), app: appInfo(dc)}
	var signer *signing.Signer
	if dc.Available() {
		signer, err = func() (*signing.Signer, error) {
			seed, err := dc.GetKey(entrySigningDomain, "ed25519")
			if err != nil {
				return nil, err
			}
			slh, err := signing.LoadOrCreateSLHKey(filepath.Join(cfg.DataDir, "keys", signing.SLHDSA+".sk"))
			if err != nil {
				return nil, err
			}
			return signing.NewSigner(seed, slh)
		}()
		if err != nil {
			s.startupErr = "cannot set up entry signing in the TEE: " + err.Error()
			log.Print(s.startupErr)
		}
	}
	if signer != nil {
		s.keys = signer.PublicKeys()
	}
	s.office = &office.Office{CharterPath: cfg.CharterPath, Model: s.model, Store: st, Signer: signer,
		Service: map[string]any{"version": cfg.ServiceVersion, "app_id": s.app["app_id"], "compose_hash": s.app["compose_hash"]}}
	if s.startupErr == "" {
		if _, err := s.office.AttestStartup(evidence(dc, s.keys, s.app)); err != nil {
			s.attestErr = err.Error()
			log.Printf("startup attestation failed: %v", err)
		}
	}
	return s, nil
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	json.NewEncoder(w).Encode(v)
}

func (s *server) health(w http.ResponseWriter, _ *http.Request) {
	status, body := http.StatusOK, map[string]any{"ok": s.startupErr == "", "version": s.cfg.ServiceVersion,
		"model": s.model.Describe(), "entries": s.office.Store.Len(), "signed": len(s.keys) > 0}
	if s.startupErr != "" {
		status, body["error"] = http.StatusServiceUnavailable, s.startupErr
	}
	writeJSON(w, status, body)
}

func (s *server) identity(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, map[string]any{"app": s.app, "entry_signing_keys": s.keys,
		"callers":      callerNames(s.cfg.Callers),
		"attest_error": nilIfEmpty(s.attestErr), "startup_error": nilIfEmpty(s.startupErr)})
}

func (s *server) entries(w http.ResponseWriter, r *http.Request) {
	from, limit := 0, 1000
	if v := r.URL.Query().Get("from"); v != "" {
		n, err := strconv.Atoi(v)
		if err != nil || n < 0 {
			http.Error(w, "from must be a whole number", http.StatusBadRequest)
			return
		}
		from = n
	}
	if v := r.URL.Query().Get("limit"); v != "" {
		n, err := strconv.Atoi(v)
		if err != nil || n < 1 || n > 10000 {
			http.Error(w, "limit must be 1 to 10000", http.StatusBadRequest)
			return
		}
		limit = n
	}
	w.Header().Set("Content-Type", "application/jsonl")
	w.Header().Set("X-Entry-Count", strconv.Itoa(s.office.Store.Len()))
	for _, line := range s.office.Store.Lines(from, limit) {
		w.Write(append(line, '\n'))
	}
}

func (s *server) latest(w http.ResponseWriter, _ *http.Request) {
	n := s.office.Store.Len()
	if n == 0 {
		http.Error(w, `{"detail":"no entries yet"}`, http.StatusNotFound)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.Write(s.office.Store.Lines(n-1, 1)[0])
}

func (s *server) decide(w http.ResponseWriter, r *http.Request) {
	if len(s.cfg.Callers) == 0 {
		writeJSON(w, http.StatusServiceUnavailable, map[string]any{"detail": "no callers configured"})
		return
	}
	caller, ok := s.authenticate(r.Header.Get("Authorization"))
	if !ok {
		writeJSON(w, http.StatusUnauthorized, map[string]any{"detail": "bad token"})
		return
	}
	if s.startupErr != "" {
		writeJSON(w, http.StatusServiceUnavailable, map[string]any{"detail": s.startupErr})
		return
	}
	raw, err := io.ReadAll(io.LimitReader(r.Body, 1<<20))
	if err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]any{"detail": err.Error()})
		return
	}
	v, err := jcs.Decode(raw)
	body, _ := v.(map[string]any)
	q, qok := body["question"].(string)
	ctx, cok := body["context"].(map[string]any)
	if _, present := body["context"]; !present {
		ctx, cok = map[string]any{}, true
	}
	if err != nil || !qok || !cok {
		writeJSON(w, http.StatusUnprocessableEntity, map[string]any{
			"detail": `body must be {"question": string, "context": object}`})
		return
	}
	intent, result, err := s.office.Decide(caller, map[string]any{"question": q, "context": ctx})
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]any{"detail": err.Error()})
		return
	}
	mc, _ := result["model_call"].(map[string]any)
	writeJSON(w, http.StatusOK, map[string]any{"intent_seq": intent["seq"], "result_seq": result["seq"],
		"outcome": result["outcome"], "entry_sha256": result["entry_sha256"], "output": result["output"],
		"receipt_id": mc["receipt_id"]})
}

// authenticate returns the caller whose token hash matches. Every configured hash is compared, in
// constant time, so timing reveals neither which callers exist nor how close a guess was.
func (s *server) authenticate(header string) (string, bool) {
	supplied, found := strings.CutPrefix(header, "Bearer ")
	if !found || strings.TrimSpace(supplied) == "" {
		return "", false
	}
	h := sha256.Sum256([]byte(strings.TrimSpace(supplied)))
	match := ""
	for name, want := range s.cfg.Callers {
		if subtle.ConstantTimeCompare(h[:], want[:]) == 1 {
			match = name
		}
	}
	return match, match != ""
}

func callerNames(m map[string][32]byte) []string {
	out := make([]string, 0, len(m))
	for name := range m {
		out = append(out, name)
	}
	sort.Strings(out)
	return out
}

func nilIfEmpty(s string) any {
	if s == "" {
		return nil
	}
	return s
}

func (s *server) routes() *http.ServeMux {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /health", s.health)
	mux.HandleFunc("GET /identity", s.identity)
	mux.HandleFunc("GET /entries", s.entries)
	mux.HandleFunc("GET /entries/latest", s.latest)
	mux.HandleFunc("POST /decide", s.decide)
	return mux
}

func main() {
	cfg, err := config.Load()
	if err != nil {
		log.Fatalf("config: %v", err)
	}
	s, err := newServer(cfg)
	if err != nil {
		log.Fatal(err)
	}
	srv := &http.Server{Addr: cfg.Listen, Handler: s.routes(), ReadHeaderTimeout: 10 * time.Second,
		ReadTimeout: time.Minute, WriteTimeout: cfg.ModelTimeout + 2*time.Minute}
	log.Printf("director-office %s listening on %s; %d entries; signed=%v", cfg.ServiceVersion, cfg.Listen,
		s.office.Store.Len(), len(s.keys) > 0)
	log.Fatal(srv.ListenAndServe())
}
