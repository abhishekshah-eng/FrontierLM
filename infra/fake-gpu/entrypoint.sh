#!/bin/sh
set -e
env | grep '^FAKE_' > /etc/fake-gpu.env || true
install -d -m 700 -o ubuntu -g ubuntu /home/ubuntu/.ssh
printf '%s\n' "$AUTHORIZED_KEY" > /home/ubuntu/.ssh/authorized_keys
chown ubuntu:ubuntu /home/ubuntu/.ssh/authorized_keys && chmod 600 /home/ubuntu/.ssh/authorized_keys
if [ -n "$PASSWORD" ]; then echo "ubuntu:$PASSWORD" | chpasswd; fi
if [ -n "$FAKE_VLLM" ] && [ ! -d /home/ubuntu/venv ]; then
  su ubuntu -c "python3 -m venv /home/ubuntu/venv"
  site=$(su ubuntu -c "/home/ubuntu/venv/bin/python -c 'import site; print(site.getsitepackages()[0])'")
  mkdir -p "$site/vllm-$FAKE_VLLM.dist-info"
  printf 'Metadata-Version: 2.1\nName: vllm\nVersion: %s\n' "$FAKE_VLLM" > "$site/vllm-$FAKE_VLLM.dist-info/METADATA"
  chown -R ubuntu:ubuntu /home/ubuntu/venv
fi
exec /usr/sbin/sshd -D -e
