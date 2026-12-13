package oocmd

import (
	"encoding/base64"
	"encoding/json"
	"fmt"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"oo/core"
)

type RepoRow struct {
	Path     string `json:"path"`
	Name     string `json:"name"`
	Branch   string `json:"branch"`
	Dirty    int    `json:"dirty"`
	Ahead    int    `json:"ahead"`
	Behind   int    `json:"behind"`
	Upstream string `json:"upstream,omitempty"`
	Last     string `json:"last_commit,omitempty"`
	LastAt   string `json:"last_commit_at,omitempty"`
}

func findRepos(root string, depth int) []string {
	var out []string
	var walk func(dir string, d int)
	walk = func(dir string, d int) {
		if exists(filepath.Join(dir, ".git")) {
			out = append(out, dir)
			return
		}
		if d >= depth {
			return
		}
		ents, err := os.ReadDir(dir)
		if err != nil {
			return
		}
		for _, e := range ents {
			if !e.IsDir() || strings.HasPrefix(e.Name(), ".") || e.Name() == "node_modules" || e.Name() == "archive" {
				continue
			}
			walk(filepath.Join(dir, e.Name()), d+1)
		}
	}
	walk(root, 0)
	sort.Strings(out)
	return out
}

func repoInfo(c *core.Ctx, gitBin, p string) RepoRow {
	row := RepoRow{Path: p, Name: filepath.Base(p)}
	r := runIn(c, p, gitBin, []string{"status", "--porcelain=v1", "-b"}, 20*time.Second, "GIT_OPTIONAL_LOCKS=0")
	for i, ln := range bufLines(r.Stdout) {
		if i == 0 && strings.HasPrefix(ln, "## ") {
			ln = ln[3:]
			if k := strings.Index(ln, " ["); k >= 0 {
				for _, m := range regexp.MustCompile(`(ahead|behind) (\d+)`).FindAllStringSubmatch(ln[k:], -1) {
					n, _ := strconv.Atoi(m[2])
					if m[1] == "ahead" {
						row.Ahead = n
					} else {
						row.Behind = n
					}
				}
				ln = ln[:k]
			}
			if k := strings.Index(ln, "..."); k >= 0 {
				row.Branch, row.Upstream = ln[:k], ln[k+3:]
			} else {
				row.Branch = strings.TrimPrefix(ln, "No commits yet on ")
			}
			continue
		}
		row.Dirty++
	}
	lr := runIn(c, p, gitBin, []string{"log", "-1", "--format=%s%x1f%cI"}, 10*time.Second, "GIT_OPTIONAL_LOCKS=0")
	if f := strings.Split(strings.TrimSpace(string(lr.Stdout)), "\x1f"); len(f) == 2 {
		row.Last, row.LastAt = f[0], f[1]
	}
	return row
}

func repoRows(c *core.Ctx, root string) ([]RepoRow, *core.Err) {
	gitBin, e := tool(c, "git")
	if e != nil {
		return nil, e
	}
	paths := findRepos(root, 2)
	rows := make([]RepoRow, len(paths))
	var wg sync.WaitGroup
	sem := make(chan struct{}, 8)
	for i, p := range paths {
		wg.Add(1)
		go func(i int, p string) {
			defer wg.Done()
			sem <- struct{}{}
			rows[i] = repoInfo(c, gitBin, p)
			<-sem
		}(i, p)
	}
	wg.Wait()
	return rows, nil
}

type RepoLsOut struct {
	Root  string    `json:"root"`
	Repos []RepoRow `json:"repos"`
	Count int       `json:"count"`
}

type RepoShowOut struct {
	RepoRow
	Status []string `json:"status"`
	Log    []string `json:"log"`
	Remote string   `json:"remote,omitempty"`
}

type RepoDiffOut struct {
	Path   string `json:"path"`
	Diff   string `json:"diff"`
	Handle string `json:"handle"`
	Bytes  int    `json:"bytes"`
	Empty  bool   `json:"empty"`
}

type RepoCommitOut struct {
	Path    string `json:"path"`
	Commit  string `json:"commit"`
	Subject string `json:"subject"`
	Files   int    `json:"files_changed"`
	Undo    string `json:"undo"`
}

type RepoPushOut struct {
	Path   string `json:"path"`
	Remote string `json:"remote"`
	Branch string `json:"branch"`
	Output string `json:"output"`
}

var credRe = regexp.MustCompile(`//[^/@\s]+:[^/@\s]+@`)

func redactURL(s string) string { return credRe.ReplaceAllString(s, "//***@") }

func repoPath(c *core.Ctx, i int) (string, *core.Err) {
	p := c.Env.Expand(c.Arg(i))
	if !exists(filepath.Join(p, ".git")) {
		return "", core.NotFound("%s is not a git repository", c.Arg(i))
	}
	return p, nil
}

func repoCmds() []*core.Cmd {
	pathArg := core.ArgSpec{Name: "path", Type: "path", Required: true, Desc: "repository directory"}
	return []*core.Cmd{
		{
			Path: []string{"repo", "ls"}, Tier: core.R, Summary: "One row per repo: branch, dirty files, ahead/behind", Needs: []string{"git"},
			Flags: []core.FlagSpec{
				{Name: "root", Type: "path", Desc: "directory to scan (default ~/work)"},
				{Name: "dirty", Type: "bool", Desc: "only repos with uncommitted changes"},
				{Name: "ahead", Type: "bool", Desc: "only repos with unpushed commits"},
			},
			Out: RepoLsOut{},
			Run: func(c *core.Ctx) (any, error) {
				root := c.Env.Expand(c.Env.Cfg.Roots.Repos)
				if r := c.Str("root"); r != "" {
					root = c.Env.Expand(r)
				}
				rows, e := repoRows(c, root)
				if e != nil {
					return nil, e
				}
				out := RepoLsOut{Root: root, Repos: []RepoRow{}}
				for _, r := range rows {
					if c.Bool("dirty") && r.Dirty == 0 || c.Bool("ahead") && r.Ahead == 0 {
						continue
					}
					out.Repos = append(out.Repos, r)
				}
				out.Count = len(out.Repos)
				return out, nil
			},
			Next: func(c *core.Ctx, d any) []string { return []string{"oo repo show <path>"} },
		},
		{
			Path: []string{"repo", "show"}, Tier: core.R, Summary: "Branch, status and recent log of one repo", Needs: []string{"git"},
			Args: []core.ArgSpec{pathArg}, Flags: []core.FlagSpec{{Name: "log", Type: "int", Desc: "commits to list", Default: "10"}},
			Out: RepoShowOut{},
			Run: func(c *core.Ctx) (any, error) {
				p, e := repoPath(c, 0)
				if e != nil {
					return nil, e
				}
				g, _ := tool(c, "git")
				out := RepoShowOut{RepoRow: repoInfo(c, g, p), Status: []string{}, Log: []string{}}
				st := runIn(c, p, g, []string{"status", "--short"}, 20*time.Second, "GIT_OPTIONAL_LOCKS=0")
				out.Status = append(out.Status, bufLines(st.Stdout)...)
				lg := runIn(c, p, g, []string{"log", "-n", strconv.Itoa(c.Int("log")), "--format=%h %cs %an: %s"}, 20*time.Second)
				out.Log = append(out.Log, bufLines(lg.Stdout)...)
				rm := runIn(c, p, g, []string{"remote", "get-url", "origin"}, 10*time.Second)
				out.Remote = redactURL(strings.TrimSpace(string(rm.Stdout)))
				return out, nil
			},
		},
		{
			Path: []string{"repo", "diff"}, Tier: core.R, Summary: "Diff of a repo (working tree, staged, stat or a revision range)", Needs: []string{"git"},
			Args: []core.ArgSpec{pathArg},
			Flags: []core.FlagSpec{
				{Name: "staged", Type: "bool"}, {Name: "stat", Type: "bool"}, {Name: "rev", Type: "string", Desc: "A..B"},
			},
			Out: RepoDiffOut{},
			Run: func(c *core.Ctx) (any, error) {
				p, e := repoPath(c, 0)
				if e != nil {
					return nil, e
				}
				g, _ := tool(c, "git")
				args := []string{"diff", "--no-color"}
				if c.Bool("staged") {
					args = append(args, "--staged")
				}
				if c.Bool("stat") {
					args = append(args, "--stat")
				}
				if r := c.Str("rev"); r != "" {
					if strings.HasPrefix(r, "-") {
						return nil, core.Usage("--rev must be a revision range")
					}
					args = append(args, r)
				}
				r := runIn(c, p, g, args, timeout(c, 30*time.Second), "GIT_OPTIONAL_LOCKS=0")
				if r.Exit != 0 {
					return nil, failFrom("git diff", r)
				}
				return RepoDiffOut{Path: p, Diff: string(r.Stdout), Handle: putHandle(c, r.Stdout), Bytes: len(r.Stdout), Empty: len(r.Stdout) == 0}, nil
			},
		},
		{
			Path: []string{"repo", "commit"}, Tier: core.W, Summary: "Commit staged changes (--all stages everything first)", Needs: []string{"git"},
			Args:  []core.ArgSpec{pathArg},
			Flags: []core.FlagSpec{{Name: "message", Short: "m", Type: "string", Desc: "commit message"}, {Name: "all", Type: "bool", Desc: "stage all changes first"}},
			Out:   RepoCommitOut{},
			Precond: func(c *core.Ctx) (string, error) {
				p, e := repoPath(c, 0)
				if e != nil {
					return "", e
				}
				g, _ := tool(c, "git")
				r := runIn(c, p, g, []string{"status", "--porcelain=v1"}, 20*time.Second)
				return string(r.Stdout), nil
			},
			Preview: func(c *core.Ctx) (any, error) {
				p, e := repoPath(c, 0)
				if e != nil {
					return nil, e
				}
				g, _ := tool(c, "git")
				r := runIn(c, p, g, []string{"status", "--short"}, 20*time.Second)
				return map[string]any{"message": c.Str("message"), "stage_all": c.Bool("all"), "status": bufLines(r.Stdout)}, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				if strings.TrimSpace(c.Str("message")) == "" {
					return nil, core.Usage("repo commit needs -m MESSAGE")
				}
				p, e := repoPath(c, 0)
				if e != nil {
					return nil, e
				}
				g, _ := tool(c, "git")
				if c.Bool("all") {
					if r := runIn(c, p, g, []string{"add", "-A"}, 60*time.Second); r.Exit != 0 {
						return nil, failFrom("git add", r)
					}
				}
				r := runIn(c, p, g, []string{"commit", "-m", c.Str("message")}, 60*time.Second)
				if r.Exit != 0 {
					return nil, failFrom("git commit", r)
				}
				h := runIn(c, p, g, []string{"rev-parse", "--short", "HEAD"}, 10*time.Second)
				n := runIn(c, p, g, []string{"show", "--stat", "--format=", "HEAD"}, 10*time.Second)
				return RepoCommitOut{Path: p, Commit: strings.TrimSpace(string(h.Stdout)), Subject: c.Str("message"), Files: len(bufLines(n.Stdout)) - 1,
					Undo: "git -C " + p + " reset --soft HEAD~1"}, nil
			},
		},
		{
			Path: []string{"repo", "push"}, Tier: core.S, Summary: "Push the current branch to a remote (leaves the machine: needs approval)", Needs: []string{"git"},
			Args: []core.ArgSpec{pathArg}, Flags: []core.FlagSpec{{Name: "remote", Type: "string", Desc: "remote name", Default: "origin"}},
			Out: RepoPushOut{},
			Precond: func(c *core.Ctx) (string, error) {
				p, e := repoPath(c, 0)
				if e != nil {
					return "", e
				}
				g, _ := tool(c, "git")
				r := runIn(c, p, g, []string{"rev-parse", "HEAD"}, 10*time.Second)
				return string(r.Stdout), nil
			},
			Preview: func(c *core.Ctx) (any, error) {
				p, e := repoPath(c, 0)
				if e != nil {
					return nil, e
				}
				g, _ := tool(c, "git")
				rm := runIn(c, p, g, []string{"remote", "get-url", c.Str("remote")}, 10*time.Second)
				if rm.Exit != 0 {
					return nil, core.Ef("NOT_FOUND", "git remote -v", "no remote %q", c.Str("remote"))
				}
				br := runIn(c, p, g, []string{"rev-parse", "--abbrev-ref", "HEAD"}, 10*time.Second)
				lg := runIn(c, p, g, []string{"log", "--oneline", "@{u}..HEAD"}, 10*time.Second)
				commits := bufLines(lg.Stdout)
				if lg.Exit != 0 {
					lg = runIn(c, p, g, []string{"log", "--oneline", "-n", "20"}, 10*time.Second)
					commits = append([]string{"(no upstream configured: showing the last 20 commits)"}, bufLines(lg.Stdout)...)
				}
				return map[string]any{"remote": c.Str("remote"), "url": redactURL(strings.TrimSpace(string(rm.Stdout))), "branch": strings.TrimSpace(string(br.Stdout)), "commits_to_push": commits}, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				p, e := repoPath(c, 0)
				if e != nil {
					return nil, e
				}
				g, _ := tool(c, "git")
				br := runIn(c, p, g, []string{"rev-parse", "--abbrev-ref", "HEAD"}, 10*time.Second)
				r := runIn(c, p, g, []string{"push", c.Str("remote"), "HEAD"}, timeout(c, 2*time.Minute))
				if r.TimedOut {
					return nil, core.E("TIMEOUT", "git push timed out", "check network and retry the plan")
				}
				if r.Exit != 0 {
					return nil, failFrom("git push", r)
				}
				return RepoPushOut{Path: p, Remote: c.Str("remote"), Branch: strings.TrimSpace(string(br.Stdout)), Output: redactURL(string(append(r.Stdout, r.Stderr...)))}, nil
			},
		},
		ghReadCmd(),
		ghSearchCmd(),
	}
}

type GhReadOut struct {
	Repo    string   `json:"repo"`
	Ref     string   `json:"ref"`
	Path    string   `json:"path"`
	Kind    string   `json:"kind"` // file | dir | tree
	Content string   `json:"content,omitempty"`
	Entries []string `json:"entries,omitempty"`
	Size    int      `json:"size"`
	Handle  string   `json:"handle,omitempty"`
}

func ghAPI(c *core.Ctx, path string) ([]byte, *core.Err) {
	gh, e := tool(c, "gh")
	if e != nil {
		return nil, e
	}
	r := run(c, gh, []string{"api", path}, timeout(c, 45*time.Second), "GH_PROMPT_DISABLED=1", "NO_COLOR=1")
	if r.TimedOut {
		return nil, core.E("TIMEOUT", "gh api timed out", "retry")
	}
	if r.Exit != 0 {
		msg := firstLine(string(append(r.Stderr, r.Stdout...)))
		if strings.Contains(msg, "404") || strings.Contains(msg, "Not Found") {
			return nil, core.NotFound("GitHub says not found: %s", path)
		}
		if strings.Contains(msg, "auth") || strings.Contains(msg, "401") {
			return nil, core.E("AUTH", msg, "run `gh auth login`")
		}
		return nil, core.E("FAILED", msg, "")
	}
	return r.Stdout, nil
}

func ghReadCmd() *core.Cmd {
	return &core.Cmd{
		Path: []string{"gh", "read"}, Tier: core.R, Summary: "Read a GitHub file, directory or tree without cloning", Needs: []string{"gh"},
		Args: []core.ArgSpec{{Name: "target", Type: "string", Required: true, Desc: "owner/repo[/path]"}},
		Flags: []core.FlagSpec{
			{Name: "ref", Type: "string", Desc: "branch, tag or sha"},
			{Name: "tree", Type: "bool", Desc: "list the whole tree"},
			{Name: "depth", Type: "int", Desc: "max path depth for --tree", Default: "3"},
		},
		Out: GhReadOut{},
		Run: func(c *core.Ctx) (any, error) {
			parts := strings.SplitN(strings.Trim(c.Arg(0), "/"), "/", 3)
			if len(parts) < 2 || strings.ContainsAny(parts[0]+parts[1], " \t?&#") {
				return nil, core.Usage("target must look like owner/repo[/path]")
			}
			repo := parts[0] + "/" + parts[1]
			path := ""
			if len(parts) == 3 {
				path = parts[2]
			}
			ref := c.Str("ref")
			out := GhReadOut{Repo: repo, Ref: ref, Path: path}
			if c.Bool("tree") {
				r := ref
				if r == "" {
					r = "HEAD"
				}
				b, e := ghAPI(c, fmt.Sprintf("repos/%s/git/trees/%s?recursive=1", repo, url.PathEscape(r)))
				if e != nil {
					return nil, e
				}
				var t struct {
					Tree []struct{ Path, Type string }
				}
				if err := json.Unmarshal(b, &t); err != nil {
					return nil, core.E("FAILED", err.Error(), "")
				}
				out.Kind, out.Entries = "tree", []string{}
				for _, n := range t.Tree {
					if path != "" && !strings.HasPrefix(n.Path, path) {
						continue
					}
					if strings.Count(n.Path, "/")+1 > c.Int("depth")+strings.Count(path, "/")+btoi(path != "") {
						continue
					}
					suffix := ""
					if n.Type == "tree" {
						suffix = "/"
					}
					out.Entries = append(out.Entries, n.Path+suffix)
				}
				out.Size = len(out.Entries)
				out.Handle = putHandle(c, []byte(strings.Join(out.Entries, "\n")))
				return out, nil
			}
			q := fmt.Sprintf("repos/%s/contents/%s", repo, strings.TrimPrefix(url.PathEscape(path), "/"))
			q = strings.ReplaceAll(q, "%2F", "/")
			if ref != "" {
				q += "?ref=" + url.QueryEscape(ref)
			}
			b, e := ghAPI(c, q)
			if e != nil {
				return nil, e
			}
			if len(b) > 0 && b[0] == '[' {
				var ents []struct{ Name, Type string }
				if err := json.Unmarshal(b, &ents); err != nil {
					return nil, core.E("FAILED", err.Error(), "")
				}
				out.Kind, out.Entries = "dir", []string{}
				for _, n := range ents {
					s := n.Name
					if n.Type == "dir" {
						s += "/"
					}
					out.Entries = append(out.Entries, s)
				}
				out.Size = len(out.Entries)
				return out, nil
			}
			var f struct {
				Content  string
				Encoding string
				Size     int
			}
			if err := json.Unmarshal(b, &f); err != nil {
				return nil, core.E("FAILED", err.Error(), "")
			}
			raw, err := base64.StdEncoding.DecodeString(strings.ReplaceAll(f.Content, "\n", ""))
			if err != nil {
				return nil, core.E("FAILED", "cannot decode content: "+err.Error(), "")
			}
			out.Kind, out.Size, out.Content = "file", f.Size, string(raw)
			out.Handle = putHandle(c, raw)
			return out, nil
		},
	}
}

func btoi(b bool) int {
	if b {
		return 1
	}
	return 0
}

type GhSearchOut struct {
	Query string           `json:"query"`
	Kind  string           `json:"kind"`
	Total int              `json:"total"`
	Items []map[string]any `json:"items"`
}

func ghSearchCmd() *core.Cmd {
	return &core.Cmd{
		Path: []string{"gh", "search"}, Tier: core.R, Summary: "Search GitHub repos, code or issues", Needs: []string{"gh"},
		Args:  []core.ArgSpec{{Name: "query", Type: "string", Required: true}},
		Flags: []core.FlagSpec{{Name: "kind", Type: "string", Enum: []string{"repo", "code", "issue"}, Default: "repo"}},
		Out:   GhSearchOut{},
		Run: func(c *core.Ctx) (any, error) {
			ep := map[string]string{"repo": "search/repositories", "code": "search/code", "issue": "search/issues"}[c.Str("kind")]
			b, e := ghAPI(c, fmt.Sprintf("%s?q=%s&per_page=%d", ep, url.QueryEscape(c.Arg(0)), min(c.G.Limit, 30)))
			if e != nil {
				return nil, e
			}
			var r struct {
				Total int `json:"total_count"`
				Items []map[string]any
			}
			if err := json.Unmarshal(b, &r); err != nil {
				return nil, core.E("FAILED", err.Error(), "")
			}
			out := GhSearchOut{Query: c.Arg(0), Kind: c.Str("kind"), Total: r.Total, Items: []map[string]any{}}
			for _, it := range r.Items {
				slim := map[string]any{}
				for _, k := range []string{"full_name", "html_url", "description", "stargazers_count", "language", "updated_at", "name", "path", "title", "state", "number"} {
					if v, ok := it[k]; ok {
						slim[k] = v
					}
				}
				if rp, ok := it["repository"].(map[string]any); ok {
					slim["repository"] = rp["full_name"]
				}
				out.Items = append(out.Items, slim)
			}
			return out, nil
		},
	}
}
