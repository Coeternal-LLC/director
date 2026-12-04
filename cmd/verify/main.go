// Command verify checks a company log.
//
//	verify [-signatures] <entries.jsonl | log repo dir | office URL>
//
// Accepts the office's entries.jsonl, a clone of the public log repo (entries/**/*.json), or a
// running office's base URL. -signatures also checks every entry against the signing keys the
// log's own attestations name, for every algorithm. Prints each entry's status, then problems
// or "ok". Exit status 1 means problems were found.
package main

import (
	"flag"
	"fmt"
	"os"
	"strings"

	"github.com/Coeternal-LLC/director-office/internal/entry"
	"github.com/Coeternal-LLC/director-office/internal/feed"
)

func main() {
	sigs := flag.Bool("signatures", false, "require valid signatures by attested keys")
	quiet := flag.Bool("q", false, "print only problems or ok")
	flag.Parse()
	if flag.NArg() != 1 {
		fmt.Fprintln(os.Stderr, "usage: verify [-signatures] [-q] <entries.jsonl | log repo dir | office URL>")
		os.Exit(2)
	}
	src := flag.Arg(0)
	var log []entry.Entry
	var err error
	if strings.HasPrefix(src, "http://") || strings.HasPrefix(src, "https://") {
		log, err = feed.Fetch(src, 0)
	} else {
		log, err = entry.Load(src)
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(2)
	}
	if !*quiet {
		for i, st := range entry.Status(log) {
			fmt.Println(entry.Summary(log[i], st))
		}
	}
	problems := entry.VerifyChain(log, *sigs)
	if len(problems) > 0 {
		fmt.Println(strings.Join(problems, "\n"))
		os.Exit(1)
	}
	fmt.Printf("ok: %d entries\n", len(log))
}
