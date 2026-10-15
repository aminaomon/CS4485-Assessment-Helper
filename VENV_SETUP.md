# Python environment setup

Run from the repository root. Use the same Python minor version across the team.

## Windows PowerShell

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

If activation is blocked, use `.\.venv\Scripts\python.exe` instead of `python`.

## macOS / Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Use a versioned interpreter, such as `py -3.14` or `python3.14`, if needed to
match the team. Reactivate `.venv` in each new terminal; only create it once.

## Updating and checking

After pulling changes to `requirements.txt`, activate `.venv` and run:

```text
python -m pip install -r requirements.txt
python -m pip check
```

Run `deactivate` to leave the environment. To rebuild it, deactivate, remove
only `.venv`, and repeat setup.

Keep `.venv` and `.env` local. Add shared dependencies to `requirements.txt`.
Its version ranges allow package versions to vary between installs; exact
version matching would require a pinned dependency file.

Continue with the [project setup](README.md#setup) for `.env` and PostgreSQL.
