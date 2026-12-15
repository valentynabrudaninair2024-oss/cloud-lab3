FROM python:3.12-slim

WORKDIR /emulator
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY emulator.py devices.json ./

RUN useradd --create-home sensor
USER sensor

ENV PYTHONUNBUFFERED=1
ENTRYPOINT ["python", "emulator.py"]
