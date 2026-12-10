# Setting up calsync on Windows

This guide starts from a Windows laptop with nothing installed. It takes about
15 minutes, most of it collecting your calendars' ICS links.

## 1. Open PowerShell

Press the **Windows key**, type **PowerShell** and open it. (In VS Code,
*Terminal → New Terminal* works too.)

## 2. Install Python and Git (once)

```powershell
winget install Python.Python.3.13
winget install Git.Git
```

Then **close PowerShell and open a new window**. Windows only notices newly
installed programs in new windows.

If `winget` is not recognised, install Python from python.org/downloads (tick
**"Add python.exe to PATH"** on the first screen) and Git from git-scm.com.

## 3. Download calsync and install it

```powershell
cd $HOME\Documents
git clone https://github.com/GregorMaxwell/Praxagentic-calander-consolidator
cd Praxagentic-calander-consolidator
py -m venv .venv
Set-ExecutionPolicy -Scope Process Bypass
.venv\Scripts\Activate.ps1
pip install -e ".[all]"
```

When it works, the prompt starts with `(.venv)`.

## 4. Run the set-up

```powershell
calsync setup
```

Follow the questions. Press **Enter** to accept the suggestion shown in
`[brackets]`. To paste a link into PowerShell, use **Ctrl+V** or right-click.

At the end, answer **Y** to "Keep your calendar in sync automatically" and
calsync adds a Windows scheduled task that syncs every 30 minutes while you
are signed in. No window pops up; results go to `calsync.log`.

## Coming back later

To add or change calendars, or to sync by hand:

```powershell
cd $HOME\Documents\Praxagentic-calander-consolidator
Set-ExecutionPolicy -Scope Process Bypass
.venv\Scripts\Activate.ps1
calsync setup        # or: calsync sync
```

To get the newest version of calsync: `git pull`, then
`pip install -e ".[all]"`.

## Common problems

| You see | What to do |
|---|---|
| `py` / `python` / `pip` "is not recognized" | Python isn't installed, or this window was opened before it was. Open a new PowerShell window. Still failing? Use the full path: `& "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe" -m venv .venv` |
| "running scripts is disabled on this system" | Run `Set-ExecutionPolicy -Scope Process Bypass` first (it only affects this window). |
| "The module '.venv' could not be loaded" | The `py -m venv .venv` step hasn't worked yet; do that first. |
| `calsync` "is not recognized" | The environment isn't active: run `.venv\Scripts\Activate.ps1`. |
| Two commands ran together, odd errors | Paste one command at a time and press Enter after each. |
| A calendar shows `FAILED` or `PROBLEM` | Run `calsync setup`, choose **c** to change that calendar and paste a fresh ICS link. |
| The scheduled sync stopped working | Open `calsync.log`. If it says a Microsoft sign-in is needed, run `calsync sync` once in PowerShell and sign in. |
| Stop automatic syncing | `calsync schedule --remove` |
