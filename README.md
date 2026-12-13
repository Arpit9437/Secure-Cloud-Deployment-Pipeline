# Automated Secure Cloud Deployment

A small FastAPI service deployed through a security-gated GitHub Actions pipeline to a single-node K3s cluster on AWS EC2.

See [DevSecOps_Implementation_Manual.md](./DevSecOps_Implementation_Manual.md) for the complete implementation and validation runbook.

## Local development

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pytest -q
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## API routes

- `GET /`
- `GET /health`
- `GET /version`

The application runs as UID/GID 10001, and deployed containers use digest-pinned GHCR images.
