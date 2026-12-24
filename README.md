# Exam Mind

## Run locally

Set `DJANGO_SECRET_KEY` to a new, private value before starting Django. For
example, in PowerShell:

```powershell
$env:DJANGO_SECRET_KEY = (python -c "import secrets; print(secrets.token_urlsafe(50))")
python manage.py runserver
```

Do not commit the secret key or place it in source control.
