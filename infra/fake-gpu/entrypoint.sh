#!/bin/sh
set -e
env | grep '^FAKE_' > /etc/fake-gpu.env || true
install -d -o ubuntu -g ubuntu /var/lib/fake-docker
[ -f /var/lib/fake-docker/images ] || { for i in $FAKE_IMAGES; do echo "$i"; done > /var/lib/fake-docker/images; }
chown ubuntu:ubuntu /var/lib/fake-docker/images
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
snap=/home/ubuntu/.cache/huggingface/hub/models--fake-org--preloaded-7b/snapshots/5a6b7c8d9e0f
if [ -n "$FAKE_PRELOADED_MODEL" ] && [ ! -d "$snap" ]; then
  mkdir -p "$snap"
  printf '{"architectures": ["LlamaForCausalLM"], "num_hidden_layers": 32, "hidden_size": 4096}\n' > "$snap/config.json"
  head -c 2000000 /dev/zero > "$snap/model.safetensors"
  chown -R ubuntu:ubuntu /home/ubuntu/.cache
fi
exec /usr/sbin/sshd -D -e
