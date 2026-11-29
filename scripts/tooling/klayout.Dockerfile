FROM ubuntu:24.04
RUN apt-get update && apt-get install -y wget ca-certificates && \
    wget -q https://github.com/TinyTapeout/klayout/releases/download/v0.30.12/klayout_0.30.12-1_ubuntu24.04_amd64.deb && \
    apt-get install -y ./klayout_0.30.12-1_ubuntu24.04_amd64.deb && rm -f *.deb && rm -rf /var/lib/apt/lists/*
