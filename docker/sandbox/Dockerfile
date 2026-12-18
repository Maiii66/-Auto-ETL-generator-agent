FROM python:3.12-slim

RUN pip install --no-cache-dir pandas numpy

RUN useradd -m -u 1000 sandbox
WORKDIR /app
COPY sandbox_entry.py /app/sandbox_entry.py
RUN chown -R sandbox:sandbox /app

USER sandbox
ENTRYPOINT ["python", "/app/sandbox_entry.py"]
