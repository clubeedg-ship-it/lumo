package tests

import (
	"encoding/json"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"oo/core"
)

func hostFile(h *H) string { return h.path("oopuo-hosts.json") }

func logHas(h *H, s string) bool {
	b, _ := os.ReadFile(h.Log)
	return strings.Contains(string(b), s)
}

func ooSteps(h *H) []step {
	f := h.path("sample.txt")
	js := h.path("sample.json")
	pre := func(t *testing.T, h *H) {
		write(t, f, "line1\nline2 needle\nline3\nline4\n", 0o644)
		write(t, js, `{"a":{"b":[1,2,3]},"name":"x"}`, 0o644)
	}
	proj := h.path("projects", "demo-wall")
	glb := filepath.Join(proj, "01-design", "build", "rev-001", "model.glb")
	goProj := h.path("work", "gomod")
	_, port, _ := net.SplitHostPort(strings.TrimPrefix(h.Srv.URL, "http://"))
	return []step{
		{bin: "oo", args: []string{"now"}, check: func(t *testing.T, h *H, r *core.Result) {
			if Data(t, r)["weekday"] == "" {
				t.Fatal("no weekday")
			}
		}},
		{bin: "oo", args: []string{"now", "--tz", "Nowhere/Land"}, code: "USAGE", nogld: true},
		{bin: "oo", args: []string{"status", "--section", "hosts,svc,repos,cron,mac,disk"}, check: func(t *testing.T, h *H, r *core.Result) {
			d := Data(t, r)
			if len(d["repos"].(map[string]any)["dirty"].([]any)) != 1 {
				t.Fatalf("exactly alpha is dirty: %v", d["repos"])
			}
			if len(d["svc"].(map[string]any)["failed"].([]any)) != 1 {
				t.Fatal("the fake failed unit must show")
			}
			if len(d["cron"].(map[string]any)["failing"].([]any)) != 1 {
				t.Fatal("the failing cron job must show")
			}
		}},
		{bin: "oo", args: []string{"peek", f, "--grep", "needle"}, pre: pre, check: func(t *testing.T, h *H, r *core.Result) {
			if !strings.Contains(Data(t, r)["content"].(string), "needle") {
				t.Fatal("grep lost the line")
			}
		}},
		{bin: "oo", args: []string{"peek", "--", "ls", h.Home}, nogld: true},
		{bin: "oo", args: []string{"peek", "--", "rm", "-rf", f}, code: "REFUSED", nogld: true},
		{bin: "oo", args: []string{"peek", "/etc/shadow"}, code: "PATH_DENIED", nogld: true},
		{bin: "oo", args: []string{"peek", h.path(".ssh", "id_rsa")}, code: "PATH_DENIED", nogld: true},
		{bin: "oo", args: []string{"pick", "a.b[1]", js}, check: func(t *testing.T, h *H, r *core.Result) {
			if Data(t, r)["result"].(json.Number).String() != "2" {
				t.Fatal("jmespath result wrong")
			}
		}},
		{bin: "oo", args: []string{"wait", "file:" + f, "--timeout", "3s"}},
		{bin: "oo", args: []string{"wait", "port:127.0.0.1:" + port, "--timeout", "3s"}, nogld: true},
		{bin: "oo", args: []string{"wait", "file:" + h.path("never"), "--timeout", "1s", "--every", "200ms"}, code: "TIMEOUT", nogld: true},
		{bin: "oo", args: []string{"hist", "needle", "--since", "30d"}, check: func(t *testing.T, h *H, r *core.Result) {
			if Data(t, r)["count"].(json.Number).String() != "1" {
				t.Fatalf("hist hits: %v", Data(t, r)["hits"])
			}
		}},
		{bin: "oo", args: []string{"shot", glb, "--views", "front,iso"}, check: func(t *testing.T, h *H, r *core.Result) {
			s := Data(t, r)["shots"].([]any)
			if len(s) != 2 {
				t.Fatal("two views expected")
			}
			if st, err := os.Stat(s[0].(map[string]any)["path"].(string)); err != nil || st.Size() < 2000 {
				t.Fatal("png missing or empty")
			}
		}},
		{bin: "oo", args: []string{"shot", filepath.Join(proj, "01-design", "view", "index.html"), "--wait-for", "body[data-ready]", "--viewport", "800x600"}, skip: chromiumSkip, nogld: true},
		{bin: "oo", args: []string{"shot", filepath.Join(proj, "02-offer", "rev-002", "offer.pdf"), "--pages", "1-1"}, skip: chromiumSkip, nogld: true},
		{bin: "oo", args: []string{"py", "ls"}},
		{bin: "oo", args: []string{"py", "run", "hx", "-c", "import os,sys;print(os.environ.get('PYTHONPATH','none'), sys.version_info[0])"}, check: func(t *testing.T, h *H, r *core.Result) {
			if !strings.Contains(Data(t, r)["stdout"].(string), "none 3") {
				t.Fatalf("PYTHONPATH leaked: %v", Data(t, r)["stdout"])
			}
		}, pre: func(t *testing.T, h *H) { t.Setenv("PYTHONPATH", "/leak") }},
		{bin: "oo", args: []string{"check", goProj}, pre: func(t *testing.T, h *H) {
			write(t, filepath.Join(goProj, "go.mod"), "module gomod\n\ngo 1.21\n", 0o644)
			write(t, filepath.Join(goProj, "a_test.go"), "package gomod\n\nimport \"testing\"\n\nfunc TestOK(t *testing.T) {}\nfunc TestBad(t *testing.T) { t.Fatal(\"boom\") }\n", 0o644)
		}, check: func(t *testing.T, h *H, r *core.Result) {
			d := Data(t, r)
			if d["pass"] != false || d["failed"].(json.Number).String() != "1" {
				t.Fatalf("check should report the one failing test: %v", d)
			}
		}},
		{bin: "oo", args: []string{"check", goProj}, nogld: true, pre: func(t *testing.T, h *H) {
			write(t, filepath.Join(goProj, "a_test.go"), "package gomod\n\nimport \"testing\"\n\nfunc TestOK(t *testing.T) {}\nfunc TestBad(t *testing.T) {}\n", 0o644)
		}, check: func(t *testing.T, h *H, r *core.Result) {
			d := Data(t, r)
			if d["pass"] != true || len(d["fixed_since_last"].([]any)) != 1 {
				t.Fatalf("delta should show TestBad fixed: %v", d)
			}
		}},
		// services
		{bin: "oo", args: []string{"svc", "ls"}},
		{bin: "oo", args: []string{"svc", "show", "demo.service"}, check: func(t *testing.T, h *H, r *core.Result) {
			d := Data(t, r)
			if d["active"] != "active" || len(d["ports"].([]any)) != 1 {
				t.Fatalf("svc show: %v", d)
			}
		}},
		{bin: "oo", args: []string{"svc", "show", "missing.service"}, code: "NOT_FOUND", nogld: true},
		{bin: "oo", args: []string{"svc", "logs", "demo.service", "--since", "1h"}},
		{bin: "oo", args: []string{"svc", "probe", h.Srv.URL + "/page"}},
		{bin: "oo", args: []string{"svc", "restart", "demo.service", "--wait-healthy"}, check: func(t *testing.T, h *H, r *core.Result) {
			if !logHas(h, "restart demo.service") {
				t.Fatal("fake systemctl did not see the restart")
			}
		}},
		{bin: "oo", args: []string{"svc", "start", "demo.service"}},
		{bin: "oo", args: []string{"svc", "stop", "demo.service"}},
		{bin: "oo", args: []string{"svc", "enable", "demo.service"}},
		{bin: "oo", args: []string{"svc", "disable", "demo.service"}},
		{bin: "oo", args: []string{"svc", "restart", "hermes-gateway.service"}, code: "NEEDS_APPROVAL", nogld: true, check: func(t *testing.T, h *H, r *core.Result) {
			if logHas(h, "hermes-gateway") {
				t.Fatal("the protected unit must not have been touched")
			}
		}},
		{bin: "oo", args: []string{"svc", "stop", "hermes-gateway"}, code: "NEEDS_APPROVAL", nogld: true},
		// hosts
		{bin: "oo", args: []string{"host", "ls"}, check: func(t *testing.T, h *H, r *core.Result) {
			states := map[string]string{}
			for _, x := range Data(t, r)["hosts"].([]any) {
				m := x.(map[string]any)
				states[m["name"].(string)] = m["state"].(string)
			}
			if states["local"] != "up" || states["mac"] != "up" || states["downhost"] == "up" {
				t.Fatalf("host states: %v", states)
			}
		}},
		{bin: "oo", args: []string{"host", "ping", "mac"}},
		{bin: "oo", args: []string{"host", "ping", "downhost"}, code: "HOST_UNREACHABLE", nogld: true},
		{bin: "oo", args: []string{"host", "run", "local", "--", "echo", "hello world"}, check: func(t *testing.T, h *H, r *core.Result) {
			if strings.TrimSpace(Data(t, r)["stdout"].(string)) != "hello world" {
				t.Fatal("stdout lost")
			}
		}},
		{bin: "oo", args: []string{"host", "run", "mac", "--", "echo", "via-ssh"}, nogld: true},
		{bin: "oo", args: []string{"host", "run", "downhost", "--", "true"}, code: "HOST_UNREACHABLE", nogld: true},
		{bin: "oo", args: []string{"host", "copy", h.path("site-new") + "/", h.path("copy-dst") + "/"}, check: func(t *testing.T, h *H, r *core.Result) {
			if !exists(h.path("copy-dst", "index.html")) {
				t.Fatal("rsync copied nothing")
			}
		}},
		{bin: "oo", args: []string{"host", "copy", h.path("site-new") + "/", h.path("copy-dst") + "/", "--delete"}, gate: true, nogld: true},
		{bin: "oo", args: []string{"host", "sync", h.path("site-new"), "local:" + h.path("sync-dst"), "--", "true"}},
		{bin: "oo", args: []string{"web", "fetch", h.Srv.URL + "/page"}, check: func(t *testing.T, h *H, r *core.Result) {
			d := Data(t, r)
			if d["title"] != "Hello" || strings.Contains(d["text"].(string), "x()") {
				t.Fatalf("text extraction wrong: %v", d)
			}
		}},
		{bin: "oo", args: []string{"web", "fetch", h.Srv.URL + "/page", "--via", "mac"}, nogld: true},
		// repos
		{bin: "oo", args: []string{"repo", "ls", "--root", h.path("work"), "--dirty"}, check: func(t *testing.T, h *H, r *core.Result) {
			if Data(t, r)["count"].(json.Number).String() != "1" {
				t.Fatal("only alpha is dirty")
			}
		}},
		{bin: "oo", args: []string{"repo", "show", h.path("work", "alpha")}},
		{bin: "oo", args: []string{"repo", "diff", h.path("work", "alpha"), "--stat"}},
		{bin: "oo", args: []string{"repo", "commit", h.path("work", "alpha"), "-m", "second", "--all"}, check: func(t *testing.T, h *H, r *core.Result) {
			if Data(t, r)["commit"] == "" {
				t.Fatal("no commit id")
			}
		}},
		{bin: "oo", args: []string{"repo", "push", h.path("work", "beta")}, gate: true},
		{bin: "oo", args: []string{"gh", "read", "o/r/README.md"}, check: func(t *testing.T, h *H, r *core.Result) {
			if Data(t, r)["content"] != "# hello\n" {
				t.Fatal("content not decoded")
			}
		}},
		{bin: "oo", args: []string{"gh", "read", "o/r", "--tree"}, nogld: true},
		{bin: "oo", args: []string{"gh", "search", "plywood", "--kind", "repo"}},
		// hermes
		{bin: "oo", args: []string{"hermes", "config", "get", "k"}, code: "FAILED", nogld: true},
		{bin: "oo", args: []string{"hermes", "config", "set", "display.skin", "mono"}, check: func(t *testing.T, h *H, r *core.Result) {
			d := Data(t, r)
			if d["verified"] != true || d["takes_effect"] != "none" {
				t.Fatalf("config set: %v", d)
			}
		}},
		{bin: "oo", args: []string{"hermes", "config", "get", "display.skin"}},
		{bin: "oo", args: []string{"hermes", "profile", "ls"}},
		{bin: "oo", args: []string{"hermes", "profile", "show", "pro1"}},
		{bin: "oo", args: []string{"hermes", "cron", "ls", "--failing"}, check: func(t *testing.T, h *H, r *core.Result) {
			if Data(t, r)["count"].(json.Number).String() != "1" {
				t.Fatal("one failing job expected")
			}
		}},
		{bin: "oo", args: []string{"hermes", "cron", "doctor"}, check: func(t *testing.T, h *H, r *core.Result) {
			d := Data(t, r)
			if d["healthy"] != false || !strings.Contains(d["issues"].([]any)[0].(map[string]any)["reason"].(string), "model") {
				t.Fatalf("doctor should name the model problem: %v", d)
			}
		}},
		{bin: "oo", args: []string{"hermes", "cron", "pause", "cccc"}},
		{bin: "oo", args: []string{"hermes", "cron", "resume", "cccc"}},
		{bin: "oo", args: []string{"hermes", "skill", "ls", "--drift"}, check: func(t *testing.T, h *H, r *core.Result) {
			if Data(t, r)["drifted"].(json.Number).String() != "1" {
				t.Fatal("demo skill drifts")
			}
		}},
		{bin: "oo", args: []string{"hermes", "skill", "sync", "demo", "--from", "default", "--to", "pro1"}, check: func(t *testing.T, h *H, r *core.Result) {
			b, _ := os.ReadFile(h.path(".hermes", "profiles", "pro1", "skills", "cat", "demo", "SKILL.md"))
			if !strings.Contains(string(b), "v1") {
				t.Fatal("skill not synced")
			}
		}},
		{bin: "oo", args: []string{"hermes", "gateway", "status"}},
		{bin: "oo", args: []string{"hermes", "gateway", "reload"}, gate: true, check: func(t *testing.T, h *H, r *core.Result) {
			if !logHas(h, "reload --user reload hermes-gateway.service") {
				t.Fatal("the approved reload did not reach systemctl")
			}
		}},
		// publish
		{bin: "oo", args: []string{"publish", "ls"}},
		{bin: "oo", args: []string{"publish", "add", "demo2", "--dir", h.path("site-new")}, gate: true, check: func(t *testing.T, h *H, r *core.Result) {
			if !logHas(h, "oopuo add demo2") {
				t.Fatal("oopuo add not called")
			}
		}},
		{bin: "oo", args: []string{"publish", "add", "demo3", "--port", "9", "--tailnet"}, code: "NEEDS_APPROVAL", nogld: true},
		{bin: "oo", args: []string{"publish", "check", "demo2"}},
		{bin: "oo", args: []string{"publish", "add", "demo", "--dir", h.path("site-new")}, gate: true, nogld: true},
		{bin: "oo", args: []string{"publish", "rollback", "demo"}, gate: true, check: func(t *testing.T, h *H, r *core.Result) {
			b, _ := os.ReadFile(hostFile(h))
			if !strings.Contains(string(b), "site-old") {
				t.Fatalf("rollback should restore the old target: %s", b)
			}
		}},
		{bin: "oo", args: []string{"publish", "rm", "demo2"}, gate: true},
		// mail
		{bin: "oo", args: []string{"inbox", "--since", "2d"}, check: func(t *testing.T, h *H, r *core.Result) {
			d := Data(t, r)
			if d["count"].(json.Number).String() != "1" || d["whatsapp"].(map[string]any)["available"] != false {
				t.Fatalf("inbox: %v", d)
			}
		}},
		{bin: "oo", args: []string{"mail", "search", "quote"}},
		{bin: "oo", args: []string{"mail", "read", "me@x.test/INBOX/7", "--thread"}},
		{bin: "oo", args: []string{"mail", "draft", "--reply", "me@x.test/INBOX/7", "--body", f}, check: func(t *testing.T, h *H, r *core.Result) {
			if Data(t, r)["draft"] == "" {
				t.Fatal("no draft id")
			}
		}},
		{bin: "oo", args: []string{"mail", "send", "draft-000000"}, code: "NEEDS_APPROVAL", nogld: true},
		{bin: "oo", args: []string{"wa", "search", "hello"}, code: "DEPENDENCY_MISSING"},
		{bin: "oo", args: []string{"wa", "read", "chat1"}, code: "DEPENDENCY_MISSING"},
		// snapshots, plans, log, audit
		{bin: "oo", args: []string{"snap", "create", h.path("site-new"), "--label", "test"}},
		{bin: "oo", args: []string{"snap", "ls", h.path("site-new")}},
		{bin: "oo", args: []string{"snap", "diff", "s:nosuchsnap"}, code: "NOT_FOUND", nogld: true},
		{bin: "oo", args: []string{"plan", "ls"}},
		{bin: "oo", args: []string{"log", "--since", "1d", "--tier", "S,D"}, check: func(t *testing.T, h *H, r *core.Result) {
			if Data(t, r)["count"].(json.Number).String() == "0" {
				t.Fatal("the log must contain the S/D runs")
			}
		}},
		{bin: "oo", args: []string{"audit", "run", "--scope", "secrets"}},
		{bin: "oo", args: []string{"commands", "--format", "json"}, check: func(t *testing.T, h *H, r *core.Result) {
			if Data(t, r)["count"].(json.Number).String() != itoa(len(h.OO.Cmds)) {
				t.Fatal("oo commands count differs from the registry")
			}
		}},
		{bin: "oo", args: []string{"schema", "svc", "restart"}},
		{bin: "oo", args: []string{"completion", "zsh"}},
		{bin: "oo", args: []string{"doctor"}, check: func(t *testing.T, h *H, r *core.Result) {
			d := Data(t, r)
			var wa bool
			for _, x := range d["deps"].([]any) {
				m := x.(map[string]any)
				if m["name"] == "wa" && m["ok"] == false && m["fix"] != "" {
					wa = true
				}
			}
			if !wa {
				t.Fatal("doctor must report the missing wa with a fix")
			}
		}},
	}
}

func itoa(n int) string { b, _ := json.Marshal(n); return string(b) }
