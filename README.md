# Amrabad Tiger Reserve: File Management System

A private website that runs on your **Windows Server 2019** file server. It reads the
local folders you choose, builds a search index, and lets signed-in staff:

- **Search** by file name, folder name, and the text inside Word, PowerPoint, PDF and text files
- Open the separate sections: **Photos** (thumbnail grid), **Plans**, **PPTs**, **Brief Notes**
- **Browse** the server folders exactly as they are on disk
- **Preview** photos, PDFs, Word, Excel and PowerPoint files in the browser, and **download** any file
  (install the free **LibreOffice** on the server for exact-layout Word/PowerPoint previews; optional)
- Filter by year, sort by date, name or size
- Admins can **re-scan** the folders and see an **activity log** (sign-ins, views, downloads, with IP address)

The website only **reads** your files. It never moves, changes or deletes anything on the server.

```
 Office PCs ──(LAN)──► http://SERVER-IP:8080 ─┐
                                              ├─► app.py (this app) ──► D:\ATR Files\...
 Outside   ──(HTTPS)─► https://your-domain ───┘   via Caddy (HTTPS)
```

---

## 1. Install (once, on the server)

1. Install **Python 3.11 or newer** from python.org. During setup tick **"Add python.exe to PATH"**.
2. Copy this whole `atr-fms` folder to the server, for example to `C:\ATR-FMS`.
3. Open **Command Prompt as Administrator**, then:
   ```bat
   cd C:\ATR-FMS
   install.bat
   ```

## 2. Point it at your folders

`config.ini` is already set to your **FTP server's address** (`ftp://…:21/`, in the `roots` list). The site only
lists and downloads files over FTP; it never uploads, renames or deletes anything there.

**Save the FTP sign-in** (on the server, once). The password is typed here, not written in
`config.ini`; it is stored in `data\secrets.ini`, so make sure only administrators can open the
`C:\ATR-FMS` folder:

```bat
venv\Scripts\python manage.py ftp-login FTP-SERVER-IP
venv\Scripts\python manage.py ftp-test
```

`ftp-test` should print `OK` for the FTP line. If it fails, check the username/password and
that this machine can reach port 21 on the FTP server.

- **Only part of the FTP site?** Add the folder to the address, one line each, e.g.
  `ftp://FTP-SERVER-IP:21/office files` and `ftp://FTP-SERVER-IP:21/atr-database`.
- **Use encryption if you can.** Plain FTP sends the password and files unencrypted. If the
  FTP server supports TLS (FileZilla Server and IIS FTP both do), change `ftp://` to
  `ftps://` and run `ftp-test` again. If you can't use FTPS, install this website on a machine
  in the **same office network** as the FTP server, so FTP traffic never crosses the internet.
- Give the website its **own FTP account with read-only permission**.
- Content search (words inside documents) downloads each Word/PowerPoint/PDF once while indexing.
  The first scan of a large FTP site can take a while; later scans only read new or changed files.

**Other kinds of folders also work** in `roots`: a network share (`\\SERVER\Share\Folder`;
mapped drive letters like `D:` don't work for a service, run `net use` to find the full path)
or a local folder (`E:\Data`). You can mix them.

To try the demo files instead, put `./sample_files` in the list.

**How files are sorted into sections.** A file goes into a section when any of its folder
names contains one of that section's keywords (for example a folder called `Photos` or
`Camera Trap 2024` goes to **Photos**; `Management Plan` or `Maps` goes to **Plans**).
If no folder matches, the file type decides (`.jpg` to Photos, `.pptx` to PPTs, `.docx`
and `.pdf` to Brief Notes). You can change the keywords and file types in the
`[category:...]` blocks of `config.ini`, then restart.

The **secret key** that protects sign-in cookies is created automatically on first start
(in `data\secret.key`). Nothing to do here.

## 3. Create user accounts

```bat
venv\Scripts\python manage.py adduser admin --admin
venv\Scripts\python manage.py adduser ranger.mannanur
```

You are asked to type the password on the server (it is never shown or stored in plain
text). Other commands: `manage.py users`, `manage.py deluser NAME`, and
`manage.py adduser NAME` again to reset a password.

- **viewer** (default): search, preview, download
- **admin**: also re-scan folders and see the activity log

## 4. Start it and use it in the office

```bat
run.bat
```

The first scan starts right away (large drives may take several minutes; the site
works while it runs). Then on any office PC open **http://SERVER-IP:8080**.

Allow the port through Windows Firewall (Administrator Command Prompt):

```bat
netsh advfirewall firewall add rule name="ATR FMS (LAN)" dir=in action=allow protocol=TCP localport=8080 remoteip=localsubnet
```

New and changed files are picked up automatically every 30 minutes
(`rescan_minutes` in `config.ini`), or straight away with **Index & activity → Re-scan**.

## 5. Keep it running after a reboot (Windows service)

1. Download **NSSM** (nssm.cc) and copy `nssm.exe` to `C:\ATR-FMS`.
2. In an Administrator Command Prompt:
   ```bat
   cd C:\ATR-FMS
   nssm install ATR-FMS "C:\ATR-FMS\venv\Scripts\python.exe" "C:\ATR-FMS\app.py"
   nssm set ATR-FMS AppDirectory C:\ATR-FMS
   nssm set ATR-FMS AppStdout C:\ATR-FMS\data\service.log
   nssm set ATR-FMS AppStderr C:\ATR-FMS\data\service.log
   nssm start ATR-FMS
   ```
**Network shares only (not needed for FTP):** which account the service runs as matters. By default it runs as
*Local System*, which can read local drives but usually **cannot** read a network share.
When your folders are on another machine (UNC paths), run the service as an account
that has **read** access to that share:

- Ask your IT admin for a dedicated account, for example `ATR\svc-filesite` (domain) or a local
  account with the same name and password on both machines (workgroup). Give it **Read**
  permission on the share and on the two folders. It does not need write access.
- In `services.msc`, open **ATR-FMS → Properties → Log On → This account**, enter that account
  and its password there, then restart the service. (Or type on the server:
  `nssm set ATR-FMS ObjectName ACCOUNT PASSWORD`.) Never put this password in `config.ini`.
- Check it worked: **Index & activity** on the site shows the file count. If it says
  "Folder not reachable", the account can't see the share or the path is wrong.

## 6. Access from outside the office (HTTPS on your public IP)

Never open port 8080 to the internet directly: passwords would travel unencrypted.
Put **Caddy** in front. It adds HTTPS and forwards visitors to the app.

**Step 1: forward ports on the office router.** Forward **TCP 80 and 443** from the public
IP to the server's local IP (your network admin or internet provider can do this).

**Step 2: choose how people will type the address.**

- **Option A, recommended: a free name for your public IP.** Go to **duckdns.org**, sign in,
  create a name such as `amrabad-atr` and enter your public IP. Staff then open
  `https://amrabad-atr.duckdns.org`. Browsers trust it (no warnings) and the certificate
  renews itself. You can switch to an official domain (e.g. `files.amrabadtiger.in`) later
  by changing one line.
- **Option B: the bare IP**, `https://YOUR-PUBLIC-IP`. Still encrypted, but each browser shows
  a certificate warning the first time, which staff must click past. Use the second block in
  `Caddyfile`.

**Step 3: install Caddy.**

1. Download `caddy.exe` for Windows (caddyserver.com/download) into `C:\ATR-FMS`.
2. Edit `Caddyfile`: put your DuckDNS name (Option A) or your public IP (Option B).
3. In `config.ini` set `host = 127.0.0.1` and `secure_cookies = true`, then restart ATR-FMS
   (`nssm restart ATR-FMS`). Office PCs then use the same `https://` address.
4. Open the firewall and install Caddy as a service:
   ```bat
   netsh advfirewall firewall add rule name="ATR FMS (HTTPS)" dir=in action=allow protocol=TCP localport=80,443
   nssm install ATR-Caddy "C:\ATR-FMS\caddy.exe" run --config "C:\ATR-FMS\Caddyfile"
   nssm set ATR-Caddy AppDirectory C:\ATR-FMS
   nssm start ATR-Caddy
   ```
5. Test from a phone on mobile data (not office Wi-Fi).

If office PCs can't open the public address from inside the office (some routers don't
allow it), they can keep using `http://SERVER-IP:8080` instead: set `host = 0.0.0.0` and keep
`secure_cookies = false` in that case.

### Security built in
- Every page and file needs a sign-in; passwords are stored as salted hashes
- 10 wrong passwords from one IP blocks that IP for 10 minutes
- Sign-ins expire after 8 hours (`session_minutes`)
- Files are served only from the configured folders (no `..\` tricks)
- Activity log of sign-ins, failed sign-ins, views and downloads
- Read-only: the site cannot change or delete server files (local, network share or FTP)
- FTP password kept out of `config.ini` (in `data\secrets.ini`, or `ATR_FTP_USER` / `ATR_FTP_PASSWORD` environment variables)

Keep Windows updated, use strong passwords, and remove accounts of staff who leave.

## Trying it with the sample files

The `sample_files` folder holds made-up demo files (marked SAMPLE). To try the site on
any PC: run `install.bat`, then `venv\Scripts\python manage.py adduser admin --admin`,
then `run.bat`, and open http://localhost:8080.

## Files in this folder

| File | Purpose |
|---|---|
| `app.py` | The web app and file indexer |
| `config.example.ini` / `config.ini` | Settings: folders, sections, port, security |
| `manage.py` | User accounts, FTP sign-in and test, manual re-scan |
| `sources.py` | Reads local folders, network shares and FTP/FTPS (read-only) |
| `static/` | Website pages, styles and logo |
| `install.bat`, `run.bat` | Windows setup and start |
| `Caddyfile` | HTTPS for outside access |
| `make_samples.py`, `sample_files/` | Demo data (safe to delete) |
| `data/` | Created at runtime: search index, thumbnails, users (back this up) |
