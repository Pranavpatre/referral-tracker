# RefSort website. Build from the repository root:  docker build -t refsort .
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    REFERRAL_PLATFORM_HOME=/data \
    HOST=0.0.0.0 \
    PORT=8080

WORKDIR /app
# anthropic: Claude fit checks (optional; without credentials the basic keyword match is used).
# pillow: resizes profile photos and strips their hidden details.
# pypdf: reads resumes.
# cryptography: encrypts stored Gmail access when TOKEN_KEY is set.
RUN pip install --no-cache-dir "anthropic>=0.40" "cryptography>=42" "pillow>=11" "pypdf>=6" && useradd --create-home --uid 10001 refsort \
    && mkdir -p /data && chown refsort /data

# The server uses the skill's job-board fetcher, scorer (tracker.py) and fit rubric, so those are copied too.
COPY platform/ /app/platform/
COPY skills/referrals/scripts/ /app/skills/referrals/scripts/
COPY skills/referrals/references/ /app/skills/referrals/references/

USER refsort
VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request,os;urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/healthz',timeout=4)"
CMD ["python", "/app/platform/server.py"]
