#!/bin/sh
set -eu

if [ -s /etc/letsencrypt/live/microflix.site/fullchain.pem ]; then
    cp /etc/nginx/microflix-https.conf /etc/nginx/conf.d/https.conf
else
    rm -f /etc/nginx/conf.d/https.conf
fi
nginx -t
