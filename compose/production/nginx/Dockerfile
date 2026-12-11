FROM docker.io/nginx:1.31.10-alpine
COPY ./compose/production/nginx/default.conf /etc/nginx/conf.d/default.conf
COPY ./compose/production/nginx/https.conf /etc/nginx/microflix-https.conf
COPY ./compose/production/nginx/40-enable-https.sh /docker-entrypoint.d/
