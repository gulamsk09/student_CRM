FROM python:3.11-slim

WORKDIR /app

# Build dependencies + nginx (assetlinks.json serve karne ke liye)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    nginx \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Streamlit config directory taaki secrets mount ho sakein
RUN mkdir -p /app/.streamlit /var/www/.well-known

# Start script banate hain jo APP_FILE ke hisaab se sahi assetlinks.json banayega
RUN printf '#!/bin/sh\n\
PORT_NUM="${PORT:-8080}"\n\
if [ "$APP_FILE" = "parent_app.py" ]; then\n\
  PKG="in.aimiitmedicalnagpur.parent"\n\
else\n\
  PKG="in.aimiitmedicalnagpur.crm"\n\
fi\n\
cat <<EOF > /var/www/.well-known/assetlinks.json\n\
[{\n\
  "relation": ["delegate_permission/common.handle_all_urls"],\n\
  "target": {\n\
    "namespace": "android_app",\n\
    "package_name": "$PKG",\n\
    "sha256_cert_fingerprints": [\n\
      "A8:3C:FD:8C:FB:D3:C7:CF:94:9B:F2:ED:10:06:A4:A0:16:B8:B1:B9:6A:EF:EB:77:6D:34:27:B1:94:FE:3E:FC"\n\
    ]\n\
  }\n\
}]\n\
EOF\n\
cat <<EOF > /etc/nginx/sites-available/default\n\
server {\n\
    listen $PORT_NUM;\n\
    server_name _;\n\
\n\
    location = /.well-known/assetlinks.json {\n\
        alias /var/www/.well-known/assetlinks.json;\n\
        default_type application/json;\n\
        add_header Access-Control-Allow-Origin *;\n\
    }\n\
\n\
    location / {\n\
        proxy_pass http://127.0.0.1:8501;\n\
        proxy_http_version 1.1;\n\
        proxy_set_header Upgrade \$http_upgrade;\n\
        proxy_set_header Connection "upgrade";\n\
        proxy_set_header Host \$host;\n\
        proxy_set_header X-Real-IP \$remote_addr;\n\
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;\n\
        proxy_set_header X-Forwarded-Proto \$scheme;\n\
        proxy_read_timeout 86400;\n\
    }\n\
}\n\
EOF\n\
streamlit run "$APP_FILE" --server.port=8501 --server.address=127.0.0.1 --server.headless=true &\n\
ST_PID=$!\n\
for i in $(seq 1 60); do\n\
  python3 -c "import socket; s=socket.create_connection(('127.0.0.1',8501),1); s.close()" 2>/dev/null && break\n\
  sleep 1\n\
done\n\
nginx -g "daemon off;"\n\
wait $ST_PID\n' > /app/start.sh && chmod +x /app/start.sh

ENV APP_FILE=app.py
CMD ["/app/start.sh"]

