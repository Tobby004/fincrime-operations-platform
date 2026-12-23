FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src ./src
COPY data ./data
ENV HOST=0.0.0.0 PORT=5001
EXPOSE 5001
CMD ["python", "src/app.py"]
