# One image, one link: the React app is built here and served by Django, so the
# app and its API share an origin and the session cookie needs no custom domain.
# See config/settings.py, "One link". Used by render.yaml; any Docker host works.

# 1. Build the frontend. tokens.css lives at the repo root, so the build runs
#    from a copy of the whole repo, not just frontend/.
FROM node:24-slim AS frontend
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./frontend/
RUN cd frontend && npm ci
COPY tokens.css ./
COPY frontend ./frontend
# Same origin: the API is wherever the page came from.
ENV VITE_API_URL=/api
RUN cd frontend && npm run build

# 2. The Django app, serving the API and the built frontend.
FROM python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FRONTEND_DIST=/app/frontend/dist
WORKDIR /app
COPY backend/requirements.txt ./backend/
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend ./backend
COPY --from=frontend /app/frontend/dist ./frontend/dist
COPY deploy/start.sh ./deploy/start.sh
# collectstatic reads settings, which need these to exist; the real values
# come from the host at run time.
RUN cd backend && SECRET_KEY=build DATABASE_URL=sqlite:////tmp/build.sqlite3 \
    python manage.py collectstatic --noinput
EXPOSE 8000
CMD ["sh", "deploy/start.sh"]
