package core

import (
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"
)

// DepStatus is the state of one dependency on this host.
type DepStatus struct {
	Name   string `json:"name"`
	OK     bool   `json:"ok"`
	Path   string `json:"path,omitempty"`
	Detail string `json:"detail"`
	Fix    string `json:"fix,omitempty"`
	Used   string `json:"used_by,omitempty"`
}

var depUse = map[string]string{
	"oopuo":         "oo publish *",
	"mailgate":      "oo mail *, oo inbox, ce offer send, ce quotes import",
	"wa":            "oo wa *, oo inbox (WhatsApp half)",
	"blender":       "ce model build (.blend output)",
	"tailscale":     "oo host ping, oo status, oo audit",
	"git":           "oo repo *, oo status",
	"gh":            "oo gh *",
	"rsync":         "oo host copy, oo host sync",
	"ssh":           "oo host *",
	"systemctl":     "oo svc *",
	"journalctl":    "oo svc logs",
	"hermes":        "oo hermes *",
	"python3":       "oo py run, oo shot pdf",
	"chromium":      "oo shot, ce offer build (PDF), ce page build",
	"chromium-libs": "oo shot (needs LD_LIBRARY_PATH)",
	"pymupdf":       "oo shot pdf",
	"docker":        "oo svc show (containers)",
	"go":            "oo check --suite go",
	"pytest":        "oo check --suite pytest",
	"npm":           "oo check --suite npm",
}

// DepNames is every dependency doctor reports.
func DepNames() []string {
	var out []string
	for k := range depUse {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

func (e *Env) Chromium() (string, bool) {
	if v := e.Getenv("OO_TOOL_CHROMIUM"); v != "" {
		return v, fileExec(v)
	}
	home := e.Home
	pats := []string{
		filepath.Join(home, ".cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"),
		filepath.Join(home, ".cache/ms-playwright/chromium-*/chrome-linux64/chrome"),
	}
	for _, p := range pats {
		ms, _ := filepath.Glob(p)
		sort.Strings(ms)
		for i := len(ms) - 1; i >= 0; i-- {
			if fileExec(ms[i]) {
				return ms[i], true
			}
		}
	}
	return "", false
}

// PythonBin is the Hermes-managed interpreter used for helper scripts (always run with a clean env).
func (e *Env) PythonBin() (string, bool) {
	ms, _ := filepath.Glob(filepath.Join(e.Home, ".hermes/tools/python-*/bin/python3"))
	sort.Strings(ms)
	for i := len(ms) - 1; i >= 0; i-- {
		if fileExec(ms[i]) {
			return ms[i], true
		}
	}
	if p, err := exec.LookPath("python3"); err == nil {
		return p, true
	}
	return "", false
}

func CheckDep(e *Env, name string) DepStatus {
	d := DepStatus{Name: name, Used: depUse[name]}
	switch name {
	case "chromium":
		p, ok := e.Chromium()
		d.OK, d.Path = ok, p
		d.Detail = "headless chromium found"
		if !ok {
			d.Detail = "no Playwright chromium under ~/.cache/ms-playwright"
			d.Fix = "install Playwright chromium: python -m playwright install chromium (no sudo needed)"
		}
	case "chromium-libs":
		dir := e.Cfg.CE.ChromiumLibs
		st, err := os.Stat(dir)
		d.OK, d.Path = err == nil && st.IsDir(), dir
		d.Detail = "shared libraries present (set as LD_LIBRARY_PATH for chromium)"
		if !d.OK {
			d.Detail = "library directory missing: " + dir
			d.Fix = "restore ~/.local/share/chromium-deps or set [ce] chromium_libs in config.toml"
		}
	case "python3":
		p, ok := e.PythonBin()
		d.OK, d.Path, d.Detail = ok, p, "python interpreter found"
		if !ok {
			d.Detail, d.Fix = "no python3 on PATH", "install python3"
		}
	case "pymupdf":
		py, ok := e.PythonBin()
		if !ok {
			d.Detail, d.Fix = "no python interpreter", "install python3"
			break
		}
		r := Exec(ExecOpts{Name: py, Args: []string{"-c", "import pymupdf"}, Timeout: 20e9})
		d.OK, d.Path = r.Exit == 0, py
		d.Detail = "pymupdf importable"
		if !d.OK {
			d.Detail, d.Fix = "pymupdf is not importable", "uv pip install pymupdf into the Hermes python"
		}
	case "pytest":
		d.Detail = "run per venv"
		for name, p := range e.Cfg.Venvs {
			if fileExec(filepath.Join(e.Expand(p), "bin", "pytest")) {
				d.OK, d.Path, d.Detail = true, filepath.Join(e.Expand(p), "bin", "pytest"), "pytest in venv "+name
				break
			}
		}
		if !d.OK {
			d.Detail, d.Fix = "no configured venv has pytest", "pip install pytest in a venv listed under [venvs]"
		}
	default:
		p, ok := e.Tool(name)
		d.OK, d.Path = ok, p
		d.Detail = "found"
		if !ok {
			d.Detail = name + " not found on PATH or in ~/.local/bin"
			d.Fix = installHint(name)
		}
	}
	if !d.OK && d.Fix == "" {
		d.Fix = "install " + name
	}
	if strings.TrimSpace(d.Detail) == "" {
		d.Detail = "ok"
	}
	return d
}

func installHint(name string) string {
	switch name {
	case "blender":
		return "install Blender (e.g. snap/apt/flatpak or the portable tarball) and put `blender` on PATH; until then ce emits glb/obj/stl only"
	case "wa":
		return "install or restore the `wa` WhatsApp CLI into ~/.local/bin (not present on this host)"
	case "oopuo", "mailgate":
		return "restore ~/.local/bin/" + name
	case "gh":
		return "install the GitHub CLI and run `gh auth login`"
	case "tailscale":
		return "install tailscale"
	}
	return "install " + name
}
