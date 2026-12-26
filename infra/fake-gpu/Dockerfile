# A pretend GPU machine for developing the GPU servers screens: real SSH, fake GPU tools.
FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends openssh-server python3 python3-venv procps curl ca-certificates \
    && rm -rf /var/lib/apt/lists/* && mkdir -p /run/sshd \
    && useradd -m -s /bin/bash ubuntu
COPY bin/ /usr/local/bin/
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /usr/local/bin/* /entrypoint.sh
EXPOSE 22
ENTRYPOINT ["/entrypoint.sh"]
