FROM python:3.12-slim

# The versions live in requirements.txt so the image and a local test run
# install the same thing; repeating them here is how they drift (#675).
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt \
    && useradd --create-home --uid 10001 feedback \
    && mkdir -p /data && chown feedback:feedback /data

WORKDIR /app
COPY app.py /app/app.py
COPY static /app/static
# COPY preserves the source's permission bits, and a checkout copied from a
# machine that does not have them (Windows, an scp of a 0700 directory) then
# produces an image whose own unprivileged user cannot read its own pages.
RUN chmod -R a+rX /app/static /app/app.py

USER feedback
ENV DATA_DIR=/data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3).status==200 else 1)"

# X-Forwarded-For is believed only from the addresses in FORWARDED_ALLOW_IPS
# (uvicorn reads it; unset, that is this container alone). Believing it from
# anyone would let a sender pick its own rate-limit bucket.
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
