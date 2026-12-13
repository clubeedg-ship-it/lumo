package core

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"
)

// ---------- handles (h:) ----------

func (e *Env) dir(sub string) string {
	d := filepath.Join(e.StateDir, sub)
	_ = os.MkdirAll(d, 0o700)
	return d
}

// PutHandle stores content-addressed bytes and returns the h: handle and path.
func (e *Env) PutHandle(b []byte) (string, string, error) {
	sum := sha256.Sum256(b)
	full := hex.EncodeToString(sum[:])
	p := filepath.Join(e.dir("handles"), full)
	if _, err := os.Stat(p); err != nil {
		if err := os.WriteFile(p, b, 0o600); err != nil {
			return "", "", err
		}
	}
	return "h:" + full[:10], p, nil
}

func (e *Env) resolvePrefix(sub, prefix string) (string, *Err) {
	if len(prefix) < 6 {
		return "", NotFound("handle %q too short", prefix)
	}
	ms, _ := filepath.Glob(filepath.Join(e.dir(sub), prefix+"*"))
	var keep []string
	for _, m := range ms {
		if !strings.HasSuffix(m, ".tmp") {
			keep = append(keep, m)
		}
	}
	switch len(keep) {
	case 0:
		return "", NotFound("no such handle %s in %s", prefix, sub)
	case 1:
		return keep[0], nil
	}
	return "", Usage("handle prefix %s is ambiguous", prefix)
}

// ResolveFile turns a path or h: handle into a readable path.
func (e *Env) ResolveFile(arg string) (string, *Err) {
	if strings.HasPrefix(arg, "h:") {
		return e.resolvePrefix("handles", arg[2:])
	}
	return e.Expand(arg), nil
}

func (e *Env) ReadArg(arg string) ([]byte, *Err) {
	p, e2 := e.ResolveFile(arg)
	if e2 != nil {
		return nil, e2
	}
	b, err := os.ReadFile(p)
	if err != nil {
		if os.IsNotExist(err) {
			return nil, NotFound("%s does not exist", arg)
		}
		return nil, E("IO", err.Error(), "")
	}
	return b, nil
}

// ---------- run log (r:) ----------

type LogEntry struct {
	ID     string   `json:"id"`
	TS     string   `json:"ts"`
	Cmd    string   `json:"cmd"`
	Argv   []string `json:"argv"`
	Tier   string   `json:"tier"`
	OK     bool     `json:"ok"`
	Code   string   `json:"code,omitempty"`
	Exit   int      `json:"exit"`
	DurMS  int64    `json:"dur_ms"`
	Snap   string   `json:"snap,omitempty"`
	Plan   string   `json:"plan,omitempty"`
	DryRun bool     `json:"dry_run,omitempty"`
	Cwd    string   `json:"cwd,omitempty"`
	Bin    string   `json:"bin"`
}

func (e *Env) LogPath() string { return filepath.Join(e.dir("."), "log.jsonl") }

func (e *Env) AppendLog(le *LogEntry) error {
	le.TS = e.Now().UTC().Format(time.RFC3339)
	sum := sha256.Sum256([]byte(fmt.Sprintf("%s|%s|%v|%d", le.TS, le.Cmd, le.Argv, time.Now().UnixNano())))
	le.ID = "r:" + hex.EncodeToString(sum[:])[:10]
	b, _ := json.Marshal(le)
	f, err := os.OpenFile(e.LogPath(), os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o600)
	if err != nil {
		return err
	}
	defer f.Close()
	_, err = f.Write(append(b, '\n'))
	return err
}

func (e *Env) ReadLog() ([]LogEntry, error) {
	b, err := os.ReadFile(e.LogPath())
	if err != nil {
		if os.IsNotExist(err) {
			return nil, nil
		}
		return nil, err
	}
	var out []LogEntry
	for _, ln := range strings.Split(string(b), "\n") {
		if strings.TrimSpace(ln) == "" {
			continue
		}
		var le LogEntry
		if json.Unmarshal([]byte(ln), &le) == nil {
			out = append(out, le)
		}
	}
	return out, nil
}

// RedactArgv hides values that look like secrets.
func RedactArgv(argv []string) []string {
	out := make([]string, len(argv))
	for i, a := range argv {
		l := strings.ToLower(a)
		if strings.Contains(l, "token=") || strings.Contains(l, "password=") || strings.Contains(l, "secret=") || strings.Contains(l, "api_key=") {
			if k := strings.Index(a, "="); k >= 0 {
				a = a[:k+1] + "***"
			}
		}
		out[i] = a
	}
	return out
}

// ---------- plans (p:) ----------

type Plan struct {
	ID           string   `json:"id"`
	Created      string   `json:"created"`
	Cmd          string   `json:"cmd"`
	Tier         string   `json:"tier"`
	Argv         []string `json:"argv"`
	Cwd          string   `json:"cwd"`
	Preview      any      `json:"preview"`
	Precondition string   `json:"precondition"`
	Status       string   `json:"status"` // pending | applied | refused
	AppliedAt    string   `json:"applied_at,omitempty"`
}

func (e *Env) SavePlan(p *Plan) error {
	if p.ID == "" {
		sum := sha256.Sum256([]byte(fmt.Sprintf("%s|%v|%s|%d", p.Cmd, p.Argv, p.Precondition, time.Now().UnixNano())))
		full := hex.EncodeToString(sum[:])
		p.ID = "p:" + full[:10]
		p.Created = e.Now().UTC().Format(time.RFC3339)
		p.Status = "pending"
	}
	b, _ := json.MarshalIndent(p, "", " ")
	return os.WriteFile(filepath.Join(e.dir("plans"), p.ID[2:]+".json"), b, 0o600)
}

func (e *Env) LoadPlan(id string) (*Plan, error) {
	id = strings.TrimPrefix(id, "p:")
	ms, _ := filepath.Glob(filepath.Join(e.dir("plans"), id+"*.json"))
	if len(ms) == 0 {
		return nil, NotFound("no such plan p:%s", id)
	}
	if len(ms) > 1 {
		return nil, Usage("plan prefix %s is ambiguous", id)
	}
	b, err := os.ReadFile(ms[0])
	if err != nil {
		return nil, E("IO", err.Error(), "")
	}
	var p Plan
	if err := json.Unmarshal(b, &p); err != nil {
		return nil, E("IO", "corrupt plan: "+err.Error(), "")
	}
	return &p, nil
}

func (e *Env) ListPlans() ([]Plan, error) {
	ms, _ := filepath.Glob(filepath.Join(e.dir("plans"), "*.json"))
	var out []Plan
	for _, m := range ms {
		b, err := os.ReadFile(m)
		if err != nil {
			continue
		}
		var p Plan
		if json.Unmarshal(b, &p) == nil {
			out = append(out, p)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Created > out[j].Created })
	return out, nil
}

// ---------- snapshots (s:) ----------

type SnapFile struct {
	Rel  string `json:"rel"`
	Mode uint32 `json:"mode"`
	Size int64  `json:"size"`
	SHA  string `json:"sha"`
	Link string `json:"link,omitempty"`
}
type SnapEntry struct {
	Path  string     `json:"path"`
	Kind  string     `json:"kind"` // file | dir | missing
	Idx   int        `json:"idx"`
	Files []SnapFile `json:"files,omitempty"`
}
type SnapManifest struct {
	ID      string      `json:"id"`
	Label   string      `json:"label,omitempty"`
	Created string      `json:"created"`
	Cmd     string      `json:"cmd,omitempty"`
	Entries []SnapEntry `json:"entries"`
	Bytes   int64       `json:"bytes"`
}

const snapMaxBytes = 1 << 30

var snapSkip = map[string]bool{".git": true, "node_modules": true, ".venv": true, "__pycache__": true}

func (e *Env) SnapRoot(id string) string { return filepath.Join(e.dir("snaps"), id) }

// CreateSnap copies the given paths into the snapshot store.
func (e *Env) CreateSnap(paths []string, label, cmd string) (*SnapManifest, error) {
	tmp := filepath.Join(e.dir("snaps"), fmt.Sprintf(".new-%d", time.Now().UnixNano()))
	if err := os.MkdirAll(tmp, 0o700); err != nil {
		return nil, E("IO", err.Error(), "")
	}
	m := &SnapManifest{Label: label, Cmd: cmd, Created: e.Now().UTC().Format(time.RFC3339)}
	for i, raw := range paths {
		p, err := filepath.Abs(e.Expand(raw))
		if err != nil {
			os.RemoveAll(tmp)
			return nil, E("IO", err.Error(), "")
		}
		ent := SnapEntry{Path: p, Idx: i}
		st, err := os.Lstat(p)
		switch {
		case err != nil:
			ent.Kind = "missing"
		case st.IsDir():
			ent.Kind = "dir"
			base := filepath.Join(tmp, fmt.Sprint(i))
			err = filepath.WalkDir(p, func(q string, d os.DirEntry, werr error) error {
				if werr != nil {
					return werr
				}
				if d.IsDir() && snapSkip[d.Name()] && q != p {
					return filepath.SkipDir
				}
				rel, _ := filepath.Rel(p, q)
				if d.IsDir() {
					return os.MkdirAll(filepath.Join(base, rel), 0o700)
				}
				info, err := d.Info()
				if err != nil {
					return err
				}
				f := SnapFile{Rel: rel, Mode: uint32(info.Mode().Perm()), Size: info.Size()}
				if info.Mode()&os.ModeSymlink != 0 {
					l, _ := os.Readlink(q)
					f.Link = l
					ent.Files = append(ent.Files, f)
					return nil
				}
				if !info.Mode().IsRegular() {
					return nil
				}
				m.Bytes += info.Size()
				if m.Bytes > snapMaxBytes {
					return E("SNAP_TOO_LARGE", "snapshot would exceed 1 GiB", "snapshot a narrower path")
				}
				sum, err := copyFile(q, filepath.Join(base, rel), info.Mode().Perm())
				if err != nil {
					return err
				}
				f.SHA = sum
				ent.Files = append(ent.Files, f)
				return nil
			})
			if err != nil {
				os.RemoveAll(tmp)
				if ee, ok := err.(*Err); ok {
					return nil, ee
				}
				return nil, E("IO", err.Error(), "")
			}
		default:
			ent.Kind = "file"
			m.Bytes += st.Size()
			if m.Bytes > snapMaxBytes {
				os.RemoveAll(tmp)
				return nil, E("SNAP_TOO_LARGE", "snapshot would exceed 1 GiB", "snapshot a narrower path")
			}
			sum, err := copyFile(p, filepath.Join(tmp, fmt.Sprint(i)), st.Mode().Perm())
			if err != nil {
				os.RemoveAll(tmp)
				return nil, E("IO", err.Error(), "")
			}
			ent.Files = []SnapFile{{Rel: ".", Mode: uint32(st.Mode().Perm()), Size: st.Size(), SHA: sum}}
		}
		m.Entries = append(m.Entries, ent)
	}
	mb, _ := json.Marshal(m)
	sum := sha256.Sum256(append(mb, []byte(fmt.Sprint(time.Now().UnixNano()))...))
	m.ID = "s:" + hex.EncodeToString(sum[:])[:10]
	mb, _ = json.MarshalIndent(m, "", " ")
	if err := os.WriteFile(filepath.Join(tmp, "manifest.json"), mb, 0o600); err != nil {
		os.RemoveAll(tmp)
		return nil, E("IO", err.Error(), "")
	}
	if err := os.Rename(tmp, e.SnapRoot(m.ID[2:])); err != nil {
		os.RemoveAll(tmp)
		return nil, E("IO", err.Error(), "")
	}
	return m, nil
}

func copyFile(src, dst string, mode os.FileMode) (string, error) {
	if err := os.MkdirAll(filepath.Dir(dst), 0o700); err != nil {
		return "", err
	}
	in, err := os.Open(src)
	if err != nil {
		return "", err
	}
	defer in.Close()
	out, err := os.OpenFile(dst, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, mode|0o200)
	if err != nil {
		return "", err
	}
	defer out.Close()
	h := sha256.New()
	if _, err := io.Copy(io.MultiWriter(out, h), in); err != nil {
		return "", err
	}
	return hex.EncodeToString(h.Sum(nil)), nil
}

func (e *Env) LoadSnap(id string) (*SnapManifest, string, error) {
	id = strings.TrimPrefix(id, "s:")
	if len(id) < 6 {
		return nil, "", NotFound("snapshot id too short")
	}
	ms, _ := filepath.Glob(filepath.Join(e.dir("snaps"), id+"*"))
	if len(ms) != 1 {
		if len(ms) == 0 {
			return nil, "", NotFound("no such snapshot s:%s", id)
		}
		return nil, "", Usage("snapshot prefix %s is ambiguous", id)
	}
	b, err := os.ReadFile(filepath.Join(ms[0], "manifest.json"))
	if err != nil {
		return nil, "", E("IO", err.Error(), "")
	}
	var m SnapManifest
	if err := json.Unmarshal(b, &m); err != nil {
		return nil, "", E("IO", err.Error(), "")
	}
	return &m, ms[0], nil
}

func (e *Env) ListSnaps() ([]SnapManifest, error) {
	ds, _ := os.ReadDir(e.dir("snaps"))
	var out []SnapManifest
	for _, d := range ds {
		if !d.IsDir() || strings.HasPrefix(d.Name(), ".") {
			continue
		}
		b, err := os.ReadFile(filepath.Join(e.SnapRoot(d.Name()), "manifest.json"))
		if err != nil {
			continue
		}
		var m SnapManifest
		if json.Unmarshal(b, &m) == nil {
			out = append(out, m)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Created > out[j].Created })
	return out, nil
}

// RestoreSnap puts the snapshot content back. Callers snapshot the current state first.
func (e *Env) RestoreSnap(m *SnapManifest, root string) ([]string, error) {
	var restored []string
	for _, ent := range m.Entries {
		src := filepath.Join(root, fmt.Sprint(ent.Idx))
		switch ent.Kind {
		case "missing":
			if err := os.RemoveAll(ent.Path); err != nil {
				return restored, E("IO", err.Error(), "")
			}
		case "file":
			f := ent.Files[0]
			if _, err := copyFile(src, ent.Path, os.FileMode(f.Mode)); err != nil {
				return restored, E("IO", err.Error(), "")
			}
		case "dir":
			want := map[string]bool{}
			for _, f := range ent.Files {
				want[f.Rel] = true
			}
			_ = os.MkdirAll(ent.Path, 0o755)
			// remove files not in snapshot (never descend into skipped dirs)
			var drop []string
			_ = filepath.WalkDir(ent.Path, func(q string, d os.DirEntry, err error) error {
				if err != nil {
					return nil
				}
				if d.IsDir() {
					if snapSkip[d.Name()] && q != ent.Path {
						return filepath.SkipDir
					}
					return nil
				}
				rel, _ := filepath.Rel(ent.Path, q)
				if !want[rel] {
					drop = append(drop, q)
				}
				return nil
			})
			for _, q := range drop {
				_ = os.Remove(q)
			}
			for _, f := range ent.Files {
				dst := filepath.Join(ent.Path, f.Rel)
				if f.Link != "" {
					_ = os.Remove(dst)
					_ = os.MkdirAll(filepath.Dir(dst), 0o755)
					_ = os.Symlink(f.Link, dst)
					continue
				}
				if _, err := copyFile(filepath.Join(src, f.Rel), dst, os.FileMode(f.Mode)); err != nil {
					return restored, E("IO", err.Error(), "")
				}
			}
		}
		restored = append(restored, ent.Path)
	}
	return restored, nil
}

// SnapDiff compares a manifest entry set with another manifest or the live disk.
type SnapChange struct {
	Path   string `json:"path"`
	Change string `json:"change"` // added | removed | changed
}

func fileMap(ent SnapEntry) map[string]string {
	m := map[string]string{}
	for _, f := range ent.Files {
		m[filepath.Join(ent.Path, f.Rel)] = f.SHA + f.Link
	}
	return m
}

func liveMap(ent SnapEntry) map[string]string {
	m := map[string]string{}
	st, err := os.Lstat(ent.Path)
	if err != nil {
		return m
	}
	if !st.IsDir() {
		m[ent.Path] = FileSHA(ent.Path)
		return m
	}
	_ = filepath.WalkDir(ent.Path, func(q string, d os.DirEntry, err error) error {
		if err != nil {
			return nil
		}
		if d.IsDir() {
			if snapSkip[d.Name()] && q != ent.Path {
				return filepath.SkipDir
			}
			return nil
		}
		if d.Type()&os.ModeSymlink != 0 {
			l, _ := os.Readlink(q)
			m[q] = l
			return nil
		}
		m[q] = FileSHA(q)
		return nil
	})
	return m
}

func DiffMaps(a, b map[string]string) []SnapChange {
	var out []SnapChange
	for p, s := range b {
		if o, ok := a[p]; !ok {
			out = append(out, SnapChange{p, "added"})
		} else if o != s {
			out = append(out, SnapChange{p, "changed"})
		}
	}
	for p := range a {
		if _, ok := b[p]; !ok {
			out = append(out, SnapChange{p, "removed"})
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Path < out[j].Path })
	return out
}

func (e *Env) SnapDiff(a, b *SnapManifest) []SnapChange {
	am, bm := map[string]string{}, map[string]string{}
	for _, ent := range a.Entries {
		for k, v := range fileMap(ent) {
			am[k] = v
		}
	}
	if b == nil {
		for _, ent := range a.Entries {
			for k, v := range liveMap(ent) {
				bm[k] = v
			}
		}
	} else {
		for _, ent := range b.Entries {
			for k, v := range fileMap(ent) {
				bm[k] = v
			}
		}
	}
	return DiffMaps(am, bm)
}
