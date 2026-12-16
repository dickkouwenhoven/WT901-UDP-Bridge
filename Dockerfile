FROM python:3.12-slim AS base

WORKDIR /app

COPY pyproject.toml README.md ./
COPY wt901_udp_bridge ./wt901_udp_bridge

RUN pip install --no-cache-dir .

# UDP port the WT901 streams to — must be published (-p 1399:1399/udp)
EXPOSE 1399/udp

ENTRYPOINT ["wt901_udp_bridge"]
