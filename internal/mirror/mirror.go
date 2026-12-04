// Package mirror copies new company log entries from a running office into a clone of the public
// log repo, one file per entry (entries/YYYY/MM/DD/<seq>-<hash12>.json).
//
// Nothing is written unless the whole log, existing files plus new entries, passes the same
// check as `verify -signatures`: an intact hash chain that continues from what the repo already
// holds, and valid signatures by keys the log's own attestations name. The mirror is only a
// courier: it can delay or withhold entries, but it cannot change one without detection.
package mirror

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"github.com/Coeternal-LLC/director-office/internal/entry"
	"github.com/Coeternal-LLC/director-office/internal/feed"
)

// Errors that callers tell apart.
type (
	CheckError       struct{ Problems []string } // the repo or the source failed the check
	UnreachableError struct{ Err error }         // the office could not be reached
)

func (e *CheckError) Error() string       { return strings.Join(e.Problems, "\n") }
func (e *UnreachableError) Error() string { return "source unreachable: " + e.Err.Error() }

// Pretty is the repo's file format: indented JSON with sorted keys. Verifiers recompute hashes
// from the parsed values, so layout does not matter.
func Pretty(e entry.Entry) ([]byte, error) {
	var b bytes.Buffer
	enc := json.NewEncoder(&b)
	enc.SetEscapeHTML(false)
	enc.SetIndent("", "  ")
	err := enc.Encode(e)
	return b.Bytes(), err
}

// Run copies entries the repo is missing and returns them.
func Run(source, repo string, requireSignatures bool) ([]entry.Entry, error) {
	have, err := entry.Load(repo)
	if err != nil {
		return nil, fmt.Errorf("reading repo: %w", err)
	}
	if p := entry.VerifyChain(have, requireSignatures); len(p) > 0 {
		return nil, &CheckError{append([]string{"the repo already fails its check:"}, p...)}
	}
	fresh, err := feed.Fetch(source, len(have))
	if err != nil {
		return nil, &UnreachableError{err}
	}
	if len(fresh) == 0 {
		return nil, nil
	}
	if p := entry.VerifyChain(append(have, fresh...), requireSignatures); len(p) > 0 {
		return nil, &CheckError{append([]string{"the source's entries fail the check:"}, p...)}
	}
	for _, e := range fresh {
		out := filepath.Join(repo, entry.RepoPath(e))
		b, err := Pretty(e)
		if err == nil {
			err = os.MkdirAll(filepath.Dir(out), 0o755)
		}
		if err == nil {
			err = os.WriteFile(out, b, 0o644)
		}
		if err != nil {
			return nil, fmt.Errorf("writing %s: %w", out, err)
		}
	}
	return fresh, nil
}
