# Scripts

Local helper scripts for development and release checks.

## Privacy Check

Run this before any GitHub push:

```powershell
python scripts/privacy_check.py --root .
```

The script scans for common secret patterns and local runtime files such as databases, logs, caches, storage, uploads, and `.env` files.

Passing this script is not automatic permission to push. Report the result to the user and wait for confirmation before pushing.
