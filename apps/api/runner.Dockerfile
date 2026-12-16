# The local runner: crawls GeM, CPPP and Jharkhand and fetches GeM documents from a PC in India, and sends
# everything to the hosted backend. The portals refuse the hosted server (docs/deploy.md, "Local runner").
# Small on purpose: only sources/ and its three libraries, none of the backend.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /runner
COPY requirements-runner.txt .
RUN pip install -r requirements-runner.txt
COPY sources/ sources/

RUN useradd --create-home --uid 10001 runner
USER runner

CMD ["python", "-m", "sources.schedule"]
