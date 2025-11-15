
FROM python:3.11-slim
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY . .
EXPOSE 5000
ENV PORT=5000
CMD ["bash","-lc","python backend/server.py"]
