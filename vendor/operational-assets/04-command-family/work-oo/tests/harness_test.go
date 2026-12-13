package tests

import (
	"encoding/json"
	"fmt"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	_ "modernc.org/sqlite"

	"database/sql"

	"oo/ce"
	"oo/core"
	"oo/oocmd"
)

// fakeApprover stands in for the person at the terminal.
type fakeApprover struct {
	yes   bool
	asked []string
}

func (f *fakeApprover) Name() string { return "test-approver" }
func (f *fakeApprover) Approve(p string) (bool, error) {
	f.asked = append(f.asked, p)
	return f.yes, nil
}

// H is one hermetic world: temp HOME, fake tools, a fixture project root.
type H struct {
	t        *testing.T
	Home     string
	Env      *core.Env
	OO, CE   *core.Registry
	Appr     *fakeApprover
	Log      string // file where fake tools record mutating calls
	Srv      *httptest.Server
	RealHome string
	Goldens  map[string]bool
	Covered  map[string]bool
}

func write(t *testing.T, path, content string, mode os.FileMode) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(content), mode); err != nil {
		t.Fatal(err)
	}
}

const fakeSystemctl = `#!/bin/bash
# fake systemctl: deterministic units, records mutating calls in $FAKE_LOG
args=("$@"); user=0
[ "$1" = "--user" ] && { user=1; shift; }
cmd="$1"; shift
case "$cmd" in
  list-units)
    if [ $user = 1 ]; then
      echo "  demo.service        loaded active running Demo service"
      echo "  hermes-gateway.service loaded active running Hermes gateway"
      echo "● broken.service      loaded failed failed  Broken service"
    else
      echo "  cron.service        loaded active running Cron"
    fi;;
  show)
    unit="$1"
    if [ "$unit" = "missing.service" ] || [ $user = 0 ]; then echo "LoadState=not-found"; exit 0; fi
    echo "Id=$unit"; echo "LoadState=loaded"; echo "ActiveState=active"; echo "SubState=running"; echo "MainPID=4242"
    echo "MemoryCurrent=52428800"; echo "ActiveEnterTimestamp=Thu 2026-11-19 00:00:00 UTC"; echo "Description=Fake"
    echo "FragmentPath=/fake/$unit"; echo "UnitFileState=enabled"; echo "NRestarts=0";;
  restart|start|stop|enable|disable|reload) echo "$cmd ${args[*]}" >> "$(dirname "$0")/../../fake.log";;
  *) exit 1;;
esac
`

const fakeOopuo = `#!/usr/bin/env python3
import json, os, sys
H = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
hf = os.path.join(H, "oopuo-hosts.json")
hosts = json.load(open(hf)) if os.path.exists(hf) else {}
a = sys.argv[1:]
log = open(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "fake.log"), "a")
if a[:1] == ["ls"]:
    for k, v in hosts.items():
        name = k[:-len(".oopuo.nl")]
        tgt = ("static: " + v["dir"]) if v["kind"] == "static" else ("service: " + v["service"])
        print("https://%s/  %s%s" % (k, tgt, " noindex" if v.get("noindex") else ""))
elif a[:1] == ["add"]:
    name = a[1] + ".oopuo.nl"
    log.write("oopuo " + " ".join(a) + "\n")
    e = {"kind": "static", "noindex": "--noindex" in a, "service": "http://127.0.0.1:8796", "dir": ""}
    if "--dir" in a:
        e["dir"] = a[a.index("--dir") + 1]
    else:
        e["kind"] = "service"
        e["service"] = a[a.index("--url") + 1] if "--url" in a else "http://127.0.0.1:" + a[a.index("--port") + 1]
    hosts[name] = e
    json.dump(hosts, open(hf, "w"))
    print("published", name)
elif a[:1] == ["rm"]:
    log.write("oopuo " + " ".join(a) + "\n")
    hosts.pop(a[1] + ".oopuo.nl", None)
    json.dump(hosts, open(hf, "w"))
    print("removed", a[1])
else:
    sys.exit(1)
`

const fakeMailgate = `#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
log = open(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "fake.log"), "a")
msg = {"folder": "INBOX", "uid": "7", "date": "Wed, 18 Nov 2026 05:34:15 +0000", "from": "Supplier BV <sales@supplier.test>", "to": "me@x.test", "cc": "", "subject": "Quote Q-1", "seen": False}
if a[:1] == ["accounts"]:
    print(json.dumps(["me@x.test"]))
elif a[:1] in (["inbox"], ["search"]):
    print(json.dumps([dict(msg, account="me@x.test")]))
elif a[:1] == ["read"]:
    print(json.dumps({"folder": "INBOX", "uid": "7", "from": msg["from"], "to": msg["to"], "cc": "", "reply_to": "", "subject": "Quote Q-1", "date": msg["date"], "message_id": "<1@x>", "references": "",
      "body": "Quote Supplier BV\n2026-11-02\nPlywood birch 18mm 3 plaat 64,50 193,50\nHinge 110 6 st 3,40 20,40\nTotaal 213,90\n", "attachments": []}))
elif a[:1] in (["send"], ["reply"]):
    log.write("mailgate " + " ".join(a) + "\n")
    print(json.dumps({"id": "q-test-1", "status": "pending Telegram approval"}))
else:
    sys.exit(1)
`

const fakeHermes = `#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
home = os.environ.get("OO_HERMES_HOME") or os.path.expanduser("~/.hermes")
if a[:1] == ["-p"]:
    home = os.path.join(home, "profiles", a[1]); a = a[2:]
cfg = os.path.join(home, "fake-config.json")
d = json.load(open(cfg)) if os.path.exists(cfg) else {}
if a[:2] == ["config", "get"]:
    if a[2] not in d:
        sys.exit(1)
    print(d[a[2]])
elif a[:2] == ["config", "set"]:
    d[a[2]] = a[3]; json.dump(d, open(cfg, "w"))
elif a[:2] in (["cron", "pause"], ["cron", "resume"]):
    jf = os.path.join(home, "cron", "jobs.json")
    j = json.load(open(jf))
    for x in j["jobs"]:
        if x["id"] == a[2]:
            x["state"] = "paused" if a[1] == "pause" else "scheduled"; x["enabled"] = a[1] != "pause"
    json.dump(j, open(jf, "w"))
else:
    sys.exit(1)
`

const fakeGh = `#!/usr/bin/env python3
import base64, json, sys
a = sys.argv[1:]
p = a[1] if a[:1] == ["api"] else ""
if "/contents/README.md" in p:
    print(json.dumps({"content": base64.b64encode(b"# hello\n").decode(), "encoding": "base64", "size": 8}))
elif "/contents/" in p or p.endswith("/contents"):
    print(json.dumps([{"name": "README.md", "type": "file"}, {"name": "src", "type": "dir"}]))
elif "/git/trees/" in p:
    print(json.dumps({"tree": [{"path": "README.md", "type": "blob"}, {"path": "src", "type": "tree"}, {"path": "src/main.go", "type": "blob"}]}))
elif p.startswith("search/"):
    print(json.dumps({"total_count": 1, "items": [{"full_name": "o/r", "html_url": "https://github.com/o/r", "description": "d", "stargazers_count": 3}]}))
else:
    sys.stderr.write("gh: Not Found (HTTP 404)"); sys.exit(1)
`

const fakeSSH = `#!/bin/bash
# fake ssh: host "downhost" is unreachable, anything else runs the command locally
args=("$@"); host=""; cmd=""
for ((i=0;i<${#args[@]};i++)); do
  case "${args[$i]}" in -o) i=$((i+1));; -*) ;; *) host="${args[$i]}"; cmd="${args[@]:$((i+1))}"; break;; esac
done
if [ "$host" = "downhost" ]; then echo "ssh: connect to host downhost port 22: Connection timed out" >&2; exit 255; fi
exec bash -c "${cmd:-true}"
`

const fakeTailscale = `#!/bin/bash
echo '{"BackendState":"Running","Peer":{"a":{"HostName":"macpeer","Online":true,"LastSeen":"now"}}}'
`

const fakeJournalctl = `#!/bin/bash
echo "2026-11-19T00:00:01+0000 host demo[1]: started"
echo "2026-11-19T00:00:02+0000 host demo[1]: listening"
`

const fakeSS = `#!/bin/bash
echo "LISTEN 0 128 127.0.0.1:$(cat "$(dirname "$0")/../../fake.port") 0.0.0.0:* users:((\"demo\",pid=4242,fd=3))"
`

// NewH builds the hermetic world. Tools live in $HOME/.local/bin, which oo resolves first.
func NewH(t *testing.T) *H {
	t.Helper()
	real, _ := os.UserHomeDir()
	home := t.TempDir()
	h := &H{t: t, Home: home, RealHome: real, Appr: &fakeApprover{yes: true}, Log: filepath.Join(home, "fake.log"), Goldens: map[string]bool{}, Covered: map[string]bool{}}
	bin := filepath.Join(home, ".local", "bin")
	for name, body := range map[string]string{"systemctl": fakeSystemctl, "oopuo": fakeOopuo, "mailgate": fakeMailgate, "hermes": fakeHermes, "gh": fakeGh, "ssh": fakeSSH, "tailscale": fakeTailscale, "journalctl": fakeJournalctl, "ss": fakeSS} {
		write(t, filepath.Join(bin, name), body, 0o755)
	}
	t.Setenv("OO_HOME", home)
	t.Setenv("OO_CONFIG_DIR", filepath.Join(home, ".config", "oo"))
	t.Setenv("OO_STATE_DIR", filepath.Join(home, ".local", "state", "oo"))
	t.Setenv("CE_PROJECTS_ROOT", filepath.Join(home, "projects"))
	t.Setenv("OO_HERMES_HOME", filepath.Join(home, ".hermes"))
	t.Setenv("OO_OOPUO_HOSTS", filepath.Join(home, "oopuo-hosts.json"))
	t.Setenv("OO_PROBE", "off")
	t.Setenv("FAKE_LOG", h.Log)
	t.Setenv("FAKE_UNIT_DIR", filepath.Join(home, ".config", "systemd", "user"))
	// python and chromium come from the real host when present
	_ = os.MkdirAll(filepath.Join(home, ".hermes"), 0o755)
	if _, err := os.Stat(filepath.Join(real, ".hermes", "tools")); err == nil {
		_ = os.Symlink(filepath.Join(real, ".hermes", "tools"), filepath.Join(home, ".hermes", "tools"))
	}
	h.Srv = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/search":
			fmt.Fprint(w, `<html><a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.houthandel.nl%2Fberken">Berken multiplex 18mm <b>2500x1250</b></a><a class="result__snippet">Birch plywood 18mm, delivery NL</a>
<a class="result__a" href="https://plywood.example.com/">Plywood store</a><a class="result__snippet">generic</a></html>`)
		case "/page":
			fmt.Fprint(w, "<html><head><title>Hello</title></head><body><h1>Hi there</h1><script>x()</script><p>Text</p></body></html>")
		case "/portal":
			fmt.Fprint(w, `<html><body><input id="email"><input id="file" type="file"><button id="go" onclick="document.body.setAttribute('data-sent','1');document.title='sent'">Send</button></body></html>`)
		default:
			fmt.Fprint(w, "ok")
		}
	}))
	t.Cleanup(h.Srv.Close)
	t.Setenv("CE_SEARCH_URL", h.Srv.URL+"/search")
	_, fport, _ := net.SplitHostPort(strings.TrimPrefix(h.Srv.URL, "http://"))
	write(t, filepath.Join(home, "fake.port"), fport, 0o644)
	h.seed()
	env, err := core.NewEnv("oo")
	if err != nil {
		t.Fatal(err)
	}
	env.Approver = h.Appr
	h.Env = env
	h.OO, h.CE = oocmd.NewRegistry(), ce.NewRegistry()
	core.Registries["oo"], core.Registries["ce"] = oocmd.NewRegistry, ce.NewRegistry
	return h
}

func (h *H) path(p ...string) string { return filepath.Join(append([]string{h.Home}, p...)...) }

func git(t *testing.T, dir string, args ...string) {
	t.Helper()
	cmd := exec.Command("git", append([]string{"-c", "user.name=t", "-c", "user.email=t@t.test", "-c", "commit.gpgsign=false"}, args...)...)
	cmd.Dir = dir
	cmd.Env = append(os.Environ(), "GIT_CONFIG_GLOBAL=/dev/null")
	if out, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("git %v: %v\n%s", args, err, out)
	}
}

func (h *H) seed() {
	t, home := h.t, h.Home
	// config: hosts reachable through the http test server's TCP port, plus an unreachable one
	_, port, _ := net.SplitHostPort(strings.TrimPrefix(h.Srv.URL, "http://"))
	var cfg strings.Builder
	fmt.Fprintf(&cfg, "[hosts.mac]\nkind='ssh'\nssh='macalias'\naddr='127.0.0.1:%s'\npeer='macpeer'\n[hosts.downhost]\nkind='ssh'\nssh='downhost'\naddr='127.0.0.1:1'\npeer='gone'\n", port)
	if libs := filepath.Join(h.RealHome, ".local/share/chromium-deps/root/usr/lib/x86_64-linux-gnu"); exists(libs) {
		fmt.Fprintf(&cfg, "[ce]\nchromium_libs='%s'\n", libs)
	}
	write(t, filepath.Join(home, ".config", "oo", "config.toml"), cfg.String(), 0o644)
	if m, _ := filepath.Glob(filepath.Join(h.RealHome, ".cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell")); len(m) > 0 {
		t.Setenv("OO_TOOL_CHROMIUM", m[len(m)-1])
	}
	// repos
	alpha := filepath.Join(home, "work", "alpha")
	_ = os.MkdirAll(alpha, 0o755)
	git(t, alpha, "init", "-q", "-b", "main")
	write(t, filepath.Join(alpha, "a.txt"), "one\n", 0o644)
	git(t, alpha, "add", "-A")
	git(t, alpha, "commit", "-qm", "first")
	write(t, filepath.Join(alpha, "a.txt"), "one\ntwo\n", 0o644) // dirty
	beta := filepath.Join(home, "work", "beta")
	bare := filepath.Join(home, "remotes", "beta.git")
	_ = os.MkdirAll(bare, 0o755)
	git(t, bare, "init", "-q", "--bare", "-b", "main")
	_ = os.MkdirAll(beta, 0o755)
	git(t, beta, "init", "-q", "-b", "main")
	write(t, filepath.Join(beta, "b.txt"), "b\n", 0o644)
	git(t, beta, "add", "-A")
	git(t, beta, "commit", "-qm", "b1")
	git(t, beta, "remote", "add", "origin", bare)
	git(t, beta, "push", "-q", "-u", "origin", "main")
	write(t, filepath.Join(beta, "b.txt"), "b\nb2\n", 0o644)
	git(t, beta, "commit", "-qam", "b2") // ahead 1
	// hermes home: default and one profile, with a drifting skill and cron jobs
	hh := filepath.Join(home, ".hermes")
	write(t, filepath.Join(hh, "config.yaml"), "model: test-model\n", 0o644)
	write(t, filepath.Join(hh, "skills", "cat", "demo", "SKILL.md"), "---\nname: demo\n---\nv1\n", 0o644)
	write(t, filepath.Join(hh, "profiles", "pro1", "config.yaml"), "model:\n  default: other\n", 0o644)
	write(t, filepath.Join(hh, "profiles", "pro1", "skills", "cat", "demo", "SKILL.md"), "---\nname: demo\n---\nv2 drift\n", 0o644)
	jobs := `{"jobs":[{"id":"aaaa1111bbbb","name":"good","schedule_display":"every 5m","enabled":true,"state":"scheduled","last_status":"ok","next_run_at":"2099-01-01T00:00:00+00:00","failure_streak":0},
{"id":"cccc2222dddd","name":"bad","schedule_display":"every 60m","enabled":true,"state":"scheduled","last_status":"error","last_error":"RuntimeError: HTTP 400: The 'x-1' model is not supported","model":"x-1","failure_streak":9,"next_run_at":"2099-01-01T00:00:00+00:00"}]}`
	write(t, filepath.Join(hh, "cron", "jobs.json"), jobs, 0o644)
	write(t, filepath.Join(hh, "profiles", "pro1", "cron", "jobs.json"), `{"jobs":[]}`, 0o644)
	db, err := sql.Open("sqlite", filepath.Join(hh, "state.db"))
	if err != nil {
		t.Fatal(err)
	}
	for _, q := range []string{
		`CREATE TABLE sessions (id TEXT PRIMARY KEY, title TEXT)`,
		`CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT, content TEXT, tool_calls TEXT, tool_name TEXT, timestamp REAL)`,
		`INSERT INTO sessions VALUES ('s1','demo session')`,
		fmt.Sprintf(`INSERT INTO messages (session_id, role, content, tool_calls, tool_name, timestamp) VALUES ('s1','user','find the needle in the haystack','', '', %d)`, h.nowUnix()),
	} {
		if _, err := db.Exec(q); err != nil {
			t.Fatal(err)
		}
	}
	db.Close()
	// venv "hx" backed by the real python
	if py, err := exec.LookPath("python3"); err == nil {
		_ = os.MkdirAll(filepath.Join(home, "work", "hx", ".venv", "bin"), 0o755)
		_ = os.Symlink(py, filepath.Join(home, "work", "hx", ".venv", "bin", "python"))
	}
	// published sites (the fake oopuo reads this file)
	write(t, filepath.Join(home, "oopuo-hosts.json"), `{"demo.oopuo.nl":{"kind":"static","dir":"`+filepath.Join(home, "site-old")+`","noindex":true,"service":"http://127.0.0.1:8796"}}`, 0o644)
	write(t, filepath.Join(home, "site-old", "index.html"), "<html>old</html>", 0o644)
	write(t, filepath.Join(home, "site-new", "index.html"), "<html>new</html>", 0o644)
	// ce: projects root with the shared price book
	pb, _ := os.ReadFile(filepath.Join(testRoot, "testdata", "ce-projects", "pricebook.yaml"))
	write(t, filepath.Join(home, "projects", "pricebook.yaml"), string(pb), 0o644)
	write(t, filepath.Join(home, "unit-dir", "x"), "x", 0o644)
	_ = os.MkdirAll(filepath.Join(home, ".config", "systemd", "user"), 0o755)
}

func (h *H) nowUnix() int64 { return nowFn().Unix() }

func exists(p string) bool { _, err := os.Stat(p); return err == nil }

// Run executes a command line in-process, like main() would, and returns the envelope.
func (h *H) Run(bin string, args ...string) *core.Result {
	h.t.Helper()
	reg := h.OO
	if bin == "ce" {
		reg = h.CE
	}
	h.Env.Cwd = h.Home
	r := core.Execute(reg, h.Env, args, core.IO{In: strings.NewReader(""), Out: os.Stderr, Err: os.Stderr}, "")
	if r.Env.Cmd != "" {
		h.Covered[r.Env.Cmd] = true
	}
	return r
}

// Data returns the data of a successful result as generic JSON.
func Data(t *testing.T, r *core.Result) map[string]any {
	t.Helper()
	if !r.Env.OK {
		t.Fatalf("%s failed: %+v", r.Env.Cmd, r.Env.Error)
	}
	g, err := core.Generalize(r.Env.Data)
	if err != nil {
		t.Fatal(err)
	}
	m, _ := g.(map[string]any)
	return m
}

func jsonOf(v any) string { b, _ := json.Marshal(v); return string(b) }
