FROM python:3-slim
COPY web.py page.html /app/
RUN mkdir -p /shared/inbox && chown -R 1000:1000 /shared
USER 1000
CMD ["python3", "-I", "-u", "/app/web.py"]
