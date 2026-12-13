FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HABITUS_DATA=/var/lib/habitus
WORKDIR /app
COPY pyproject.toml requirements.lock ./
COPY habitus/ habitus/
COPY seed_demo.py generate.py ./
RUN python -m pip install --no-cache-dir -c requirements.lock . \
    && useradd --system --create-home --home-dir /var/lib/habitus habitus
USER habitus
VOLUME ["/var/lib/habitus"]
HEALTHCHECK --interval=30s --timeout=8s CMD python -c "from habitus.config import load; import http.client; c=load(); r=http.client.HTTPConnection(c.host,c.port,timeout=5); r.request('GET','/api/snapshot'); assert r.getresponse().status==200"
CMD ["hab","serve"]
