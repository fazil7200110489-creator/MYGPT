# MYGPT — Development & Production Safety Rules

## 1. MANDATORY RULE: NEVER TOUCH DOCKER OR DOCKER COMPOSE FILES

> [!CAUTION]
> **STRICT ENFORCEMENT: FROZEN PRODUCTION INFRASTRUCTURE**
> Never, under any circumstances, modify, edit, rename, move, reformat, or delete any Docker or Docker Compose files in this repository.

### Protected Files:
- `docker-compose.yml` (and any `docker-compose.*.yml`)
- `backend/Dockerfile`
- `frontend/Dockerfile`
- Any `Dockerfile` in any directory
- `.dockerignore`

### Reason:
These files are production server setup files specifically configured and hardened for the target production server deployment. 

### Development Rules:
1. **Zero Modifications**: Do not alter build contexts, port allocations, environment variables, volume mounts, entrypoints, base images, or dependency installation commands in any Docker-related file.
2. **Adapt Application Code**: All backend and frontend code, paths, and configurations must conform to the existing Docker setup, never the reverse.
3. **No Overwrites**: Automated scripts, migration tools, or agents must treat all Docker and Compose files as strictly read-only.

