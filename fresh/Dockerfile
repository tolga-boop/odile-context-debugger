FROM python:3.9.25-slim@sha256:2d97f6910b16bd338d3060f261f53f144965f755599aab1acda1e13cf1731b1b
RUN python -m pip install --no-cache-dir pytz==2026.2 sqlparse==0.5.5 asgiref==3.11.1
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1
WORKDIR /case
