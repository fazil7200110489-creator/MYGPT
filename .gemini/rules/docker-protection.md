---
description: Strict protection of production Docker and Docker Compose files
globs: ["*Dockerfile*", "*docker-compose*"]
alwaysApply: true
---

# Production Docker Protection Rule

Under NO circumstances modify, edit, rename, move, reformat, or delete:
- `docker-compose.yml`
- `docker-compose.*.yml`
- `backend/Dockerfile`
- `frontend/Dockerfile`
- Any `Dockerfile` across the repository
- `.dockerignore`

These files are frozen production server setup files. All application code must adapt to these configurations. Never touch them.

