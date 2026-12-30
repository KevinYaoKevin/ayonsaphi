FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir Flask pymongo paho-mqtt gunicorn
COPY api ./api
EXPOSE 5000
CMD ["python", "-m", "api.server", "--port", "5000", "--mqtt-host", "mosquitto"]
