# cadwin — AutoCAD PoC host (Keith's laptop)

- Host: laptop-van6cfnq, Tailscale 100.74.99.20, user `keith`, Win 11 Home, i7-8550U, 8 GB.
- Access: `ssh cadwin` (key ~/.ssh/id_ed25519_cadwin; Win32-OpenSSH 10.4 MSI; firewall rule `hermes-ssh` allows only 100.68.94.38). Default shell = cmd.
- Installed: AutoCAD LT 2022/2023/2024 only (no full AutoCAD / suite). Each has accoreconsole.exe.
- Network: on nano's iPhone hotspot; ~230 ms from hermeslocal, ~22 ms from nano's Mac.

## PoC 2026-10-28: PASS
`accoreconsole.exe` (LT 2024, ACADVER 24.3, PRODUCT "AutoCAD LT") headless over SSH:
- poc/test.scr: LINE/CIRCLE/TEXT + AutoLISP (open/write-line/ssget/getvar) + SAVEAS 2018 + DXFOUT -> out.dwg, out.dxf, report.txt (entities=6).
- poc/plot.scr: -PLOT via "PublishToWeb PNG.pc3", monochrome.ctb, extents/fit -> out.png (1600x1280).
- Run: `ssh cadwin '"C:\Program Files\Autodesk\AutoCAD LT 2024\accoreconsole.exe" /i <dwg> /s <scr> /l en-US'`; pipe output through `tr -d '\000'`.
- Work dir on host: C:\hermes\poc. scp paths as C:/hermes/poc/...
